"""Per-process protection for the local HTTP API."""

import hmac
import os
import secrets
import threading
import time
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse


SESSION_TOKEN = secrets.token_urlsafe(32)
TOKEN_HEADER = "X-Touhou-Token"
PUBLIC_API_PATHS = {"/api/health", "/api/version"}

_GM_GRANT_TTL_SECONDS = 600.0
_GM_GRANTS: dict[str, float] = {}
_GM_GRANTS_LOCK = threading.Lock()


def gm_env_enabled() -> bool:
    """Allow explicit developer / E2E opt-in for GM mode creation."""
    for env_name in ("TOUHOU_ENABLE_GM", "TOUHOU_E2E_MOCK_AI"):
        if os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes"):
            return True
    return False


def _prune_gm_grants(now: float) -> None:
    expired = [token for token, expires_at in _GM_GRANTS.items() if expires_at <= now]
    for token in expired:
        _GM_GRANTS.pop(token, None)


def issue_gm_grant(ttl_seconds: float = _GM_GRANT_TTL_SECONDS) -> str:
    """Issue a one-time server-side GM grant token."""
    token = secrets.token_urlsafe(24)
    now = time.monotonic()
    with _GM_GRANTS_LOCK:
        _prune_gm_grants(now)
        if len(_GM_GRANTS) > 128:
            oldest = sorted(_GM_GRANTS.items(), key=lambda item: item[1])[: len(_GM_GRANTS) - 64]
            for old_token, _ in oldest:
                _GM_GRANTS.pop(old_token, None)
        _GM_GRANTS[token] = now + max(10.0, float(ttl_seconds))
    return token


def consume_gm_grant(token: Optional[str]) -> bool:
    """Consume a previously issued one-time GM grant token."""
    if not token or not isinstance(token, str):
        return False
    now = time.monotonic()
    with _GM_GRANTS_LOCK:
        _prune_gm_grants(now)
        expires_at = _GM_GRANTS.pop(token.strip(), None)
    return bool(expires_at and expires_at > now)


def inject_session_token(html: str) -> str:
    marker = '<meta name="touhou-session-token"'
    if marker in html:
        return html
    tag = f'<meta name="touhou-session-token" content="{SESSION_TOKEN}">'
    return html.replace("</head>", f"    {tag}\n</head>")


def _apply_security_headers(response, path: str) -> None:
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    if path == "/" or path.startswith("/api"):
        if "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"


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
