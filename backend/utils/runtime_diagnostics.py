"""Lightweight structured counters and debug logging for suppressed runtime errors."""

from collections import Counter, deque
from datetime import datetime
import logging
import threading
from typing import Any, Dict

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
MAX_DIAGNOSTIC_KEYS = 256
OVERFLOW_KEY = "__overflow__"
_COUNTS: Counter[str] = Counter()
_RECENT: deque[Dict[str, Any]] = deque(maxlen=40)


def record_suppressed_error(
    component: str,
    exc: BaseException,
    *,
    context: str = "",
) -> None:
    """Record a non-fatal suppressed exception with structured counter + debug log."""
    key = f"{str(component or 'unknown').strip()}:{type(exc).__name__}"
    with _LOCK:
        if key not in _COUNTS and len(_COUNTS) >= MAX_DIAGNOSTIC_KEYS:
            _COUNTS[OVERFLOW_KEY] += 1
        else:
            _COUNTS[key] += 1
        _RECENT.append({
            "component": str(component or "unknown").strip(),
            "error_type": type(exc).__name__,
            "context": str(context or "")[:160],
            "at": datetime.now().isoformat(),
        })
    if context:
        logger.debug("suppressed_error component=%s context=%s error=%s", component, context, exc)
    else:
        logger.debug("suppressed_error component=%s error=%s", component, exc)


def get_diagnostics_snapshot() -> Dict[str, Any]:
    with _LOCK:
        counts = dict(_COUNTS)
        recent = list(_RECENT)
    return {
        "total_suppressed": sum(counts.values()),
        "counts": counts,
        "recent": recent[-20:],
    }


def reset_diagnostics() -> None:
    with _LOCK:
        _COUNTS.clear()
        _RECENT.clear()
