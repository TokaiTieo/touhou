# backend/routes/system.py
# 系统相关路由（健康检查、静态文件等）

from datetime import datetime
import json
import logging
import sys
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend.config import BASE_DIR, DATA_DIR
from backend.version import APP_VERSION, DISPLAY_VERSION, VERSION_MANIFEST

logger = logging.getLogger(__name__)
router = APIRouter()

# ========== 静态文件挂载 ==========
js_dir = BASE_DIR / "js"
css_dir = BASE_DIR / "css"
avatars_dir = BASE_DIR / "avatars"
_ALLOWED_BGM_EXTS = (".ogg", ".mp3", ".wav")
_WEBP_FALLBACK_EXTS = (".png", ".jpg", ".jpeg")


def _bgm_search_dirs():
    dirs = []
    for candidate in (DATA_DIR / "bgm", BASE_DIR / "bgm"):
        if candidate not in dirs:
            dirs.append(candidate)
    return dirs


def _scan_bgm_manifest() -> dict[str, str]:
    tracks: dict[str, str] = {}
    # DATA_DIR/bgm overrides bundled BASE_DIR/bgm
    for directory in reversed(_bgm_search_dirs()):
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix.lower() in _ALLOWED_BGM_EXTS:
                tracks[path.stem] = f"/bgm/{path.name}"
    return tracks


def _safe_resolve_under(base_dir: Path, relative_path: str) -> Path | None:
    clean = str(relative_path or "").strip().lstrip("/")
    if not clean or "\\" in clean:
        return None
    parts = Path(clean).parts
    if not parts or any(part in ("..", "") or part.startswith(".") for part in parts):
        return None
    try:
        resolved_base = base_dir.resolve()
        candidate = (resolved_base / clean).resolve()
    except OSError:
        return None
    if resolved_base not in candidate.parents:
        return None
    return candidate


def _resolve_asset_with_webp_fallback(
    search_dirs: list[Path],
    relative_path: str,
    accept_header: str = "",
) -> tuple[Path | None, bool]:
    """Resolve asset path across directories with transparent .png -> .webp fallback.

    Returns (resolved_file_path, served_via_webp_fallback).
    """
    wants_webp = "image/webp" in (accept_header or "").lower()
    suffix = Path(relative_path).suffix.lower()
    can_fallback_webp = suffix in _WEBP_FALLBACK_EXTS

    for base_dir in search_dirs:
        if not base_dir.is_dir():
            continue
        candidate = _safe_resolve_under(base_dir, relative_path)
        if candidate is None:
            continue
        webp_candidate = candidate.with_suffix(".webp") if can_fallback_webp else None
        if wants_webp and webp_candidate is not None and webp_candidate.is_file():
            return webp_candidate, True
        if candidate.is_file():
            return candidate, False
        if webp_candidate is not None and webp_candidate.is_file():
            return webp_candidate, True
    return None, False


def _asset_file_response(file_path: Path, *, webp_fallback: bool) -> FileResponse:
    headers = {"Cache-Control": "public, max-age=86400"}
    media_type = None
    if webp_fallback or file_path.suffix.lower() == ".webp":
        media_type = "image/webp"
        headers["Vary"] = "Accept"
    return FileResponse(str(file_path), media_type=media_type, headers=headers)


# 注意：静态文件挂载需要在主应用中执行，这里只定义路由


@router.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "version": APP_VERSION, "timestamp": datetime.now().isoformat()}


@router.get("/version")
async def version_info():
    build = {}
    if getattr(sys, "frozen", False):
        try:
            build = json.loads((BASE_DIR / "build-info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {
        "build_id": build.get("build_id"),
        "build_mode": "packaged" if getattr(sys, "frozen", False) else "source",
        "version": APP_VERSION,
        "display_version": DISPLAY_VERSION,
        "save_schema": VERSION_MANIFEST.get("save_schema", 8),
        "content_schema": VERSION_MANIFEST.get("content_schema", 8),
    }


@router.post("/shutdown")
async def shutdown_app(request: Request):
    from backend.services.ai_service import close_ai_clients
    from backend.services.turn_workflow import close_workflow_runtime

    await close_ai_clients()
    await close_workflow_runtime()
    callback = getattr(request.app.state, "shutdown_callback", None)
    if not callback:
        return {"status": "ignored", "message": "当前为开发服务器"}
    callback()
    return {"status": "ok"}


@router.get("/bgm/manifest")
async def bgm_manifest():
    """返回可用的本地 BGM 曲目清单（支持 DATA_DIR/bgm 与内置 bgm/）。"""
    return {"tracks": _scan_bgm_manifest()}


def mount_static_files(app):
    """挂载静态文件目录（在主应用中调用）"""
    if js_dir.exists():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")
        logger.info("挂载 /js -> %s", js_dir)
    if css_dir.exists():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")
        logger.info("挂载 /css -> %s", css_dir)

    if avatars_dir.exists():
        bound_avatars_dir = avatars_dir

        def _avatar_alias_redirect(clean: str) -> str | None:
            if "/" in clean or "\\" in clean:
                return None
            path_obj = Path(clean)
            suffix = path_obj.suffix.lower()
            if suffix not in (".png", ".webp", ".jpg", ".jpeg"):
                return None
            stem = path_obj.stem
            from backend.services.npc_identity_service import ID_ALIASES, canonical_npc_id
            try:
                canonical = canonical_npc_id(stem)
            except (OSError, ValueError):
                canonical = ID_ALIASES.get(stem, stem)
            if canonical and canonical != stem:
                return f"/avatars/{quote(canonical, safe='')}{suffix}"
            return None

        async def serve_avatar(filename: str, request: Request):
            clean = str(filename or "").strip().lstrip("/")
            alias_target = _avatar_alias_redirect(clean)
            if alias_target:
                return RedirectResponse(alias_target, status_code=307)
            dirs = [bound_avatars_dir]
            user_avatars_dir = DATA_DIR / "avatars"
            if clean.startswith("custom/"):
                dirs = [user_avatars_dir, bound_avatars_dir]
            elif user_avatars_dir != bound_avatars_dir:
                dirs.append(user_avatars_dir)
            resolved, webp_fallback = _resolve_asset_with_webp_fallback(
                dirs, clean, request.headers.get("accept", "")
            )
            if resolved is None:
                raise HTTPException(status_code=404, detail="未找到头像文件")
            return _asset_file_response(resolved, webp_fallback=webp_fallback)

        app.add_api_route(
            "/avatars/{filename:path}",
            serve_avatar,
            methods=["GET", "HEAD"],
            include_in_schema=False,
        )
        logger.info("挂载 /avatars -> %s", bound_avatars_dir)

    static_dir = BASE_DIR / "static"
    if static_dir.exists():
        bound_static_dir = static_dir

        async def serve_favicon():
            ico_path = bound_static_dir / "touhou.ico"
            if ico_path.is_file():
                return FileResponse(
                    str(ico_path),
                    media_type="image/x-icon",
                    headers={"Cache-Control": "public, max-age=86400"},
                )
            svg_path = bound_static_dir / "touhou-favicon.svg"
            if svg_path.is_file():
                return FileResponse(
                    str(svg_path),
                    media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"},
                )
            raise HTTPException(status_code=404, detail="未找到站点图标")

        async def serve_static_asset(filename: str, request: Request):
            resolved, webp_fallback = _resolve_asset_with_webp_fallback(
                [bound_static_dir], filename, request.headers.get("accept", "")
            )
            if resolved is None:
                raise HTTPException(status_code=404, detail="未找到静态资源")
            return _asset_file_response(resolved, webp_fallback=webp_fallback)

        app.add_api_route(
            "/favicon.ico",
            serve_favicon,
            methods=["GET", "HEAD"],
            include_in_schema=False,
        )

        # Cached clients used /static/static; neither route may expose BASE_DIR.
        app.add_api_route(
            "/static/static/{filename:path}",
            serve_static_asset,
            methods=["GET", "HEAD"],
            include_in_schema=False,
        )
        app.add_api_route(
            "/static/{filename:path}",
            serve_static_asset,
            methods=["GET", "HEAD"],
            include_in_schema=False,
        )

    async def serve_bgm(filename: str):
        clean = str(filename or "").strip().lstrip("/")
        if not clean or ".." in Path(clean).parts or "\\" in clean:
            raise HTTPException(status_code=400, detail="无效的音频路径")
        if Path(clean).suffix.lower() not in _ALLOWED_BGM_EXTS:
            raise HTTPException(status_code=404, detail="不支持的音频格式")
        for directory in _bgm_search_dirs():
            if not directory.is_dir():
                continue
            resolved_dir = directory.resolve()
            candidate = (resolved_dir / clean).resolve()
            if resolved_dir not in candidate.parents or not candidate.is_file():
                continue
            return FileResponse(
                str(candidate),
                headers={"Cache-Control": "public, max-age=86400"},
            )
        raise HTTPException(status_code=404, detail="未找到音频文件")

    app.add_api_route("/bgm/{filename:path}", serve_bgm, methods=["GET", "HEAD"], include_in_schema=False)
