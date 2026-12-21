"""Regression tests for v0.19.3 Stage 1:
- Static prefix KV cache pinning & multi-provider cached token observability
- BYOK multi-provider presets, keyless local Ollama/LM Studio, capability fallback, secret-safe diagnostics
- FastAPI event-loop unblocking (zero blocking async def route handlers without async syntax)
- 1v1 pure-action input unblock & deterministic offline-to-AI dynamic context bridge
"""

import ast
import asyncio
import copy
import hashlib
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
ROUTES_DIR = REPO_ROOT / "backend" / "routes"


def _auth_headers() -> dict:
    from backend.security import SESSION_TOKEN, TOKEN_HEADER

    return {TOKEN_HEADER: SESSION_TOKEN}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _node_has_async_syntax(func_node: ast.AsyncFunctionDef) -> bool:
    """Return True if an async function body contains await, async for, async with, or yield."""
    for child in ast.walk(func_node):
        if isinstance(child, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Yield | ast.YieldFrom):
            return True
    return False


def _is_route_decorator(dec: ast.expr) -> bool:
    if (
        isinstance(dec, ast.Call)
        and isinstance(dec.func, ast.Attribute)
        and isinstance(dec.func.value, ast.Name)
        and dec.func.value.id in ("router", "app")
    ):
        return dec.func.attr in {
            "get",
            "post",
            "put",
            "delete",
            "patch",
            "options",
            "head",
            "api_route",
            "websocket",
        }
    return False


class TestStaticPrefixKvCacheAndUsage(unittest.TestCase):
    def test_world_setting_static_prefix_stays_byte_identical_across_growing_turns(self):
        from backend.services.context_budget_service import budget_context_sections
        from backend.services.turn_prompt_service import render_prompt_parts

        worldview = "幻想乡由博丽大结界守护。" * 900  # > DEFAULT_LIMITS["world_setting"]
        env_template = (REPO_ROOT / "prompts" / "environment_interact.txt").read_text(encoding="utf-8")
        dlg_template = (REPO_ROOT / "prompts" / "npc_dialogue.txt").read_text(encoding="utf-8")

        env_hashes = []
        dlg_hashes = []
        for turn in range(1, 4):
            history = "\n".join(f"回合{i}：在博丽神社与灵梦交谈并观察结界波动。" * 10 for i in range(turn * 40))
            memories = "\n".join(f"记忆{i}：记住了灵梦喝茶的偏好。" * 8 for i in range(turn * 30))
            offline = f"- 借一盏明天：章节「第{turn}夜」，已达{turn}结局" if turn > 1 else ""

            env_sections, env_diag = budget_context_sections(
                {
                    "rule_context": f"第{turn}回合规则裁定",
                    "world_setting": worldview,
                    "player_background": "外来者背景",
                    "history_text": history,
                    "npc_memories": memories,
                    "offline_context": offline,
                },
                total_chars=12000,
                protected=("rule_context", "player_background"),
            )
            self.assertTrue(env_diag["static_prefix_pinned"])
            sys_env, usr_env = render_prompt_parts(
                env_template,
                {
                    "world_setting": env_sections["world_setting"],
                    "dynamic_world_info": f"第{turn}天动态情报",
                    "location_id": "博丽神社",
                    "player_name": "外来者",
                    "player_identity": "旅人",
                    "player_appearance": "素色羽织",
                    "player_personality": "冷静",
                    "player_background": env_sections["player_background"],
                    "npc_info": "博丽灵梦",
                    "history_text": env_sections["history_text"],
                    "story_summary": f"第{turn}回合摘要",
                    "progression_context": "进度",
                    "user_input": f"第{turn}回合行动",
                    "existing_locations": "博丽神社",
                    "current_day": turn,
                    "current_hour": 8 + turn,
                    "energy_state": "精力充沛",
                    "time_remaining": "白天",
                    "current_relationships": "博丽灵梦:友好",
                    "active_tasks": "调查异变",
                    "npc_memories": env_sections["npc_memories"],
                    "offline_context": env_sections["offline_context"],
                },
                env_sections["rule_context"],
            )
            env_hashes.append(_sha256(sys_env))
            if offline:
                self.assertNotIn("借一盏明天", sys_env)
                self.assertIn("借一盏明天", usr_env)

            dlg_sections, _ = budget_context_sections(
                {
                    "rule_context": f"第{turn}回合对话规则",
                    "world_setting": worldview,
                    "npc_info": "博丽灵梦设定",
                    "player_info": "外来者设定",
                    "history_text": history,
                    "npc_memories": memories,
                    "offline_context": offline,
                },
                total_chars=12000,
                protected=("rule_context", "player_info", "npc_info"),
            )
            sys_dlg, usr_dlg = render_prompt_parts(
                dlg_template,
                {
                    "world_setting": dlg_sections["world_setting"],
                    "dynamic_world_info": f"第{turn}天动态",
                    "npc_info": dlg_sections["npc_info"],
                    "player_info": dlg_sections["player_info"],
                    "scene": "博丽神社",
                    "existing_locations": "博丽神社",
                    "current_day": turn,
                    "current_hour": 9 + turn,
                    "energy_state": "正常",
                    "time_remaining": "白天",
                    "scene_npcs": "博丽灵梦",
                    "history_text": dlg_sections["history_text"],
                    "story_summary": f"摘要{turn}",
                    "progression_context": "进度",
                    "user_input": f"（无声动作：*敲了敲门*）第{turn}回",
                    "npc_name": "博丽灵梦",
                    "current_relationships": "友好",
                    "active_tasks": "无",
                    "npc_memories": dlg_sections["npc_memories"],
                    "offline_context": dlg_sections["offline_context"],
                },
                dlg_sections["rule_context"],
            )
            dlg_hashes.append(_sha256(sys_dlg))
            if offline:
                self.assertNotIn("借一盏明天", sys_dlg)
                self.assertIn("借一盏明天", usr_dlg)

        self.assertEqual(len(set(env_hashes)), 1, "environment_interact system_prompt mutated across turns")
        self.assertEqual(len(set(dlg_hashes)), 1, "npc_dialogue system_prompt mutated across turns")

    def test_agent_scheduler_host_and_retrieval_keep_gm_directive_out_of_static_prefix(self):
        src = (REPO_ROOT / "backend" / "services" / "agent_scheduler.py").read_text(encoding="utf-8")
        self.assertNotIn("+ gm_directive +", src)
        self.assertIn('publication["gm_directive"]', src)
        self.assertIn('retrieval_payload["gm_directive"]', src)
        self.assertIn('publication["offline_context"]', src)
        self.assertIn('retrieval_payload["offline_context"]', src)

    def test_normalize_usage_supports_all_four_provider_cache_fields_and_diagnostics(self):
        from backend.services.ai_service import _normalize_usage
        from backend.services.ai_diagnostics_service import public_usage_summary, update_usage_stats

        # 1. OpenAI (object with prompt_tokens_details.cached_tokens)
        openai_usage = SimpleNamespace(
            prompt_tokens=2000,
            completion_tokens=300,
            total_tokens=2300,
            prompt_tokens_details=SimpleNamespace(cached_tokens=1500),
        )
        norm_openai = _normalize_usage(openai_usage)
        self.assertEqual(norm_openai["cached_tokens"], 1500)
        self.assertEqual(norm_openai["cache_hit_ratio"], 0.75)

        # 2. DeepSeek (prompt_cache_hit_tokens)
        norm_ds = _normalize_usage(
            {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100, "prompt_cache_hit_tokens": 800}
        )
        self.assertEqual(norm_ds["cached_tokens"], 800)
        self.assertEqual(norm_ds["cache_hit_ratio"], 0.8)

        # 3. Anthropic (cache_read_input_tokens)
        norm_ant = _normalize_usage(
            {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200, "cache_read_input_tokens": 500}
        )
        self.assertEqual(norm_ant["cached_tokens"], 500)
        self.assertEqual(norm_ant["cache_hit_ratio"], 0.5)

        # 4. Gemini (cached_content_token_count)
        norm_gem = _normalize_usage(
            {"prompt_tokens": 4000, "completion_tokens": 400, "total_tokens": 4400, "cached_content_token_count": 3000}
        )
        self.assertEqual(norm_gem["cached_tokens"], 3000)
        self.assertEqual(norm_gem["cache_hit_ratio"], 0.75)

        # 5. Clamping & zero prompt_tokens safety
        norm_zero = _normalize_usage({"prompt_tokens": 0, "completion_tokens": 10, "total_tokens": 10})
        self.assertEqual(norm_zero["cached_tokens"], 0)
        self.assertEqual(norm_zero["cache_hit_ratio"], 0.0)

        # 6. Character usage_stats accumulation & public_usage_summary
        character = {}
        update_usage_stats(character, norm_ds, 1000, "deepseek-v4-flash")
        update_usage_stats(character, norm_ant, 1000, "deepseek-v4-flash")
        summary = public_usage_summary(character)
        self.assertEqual(summary["prompt_tokens"], 2000)
        self.assertEqual(summary["cached_tokens"], 1300)
        self.assertEqual(summary["cache_hit_ratio"], 0.65)
        self.assertEqual(summary["last_cached_tokens"], 500)
        self.assertEqual(summary["last_cache_hit_ratio"], 0.5)
        # Backward-compatible keys preserved
        for legacy_key in ("requests", "completion_tokens", "total_tokens", "estimated_tokens", "last_model"):
            self.assertIn(legacy_key, summary)


class TestByokMultiProviderLocalAndFallback(unittest.TestCase):
    def setUp(self):
        from backend.services.ai_provider_service import clear_capability_fallbacks

        clear_capability_fallbacks()

    def tearDown(self):
        from backend.services.ai_provider_service import clear_capability_fallbacks

        clear_capability_fallbacks()

    def test_provider_presets_endpoint_exposes_all_seven_presets_and_custom(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        resp = client.get("/api/ghost/provider/presets", headers=_auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        preset_ids = [item["id"] for item in data["presets"]]
        for expected in ("deepseek", "openai", "openrouter", "gemini", "siliconflow", "ollama", "lmstudio", "custom"):
            self.assertIn(expected, preset_ids)
        ollama = next(item for item in data["presets"] if item["id"] == "ollama")
        lmstudio = next(item for item in data["presets"] if item["id"] == "lmstudio")
        self.assertFalse(ollama["requires_api_key"])
        self.assertTrue(ollama["is_local"])
        self.assertFalse(lmstudio["requires_api_key"])
        self.assertTrue(lmstudio["is_local"])
        self.assertIn("ai_ready", data)
        self.assertIn("auth_mode", data)

    def test_keyless_local_client_omits_authorization_header_and_blocks_public_keyless(self):
        from backend.services.ai_provider_service import is_keyless_local_url
        from backend.services.ai_service import build_openai_client

        self.assertTrue(is_keyless_local_url("http://127.0.0.1:11434/v1"))
        self.assertTrue(is_keyless_local_url("http://127.0.0.1:1234/v1"))
        self.assertTrue(is_keyless_local_url("http://localhost:8080/v1"))
        self.assertFalse(is_keyless_local_url("https://api.openai.com/v1"))
        self.assertFalse(is_keyless_local_url("http://169.254.169.254/latest/meta-data"))

        client = build_openai_client(api_key="", base_url="http://127.0.0.1:11434/v1", timeout=5)
        try:
            hooks = client._client.event_hooks.get("request", [])
            self.assertTrue(hooks, "Keyless local client must register request header strip hook")
            req = httpx.Request(
                "POST",
                "http://127.0.0.1:11434/v1/chat/completions",
                headers={"Authorization": "Bearer local-no-key"},
            )
            for hook in hooks:
                hook(req)
            self.assertNotIn("authorization", {k.lower() for k in req.headers})
        finally:
            client.close()

    def test_ai_ready_indicator_switches_with_keyless_local_provider(self):
        from backend.api import app
        from backend.services.ai_service import ai_service

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        orig_url = ai_service.base_url
        orig_models = list(ai_service.available_models)
        orig_model = ai_service.model
        orig_has_key = ai_service._has_key
        orig_key = ai_service._api_key
        try:
            ai_service._api_key = ""
            ai_service._has_key = False
            ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
            with mock.patch("backend.routes.settings.load_secret", return_value=""), \
                 mock.patch("backend.routes.settings.DEEPSEEK_API_KEY", ""), \
                 mock.patch("backend.routes.settings.ENV_PATH", Path("/nonexistent/.env.test")):
                resp_remote = client.get("/api/ghost/get_api_key", headers=_auth_headers())
                self.assertEqual(resp_remote.status_code, 200)
                self.assertFalse(resp_remote.json()["has_key"])
                self.assertFalse(resp_remote.json()["ai_ready"])
                self.assertEqual(resp_remote.json()["auth_mode"], "unconfigured")

                ai_service.set_provider("http://127.0.0.1:11434/v1", ["qwen2.5:14b"], "qwen2.5:14b")
                self.assertTrue(ai_service.is_ready)
                self.assertIsNotNone(ai_service._current_client())

                resp_local = client.get("/api/ghost/get_api_key", headers=_auth_headers())
                self.assertEqual(resp_local.status_code, 200)
                self.assertFalse(resp_local.json()["has_key"])
                self.assertTrue(resp_local.json()["ai_ready"])
                self.assertTrue(resp_local.json()["keyless_local"])
                self.assertEqual(resp_local.json()["auth_mode"], "local_keyless")
        finally:
            ai_service._api_key = orig_key
            ai_service._has_key = orig_has_key
            ai_service.set_provider(orig_url, orig_models, orig_model)

    def test_capability_fallback_retries_and_caches_per_base_url_and_model(self):
        from backend.services.ai_provider_service import is_capability_unsupported, structured_request_options
        from backend.services.ai_service import AIService

        service = AIService.__new__(AIService)
        service._client_lock = threading.RLock()
        service._async_clients = {}
        service._api_key = ""
        service._has_key = False
        service._base_url = "http://127.0.0.1:11434/v1"
        service._available_models = ["qwen2.5:14b"]
        service._model = "qwen2.5:14b"

        calls = []

        class _FakeCompletions:
            def create(self, **kwargs):
                calls.append(dict(kwargs))
                if "response_format" in kwargs:
                    exc = RuntimeError("Error code: 400 - response_format json_object is not supported")
                    exc.status_code = 400
                    raise exc
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"description":"ok"}'), finish_reason="stop")],
                    usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120),
                )

        service.client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

        out1 = service.call("hello", structured=True, single_attempt=True)
        self.assertEqual(out1, '{"description":"ok"}')
        self.assertEqual(len(calls), 2)
        self.assertIn("response_format", calls[0])
        self.assertNotIn("response_format", calls[1])
        self.assertTrue(is_capability_unsupported("http://127.0.0.1:11434/v1", "qwen2.5:14b", "response_format"))
        self.assertEqual(structured_request_options("http://127.0.0.1:11434/v1", "qwen2.5:14b"), {})

        # Second call skips response_format immediately without triggering a 400
        out2 = service.call("hello again", structured=True, single_attempt=True)
        self.assertEqual(out2, '{"description":"ok"}')
        self.assertEqual(len(calls), 3)
        self.assertNotIn("response_format", calls[2])

    def test_connection_test_structured_secret_safe_diagnostics(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        secret_key = "sk-super-secret-value-never-leak-99999"

        cases = [
            ("http://127.0.0.1:11434/v1", "", ConnectionError("Connection refused to 127.0.0.1:11434"), "local_unreachable"),
            ("https://api.openai.com/v1", secret_key, RuntimeError(f"401 Unauthorized for {secret_key}"), "authentication"),
            ("https://api.openai.com/v1", secret_key, RuntimeError("404 model not found"), "model"),
            ("https://api.openai.com/v1", secret_key, RuntimeError("429 rate limit exceeded"), "rate_limit"),
            ("https://api.openai.com/v1", secret_key, TimeoutError("request timed out"), "timeout"),
        ]
        for base_url, api_key, err, expected_code in cases:
            fake_client = mock.MagicMock()
            fake_client.chat.completions.create.side_effect = err
            with mock.patch("backend.routes.settings.build_openai_client", return_value=fake_client):
                resp = client.post(
                    "/api/ghost/test_ai_with_key",
                    json={"api_key": api_key, "base_url": base_url, "model": "test-model"},
                    headers=_auth_headers(),
                )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertFalse(body["success"])
            self.assertEqual(body["error_code"], expected_code)
            self.assertIn("latency_ms", body)
            self.assertNotIn(secret_key, resp.text)

    def test_keyless_local_async_client_and_native_capture_succeed_without_api_key(self):
        from openai import AsyncOpenAI

        from backend.services.ai_service import AIService

        service = AIService.__new__(AIService)
        service._client_lock = threading.RLock()
        service._async_clients = {}
        service._api_key = ""
        service._has_key = False
        service._key_origin = None
        service._base_url = "http://127.0.0.1:11434/v1"
        service._available_models = ["qwen2.5:14b", "qwen2.5:7b"]
        service._model = "qwen2.5:14b"
        service.client = service._make_client()

        async def _verify_async():
            client, pooled = service._get_async_client()
            try:
                self.assertIsNotNone(client)
                self.assertIsInstance(client, AsyncOpenAI)
                self.assertTrue(pooled)
                # Confirm wire auth hook strips Authorization on async client
                hooks = client._client.event_hooks.get("request", [])
                self.assertTrue(hooks)
                req = httpx.Request(
                    "POST",
                    "http://127.0.0.1:11434/v1/chat/completions",
                    headers={"Authorization": "Bearer local-no-key"},
                )
                for hook in hooks:
                    await hook(req)
                self.assertNotIn("authorization", {k.lower() for k in req.headers})

                # Confirm _acall_native_capture executes end-to-end when keyless local
                async def _fake_create(**kwargs):
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content="local-async-ok"), finish_reason="stop")],
                        usage=SimpleNamespace(prompt_tokens=60, completion_tokens=10, total_tokens=70),
                    )

                fake_async = SimpleNamespace(
                    chat=SimpleNamespace(completions=SimpleNamespace(create=_fake_create)),
                    close=lambda: None,
                )
                with mock.patch.object(service, "_get_async_client", return_value=(fake_async, True)):
                    text, usage, err, runtime = await service._acall_native_capture("ping", 0.2)
                self.assertEqual(text, "local-async-ok")
                self.assertEqual(err, {})
                self.assertEqual(usage["prompt_tokens"], 60)
                self.assertEqual(runtime["error_code"], "")
            finally:
                await service.close_async_clients()

        try:
            asyncio.run(_verify_async())
        finally:
            if service.client is not None:
                service.client.close()

        # Verify sync call() breaks immediately on local_unreachable instead of retrying fallback models
        attempts = []

        class _UnreachableCompletions:
            def create(self, **kwargs):
                attempts.append(kwargs["model"])
                raise ConnectionError("Connection refused to 127.0.0.1:11434")

        service.client = SimpleNamespace(chat=SimpleNamespace(completions=_UnreachableCompletions()))
        res = service.call("ping")
        self.assertIn("无法连接本地模型服务", res)
        self.assertEqual(attempts, ["qwen2.5:14b"])

    def test_detect_unsupported_capability_rejects_false_positives_and_bounds_cache(self):
        from backend.services.ai_provider_service import (
            _MAX_CAPABILITY_CACHE_ENTRIES,
            _UNSUPPORTED_CAPABILITIES,
            detect_unsupported_capability,
            is_capability_unsupported,
            mark_capability_unsupported,
        )

        # Positive cases: explicit 400/422 + unsupported/unknown parameter
        err_400 = RuntimeError("Error code: 400 - response_format json_object is not supported")
        err_400.status_code = 400
        self.assertEqual(detect_unsupported_capability(err_400, {"response_format": {"type": "json_object"}}), "response_format")

        err_422 = RuntimeError("422 extra_forbidden: thinking parameter is unsupported")
        self.assertEqual(detect_unsupported_capability(err_422, {"extra_body": {"thinking": {"type": "disabled"}}}), "extra_body")

        # Negative cases: non-400/422 status codes, auth/quota/rate/context-length/substring-4000
        negatives = [
            (401, "Error code: 401 - invalid_request_error: API key not authorized for thinking"),
            (403, "403 Forbidden: response_format not supported on your plan"),
            (429, "429 Too Many Requests: rate limit while using stream_options"),
            (500, "500 Internal Server Error: unsupported response_format crash"),
            (400, "Error code: 400 - maximum context length 4096 exceeded while generating response_format json_object"),
            (None, "maximum context length 4000 exceeded during thinking"),
            (400, "Error code: 400 - malformed user message near response_format"),
        ]
        for code, msg in negatives:
            exc = RuntimeError(msg)
            if code is not None:
                exc.status_code = code
            self.assertIsNone(
                detect_unsupported_capability(
                    exc,
                    {"response_format": {"type": "json_object"}, "extra_body": {"thinking": {"type": "disabled"}}, "stream_options": {"include_usage": True}},
                ),
                f"Must not classify as unsupported capability: ({code}) {msg}",
            )

        # Cache LRU eviction bound
        total = _MAX_CAPABILITY_CACHE_ENTRIES + 40
        for idx in range(total):
            mark_capability_unsupported(f"http://127.0.0.1:11434/v1/slot-{idx}", f"model-{idx}", "response_format")
        self.assertLessEqual(len(_UNSUPPORTED_CAPABILITIES), _MAX_CAPABILITY_CACHE_ENTRIES)
        self.assertFalse(is_capability_unsupported("http://127.0.0.1:11434/v1/slot-0", "model-0", "response_format"))
        self.assertTrue(
            is_capability_unsupported(
                f"http://127.0.0.1:11434/v1/slot-{total - 1}", f"model-{total - 1}", "response_format"
            )
        )

    def test_keyless_local_setup_cloud_to_local_switching_and_no_cloud_key_leakage(self):
        from backend.api import app
        from backend.services.ai_service import ai_service

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        cloud_key = "sk-cloud-secret-never-forward-to-localhost"
        orig_url = ai_service.base_url
        orig_models = list(ai_service.available_models)
        orig_model = ai_service.model
        orig_has_key = ai_service._has_key
        orig_key = ai_service._api_key
        orig_key_origin = getattr(ai_service, "_key_origin", None)
        try:
            # (a) SettingsDialog allows submitting blank key when base_url is present (delegating to backend)
            dialog_src = (REPO_ROOT / "js" / "vue" / "settings-dialog.js").read_text(encoding="utf-8")
            self.assertNotIn("if (!trimmedKey && !hasKey.value) {", dialog_src)
            self.assertIn("if (!trimmedKey && !hasKey.value && !trimmedBaseUrl)", dialog_src)

            # (b) Brand-new user (no stored key) testing Ollama keyless succeeds with api_key=""
            ai_service._api_key = ""
            ai_service._has_key = False
            ai_service._key_origin = None
            ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")

            captured_keys = []

            def _fake_builder(*, api_key, base_url, timeout=30, max_retries=1, async_mode=False):
                captured_keys.append((api_key, base_url))
                fake = mock.MagicMock()
                fake.chat.completions.create.return_value = SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))]
                )
                return fake

            with mock.patch("backend.routes.settings.load_secret", return_value=""), \
                 mock.patch("backend.routes.settings.DEEPSEEK_API_KEY", ""), \
                 mock.patch("backend.routes.settings.build_openai_client", side_effect=_fake_builder):
                resp_new = client.post(
                    "/api/ghost/test_ai_with_key",
                    json={"api_key": "", "use_stored_key": True, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b"},
                    headers=_auth_headers(),
                )
            self.assertEqual(resp_new.status_code, 200)
            self.assertTrue(resp_new.json()["success"])
            self.assertEqual(captured_keys[-1], ("", "http://127.0.0.1:11434/v1"))

            # (c) Existing cloud-key user switching to Ollama with blank key + use_stored_key=True:
            # must NOT fail with HTTP 400 and must NOT forward cloud_key
            ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
            ai_service.set_api_key(cloud_key)
            with mock.patch("backend.routes.settings.load_secret", return_value=cloud_key), \
                 mock.patch("backend.routes.settings.build_openai_client", side_effect=_fake_builder):
                resp_switch = client.post(
                    "/api/ghost/test_ai_with_key",
                    json={"api_key": "", "use_stored_key": True, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b"},
                    headers=_auth_headers(),
                )
                # Cloud-to-different-cloud with stored key must STILL be rejected with HTTP 400
                resp_cloud_cross = client.post(
                    "/api/ghost/test_ai_with_key",
                    json={"api_key": "", "use_stored_key": True, "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
                    headers=_auth_headers(),
                )
            self.assertEqual(resp_switch.status_code, 200)
            self.assertTrue(resp_switch.json()["success"])
            self.assertEqual(captured_keys[-1], ("", "http://127.0.0.1:11434/v1"))
            self.assertEqual(resp_cloud_cross.status_code, 400)

            # (d) set_provider() cross-origin switch from cloud to local HTTP never forwards cloud _api_key
            ai_service.set_provider("http://127.0.0.1:11434/v1", ["qwen2.5:14b"], "qwen2.5:14b")
            self.assertEqual(ai_service._effective_api_key(), "")
            self.assertEqual(ai_service.auth_mode, "local_keyless")
            sync_client = ai_service._current_client()
            self.assertIsNotNone(sync_client)
            sync_hooks = sync_client._client.event_hooks.get("request", [])
            self.assertTrue(sync_hooks, "Cross-origin switch to local HTTP must strip Authorization header")
            req = httpx.Request("POST", "http://127.0.0.1:11434/v1/chat/completions", headers={"Authorization": f"Bearer {cloud_key}"})
            for hook in sync_hooks:
                hook(req)
            self.assertNotIn("authorization", {k.lower() for k in req.headers})
        finally:
            ai_service._api_key = orig_key
            ai_service._has_key = orig_has_key
            ai_service._key_origin = orig_key_origin
            ai_service.set_provider(orig_url, orig_models, orig_model)

    def test_key_origin_persists_across_restart_and_prevents_stale_cloud_key_leakage(self):
        import tempfile
        from unittest.mock import patch
        import httpx
        from dotenv import dotenv_values
        from fastapi.testclient import TestClient
        from backend.api import app
        from backend.routes import settings as settings_route
        from backend.services import ai_service as ai_mod
        from backend.services.ai_service import AIService, ai_service
        from backend.utils.secret_store import load_secret

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        orig_url = ai_service.base_url
        orig_models = list(ai_service.available_models)
        orig_model = ai_service.model
        orig_key = ai_service._api_key
        orig_has_key = ai_service._has_key
        orig_key_origin = getattr(ai_service, "_key_origin", None)
        cloud_key = "sk-cloud-restart-persist-0001"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = Path(tmpdir)
                env_file = tmp_path / ".env"
                secret_file = tmp_path / "config" / "api_key.dat"

                with patch.object(settings_route, "ENV_PATH", env_file), patch.object(
                    settings_route, "SECRET_PATH", secret_file
                ):
                    # 1) Save cloud key for Cloud A -> persists TOUHOU_API_KEY_ORIGIN
                    ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
                    resp_key = client.post(
                        "/api/ghost/update_api_key",
                        json={"api_key": cloud_key, "base_url": "https://api.deepseek.com"},
                        headers=_auth_headers(),
                    )
                    self.assertEqual(resp_key.status_code, 200)
                    env_after_key = dotenv_values(env_file, encoding="utf-8-sig")
                    self.assertEqual(env_after_key.get("TOUHOU_API_KEY_ORIGIN"), "https://api.deepseek.com")

                    # Switch to keyless local HTTP -> persists DEEPSEEK_BASE_URL while keeping TOUHOU_API_KEY_ORIGIN
                    resp_local = client.post(
                        "/api/ghost/provider",
                        json={
                            "base_url": "http://127.0.0.1:11434/v1",
                            "models": ["qwen2.5:14b"],
                            "model": "qwen2.5:14b",
                        },
                        headers=_auth_headers(),
                    )
                    self.assertEqual(resp_local.status_code, 200)
                    env_after_local = dotenv_values(env_file, encoding="utf-8-sig")
                    self.assertEqual(env_after_local.get("DEEPSEEK_BASE_URL"), "http://127.0.0.1:11434/v1")
                    self.assertEqual(env_after_local.get("TOUHOU_API_KEY_ORIGIN"), "https://api.deepseek.com")

                    # 2) Legacy upgrade path: .env without TOUHOU_API_KEY_ORIGIN still persists prior cloud origin
                    env_file.write_text("DEEPSEEK_BASE_URL=https://api.deepseek.com\n", encoding="utf-8")
                    ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
                    ai_service._key_origin = None
                    resp_lan = client.post(
                        "/api/ghost/provider",
                        json={
                            "base_url": "http://192.168.1.50:11434/v1",
                            "models": ["qwen2.5:14b"],
                            "model": "qwen2.5:14b",
                        },
                        headers=_auth_headers(),
                    )
                    self.assertEqual(resp_lan.status_code, 200)
                    persisted_env = dotenv_values(env_file, encoding="utf-8-sig")
                    self.assertEqual(persisted_env.get("DEEPSEEK_BASE_URL"), "http://192.168.1.50:11434/v1")
                    self.assertEqual(persisted_env.get("TOUHOU_API_KEY_ORIGIN"), "https://api.deepseek.com")
                    persisted_key = load_secret(secret_file)
                    self.assertEqual(persisted_key, cloud_key)

                    # 3) Simulated restart from disk: construct fresh AIService from persisted .env + SECRET_PATH
                    restarted = object.__new__(AIService)
                    restarted._initialized = False
                    with patch.object(ai_mod, "DEEPSEEK_API_KEY", persisted_key), patch.object(
                        ai_mod, "DEEPSEEK_BASE_URL", persisted_env["DEEPSEEK_BASE_URL"]
                    ), patch.object(
                        ai_mod, "API_KEY_ORIGIN", persisted_env["TOUHOU_API_KEY_ORIGIN"]
                    ):
                        restarted.__init__()

                    self.assertEqual(restarted._effective_api_key(), "")
                    self.assertEqual(restarted.auth_mode, "local_keyless")
                    self.assertTrue(restarted.is_ready)

                    # Both sync and async clients strip Authorization over cleartext HTTP
                    sync_client = restarted._current_client()
                    async_client = restarted._make_async_client()
                    self.assertIsNotNone(sync_client)
                    self.assertIsNotNone(async_client)
                    try:
                        sync_req = httpx.Request(
                            "POST",
                            "http://192.168.1.50:11434/v1/chat/completions",
                            headers={"Authorization": f"Bearer {cloud_key}"},
                        )
                        for hook in sync_client._client.event_hooks.get("request", []):
                            hook(sync_req)
                        self.assertNotIn("authorization", {k.lower() for k in sync_req.headers})

                        async_req = httpx.Request(
                            "POST",
                            "http://192.168.1.50:11434/v1/chat/completions",
                            headers={"Authorization": f"Bearer {cloud_key}"},
                        )

                        async def _run_async_hooks():
                            for hook in async_client._client.event_hooks.get("request", []):
                                await hook(async_req)
                            await async_client.close()

                        asyncio.run(_run_async_hooks())
                        self.assertNotIn("authorization", {k.lower() for k in async_req.headers})
                    finally:
                        sync_client.close()

                    # 4) After restart on local HTTP, switching BACK to Cloud A reuses stored key seamlessly
                    captured_probes = []

                    def _fake_probe_client(api_key, base_url, **_kwargs):
                        captured_probes.append((api_key, base_url))
                        return SimpleNamespace(
                            chat=SimpleNamespace(
                                completions=SimpleNamespace(
                                    create=lambda **_ck: SimpleNamespace(
                                        choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))]
                                    )
                                )
                            ),
                            close=lambda: None,
                        )

                    with patch.object(settings_route, "ai_service", restarted), patch.object(
                        settings_route, "build_openai_client", side_effect=_fake_probe_client
                    ):
                        resp_back_cloud_a = client.post(
                            "/api/ghost/test_ai_with_key",
                            json={
                                "api_key": "",
                                "use_stored_key": True,
                                "base_url": "https://api.deepseek.com",
                                "model": "deepseek-v4-flash",
                            },
                            headers=_auth_headers(),
                        )
                        # 5) After restart on local HTTP, switching to Cloud B without new key is blocked (HTTP 400)
                        resp_cloud_b = client.post(
                            "/api/ghost/test_ai_with_key",
                            json={
                                "api_key": "",
                                "use_stored_key": True,
                                "base_url": "https://api.openai.com/v1",
                                "model": "gpt-4o-mini",
                            },
                            headers=_auth_headers(),
                        )

                    self.assertEqual(resp_back_cloud_a.status_code, 200)
                    self.assertTrue(resp_back_cloud_a.json()["success"])
                    self.assertEqual(captured_probes, [(cloud_key, "https://api.deepseek.com")])
                    self.assertEqual(resp_cloud_b.status_code, 400)

                    # Switching restarted service back to Cloud A restores full key readiness
                    restarted.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
                    self.assertEqual(restarted._effective_api_key(), cloud_key)
                    self.assertEqual(restarted.auth_mode, "api_key")
                    self.assertTrue(restarted.is_ready)

                    # Switching restarted service directly to Cloud B without a new key blocks forwarding
                    restarted.set_provider("https://api.openai.com/v1", ["gpt-4o-mini"], "gpt-4o-mini")
                    self.assertEqual(restarted._effective_api_key(), "")
                    self.assertEqual(restarted.auth_mode, "unconfigured")
                    self.assertFalse(restarted.is_ready)
                    self.assertIsNone(restarted._current_client())
                    self.assertIsNone(restarted._make_async_client())
        finally:
            ai_service._api_key = orig_key
            ai_service._has_key = orig_has_key
            ai_service._key_origin = orig_key_origin
            ai_service.set_provider(orig_url, orig_models, orig_model)


class TestAsyncRouteUnblocking(unittest.TestCase):
    def test_no_route_handler_is_async_def_without_async_syntax(self):
        offenders = []
        for path in sorted(ROUTES_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    is_route = any(_is_route_decorator(dec) for dec in node.decorator_list)
                    # Also catch inner serve_* functions mounted via app.add_api_route
                    is_mounted_handler = node.name.startswith("serve_")
                    if (is_route or is_mounted_handler) and not _node_has_async_syntax(node):
                        offenders.append(f"{path.name}:{node.lineno} {node.name}")
        self.assertEqual(
            offenders,
            [],
            "Blocking async def route handlers without await/async syntax found: " + ", ".join(offenders),
        )

    def test_serialize_character_access_offloads_sync_def_to_worker_thread(self):
        from backend.services.character_commands import serialize_character_access

        main_thread_id = threading.get_ident()
        observed_threads = []

        @serialize_character_access
        def sync_handler(character_id: str):
            observed_threads.append(threading.get_ident())
            return {"ok": True, "character_id": character_id}

        result = asyncio.run(sync_handler("char_sync_thread_test"))
        self.assertEqual(result, {"ok": True, "character_id": "char_sync_thread_test"})
        self.assertEqual(len(observed_threads), 1)
        self.assertNotEqual(
            observed_threads[0],
            main_thread_id,
            "Sync handler behind @serialize_character_access must execute on worker threadpool",
        )

    def test_journal_actions_and_lantern_offload_post_commit_disk_reads(self):
        journal_src = (ROUTES_DIR / "journal_actions.py").read_text(encoding="utf-8")
        lantern_src = (ROUTES_DIR / "lantern.py").read_text(encoding="utf-8")
        self.assertIn("await asyncio.to_thread(read_page,", journal_src)
        self.assertIn("await asyncio.to_thread(_page,", lantern_src)


class TestPureActionInputAndOfflineBridge(unittest.TestCase):
    def test_1v1_chat_js_accepts_pure_action_and_still_blocks_empty_input(self):
        chat_src = (REPO_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("if (!action && !speech)", chat_src)
        self.assertIn("state.isInDialogue && state.currentDialogueNPC && (action || speech)", chat_src)
        self.assertNotIn("请填写想对 NPC 说的话", chat_src)

    def test_offline_bridge_returns_empty_for_legacy_saves_and_formats_all_five_subsystems(self):
        from backend.services.offline_context_bridge import format_offline_context_for_ai

        # Legacy V8-V14 save with no offline progress returns empty cleanly without mutating save
        legacy = {"character_id": "legacy_v8", "status": {"current_scene": "博丽神社", "day": 1, "hour": 8}}
        snapshot = copy.deepcopy(legacy)
        self.assertEqual(format_offline_context_for_ai(legacy), "")
        self.assertEqual(legacy, snapshot)

        # Corrupted offline payloads must never raise
        corrupt = {
            "character_id": "corrupt_save",
            "status": {"current_scene": "博丽神社"},
            "life_state": {
                "press": {"broken": True},
                "lantern_trail": {"bad": 123},
                "soundwalk": {"score": "not-a-dict"},
                "outings": {"pages": "bad"},
                "kites": {"bad:key": {"sent": 123}},
            },
        }
        self.assertIsInstance(format_offline_context_for_ai(corrupt), str)

        # Populated save across all 5 subsystems produces deterministic bounded output <= max_chars
        with mock.patch("backend.services.press.presentation.summary", return_value={"lead": "红雾初探", "place": "红魔馆", "witness": "十六夜咲夜"}), \
             mock.patch("backend.services.lantern.presentation.summary", return_value={"chapter": "灯影重逢", "stage": "afterword", "endings": 2, "letters": 1, "scene": "人间之里"}), \
             mock.patch("backend.services.soundwalk.presentation.summary", return_value={"count": 3, "total": 5, "destination": "迷途竹林", "invalid": False}), \
             mock.patch("backend.services.outings.presentation.summary", return_value={"actor": "雾雨魔理沙", "destination": "魔法之森", "count": 2, "waiting": ["帕秋莉"]}), \
             mock.patch("backend.services.kites.album.summary", return_value={"sent": 2, "collected": 1, "waiting": ["博丽灵梦"]}):
            populated = {
                "character_id": "rich_save",
                "life_state": {
                    "press": {},
                    "lantern_trail": {},
                    "soundwalk": {},
                    "outings": {},
                    "kites": {},
                },
            }
            out_a = format_offline_context_for_ai(populated, max_chars=480)
            out_b = format_offline_context_for_ai(populated, max_chars=480)
            self.assertEqual(out_a, out_b)
            self.assertLessEqual(len(out_a), 480)
            for label in ("明日勘误", "借一盏明天", "窗外有多远", "同游手帖", "纸鸢会"):
                self.assertIn(label, out_a)

            tight = format_offline_context_for_ai(populated, max_chars=120)
            self.assertLessEqual(len(tight), 120)
            self.assertTrue(len(tight) > 0)

    def test_offline_bridge_unmocked_real_state_across_all_five_subsystems(self):
        from backend.services.kites import album as kites_album
        from backend.services.lantern import story as lantern_story
        from backend.services.offline_context_bridge import format_offline_context_for_ai
        from backend.services.outings import rules as outings_rules
        from backend.services.outings import stories as outings_stories
        from backend.services.press import sky as press_sky
        from backend.services.soundwalk import game as soundwalk_game
        from backend.services.soundwalk import score as soundwalk_score
        from backend.services.outings.presentation import absolute_hour

        # 1. Real archived press plate with a genuinely developed photo
        plate = {"key": "touhou_rift", "route": 0, "cycle": 1, "interview": "博丽神社", "decision": 0}
        _, rows = press_sky.chart(plate["key"], plate["route"], plate["decision"])

        def _find_sun_path(r_idx: int, col: int, caught_s: int, acc: str):
            if r_idx == len(rows):
                return acc if caught_s >= 2 else None
            row = rows[r_idx]
            candidates = range(len(row)) if col is None else range(max(0, col - 1), min(len(row), col + 2))
            for nxt in candidates:
                if row[nxt] == "x":
                    continue
                found = _find_sun_path(r_idx + 1, nxt, caught_s + (1 if row[nxt] == "s" else 0), acc + str(nxt))
                if found is not None:
                    return found
            return None

        sun_path = _find_sun_path(0, press_sky.START, 0, "")
        self.assertIsNotNone(sun_path)
        self.assertEqual(press_sky.develop(plate, sun_path)[0], "sun")
        plate["photos"] = {"sun": {"scene": "博丽神社", "path": sun_path}}

        # 2. Real lantern_trail state (chosen first guide -> stage "search")
        init_lantern = lantern_story.initial()
        first_choice_id = lantern_story.choices(init_lantern)[0]["id"]
        lantern_state, _ = lantern_story.advance(init_lantern, first_choice_id)

        # 3. Real soundwalk state (one recorded take at 博丽神社)
        first_district = soundwalk_score.FIELDS["博丽神社"].district
        first_voice = soundwalk_score.RULES[first_district].voices[0]
        sw_state = soundwalk_game.initial()
        sw_state["origin"] = "博丽神社"
        sw_state["takes"][first_voice] = "博丽神社"
        sw_state["score"].append(first_voice)

        # 4. Real outings state (one active walk started via real outings rules engine)
        base_status = {"current_scene": "博丽神社", "current_day": 1, "current_hour": 9}
        now = absolute_hour({"status": base_status})
        first_walk = next(iter(outings_stories.WALKS))
        companion_name = outings_rules.person(first_walk).name
        outings_state, _ = outings_rules.advance(
            outings_rules.initial(),
            now=now,
            here="博丽神社",
            present=[companion_name],
            key=first_walk,
            command="invite",
        )

        # 5. Real kites state (one sent kite tail)
        first_kite_key = next(iter(kites_album.TAILS))
        kites_state = {first_kite_key: {"sent": "博丽神社"}}

        character = {
            "character_id": "real_unmocked_offline",
            "status": base_status,
            "incident_state": {"id": "touhou_rift", "status": "resolved", "cycle": 1},
            "life_state": {
                "press": {"version": 1, "active": None, "archive": [plate]},
                "lantern_trail": lantern_state,
                "soundwalk": sw_state,
                "outings": outings_state,
                "kites": kites_state,
            },
        }
        snapshot = copy.deepcopy(character)
        rendered = format_offline_context_for_ai(character, max_chars=480)
        self.assertEqual(character, snapshot, "format_offline_context_for_ai must never mutate character")
        self.assertLessEqual(len(rendered), 480)
        self.assertIn("明日勘误：已刊印1期、留影1帧", rendered)
        for label in ("明日勘误", "借一盏明天", "窗外有多远", "同游手帖", "纸鸢会"):
            self.assertIn(label, rendered)


if __name__ == "__main__":
    unittest.main()
