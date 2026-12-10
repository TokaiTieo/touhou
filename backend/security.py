"""Per-process protection for the local HTTP API."""

import hmac
import os
import re
import secrets
import threading
import time
from typing import Callable, Optional, Sequence

from fastapi import Request
from fastapi.responses import JSONResponse, Response


SESSION_TOKEN = secrets.token_urlsafe(32)
TOKEN_HEADER = "X-Touhou-Token"
PUBLIC_API_PATHS = {"/api/health", "/api/version"}

DEFAULT_GM_TRIGGER_KEYWORD = "".join(
    chr(code) for code in [0x3010, 0x6211, 0x662f, 0x6e38, 0x620f, 0x5236, 0x4f5c, 0x4eba, 0x3011]
)
_GM_GRANTS: dict[str, Optional[float]] = {}
_GM_GRANTS_LOCK = threading.Lock()
_MISSING = object()


def gm_trigger_keyword() -> str:
    """Return configured GM trigger keyword (optional TOUHOU_GM_KEYWORD override)."""
    override = os.environ.get("TOUHOU_GM_KEYWORD", "").strip()
    return override or DEFAULT_GM_TRIGGER_KEYWORD


def matches_gm_keyword(text: Optional[str]) -> bool:
    """Return True when text contains the configured GM trigger keyword."""
    if not text or not isinstance(text, str):
        return False
    return gm_trigger_keyword() in text


def gm_env_enabled() -> bool:
    """Allow explicit developer / E2E opt-in for GM mode creation."""
    for env_name in ("TOUHOU_ENABLE_GM", "TOUHOU_E2E_MOCK_AI"):
        if os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes"):
            return True
    return False


def _prune_gm_grants(now: float) -> None:
    expired = [
        token for token, expires_at in _GM_GRANTS.items()
        if expires_at is not None and expires_at <= now
    ]
    for token in expired:
        _GM_GRANTS.pop(token, None)


def issue_gm_grant(ttl_seconds: Optional[float] = None) -> str:
    """Issue a one-time server-side GM grant token (process-lifetime by default)."""
    token = secrets.token_urlsafe(24)
    now = time.monotonic()
    expires_at = None if ttl_seconds is None else now + max(0.0, float(ttl_seconds))
    with _GM_GRANTS_LOCK:
        _prune_gm_grants(now)
        if len(_GM_GRANTS) > 128:
            oldest = list(_GM_GRANTS.keys())[: len(_GM_GRANTS) - 64]
            for old_token in oldest:
                _GM_GRANTS.pop(old_token, None)
        _GM_GRANTS[token] = expires_at
    return token


def consume_gm_grant(token: Optional[str]) -> bool:
    """Atomically consume a previously issued one-time GM grant token."""
    if not token or not isinstance(token, str):
        return False
    now = time.monotonic()
    with _GM_GRANTS_LOCK:
        _prune_gm_grants(now)
        expires_at = _GM_GRANTS.pop(token.strip(), _MISSING)
    if expires_at is _MISSING:
        return False
    return expires_at is None or expires_at > now


def inject_session_token(html: str) -> str:
    marker = '<meta name="touhou-session-token"'
    if marker in html:
        return html
    tag = f'<meta name="touhou-session-token" content="{SESSION_TOKEN}">'
    return html.replace("</head>", f"    {tag}\n</head>")


# CSP posture note: 'unsafe-eval' in script-src is intentionally scoped for the
# build-free Vue 3 runtime template compiler (vue.esm-browser.prod.js uses
# `new Function` to compile inline component `template` strings). Removing it
# requires migrating frontend templates to pre-compiled render functions / SFCs.
# All other directives stay strict: no script 'unsafe-inline', self-only
# scripts/connect, object-src 'none', base-uri 'self', frame-ancestors 'none'.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
)


def _apply_security_headers(response, path: str) -> None:
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    if (path == "/" or path.startswith("/api")) and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"


_LOOPBACK_ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d{1,5})?$")
_ALLOWED_CORS_METHODS = "GET, POST, PUT, DELETE, OPTIONS"


def is_same_origin_loopback(origin: str, host: str) -> bool:
    """Allow dynamic desktop loopback ports strictly when Origin matches the request Host."""
    clean_origin = str(origin or "").strip().rstrip("/")
    clean_host = str(host or "").strip().lower()
    if not clean_origin or not clean_host:
        return False
    if not _LOOPBACK_ORIGIN_RE.match(clean_origin):
        return False
    origin_host = clean_origin.split("://", 1)[1].lower()
    return origin_host == clean_host


def build_local_cors_middleware(allowed_origins_provider: Callable[[], Sequence[str]]):
    """Restrict CORS to configured origins or same-origin loopback, never on GET /."""

    async def local_cors_middleware(request: Request, call_next):
        path = request.url.path
        origin = request.headers.get("origin", "").strip().rstrip("/")
        # Index HTML embeds SESSION_TOKEN; never attach CORS headers to "/" so cross-port
        # localhost pages cannot fetch "/" and exfiltrate the session token.
        if path == "/":
            response = await call_next(request)
            for header_name in (
                "access-control-allow-origin",
                "access-control-allow-credentials",
                "access-control-allow-methods",
                "access-control-allow-headers",
                "access-control-expose-headers",
            ):
                if header_name in response.headers:
                    del response.headers[header_name]
            return response

        allowed_origins = {
            str(item).strip().rstrip("/")
            for item in allowed_origins_provider()
            if str(item).strip()
        }
        host = request.headers.get("host", "")
        origin_allowed = bool(origin) and (
            origin in allowed_origins or is_same_origin_loopback(origin, host)
        )

        if request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
            if not origin_allowed:
                response = Response(status_code=400, content="Disallowed CORS origin")
                _apply_security_headers(response, path)
                return response
            req_headers = request.headers.get("access-control-request-headers", "*")
            response = Response(
                status_code=200,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": _ALLOWED_CORS_METHODS,
                    "Access-Control-Allow-Headers": req_headers or "*",
                    "Access-Control-Max-Age": "600",
                    "Vary": "Origin",
                },
            )
            _apply_security_headers(response, path)
            return response

        response = await call_next(request)
        if origin_allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            existing_vary = response.headers.get("Vary", "")
            vary_tokens = [token.strip() for token in existing_vary.split(",") if token.strip()]
            if "Origin" not in vary_tokens:
                vary_tokens.append("Origin")
                response.headers["Vary"] = ", ".join(vary_tokens)
        return response

    return local_cors_middleware


async def require_local_session_token(request: Request, call_next):
    path = request.url.path
    if (
        request.method == "OPTIONS"
        or not path.startswith("/api")
        or path in PUBLIC_API_PATHS
    ):
        response = await call_next(request)
        _apply_security_headers(response, path)
        return response
    supplied = request.headers.get(TOKEN_HEADER, "")
    if not supplied or not hmac.compare_digest(supplied, SESSION_TOKEN):
        response = JSONResponse(
            status_code=403,
            content={"detail": "本地游戏会话令牌无效，请从游戏首页重新进入。"}
        )
        _apply_security_headers(response, path)
        return response
    response = await call_next(request)
    _apply_security_headers(response, path)
    return response
