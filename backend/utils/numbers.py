"""Zero-safe numeric parsing and clamping primitives shared across backend services."""

from __future__ import annotations

import math


def safe_float(value, default: float = 0.0) -> float:
    """Convert value to a finite float without treating numeric 0 as falsy."""
    if value is None or isinstance(value, bool):
        return float(default)
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(parsed):
        return float(default)
    return parsed


def safe_int(value, default: int = 0) -> int:
    """Convert value to an int without treating numeric 0 as falsy."""
    if value is None or isinstance(value, bool):
        return int(default)
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return int(default)
    if not math.isfinite(parsed):
        return int(default)
    return int(parsed)


def clamp(value, low: float = 0.0, high: float = 100.0) -> float:
    """Clamp numeric value into the inclusive [low, high] range, coercing safely."""
    low_f = safe_float(low, 0.0)
    high_f = safe_float(high, 100.0)
    return max(low_f, min(high_f, safe_float(value, low_f)))
