# backend/services/ai_service.py
# AI 调用服务 - 封装所有 AI 相关操作

import asyncio
import contextvars
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from threading import BoundedSemaphore, Event, RLock
from typing import Callable, Optional
import weakref
from openai import AsyncOpenAI, OpenAI
try:
    from openai import DefaultAsyncHttpxClient
except ImportError:  # pragma: no cover
    DefaultAsyncHttpxClient = None
try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None

logger = logging.getLogger(__name__)
from backend.config import (
    API_KEY_ORIGIN,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEFAULT_TEMPERATURE,
)
from backend.utils.ai_json import clean_json_response, safe_json_loads
from backend.services.ai_diagnostics_service import classify_ai_error, missing_key_error
from backend.services.ai_provider_service import (
    DEFAULT_MODELS,
    detect_unsupported_capability,
    is_capability_unsupported,
    is_keyless_local_url,
    mark_capability_unsupported,
    normalize_base_url,
    normalize_models,
    provider_descriptor,
    structured_request_options,
    url_origin_key,
)

# AI 调用超时（秒）
AI_TIMEOUT = 60


def _bounded_env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)) or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


AI_MAX_CONCURRENT = _bounded_env_int("TOUHOU_AI_MAX_CONCURRENT", 4, 1, 8)
_AI_EXECUTOR = ThreadPoolExecutor(max_workers=AI_MAX_CONCURRENT, thread_name_prefix="touhou-ai")
_AI_CAPACITY = BoundedSemaphore(AI_MAX_CONCURRENT)
E2E_MOCK_AI = os.environ.get("TOUHOU_E2E_MOCK_AI", "").lower() in ("1", "true", "yes")

# 支持默认列表与本地配置的兼容模型
_configured_models = os.environ.get("TOUHOU_AI_MODELS", "").strip()
AVAILABLE_MODELS = normalize_models(
    _configured_models.split(",") if _configured_models else DEFAULT_MODELS,
    DEEPSEEK_MODEL,
)


@dataclass
class AIStreamContext:
    on_chunk: Callable[[str], None]
    cancelled: Event
    on_event: Optional[Callable[[str, dict], None]] = None


_stream_context = contextvars.ContextVar("ai_stream_context", default=None)
_last_usage_context = contextvars.ContextVar("last_ai_usage", default=None)
_last_error_context = contextvars.ContextVar("last_ai_error", default=None)
_last_runtime_context = contextvars.ContextVar("last_ai_runtime", default=None)
_service_usage_var = contextvars.ContextVar("ai_service_last_usage", default=None)
_service_error_var = contextvars.ContextVar("ai_service_last_error", default=None)
_service_runtime_var = contextvars.ContextVar("ai_service_last_runtime", default=None)
_RETRYABLE_ERROR_CODES = ("rate_limit", "timeout", "network", "unknown")
_PENDING_CLOSE_TASKS: set = set()


def _schedule_client_close(client, loop=None) -> None:
    """Schedule async client.close() with a strong task reference to prevent GC leaks."""
    closer = getattr(client, "close", None)
    if not callable(closer):
        return
    try:
        target_loop = loop
        if target_loop is None:
            try:
                target_loop = asyncio.get_running_loop()
            except RuntimeError:
                target_loop = None
        if target_loop is None or target_loop.is_closed() or not target_loop.is_running():
            return

        def _spawn_close() -> None:
            try:
                res = closer()
                if asyncio.iscoroutine(res):
                    task = asyncio.create_task(res)
                    _PENDING_CLOSE_TASKS.add(task)
                    task.add_done_callback(_PENDING_CLOSE_TASKS.discard)
            except Exception:
                logger.debug("Deferred async OpenAI client close failed", exc_info=True)

        target_loop.call_soon_threadsafe(_spawn_close)
    except Exception:
        logger.debug("Failed to schedule async OpenAI client close", exc_info=True)


def _usage_field(obj, name: str, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _extract_cached_tokens(usage) -> int:
    """Normalize provider-specific KV prefix cache hit token counts."""
    details = _usage_field(usage, "prompt_tokens_details")
    candidates = (
        _usage_field(details, "cached_tokens"),
        _usage_field(usage, "prompt_cache_hit_tokens"),
        _usage_field(usage, "cache_read_input_tokens"),
        _usage_field(usage, "cached_content_token_count"),
        _usage_field(usage, "cached_tokens"),
    )
    for value in candidates:
        if value is not None:
            try:
                parsed = int(value)
                if parsed >= 0:
                    return parsed
            except (TypeError, ValueError):
                continue
    return 0


def _normalize_usage(usage=None) -> dict:
    if not usage:
        return {}
    prompt_tokens = max(0, int(_usage_field(usage, "prompt_tokens", 0) or 0))
    completion_tokens = max(0, int(_usage_field(usage, "completion_tokens", 0) or 0))
    total_tokens = max(0, int(_usage_field(usage, "total_tokens", 0) or 0))
    cached_tokens = _extract_cached_tokens(usage)
    if prompt_tokens > 0:
        cached_tokens = min(cached_tokens, prompt_tokens)
    cache_hit_ratio = round(cached_tokens / prompt_tokens, 4) if prompt_tokens > 0 else 0.0
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cached_tokens": cached_tokens,
        "cache_hit_ratio": cache_hit_ratio,
    }


def _strip_auth_header_sync(request) -> None:
    request.headers.pop("authorization", None)


async def _strip_auth_header_async(request) -> None:
    request.headers.pop("authorization", None)


def build_openai_client(
    *,
    api_key: str,
    base_url: str,
    timeout: float = AI_TIMEOUT,
    max_retries: int = 0,
    async_mode: bool = False,
):
    """Build OpenAI/AsyncOpenAI client; omit Authorization header cleanly for keyless local endpoints."""
    cleaned_key = str(api_key or "").strip()
    keyless = not cleaned_key
    kwargs = {
        "api_key": cleaned_key if cleaned_key else "local-no-key",
        "base_url": base_url,
        "timeout": timeout,
        "max_retries": max_retries,
    }
    if async_mode:
        if httpx is not None:
            http_client_cls = DefaultAsyncHttpxClient or httpx.AsyncClient
            client_kwargs = {
                "follow_redirects": True,
                "timeout": httpx.Timeout(float(timeout), connect=10.0),
                "limits": httpx.Limits(
                    max_connections=max(8, AI_MAX_CONCURRENT * 2),
                    max_keepalive_connections=max(4, AI_MAX_CONCURRENT),
                    keepalive_expiry=30.0,
                ),
            }
            if keyless:
                client_kwargs["event_hooks"] = {"request": [_strip_auth_header_async]}
            kwargs["http_client"] = http_client_cls(**client_kwargs)
        return AsyncOpenAI(**kwargs)
    if keyless and httpx is not None:
        kwargs["http_client"] = httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(float(timeout), connect=10.0),
            event_hooks={"request": [_strip_auth_header_sync]},
        )
    return OpenAI(**kwargs)


def compress_prompt(prompt: str, max_chars: int = None):
    """Deterministically compact oversized prompts while preserving instructions."""
    text = str(prompt or "")
    limit = max_chars or int(os.environ.get("TOUHOU_MAX_PROMPT_CHARS", "48000") or 48000)
    limit = max(4000, limit)
    if len(text) <= limit:
        return text, {"compressed": False, "original_chars": len(text), "prompt_chars": len(text)}
    head_size = int(limit * 0.32)
    tail_size = int(limit * 0.56)
    # Do not detach a structured record's body from its identity at a cut.
    head_end = text.rfind("\n", 0, head_size) + 1
    tail_break = text.find("\n", len(text) - tail_size)
    tail_start = tail_break + 1 if tail_break >= 0 else len(text)
    middle_budget = max(200, limit - head_size - tail_size - 120)
    middle = text[head_end:tail_start]
    anchors = [
        line.strip() for line in middle.splitlines()
        if line.strip().startswith(("##", "- ID:", "重要经历：", "尚未解决：", "关系要点："))
    ]
    anchor_text = "\n".join(anchors)
    if len(anchor_text) > middle_budget:
        kept, used = [], 0
        for line in anchors:
            if used + len(line) + 1 <= middle_budget:
                kept.append(line)
                used += len(line) + 1
        anchor_text = "\n".join(kept)
    marker = "\n\n[中段上下文已由本地压缩，保留章节标题和关键索引]\n"
    compacted = text[:head_end] + marker + anchor_text + "\n\n" + text[tail_start:]
    compacted = compacted[:limit]
    return compacted, {
        "compressed": True,
        "original_chars": len(text),
        "prompt_chars": len(compacted),
    }


def _build_messages(prompt: str, system_prompt: Optional[str] = None) -> tuple[list[dict], dict]:
    """Build OpenAI-compatible messages keeping static system prefix stable for KV cache."""
    sys_text = str(system_prompt or "").strip()
    if sys_text:
        total_limit = max(4000, int(os.environ.get("TOUHOU_MAX_PROMPT_CHARS", "48000") or 48000))
        user_limit = max(4000, total_limit - len(sys_text))
        compacted, compression = compress_prompt(prompt, max_chars=user_limit)
        messages = [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": compacted},
        ]
        compression = {
            **compression,
            "system_prompt_chars": len(sys_text),
            "total_prompt_chars": len(sys_text) + int(compression.get("prompt_chars", 0)),
            "prefix_cache_split": True,
        }
        return messages, compression
    compacted, compression = compress_prompt(prompt)
    compression = {
        **compression,
        "total_prompt_chars": int(compression.get("prompt_chars", 0)),
    }
    return [{"role": "user", "content": compacted}], compression


def _per_attempt_timeout(single_attempt: bool, model_count: int) -> float:
    """Give each candidate model attempt an independent timeout budget (45s when fallback exists)."""
    base = float(AI_TIMEOUT)
    if not single_attempt and model_count > 1 and base >= 45.0:
        return 45.0
    return base


def _outer_timeout_seconds(single_attempt: bool, model_count: int, max_attempts: int = 2) -> float:
    """Compute outer asyncio timeout so fallback models retain full per-attempt budget."""
    base = float(AI_TIMEOUT)
    if single_attempt or model_count <= 1:
        return base + min(5.0, max(0.05, base * 0.1))
    per_attempt = _per_attempt_timeout(False, model_count)
    margin = min(15.0, max(0.1, base * 0.25))
    return max(base * 2.0 + margin, per_attempt * (max(1, int(max_attempts)) + 1) + margin)


def get_outer_timeout(
    single_attempt: bool = False,
    model_count: Optional[int] = None,
    max_attempts: Optional[int] = None,
) -> float:
    """Return the outer asyncio timeout budget for the active model/retry configuration."""
    if model_count is None:
        resolved_models = max(1, len(getattr(ai_service, "available_models", AVAILABLE_MODELS) or AVAILABLE_MODELS))
    else:
        resolved_models = max(1, int(model_count))
    if max_attempts is None:
        resolved_attempts = max(1, min(4, int(os.environ.get("TOUHOU_AI_MAX_ATTEMPTS", "2") or 2)))
    else:
        resolved_attempts = max(1, min(4, int(max_attempts)))
    return _outer_timeout_seconds(single_attempt, resolved_models, max_attempts=resolved_attempts)


def _mock_response(prompt: str) -> str:
    if prompt.startswith("你是东方异变录中独立的人物"):
        return json.dumps({"commands": [{"kind": "speak", "text": "先坐下喝杯茶吧。接下来的安排，我会自己想清楚。", "target_id": "@player"}]}, ensure_ascii=False)
    if prompt.startswith("你是东方异变录的主持人"):
        return json.dumps({"description": "庭院中的风轻轻拂过，方才的回应仍留在耳边。你可以继续交谈，也可以按自己的想法行动。", "cited_event_ids": []}, ensure_ascii=False)
    is_dialogue = "## 当前NPC信息" in prompt or ('"selected_npc": "' in prompt and '"exit_dialogue"' in prompt)
    completes_incident = "完成结界裂隙" in prompt or "稳定博丽大结界" in prompt
    payload = {
        "description": "灵力沿着御札纹路稳定下来，周围的结界波纹逐渐恢复平静。",
        "time_cost": 0.5,
        "relationship_update": "博丽灵梦:友好(共同稳定结界)" if is_dialogue else None,
        "task_updates": ([{
            "action": "complete",
            "task_id": "main_touhou_rift_01",
            "info": "结界裂隙已经通过自由行动稳定。"
        }] if completes_incident else []),
        "memory_updates": ([{
            "npc_name": "博丽灵梦",
            "summary": "玩家与灵梦共同稳定了博丽神社附近的结界。",
            "tags": ["异变", "合作"],
            "importance": 8,
            "emotion": "信任"
        }] if is_dialogue else []),
        "open_event": None,
        "spellcard_result": None,
        "player_state_delta": {},
    }
    if is_dialogue:
        payload["exit_dialogue"] = False
        payload["description"] = "（灵梦收起御札，确认结界已经稳定）‘这次做得不错。之后有新动静，我会告诉你。’"
    else:
        payload["is_dead"] = False
        payload["new_location"] = None
    return json.dumps(payload, ensure_ascii=False)


def set_stream_context(
    on_chunk: Callable[[str], None],
    cancelled: Event,
    on_event: Optional[Callable[[str, dict], None]] = None,
):
    return _stream_context.set(
        AIStreamContext(on_chunk=on_chunk, cancelled=cancelled, on_event=on_event)
    )


def emit_stream_event(event: str, payload: dict) -> None:
    ctx = _stream_context.get()
    if ctx and callable(ctx.on_event) and not ctx.cancelled.is_set():
        try:
            ctx.on_event(event, payload)
        except Exception as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("ai_service.emit_stream_event", exc, context=event)


def reset_stream_context(token):
    _stream_context.reset(token)


class AIService:
    """AI 服务单例"""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._client_lock = RLock()
        self._async_clients = {}
        self._api_key = DEEPSEEK_API_KEY
        self._has_key = bool(self._api_key)
        self._base_url = normalize_base_url(DEEPSEEK_BASE_URL)
        self._key_origin = (
            self._resolve_initial_key_origin(API_KEY_ORIGIN) if self._has_key else None
        )
        self._key_origin_for_key = self._api_key if self._key_origin is not None else None
        self._available_models = list(AVAILABLE_MODELS)
        self.client = self._make_client()
        self._model = DEEPSEEK_MODEL if DEEPSEEK_MODEL in self._available_models else self._available_models[0]

    def _resolve_initial_key_origin(self, persisted_origin: str):
        raw_origin = str(persisted_origin or "").strip()
        if raw_origin:
            try:
                return url_origin_key(raw_origin)
            except ValueError:
                logger.warning("Ignoring invalid TOUHOU_API_KEY_ORIGIN; failing closed for stored key")
                return ("", "", 0)
        try:
            return url_origin_key(self._base_url)
        except ValueError:
            return None

    @property
    def key_origin(self):
        origin = getattr(self, "_key_origin", None)
        if origin is None:
            return None
        bound_key = getattr(self, "_key_origin_for_key", None)
        if bound_key is not None and str(getattr(self, "_api_key", "") or "") != bound_key:
            return None
        return origin

    @property
    def last_usage(self):
        return dict(_service_usage_var.get() or {})

    def _remember_usage(self, usage=None):
        _service_usage_var.set(_normalize_usage(usage))

    @property
    def last_error(self):
        return dict(_service_error_var.get() or {})

    def _remember_error(self, error=None):
        _service_error_var.set(dict(error or {}))

    @property
    def last_runtime(self):
        return dict(_service_runtime_var.get() or {})

    def _remember_runtime(self, runtime=None):
        _service_runtime_var.set(dict(runtime or {}))
    
    def _has_origin_mismatch(self) -> bool:
        """True when the stored API key is explicitly bound to a different origin than base_url."""
        key_origin = self.key_origin
        if key_origin is None:
            return False
        try:
            current_origin = url_origin_key(self.base_url)
        except ValueError:
            return True
        return key_origin != current_origin

    def _effective_api_key(self) -> str:
        """Return API key eligible for the active base_url, never forwarding keys across origins."""
        if not getattr(self, "_has_key", False):
            return ""
        key = str(getattr(self, "_api_key", "") or "").strip()
        if not key:
            return ""
        if self._has_origin_mismatch():
            return ""
        return key

    @property
    def is_keyless_local(self) -> bool:
        return is_keyless_local_url(self.base_url)

    @property
    def is_ready(self) -> bool:
        if self.is_keyless_local:
            return True
        return bool(getattr(self, "_has_key", False) and not self._has_origin_mismatch())

    @property
    def auth_mode(self) -> str:
        if self.is_keyless_local:
            return "api_key" if self._effective_api_key() else "local_keyless"
        if getattr(self, "_has_key", False) and not self._has_origin_mismatch():
            return "api_key"
        return "unconfigured"

    def _make_client(self):
        if not self.is_ready:
            return None
        return build_openai_client(
            api_key=self._effective_api_key(),
            base_url=self._base_url,
            timeout=AI_TIMEOUT,
            max_retries=0,
            async_mode=False,
        )

    def _make_async_client(self):
        if not self.is_ready:
            return None
        return build_openai_client(
            api_key=self._effective_api_key(),
            base_url=self._base_url,
            timeout=AI_TIMEOUT,
            max_retries=0,
            async_mode=True,
        )

    def _get_async_client(self):
        """Return (client, pooled) reusing persistent AsyncOpenAI per (base_url, effective_key, loop)."""
        if not self.is_ready:
            return None, False
        loop = asyncio.get_running_loop()
        pool = getattr(self, "_async_clients", None)
        if pool is None:
            pool = {}
            self._async_clients = pool
        effective_key = self._effective_api_key()
        key = (self._base_url, effective_key, id(loop))
        with self._client_lock:
            stale_keys = []
            for cached_key, (loop_ref, _cached_client) in list(pool.items()):
                cached_loop = loop_ref()
                if cached_loop is None or cached_loop.is_closed():
                    stale_keys.append(cached_key)
            for stale_key in stale_keys:
                pool.pop(stale_key, None)
            existing = pool.get(key)
            if existing is not None:
                cached_loop, cached_client = existing[0](), existing[1]
                if cached_loop is loop and not loop.is_closed():
                    return cached_client, True
                pool.pop(key, None)
        client = self._make_async_client()
        if client is None:
            return None, False
        if isinstance(client, AsyncOpenAI):
            lost_race = False
            with self._client_lock:
                existing = pool.get(key)
                if existing is not None and existing[0]() is loop and not loop.is_closed():
                    winner = existing[1]
                    lost_race = True
                else:
                    pool[key] = (weakref.ref(loop), client)
                    winner = client
            if lost_race:
                _schedule_client_close(client, loop)
            return winner, True
        return client, False

    def _invalidate_async_clients(self) -> None:
        pool = getattr(self, "_async_clients", None)
        if not pool:
            return
        with self._client_lock:
            entries = list(pool.values())
            pool.clear()
        for loop_ref, client in entries:
            loop = loop_ref()
            _schedule_client_close(client, loop)

    async def close_async_clients(self) -> None:
        """Close pooled AsyncOpenAI clients cleanly on application shutdown."""
        pool = getattr(self, "_async_clients", None)
        if not pool:
            return
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None
        with self._client_lock:
            entries = list(pool.values())
            pool.clear()
        for loop_ref, client in entries:
            loop = loop_ref()
            closer = getattr(client, "close", None)
            if not callable(closer):
                continue
            if loop is None or loop.is_closed():
                continue
            if current_loop is None or loop is current_loop:
                try:
                    res = closer()
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    logger.debug("Ignoring error closing pooled AsyncOpenAI client", exc_info=True)

    def _uses_real_openai_client(self) -> bool:
        client = self._current_client()
        return client is not None and type(client) is OpenAI

    async def _acall_native_capture(
        self,
        prompt: str,
        temperature: float = DEFAULT_TEMPERATURE,
        *,
        max_output_tokens: Optional[int] = None,
        single_attempt: bool = False,
        structured: bool = False,
        on_chunk: Optional[Callable[[str], None]] = None,
        cancelled: Optional[Event] = None,
        system_prompt: Optional[str] = None,
    ) -> tuple:
        """Coroutine-cancellable AsyncOpenAI call returning (text, usage, error, runtime)."""
        started_at = time.perf_counter()
        requested_model = self.model
        if not self.is_ready:
            error = missing_key_error()
            runtime = {
                "requested_model": requested_model,
                "used_model": None,
                "attempts": 0,
                "fallback_used": False,
                "error_code": error["code"],
                "elapsed_ms": 0,
            }
            return f"【AI调用失败】{error['message']}", {}, error, runtime

        messages, compression = _build_messages(prompt, system_prompt)
        configured_fallback = os.environ.get("DEEPSEEK_FALLBACK_MODEL", "").strip()
        fallbacks = [configured_fallback] if configured_fallback in self.available_models else []
        fallbacks.extend(model for model in self.available_models if model != requested_model and model not in fallbacks)
        models = [requested_model] + fallbacks
        max_attempts = max(1, min(4, int(os.environ.get("TOUHOU_AI_MAX_ATTEMPTS", "2") or 2)))
        if single_attempt:
            models, max_attempts = models[:1], 1
        attempt_timeout = _per_attempt_timeout(single_attempt, len(models))

        client, pooled = self._get_async_client()
        if client is None:
            error = missing_key_error()
            runtime = {
                **compression,
                "requested_model": requested_model,
                "used_model": None,
                "attempts": 0,
                "fallback_used": False,
                "error_code": error["code"],
                "elapsed_ms": int((time.perf_counter() - started_at) * 1000),
            }
            return f"【AI调用失败】{error['message']}", {}, error, runtime

        attempts = []
        last_error = None
        partial_output = False
        is_local = self.is_keyless_local
        try:
            for model_index, model_name in enumerate(models):
                if cancelled and cancelled.is_set():
                    last_error = classify_ai_error("timeout", is_local=is_local)
                    break
                for attempt in range(1, max_attempts + 1):
                    if cancelled and cancelled.is_set():
                        last_error = classify_ai_error("timeout", is_local=is_local)
                        break
                    options = {}
                    if structured:
                        options.update(structured_request_options(self.base_url, model_name))
                    if max_output_tokens is not None:
                        options["max_tokens"] = max(1, int(max_output_tokens))
                    emitted_non_ws = False
                    try:
                        stream_allowed = (
                            on_chunk is not None
                            and not is_capability_unsupported(self.base_url, model_name, "stream")
                        )
                        if stream_allowed:
                            parts = []
                            leading_ws = []
                            captured_usage = {}
                            request_options = {
                                "model": model_name,
                                "messages": messages,
                                "temperature": temperature,
                                "timeout": attempt_timeout,
                                "stream": True,
                                **options,
                            }
                            stream = None
                            fallback_to_non_stream = False
                            for _cap_round in range(5):
                                try:
                                    use_stream_opts = not is_capability_unsupported(
                                        self.base_url, model_name, "stream_options"
                                    )
                                    if use_stream_opts:
                                        stream = await client.chat.completions.create(
                                            **request_options,
                                            stream_options={"include_usage": True},
                                        )
                                    else:
                                        stream = await client.chat.completions.create(**request_options)
                                    break
                                except Exception as stream_exc:
                                    sent = dict(request_options)
                                    if not is_capability_unsupported(self.base_url, model_name, "stream_options"):
                                        sent["stream_options"] = {"include_usage": True}
                                    cap = detect_unsupported_capability(stream_exc, sent)
                                    if cap == "stream_options":
                                        mark_capability_unsupported(self.base_url, model_name, "stream_options")
                                        continue
                                    if cap == "stream":
                                        mark_capability_unsupported(self.base_url, model_name, "stream")
                                        fallback_to_non_stream = True
                                        break
                                    if cap and cap in request_options:
                                        mark_capability_unsupported(self.base_url, model_name, cap)
                                        request_options.pop(cap, None)
                                        options.pop(cap, None)
                                        continue
                                    raise
                            if not fallback_to_non_stream:
                                async for chunk in stream:
                                    if cancelled and cancelled.is_set():
                                        closer = getattr(stream, "close", None)
                                        if callable(closer):
                                            try:
                                                res = closer()
                                                if asyncio.iscoroutine(res):
                                                    await res
                                            except Exception:
                                                pass
                                        break
                                    if getattr(chunk, "usage", None):
                                        captured_usage = _normalize_usage(chunk.usage)
                                    choices = getattr(chunk, "choices", None) or []
                                    delta = getattr(choices[0], "delta", None) if choices else None
                                    text = getattr(delta, "content", None) if delta is not None else None
                                    if text:
                                        parts.append(text)
                                        if emitted_non_ws:
                                            on_chunk(text)
                                        elif text.strip():
                                            emitted_non_ws = True
                                            for ws in leading_ws:
                                                on_chunk(ws)
                                            leading_ws.clear()
                                            on_chunk(text)
                                        else:
                                            leading_ws.append(text)
                                if cancelled and cancelled.is_set():
                                    last_error = classify_ai_error("timeout", is_local=is_local)
                                    partial_output = emitted_non_ws
                                    attempts.append({
                                        "model": model_name,
                                        "attempt": attempt,
                                        "status": "cancelled",
                                        "code": last_error["code"],
                                    })
                                    break
                                joined = "".join(parts)
                                if not joined.strip():
                                    raise ValueError("AI 流式响应内容为空")
                                attempts.append({"model": model_name, "attempt": attempt, "status": "ok"})
                                runtime = {
                                    **compression,
                                    "requested_model": requested_model,
                                    "used_model": model_name,
                                    "attempts": len(attempts),
                                    "attempt_log": attempts,
                                    "fallback_used": model_index > 0,
                                    "error_code": "",
                                    "elapsed_ms": int((time.perf_counter() - started_at) * 1000),
                                }
                                return joined, captured_usage, {}, runtime

                        response = None
                        for _cap_round in range(3):
                            try:
                                response = await client.chat.completions.create(
                                    model=model_name,
                                    messages=messages,
                                    temperature=temperature,
                                    timeout=attempt_timeout,
                                    **options,
                                )
                                break
                            except Exception as cap_exc:
                                cap = detect_unsupported_capability(cap_exc, options)
                                if cap and cap in options:
                                    mark_capability_unsupported(self.base_url, model_name, cap)
                                    options.pop(cap, None)
                                    continue
                                raise
                        choices = getattr(response, "choices", None) or []
                        if not choices:
                            raise ValueError("AI 响应缺少 choices")
                        message = getattr(choices[0], "message", None)
                        content = getattr(message, "content", None) if message is not None else None
                        if content is None:
                            raise ValueError("AI 响应内容为空")
                        captured_usage = _normalize_usage(getattr(response, "usage", None))
                        if on_chunk is not None and content and not (cancelled and cancelled.is_set()):
                            emitted_non_ws = True
                            on_chunk(content)
                        attempts.append({"model": model_name, "attempt": attempt, "status": "ok"})
                        runtime = {
                            **compression,
                            "requested_model": requested_model,
                            "used_model": model_name,
                            "attempts": len(attempts),
                            "attempt_log": attempts,
                            "fallback_used": model_index > 0,
                            "finish_reason": getattr(choices[0], "finish_reason", None),
                            "structured": structured,
                            "error_code": "",
                            "elapsed_ms": int((time.perf_counter() - started_at) * 1000),
                        }
                        return content, captured_usage, {}, runtime
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        last_error = classify_ai_error(exc, is_local=is_local)
                        attempts.append({
                            "model": model_name,
                            "attempt": attempt,
                            "status": "error",
                            "code": last_error["code"],
                        })
                        if emitted_non_ws or (cancelled and cancelled.is_set()):
                            partial_output = emitted_non_ws
                            break
                        retryable = last_error["code"] in _RETRYABLE_ERROR_CODES
                        if retryable and attempt < max_attempts:
                            delay = min(1.5, 0.25 * (2 ** (attempt - 1)))
                            await asyncio.sleep(delay)
                            continue
                        break
                if partial_output or (cancelled and cancelled.is_set()) or (last_error and last_error["code"] in ("authentication", "quota", "missing_key", "local_unreachable")):
                    break
        finally:
            if not pooled:
                try:
                    close_res = client.close()
                    if asyncio.iscoroutine(close_res):
                        await close_res
                except Exception:
                    pass
        error = last_error or classify_ai_error("unknown error")
        runtime = {
            **compression,
            "requested_model": requested_model,
            "used_model": attempts[-1]["model"] if attempts else requested_model,
            "attempts": len(attempts),
            "attempt_log": attempts,
            "fallback_used": any(item["model"] != requested_model for item in attempts),
            "error_code": error["code"],
            "partial_output": partial_output,
            "elapsed_ms": int((time.perf_counter() - started_at) * 1000),
        }
        return f"【AI调用失败】{error['message']}", {}, error, runtime

    async def acall_native(
        self,
        prompt: str,
        temperature: float = DEFAULT_TEMPERATURE,
        *,
        max_output_tokens: Optional[int] = None,
        single_attempt: bool = False,
        structured: bool = False,
        on_chunk: Optional[Callable[[str], None]] = None,
        cancelled: Optional[Event] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """True coroutine-cancellable OpenAI call using AsyncOpenAI."""
        result, usage, error, runtime = await self._acall_native_capture(
            prompt,
            temperature,
            max_output_tokens=max_output_tokens,
            single_attempt=single_attempt,
            structured=structured,
            on_chunk=on_chunk,
            cancelled=cancelled,
            system_prompt=system_prompt,
        )
        self._remember_usage(usage)
        self._remember_error(error)
        self._remember_runtime(runtime)
        return result

    @property
    def model(self):
        return self._model

    @property
    def base_url(self):
        return getattr(self, "_base_url", normalize_base_url(DEEPSEEK_BASE_URL))

    @property
    def available_models(self):
        return list(getattr(self, "_available_models", AVAILABLE_MODELS))

    @property
    def provider(self):
        return provider_descriptor(self.base_url, self.available_models, self.model)

    def _swap_client(self, new_client):
        lock = getattr(self, "_client_lock", None)
        if lock is not None:
            with lock:
                old_client = getattr(self, "client", None)
                self.client = new_client
        else:
            old_client = getattr(self, "client", None)
            self.client = new_client
        if old_client is not None and old_client is not new_client:
            closer = getattr(old_client, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def _current_client(self):
        lock = getattr(self, "_client_lock", None)
        if lock is not None:
            with lock:
                return getattr(self, "client", None)
        return getattr(self, "client", None)

    def set_provider(self, base_url: str, models, model_name: str = "") -> bool:
        previous_url = self.base_url
        normalized_url = normalize_base_url(base_url)
        normalized_models = normalize_models(models, model_name or self.model)
        selected = str(model_name or self.model).strip()
        if selected not in normalized_models:
            selected = normalized_models[0]
        # Pin existing key to its prior origin before moving so switching from a cloud
        # provider to a keyless local HTTP endpoint never forwards the cloud API key.
        if getattr(self, "_has_key", False) and self.key_origin is None:
            try:
                self._key_origin = url_origin_key(previous_url)
                self._key_origin_for_key = str(getattr(self, "_api_key", "") or "")
            except ValueError:
                self._key_origin = None
                self._key_origin_for_key = None
        self._base_url = normalized_url
        self._available_models = normalized_models
        self._model = selected
        self._invalidate_async_clients()
        self._swap_client(self._make_client())
        return True

    def set_model(self, model_name: str) -> bool:
        """动态切换模型"""
        if model_name in self.available_models:
            self._model = model_name
            logger.info(f"🔄 AI 模型已切换为: {model_name}")
            return True
        logger.warning(f"⚠️ 不支持的模型: {model_name}，可用模型: {self.available_models}")
        return False
    
    def set_api_key(self, api_key: str, *, origin_url: Optional[str] = None) -> bool:
        """动态设置 API Key"""
        if api_key:
            self._api_key = api_key
            self._has_key = True
            target_url = str(origin_url or "").strip() or self.base_url
            try:
                self._key_origin = url_origin_key(normalize_base_url(target_url))
            except ValueError:
                try:
                    self._key_origin = url_origin_key(self.base_url)
                except ValueError:
                    self._key_origin = None
            self._key_origin_for_key = api_key if self._key_origin is not None else None
            self._invalidate_async_clients()
            self._swap_client(self._make_client())
            logger.info("🔄 API Key 已更新")
            return True
        return False
    
    def call(self, prompt: str, temperature: float = DEFAULT_TEMPERATURE, *, max_output_tokens=None, single_attempt=False, structured=False, cancelled: Optional[Event] = None, system_prompt: Optional[str] = None) -> str:
        """调用 AI API（同步阻塞）"""
        if E2E_MOCK_AI:
            self._remember_error()
            mock_input = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
            result = _mock_response(mock_input)
            self._remember_usage({
                "prompt_tokens": max(1, len(mock_input) // 3),
                "completion_tokens": max(1, len(result) // 3),
                "total_tokens": max(2, (len(mock_input) + len(result)) // 3),
            })
            self._remember_runtime({
                "requested_model": self.model,
                "used_model": self.model,
                "attempts": 1,
                "fallback_used": False,
                "compressed": False,
                "original_chars": len(prompt),
                "prompt_chars": len(prompt),
                "system_prompt_chars": len(system_prompt or ""),
                "prefix_cache_split": bool(system_prompt),
            })
            return result
        active_client = self._current_client()
        if not active_client:
            self._remember_usage()
            error = missing_key_error()
            self._remember_error(error)
            self._remember_runtime({"attempts": 0, "fallback_used": False, "error_code": error["code"]})
            return f"【系统提示】{error['message']}"
        messages, compression = _build_messages(prompt, system_prompt)
        requested_model = self.model
        configured_fallback = os.environ.get("DEEPSEEK_FALLBACK_MODEL", "").strip()
        fallbacks = [configured_fallback] if configured_fallback in self.available_models else []
        fallbacks.extend(model for model in self.available_models if model != requested_model and model not in fallbacks)
        models = [requested_model] + fallbacks
        max_attempts = max(1, min(4, int(os.environ.get("TOUHOU_AI_MAX_ATTEMPTS", "2") or 2)))
        if single_attempt:
            models, max_attempts = models[:1], 1
        attempt_timeout = _per_attempt_timeout(single_attempt, len(models))
        client = active_client.with_options(max_retries=0) if (single_attempt and hasattr(active_client, "with_options")) else active_client
        request_limits = {"max_tokens": max(1, int(max_output_tokens))} if max_output_tokens is not None else {}
        attempts = []
        final_error = None
        is_local = self.is_keyless_local
        for model_index, model_name in enumerate(models):
            if cancelled and cancelled.is_set():
                final_error = classify_ai_error("timeout", is_local=is_local)
                break
            for attempt in range(1, max_attempts + 1):
                if cancelled and cancelled.is_set():
                    final_error = classify_ai_error("timeout", is_local=is_local)
                    break
                try:
                    self._remember_error()
                    call_options = dict(request_limits)
                    if structured:
                        call_options.update(structured_request_options(self.base_url, model_name))
                    response = None
                    for _cap_round in range(3):
                        try:
                            response = client.chat.completions.create(
                                model=model_name,
                                messages=messages,
                                temperature=temperature,
                                timeout=attempt_timeout,
                                **call_options,
                            )
                            break
                        except Exception as cap_exc:
                            cap = detect_unsupported_capability(cap_exc, call_options)
                            if cap and cap in call_options:
                                mark_capability_unsupported(self.base_url, model_name, cap)
                                call_options.pop(cap, None)
                                continue
                            raise
                    choices = getattr(response, "choices", None) or []
                    if not choices:
                        raise ValueError("AI 响应缺少 choices")
                    message = getattr(choices[0], "message", None)
                    content = getattr(message, "content", None) if message is not None else None
                    if content is None:
                        raise ValueError("AI 响应内容为空")
                    self._remember_usage(getattr(response, "usage", None))
                    attempts.append({"model": model_name, "attempt": attempt, "status": "ok"})
                    self._remember_runtime({
                        **compression,
                        "requested_model": requested_model,
                        "used_model": model_name,
                        "attempts": len(attempts),
                        "attempt_log": attempts,
                        "fallback_used": model_index > 0,
                        "finish_reason": getattr(choices[0], "finish_reason", None),
                        "structured": structured,
                    })
                    return content
                except Exception as exc:
                    final_error = classify_ai_error(exc, is_local=is_local)
                    attempts.append({
                        "model": model_name,
                        "attempt": attempt,
                        "status": "error",
                        "code": final_error["code"],
                    })
                    if cancelled and cancelled.is_set():
                        break
                    retryable = final_error["code"] in ("rate_limit", "timeout", "network", "unknown")
                    if retryable and attempt < max_attempts:
                        delay = min(1.5, 0.25 * (2 ** (attempt - 1)))
                        if cancelled is not None:
                            if cancelled.wait(delay):
                                break
                        else:
                            time.sleep(delay)
                        continue
                    break
            if final_error and final_error["code"] in ("authentication", "quota", "missing_key", "local_unreachable"):
                break
        self._remember_usage()
        final_error = final_error or classify_ai_error("unknown")
        self._remember_error(final_error)
        self._remember_runtime({
            **compression,
            "requested_model": requested_model,
            "used_model": attempts[-1]["model"] if attempts else requested_model,
            "attempts": len(attempts),
            "attempt_log": attempts,
            "fallback_used": any(item["model"] != requested_model for item in attempts),
            "error_code": final_error["code"],
        })
        logger.warning(f"AI调用失败: {final_error['code']} ({len(attempts)} attempts)")
        return f"【AI调用失败】{final_error['message']}"
    
    def call_json(self, prompt: str, temperature: float = DEFAULT_TEMPERATURE, default=None):
        """调用 AI 并返回 JSON 对象"""
        response = self.call(prompt, temperature)
        return safe_json_loads(response, default)

    def stream(
        self,
        prompt: str,
        temperature: float = DEFAULT_TEMPERATURE,
        *,
        cancelled: Optional[Event] = None,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ):
        """流式调用 AI API，逐块返回文本。"""
        if E2E_MOCK_AI:
            self._remember_error()
            mock_input = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
            result = _mock_response(mock_input)
            self._remember_usage({
                "prompt_tokens": max(1, len(mock_input) // 3),
                "completion_tokens": max(1, len(result) // 3),
                "total_tokens": max(2, (len(mock_input) + len(result)) // 3),
            })
            for index in range(0, len(result), 24):
                if cancelled and cancelled.is_set():
                    break
                yield result[index:index + 24]
            self._remember_runtime({
                "requested_model": self.model, "used_model": self.model,
                "attempts": 1, "fallback_used": False, "compressed": False,
                "original_chars": len(prompt), "prompt_chars": len(prompt),
                "system_prompt_chars": len(system_prompt or ""),
                "prefix_cache_split": bool(system_prompt),
            })
            return
        active_client = self._current_client()
        if not active_client:
            self._remember_usage()
            error = missing_key_error()
            self._remember_error(error)
            self._remember_runtime({
                "requested_model": self.model,
                "used_model": None,
                "attempts": 0,
                "fallback_used": False,
                "error_code": error["code"],
            })
            yield f"【系统提示】{error['message']}"
            return
        messages, compression = _build_messages(prompt, system_prompt)
        requested_model = self.model
        configured_fallback = os.environ.get("DEEPSEEK_FALLBACK_MODEL", "").strip()
        fallbacks = [configured_fallback] if configured_fallback in self.available_models else []
        fallbacks.extend(model for model in self.available_models if model != requested_model and model not in fallbacks)
        models = [requested_model] + fallbacks
        max_attempts = max(1, min(4, int(os.environ.get("TOUHOU_AI_MAX_ATTEMPTS", "2") or 2)))
        attempt_timeout = _per_attempt_timeout(False, len(models))
        attempts = []
        is_local = self.is_keyless_local
        error = classify_ai_error("unknown", is_local=is_local)
        partial_output = False
        for model_index, model_name in enumerate(models):
            if cancelled and cancelled.is_set():
                error = classify_ai_error("timeout", is_local=is_local)
                break
            for attempt in range(1, max_attempts + 1):
                if cancelled and cancelled.is_set():
                    error = classify_ai_error("timeout", is_local=is_local)
                    break
                emitted_non_ws = False
                try:
                    self._remember_usage()
                    self._remember_error()
                    request_options = {
                        "model": model_name,
                        "messages": messages,
                        "temperature": temperature,
                        "timeout": attempt_timeout,
                        "stream": True,
                    }
                    if max_output_tokens is not None:
                        request_options["max_tokens"] = int(max_output_tokens)
                    use_stream = not is_capability_unsupported(self.base_url, model_name, "stream")
                    response = None
                    if use_stream:
                        for _cap_round in range(4):
                            try:
                                use_stream_opts = not is_capability_unsupported(
                                    self.base_url, model_name, "stream_options"
                                )
                                if use_stream_opts:
                                    response = active_client.chat.completions.create(
                                        **request_options,
                                        stream_options={"include_usage": True},
                                    )
                                else:
                                    response = active_client.chat.completions.create(**request_options)
                                break
                            except Exception as exc:
                                sent = dict(request_options)
                                if not is_capability_unsupported(self.base_url, model_name, "stream_options"):
                                    sent["stream_options"] = {"include_usage": True}
                                cap = detect_unsupported_capability(exc, sent)
                                if cap == "stream_options":
                                    mark_capability_unsupported(self.base_url, model_name, "stream_options")
                                    continue
                                if cap == "stream":
                                    mark_capability_unsupported(self.base_url, model_name, "stream")
                                    use_stream = False
                                    break
                                if cap and cap in request_options:
                                    mark_capability_unsupported(self.base_url, model_name, cap)
                                    request_options.pop(cap, None)
                                    continue
                                raise
                    if not use_stream:
                        non_stream_opts = {k: v for k, v in request_options.items() if k != "stream"}
                        response = active_client.chat.completions.create(**non_stream_opts)
                        self._remember_usage(getattr(response, "usage", None))
                        choices = getattr(response, "choices", None) or []
                        msg_obj = getattr(choices[0], "message", None) if choices else None
                        content = getattr(msg_obj, "content", None) if msg_obj is not None else ""
                        if content and content.strip():
                            emitted_non_ws = True
                            yield content
                    else:
                        leading_ws = []
                        for chunk in response:
                            if cancelled and cancelled.is_set():
                                closer = getattr(response, "close", None)
                                if callable(closer):
                                    try:
                                        closer()
                                    except Exception:
                                        pass
                                break
                            if getattr(chunk, "usage", None):
                                self._remember_usage(chunk.usage)
                            choices = getattr(chunk, "choices", None) or []
                            delta_obj = getattr(choices[0], "delta", None) if choices else None
                            delta = getattr(delta_obj, "content", None) if delta_obj is not None else ""
                            if delta:
                                if emitted_non_ws:
                                    yield delta
                                elif delta.strip():
                                    emitted_non_ws = True
                                    yield from leading_ws
                                    leading_ws.clear()
                                    yield delta
                                else:
                                    leading_ws.append(delta)
                    if cancelled and cancelled.is_set():
                        error = classify_ai_error("timeout")
                        partial_output = emitted_non_ws
                        attempts.append({
                            "model": model_name,
                            "attempt": attempt,
                            "status": "cancelled",
                            "code": error["code"],
                        })
                        break
                    if not emitted_non_ws:
                        raise ValueError("AI 流式响应内容为空")
                    attempts.append({"model": model_name, "attempt": attempt, "status": "ok"})
                    self._remember_runtime({
                        **compression,
                        "requested_model": requested_model,
                        "used_model": model_name,
                        "attempts": len(attempts),
                        "attempt_log": attempts,
                        "fallback_used": model_index > 0,
                    })
                    return
                except Exception as exc:
                    error = classify_ai_error(exc, is_local=is_local)
                    attempts.append({
                        "model": model_name,
                        "attempt": attempt,
                        "status": "error",
                        "code": error["code"],
                    })
                    if emitted_non_ws or (cancelled and cancelled.is_set()):
                        partial_output = emitted_non_ws
                        break
                    retryable = error["code"] in ("rate_limit", "timeout", "network", "unknown")
                    if retryable and attempt < max_attempts:
                        delay = min(1.5, 0.25 * (2 ** (attempt - 1)))
                        if cancelled is not None:
                            if cancelled.wait(delay):
                                break
                        else:
                            time.sleep(delay)
                        continue
                    break
            if partial_output or (cancelled and cancelled.is_set()) or error["code"] in ("authentication", "quota", "missing_key", "local_unreachable"):
                break
        self._remember_usage()
        self._remember_error(error)
        self._remember_runtime({
            **compression,
            "requested_model": requested_model,
            "used_model": attempts[-1]["model"] if attempts else requested_model,
            "attempts": len(attempts),
            "attempt_log": attempts,
            "fallback_used": any(item["model"] != requested_model for item in attempts),
            "error_code": error["code"],
            "partial_output": partial_output,
        })
        if not partial_output:
            yield f"【AI调用失败】{error['message']}"

    def call_streaming(
        self,
        prompt: str,
        temperature: float,
        on_chunk: Callable[[str], None],
        cancelled: Optional[Event] = None,
        max_output_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """Stream model output to a callback while retaining the complete response."""
        parts = []
        for chunk in self.stream(
            prompt,
            temperature,
            cancelled=cancelled,
            max_output_tokens=max_output_tokens,
            system_prompt=system_prompt,
        ):
            if cancelled and cancelled.is_set():
                break
            parts.append(chunk)
            on_chunk(chunk)
        return "".join(parts)
    
    def clean_json(self, response: str) -> str:
        """清理 JSON 响应"""
        return clean_json_response(response)


# 全局单例
ai_service = AIService()


async def close_ai_clients() -> None:
    """Close pooled async HTTP/OpenAI clients cleanly."""
    await ai_service.close_async_clients()


def call_ai(prompt: str, temperature: float = DEFAULT_TEMPERATURE, *, system_prompt: Optional[str] = None) -> str:
    """便捷函数：调用 AI（同步）"""
    if system_prompt is not None:
        return ai_service.call(prompt, temperature, system_prompt=system_prompt)
    return ai_service.call(prompt, temperature)


async def call_ai_async(
    prompt: str,
    temperature: float = DEFAULT_TEMPERATURE,
    *,
    max_output_tokens=None,
    single_attempt=False,
    structured=False,
    allow_stream: bool = False,
    system_prompt: Optional[str] = None,
) -> str:
    """便捷函数：异步调用 AI（在线程池中执行，不阻塞事件循环，带总超时与取消保护）"""
    loop = asyncio.get_running_loop()
    started_at = time.perf_counter()
    stream_context = _stream_context.get()
    call_cancel = Event()
    outer_timeout = get_outer_timeout(single_attempt=bool(single_attempt))

    if stream_context:
        class _CompositeCancel:
            @staticmethod
            def is_set() -> bool:
                return call_cancel.is_set() or stream_context.cancelled.is_set()

            @staticmethod
            def wait(timeout: float = None) -> bool:
                deadline = time.monotonic() + (timeout or 0.0)
                while not _CompositeCancel.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return _CompositeCancel.is_set()
                    call_cancel.wait(min(0.05, remaining))
                return True

        effective_cancel = _CompositeCancel()
    else:
        effective_cancel = call_cancel

    if stream_context and (
        allow_stream or (max_output_tokens is None and not single_attempt and not structured)
    ):
        caller = partial(
            ai_service.call_streaming,
            on_chunk=stream_context.on_chunk,
            cancelled=effective_cancel,
            max_output_tokens=max_output_tokens,
            **({"system_prompt": system_prompt} if system_prompt else {}),
        )
    else:
        caller = ai_service.call
        if max_output_tokens is not None or single_attempt:
            caller = partial(caller, max_output_tokens=max_output_tokens, single_attempt=single_attempt)
        if structured:
            caller = partial(caller, structured=True)
        if system_prompt:
            caller = partial(caller, system_prompt=system_prompt)
        caller = partial(caller, cancelled=effective_cancel)
    args = (prompt, temperature)

    if not _AI_CAPACITY.acquire(blocking=False):
        error = classify_ai_error("provider_busy: request queue is full")
        runtime = {
            "attempts": 0,
            "error_code": error["code"],
            "elapsed_ms": 0,
            "executor_capacity": AI_MAX_CONCURRENT,
        }
        _last_usage_context.set({})
        _last_error_context.set(error)
        _last_runtime_context.set(runtime)
        return f"【AI调用失败】{error['message']}"

    slot_lock = RLock()
    slot_released = False
    worker_started = Event()

    def release_slot():
        nonlocal slot_released
        with slot_lock:
            if not slot_released:
                slot_released = True
                _AI_CAPACITY.release()

    use_streaming = bool(
        stream_context and (
            allow_stream or (max_output_tokens is None and not single_attempt and not structured)
        )
    )
    if (
        not E2E_MOCK_AI
        and ai_service._uses_real_openai_client()
        and getattr(ai_service.call, "__func__", None) is AIService.call
        and getattr(ai_service.call_streaming, "__func__", None) is AIService.call_streaming
    ):
        try:
            native_coro = ai_service._acall_native_capture(
                prompt,
                temperature,
                max_output_tokens=max_output_tokens,
                single_attempt=single_attempt,
                structured=structured,
                on_chunk=stream_context.on_chunk if use_streaming else None,
                cancelled=effective_cancel,
                system_prompt=system_prompt,
            )
            result, usage, error, runtime = await asyncio.wait_for(native_coro, timeout=outer_timeout)
        except TimeoutError:
            call_cancel.set()
            usage = {}
            error = classify_ai_error("timeout")
            runtime = {"attempts": 1, "error_code": "timeout"}
            result = f"【AI调用失败】{error['message']}"
        except asyncio.CancelledError:
            call_cancel.set()
            raise
        finally:
            release_slot()
        runtime = dict(runtime or {})
        runtime.setdefault("elapsed_ms", int((time.perf_counter() - started_at) * 1000))
        runtime.setdefault("executor_capacity", AI_MAX_CONCURRENT)
        _last_usage_context.set(usage or {})
        _last_error_context.set(error or {})
        _last_runtime_context.set(runtime)
        ai_service._remember_usage(usage)
        ai_service._remember_error(error)
        ai_service._remember_runtime(runtime)
        return result

    def call_and_capture():
        worker_started.set()
        try:
            if call_cancel.is_set():
                return f"【AI调用失败】{classify_ai_error('timeout')['message']}", {}, classify_ai_error("timeout"), {"attempts": 0, "error_code": "timeout"}
            result = caller(*args)
            return result, ai_service.last_usage, ai_service.last_error, ai_service.last_runtime
        finally:
            release_slot()

    try:
        future = loop.run_in_executor(_AI_EXECUTOR, call_and_capture)
    except BaseException:
        release_slot()
        raise

    try:
        result, usage, error, runtime = await asyncio.wait_for(
            future,
            timeout=outer_timeout
        )
    except TimeoutError:
        call_cancel.set()
        if not future.done():
            future.cancel()
        if not worker_started.is_set():
            release_slot()
        usage = {}
        error = classify_ai_error("timeout")
        runtime = {"attempts": 1, "error_code": "timeout"}
        result = f"【AI调用失败】{error['message']}"
    except asyncio.CancelledError:
        call_cancel.set()
        if not future.done():
            future.cancel()
        if not worker_started.is_set():
            release_slot()
        raise
    runtime = {
        **(runtime or {}),
        "elapsed_ms": round((time.perf_counter() - started_at) * 1000, 2),
        "executor_capacity": AI_MAX_CONCURRENT,
    }
    _last_usage_context.set(usage)
    _last_error_context.set(error)
    _last_runtime_context.set(runtime)
    return result


def get_last_ai_usage():
    """Return usage for the most recent AI call in the current request context."""
    return dict(_last_usage_context.get() or {})


def reset_ai_diagnostics():
    """Clear request-local observations before an opt-in evaluation call."""
    _last_usage_context.set({})
    _last_error_context.set({})
    _last_runtime_context.set({})


def get_last_ai_error():
    """Return the classified error for the most recent AI call."""
    return dict(_last_error_context.get() or {})


def get_last_ai_runtime():
    return dict(_last_runtime_context.get() or {})


def call_ai_json(prompt: str, temperature: float = DEFAULT_TEMPERATURE, default=None):
    """便捷函数：调用 AI 并返回 JSON"""
    return ai_service.call_json(prompt, temperature, default)


def stream_ai(prompt: str, temperature: float = DEFAULT_TEMPERATURE):
    """便捷函数：流式调用 AI"""
    return ai_service.stream(prompt, temperature)


# 注意：这里不要重复定义 clean_json_response，使用上面的函数即可
