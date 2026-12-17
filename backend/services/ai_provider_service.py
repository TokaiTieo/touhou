"""Validation and display metadata for OpenAI-compatible providers."""

import ipaddress
import re
import socket
from typing import Iterable, List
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


def structured_request_options(base_url: str, model: str) -> dict:
    # Provider-specific options must never be guessed for compatible proxies.
    host = (urlparse(base_url).hostname or "").lower()
    if host == "api.deepseek.com" and model.startswith(("deepseek-v4", "deepseek-flash")):
        return {"response_format": {"type": "json_object"}, "extra_body": {"thinking": {"type": "disabled"}}}
    return {}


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
    host = (urlparse(normalized_url).hostname or "").lower()
    is_deepseek = host == "deepseek.com" or host.endswith(".deepseek.com")
    selected_model = str(current_model or "").strip()
    if selected_model not in normalized_models:
        selected_model = normalized_models[0]
    return {
        "name": "DeepSeek" if is_deepseek else "自定义兼容服务",
        "protocol": "openai_compatible",
        "base_url": normalized_url,
        "models": normalized_models,
        "current_model": selected_model,
        "is_custom": not is_deepseek,
    }
