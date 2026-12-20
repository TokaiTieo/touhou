# backend/api.py
# 主入口文件 - 只负责创建应用和注册路由

from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
import logging

from backend.config import APP_HOST, APP_PORT, BASE_DIR, DATA_DIR, DEBUG
from backend.routes import register_routes
from backend.routes.system import mount_static_files
from backend.security import (
    CONTENT_SECURITY_POLICY,
    build_local_cors_middleware,
    inject_session_token,
    require_local_session_token,
)
from backend.utils.logging_config import configure_logging
from backend.version import APP_VERSION
from backend.services.storage_paths import CorruptSaveError, InvalidStoragePath, FutureSaveVersion, PendingSaveError

configure_logging(DATA_DIR, DEBUG)
logger = logging.getLogger(__name__)


def _allowed_cors_origins() -> list[str]:
    origins = [
        f"http://{APP_HOST}:{APP_PORT}",
        f"http://127.0.0.1:{APP_PORT}",
        f"http://localhost:{APP_PORT}",
    ]
    extra = os.environ.get("TOUHOU_CORS_ORIGINS", "")
    for item in extra.split(","):
        origin = item.strip().rstrip("/")
        if origin and origin not in origins:
            origins.append(origin)
    return list(dict.fromkeys(origins))


@asynccontextmanager
async def app_lifespan(_app: FastAPI):
    try:
        yield
    finally:
        from backend.services.ai_service import close_ai_clients
        from backend.services.turn_workflow import close_workflow_runtime

        await close_ai_clients()
        await close_workflow_runtime()


# 创建 FastAPI 应用
app = FastAPI(
    title="东方异变录 API",
    version=APP_VERSION,
    lifespan=app_lifespan,
)
app.middleware("http")(require_local_session_token)
# CORS 配置：仅放行精确配置的本机来源或严格同源回环，且绝不为承载 SESSION_TOKEN 的首页 GET / 附带 CORS 头
app.middleware("http")(build_local_cors_middleware(_allowed_cors_origins))

# 全局异常处理器
@app.exception_handler(PendingSaveError)
async def pending_save_handler(request: Request, exc: PendingSaveError):
    return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Cache-Control": "no-store"})


@app.exception_handler(InvalidStoragePath)
@app.exception_handler(FutureSaveVersion)
@app.exception_handler(CorruptSaveError)
async def storage_exception_handler(request: Request, exc: ValueError):
    if isinstance(exc, FutureSaveVersion):
        status_code = 409
    elif isinstance(exc, CorruptSaveError):
        status_code = 422
    else:
        status_code = 400
    return JSONResponse(status_code=status_code, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常处理器，确保所有错误返回JSON且不泄露内部堆栈或路径"""
    logger.exception("Unhandled API error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "服务器内部错误，请稍后重试或查看本地诊断日志。",
            "description": "服务器内部错误，请稍后重试或查看本地诊断日志。",
            "task_generated": False,
            "task": None,
            "task_data": None,
        },
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        },
    )

# 注册所有路由
register_routes(app)

# 挂载静态文件
mount_static_files(app)


@app.get("/")
async def serve_index():
    """服务首页"""
    index_path = BASE_DIR / "index.html"
    if index_path.exists():
        html = index_path.read_text(encoding="utf-8-sig").replace("?v=runtime", f"?v={APP_VERSION}")
        return HTMLResponse(
            inject_session_token(html),
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "X-Content-Type-Options": "nosniff",
            },
        )
    return {"message": "touhou API is running"}


# ========== 启动配置 ==========
if __name__ == "__main__":
    from backend.config import IS_FROZEN
    if IS_FROZEN:
        from backend.desktop_launcher import run_desktop
        try:
            run_desktop(app, APP_HOST, APP_PORT, DATA_DIR)
        except BaseException:
            logger.exception("Desktop startup failed")
            raise
    else:
        import uvicorn
        logger.info("TouHou API starting on http://%s:%s", APP_HOST, APP_PORT)
        uvicorn.run(app, host=APP_HOST, port=APP_PORT)
