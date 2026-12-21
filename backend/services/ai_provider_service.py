"""Validation, presets, capability fallback, and metadata for OpenAI-compatible providers."""

from collections import OrderedDict
import copy
import ipaddress
import re
import socket
from threading import RLock
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlparse


DEFAULT_MODELS = ["deepseek-v4-flash", "deepseek-v4-pro"]
_INT_LIKE_LABEL_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)$")
_BLOCKED_METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
    "169.254.169.254",
    "169.254.170.2",
    "fd00:ec2::254",
}

# Canonical BYOK multi-provider presets (7 named presets + Custom OpenAI-compat).
PROVIDER_PRESETS: Tuple[Dict, ...] = (
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "protocol": "openai_compatible",
        "base_url": "https://api.deepseek.com",
        "default_models": ["deepseek-v4-flash", "deepseek-v4-pro", "deepseek-chat"],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": True,
            "thinking_disable": True,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "原生前缀缓存，中文叙事性价比高。",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "protocol": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "default_models": ["gpt-4.1-mini", "gpt-4o-mini", "gpt-4.1"],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "官方 OpenAI 接口，自动支持 Prompt Caching。",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "protocol": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "default_models": [
            "deepseek/deepseek-chat-v3-0324",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-haiku",
        ],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "单一 Key 路由多家模型。",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "protocol": "openai_compatible",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_models": ["gemini-2.5-flash", "gemini-2.5-pro"],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "Google Gemini OpenAI 兼容接口。",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 (SiliconFlow)",
        "protocol": "openai_compatible",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": False,
        },
        "hint": "国内低延迟开源模型托管服务。",
    },
    {
        "id": "ollama",
        "name": "Ollama (本地)",
        "protocol": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_models": ["qwen2.5:14b", "qwen2.5:7b", "deepseek-r1:14b"],
        "requires_api_key": False,
        "is_local": True,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "本机 Ollama 服务，无需 API Key。",
    },
    {
        "id": "lmstudio",
        "name": "LM Studio (本地)",
        "protocol": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_models": ["local-model"],
        "requires_api_key": False,
        "is_local": True,
        "capabilities": {
            "json_object": True,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": True,
        },
        "hint": "本机 LM Studio 服务，无需 API Key。",
    },
    {
        "id": "custom",
        "name": "自定义兼容服务",
        "protocol": "openai_compatible",
        "base_url": "",
        "default_models": [],
        "requires_api_key": True,
        "is_local": False,
        "capabilities": {
            "json_object": False,
            "thinking_disable": False,
            "stream_options": True,
            "prefix_cache": False,
        },
        "hint": "任意 OpenAI Chat Completions 兼容接口；本机或局域网地址可留空 API Key。",
    },
)

_PRESETS_BY_ID: Dict[str, Dict] = {preset["id"]: preset for preset in PROVIDER_PRESETS}
_CAPABILITY_LOCK = RLock()
_MAX_CAPABILITY_CACHE_ENTRIES = 256
_UNSUPPORTED_CAPABILITIES: "OrderedDict[Tuple[str, str], Set[str]]" = OrderedDict()
_STATUS_400_422_RE = re.compile(r"\b(?:400|422)\b")
_FORBIDDEN_AUTH_RE = re.compile(r"\b(?:403|forbidden)\b")
_NON_CAPABILITY_ERROR_MARKERS = (
    "context_length",
    "context length",
    "maximum context",
    "too many tokens",
    "token limit",
    "payload too large",
    "request too large",
    "unauthorized",
    "authentication",
    "api key",
    "api_key",
    "quota",
    "billing",
    "balance",
    "insufficient",
    "rate limit",
    "too many requests",
    "content_filter",
    "content filter",
)
_UNSUPPORTED_PARAM_MARKERS = (
    "unsupported",
    "not supported",
    "does not support",
    "unrecognized",
    "unknown field",
    "unknown parameter",
    "extra_forbidden",
    "extra inputs are not permitted",
    "invalid parameter",
    "not allowed",
)


def list_provider_presets() -> List[Dict]:
    """Return deep copies of canonical provider presets for settings UI consumption."""
    return [copy.deepcopy(preset) for preset in PROVIDER_PRESETS]


def _capability_key(base_url: str, model: str) -> Tuple[str, str]:
    normalized_url = str(base_url or "").strip().rstrip("/").lower()
    normalized_model = str(model or "").strip().lower()
    return (normalized_url, normalized_model)


def mark_capability_unsupported(base_url: str, model: str, capability: str) -> None:
    """Cache an unsupported optional request capability for (base_url, model) with bounded LRU eviction."""
    cap = str(capability or "").strip().lower()
    if not cap:
        return
    key = _capability_key(base_url, model)
    with _CAPABILITY_LOCK:
        existing = _UNSUPPORTED_CAPABILITIES.get(key)
        if existing is None:
            existing = set()
            _UNSUPPORTED_CAPABILITIES[key] = existing
        else:
            _UNSUPPORTED_CAPABILITIES.move_to_end(key)
        existing.add(cap)
        while len(_UNSUPPORTED_CAPABILITIES) > _MAX_CAPABILITY_CACHE_ENTRIES:
            _UNSUPPORTED_CAPABILITIES.popitem(last=False)


def is_capability_unsupported(base_url: str, model: str, capability: str) -> bool:
    cap = str(capability or "").strip().lower()
    if not cap:
        return False
    key = _capability_key(base_url, model)
    with _CAPABILITY_LOCK:
        existing = _UNSUPPORTED_CAPABILITIES.get(key)
        if existing is None:
            return False
        _UNSUPPORTED_CAPABILITIES.move_to_end(key)
        return cap in existing


def clear_capability_fallbacks() -> None:
    with _CAPABILITY_LOCK:
        _UNSUPPORTED_CAPABILITIES.clear()


def get_capability_fallbacks(base_url: str, model: str) -> List[str]:
    key = _capability_key(base_url, model)
    with _CAPABILITY_LOCK:
        return sorted(_UNSUPPORTED_CAPABILITIES.get(key, ()))


def detect_unsupported_capability(error: object, sent_options: Optional[Dict] = None) -> Optional[str]:
    """Return capability name only when a 400/422 error explicitly rejects an optional parameter."""
    status_code = getattr(error, "status_code", None)
    if status_code is not None and status_code not in (400, 422):
        return None
    text = str(error or "")
    lower = text.lower()
    if any(marker in lower for marker in _NON_CAPABILITY_ERROR_MARKERS) or _FORBIDDEN_AUTH_RE.search(lower):
        return None
    has_400_422 = (status_code in (400, 422)) or (
        status_code is None and bool(_STATUS_400_422_RE.search(lower))
    )
    has_unsupported_marker = any(marker in lower for marker in _UNSUPPORTED_PARAM_MARKERS)
    if not (has_400_422 and has_unsupported_marker):
        return None
    active = sent_options or {}
    if "stream_options" in lower and ("stream_options" in active or not active):
        return "stream_options"
    if any(token in lower for token in ("thinking", "extra_body")) and ("extra_body" in active or not active):
        return "extra_body"
    if any(token in lower for token in ("response_format", "json_object")) and ("response_format" in active or not active):
        return "response_format"
    if active.get("stream") is True and re.search(r"\bstream(?:ing)?\b", lower):
        return "stream"
    return None


def detect_provider_preset(base_url: str) -> Dict:
    """Identify the canonical preset matching a base URL (falling back to custom)."""
    parsed = urlparse(str(base_url or "").strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    if host == "deepseek.com" or host.endswith(".deepseek.com"):
        return copy.deepcopy(_PRESETS_BY_ID["deepseek"])
    if host == "api.openai.com":
        return copy.deepcopy(_PRESETS_BY_ID["openai"])
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        return copy.deepcopy(_PRESETS_BY_ID["openrouter"])
    if host == "generativelanguage.googleapis.com":
        return copy.deepcopy(_PRESETS_BY_ID["gemini"])
    if host == "api.siliconflow.cn" or host.endswith(".siliconflow.cn"):
        return copy.deepcopy(_PRESETS_BY_ID["siliconflow"])
    if _is_local_or_lan_host(host):
        if port == 11434:
            return copy.deepcopy(_PRESETS_BY_ID["ollama"])
        if port == 1234:
            return copy.deepcopy(_PRESETS_BY_ID["lmstudio"])
        custom = copy.deepcopy(_PRESETS_BY_ID["custom"])
        custom["is_local"] = True
        custom["requires_api_key"] = False
        return custom
    return copy.deepcopy(_PRESETS_BY_ID["custom"])


def is_keyless_local_url(base_url: str) -> bool:
    """Return True only when base_url is a validated local/LAN OpenAI-compatible endpoint."""
    try:
        normalized = normalize_base_url(base_url)
    except ValueError:
        return False
    host = (urlparse(normalized).hostname or "").lower().rstrip(".")
    return _is_local_or_lan_host(host)


def structured_request_options(base_url: str, model: str) -> dict:
    # Provider-specific options are only emitted for recognized presets, never unknown proxies.
    parsed = urlparse(str(base_url or "").strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    preset = detect_provider_preset(base_url)
    options: Dict = {}
    if host == "api.deepseek.com" and str(model or "").startswith(("deepseek-v4", "deepseek-flash")):
        if not is_capability_unsupported(base_url, model, "response_format"):
            options["response_format"] = {"type": "json_object"}
        if not is_capability_unsupported(base_url, model, "extra_body"):
            options["extra_body"] = {"thinking": {"type": "disabled"}}
        return options
    if (
        preset["id"] != "custom"
        and preset.get("capabilities", {}).get("json_object")
        and not is_capability_unsupported(base_url, model, "response_format")
    ):
        options["response_format"] = {"type": "json_object"}
    return options


def _unwrap_ip(host: str):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_local_or_lan_host(host: str) -> bool:
    lowered = (host or "").strip().lower().rstrip(".")
    if lowered in ("localhost", "127.0.0.1", "::1") or lowered.endswith(".local"):
        return True
    ip = _unwrap_ip(lowered)
    if ip is None:
        return False
    if str(ip) in _BLOCKED_METADATA_HOSTS:
        return False
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return False
    return ip.is_loopback or ip.is_private


def _is_nonstandard_ip_host(lowered: str) -> bool:
    """Detect decimal, hex, octal, or shorthand IPv4 literals rejected by strict ipaddress."""
    if not lowered or ":" in lowered:
        return False
    labels = lowered.split(".")
    if not labels or not all(_INT_LIKE_LABEL_RE.match(label) for label in labels):
        return False
    return _unwrap_ip(lowered) is None


def _is_forbidden_resolved_ip(ip) -> bool:
    if ip is None:
        return False
    if str(ip) in _BLOCKED_METADATA_HOSTS:
        return True
    return bool(ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip.is_private or ip.is_reserved)


def _assert_safe_host(host: str, scheme: str) -> None:
    lowered = (host or "").strip().lower().rstrip(".")
    if not lowered:
        raise ValueError("接口地址缺少有效主机名")
    if lowered in _BLOCKED_METADATA_HOSTS:
        raise ValueError("禁止访问云元数据或受限内网端点")
    if _is_nonstandard_ip_host(lowered):
        raise ValueError("禁止使用非标准 IP 地址格式")
    ip = _unwrap_ip(lowered)
    if ip is not None:
        if str(ip) in _BLOCKED_METADATA_HOSTS:
            raise ValueError("禁止访问云元数据或受限内网端点")
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise ValueError("禁止访问链路本地或元数据 IP 地址")
    elif not _is_local_or_lan_host(lowered):
        # DNS resolution check for non-local hostnames to prevent DNS rebinding / metadata SSRF
        try:
            addrinfos = socket.getaddrinfo(lowered, None, type=socket.SOCK_STREAM)
        except OSError:
            addrinfos = []
        for entry in addrinfos:
            resolved_ip = _unwrap_ip(entry[4][0])
            if _is_forbidden_resolved_ip(resolved_ip):
                raise ValueError("域名解析到受限的本机、内网或云元数据地址")
    if scheme == "http" and not _is_local_or_lan_host(lowered):
        raise ValueError("公网接口必须使用 HTTPS，明文 HTTP 仅允许本机或局域网模型服务")


def url_origin_key(url: str) -> tuple[str, str, int]:
    """Return normalized (scheme, hostname, effective_port) for strict origin comparison."""
    parsed = urlparse(normalize_base_url(url))
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    return (scheme, host, port)


def format_origin_url(origin_key: tuple[str, str, int]) -> str:
    """Format a normalized (scheme, hostname, port) origin tuple as a canonical URL."""
    scheme, host, port = origin_key
    rendered_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        return f"{scheme}://{rendered_host}"
    return f"{scheme}://{rendered_host}:{port}"


def normalize_base_url(value: str) -> str:
    url = str(value or "").strip().rstrip("/")
    if any(ord(character) < 32 for character in url):
        raise ValueError("接口地址不能包含控制字符")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("接口地址必须是有效的 HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("接口地址中不能包含账号或密码")
    if parsed.query or parsed.fragment:
        raise ValueError("接口地址中不能包含查询参数或片段")
    _assert_safe_host(parsed.hostname or "", parsed.scheme)
    return url


def normalize_models(values: Iterable[str], current_model: str = "") -> List[str]:
    if isinstance(values, str):
        values = values.replace("，", ",").split(",")
    models = []
    for value in values or []:
        name = str(value or "").strip()
        if not name or name in models:
            continue
        if any(ord(character) < 32 for character in name):
            raise ValueError("模型名称不能包含控制字符")
        if len(name) > 160:
            raise ValueError("模型名称不能超过 160 个字符")
        models.append(name)
    current = str(current_model or "").strip()
    if current:
        if any(ord(character) < 32 for character in current):
            raise ValueError("模型名称不能包含控制字符")
        if len(current) > 160:
            raise ValueError("模型名称不能超过 160 个字符")
        if current not in models:
            models.insert(0, current)
    if not models:
        raise ValueError("至少需要配置一个模型")
    return models[:20]


def provider_descriptor(base_url: str, models: Iterable[str], current_model: str) -> dict:
    normalized_url = normalize_base_url(base_url)
    normalized_models = normalize_models(models, current_model)
    preset = detect_provider_preset(normalized_url)
    selected_model = str(current_model or "").strip()
    if selected_model not in normalized_models:
        selected_model = normalized_models[0]
    return {
        "name": preset["name"],
        "preset_id": preset["id"],
        "protocol": "openai_compatible",
        "base_url": normalized_url,
        "models": normalized_models,
        "current_model": selected_model,
        "is_custom": preset["id"] == "custom",
        "is_local": bool(preset.get("is_local")),
        "requires_api_key": bool(preset.get("requires_api_key", True)),
        "capabilities": dict(preset.get("capabilities") or {}),
    }
