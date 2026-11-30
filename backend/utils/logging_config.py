"""Application logging with bounded local files, privacy-aware defaults, and error sanitization."""

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+\S+|api[_-]?key\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_PATH_PATTERN = re.compile(r"([A-Za-z]:\\[^\s\"']+|/(?:home|Users|var|tmp|etc|opt|agent)/[^\s\"']+)")


def safe_error_detail(exc: BaseException, fallback: str = "服务处理失败，请稍后重试") -> str:
    """Return a sanitized, user-safe error summary without tracebacks, secrets, or local file paths."""
    if exc is None:
        return fallback
    text = str(exc).strip()
    if not text:
        return fallback
    text = text.splitlines()[0].strip()
    text = _SECRET_PATTERN.sub("[REDACTED]", text)
    text = _PATH_PATTERN.sub("[PATH]", text)
    if len(text) > 160:
        text = text[:157] + "..."
    return text or fallback


def configure_logging(data_dir: Path, debug: bool = False) -> None:
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    level = logging.DEBUG if debug else logging.INFO
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    root = logging.getLogger()
    root.setLevel(level)
    if not any(getattr(handler, "_touhou_handler", False) for handler in root.handlers):
        file_handler = RotatingFileHandler(
            log_dir / "touhou.log",
            maxBytes=1_500_000,
            backupCount=3,
            encoding="utf-8"
        )
        file_handler._touhou_handler = True
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
