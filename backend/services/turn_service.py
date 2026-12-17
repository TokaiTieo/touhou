"""Deterministic state changes shared by environment and dialogue routes."""

from datetime import datetime
from typing import Dict, Iterable, Optional

from backend.utils.numbers import safe_float, safe_int

_number = safe_float


def get_current_day(character: Optional[Dict], default: int = 1) -> int:
    time_info = character.get("time") if isinstance(character, dict) else None
    raw = time_info.get("current_day") if isinstance(time_info, dict) else None
    return max(1, safe_int(raw, default))


def get_current_hour(character: Optional[Dict], default: float = 8.0) -> float:
    time_info = character.get("time") if isinstance(character, dict) else None
    raw = time_info.get("current_hour") if isinstance(time_info, dict) else None
    return safe_float(raw, default)


def get_chapter_time_remaining(character: Optional[Dict], default: float = 72.0) -> float:
    time_info = character.get("time") if isinstance(character, dict) else None
    raw = time_info.get("chapter_time_remaining") if isinstance(time_info, dict) else None
    return safe_float(raw, default)


def absolute_hour(
    character: Optional[Dict],
    current_hour=None,
    day=None,
    *,
    default_hour: float = 0.0,
) -> float:
    """Compute monotonic absolute game hour without falsy-zero bugs."""
    day_val = max(1, safe_int(day, 1)) if day is not None else get_current_day(character, default=1)
    hour_val = (
        safe_float(current_hour, default_hour)
        if current_hour is not None
        else get_current_hour(character, default=default_hour)
    )
    return round((day_val - 1) * 24.0 + hour_val, 4)


def advance_character_clock(
    character: Dict,
    hours: float,
    *,
    max_hours: Optional[float] = None,
) -> tuple[int, float]:
    """Advance day, hour, and chapter countdown safely across midnight (0.0) and 0.0 remaining."""
    delta = max(0.0, safe_float(hours, 0.0))
    if max_hours is not None:
        delta = min(delta, safe_float(max_hours, delta))
    time_info = character.setdefault("time", {})
    current_hour = get_current_hour(character, default=8.0)
    current_day = get_current_day(character, default=1)
    if delta <= 0:
        return current_day, current_hour
    total_hour = current_hour + delta
    new_day = current_day + int(total_hour // 24)
    new_hour = round(total_hour % 24, 4)
    time_info["current_day"] = new_day
    time_info["current_hour"] = new_hour
    if time_info.get("anomaly_state") != "waiting":
        remaining = get_chapter_time_remaining(character, default=72.0)
        time_info["chapter_time_remaining"] = max(0.0, round(remaining - delta, 4))
    return new_day, new_hour


def format_time_cost(cost: float) -> str:
    minutes = max(0, round(_number(cost) * 60))
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours}小时{minutes}分钟"
    if hours:
        return f"{hours}小时"
    return f"{minutes}分钟"


def apply_time_progression(character: Dict, result: Dict) -> bool:
    time_cost = max(0.0, min(12.0, _number(result.get("time_cost"), 0.0)))
    if time_cost <= 0:
        return False
    advance_character_clock(character, time_cost, max_hours=12.0)
    result["time_cost"] = time_cost
    result["description"] = f"{result.get('description', '')}\n\n〔时计〕过了{format_time_cost(time_cost)}"
    return True


def _safe_priority(value, default: int = 100) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(1, min(1000, parsed))


def apply_task_updates(
    tasks_data: Dict,
    updates: Iterable[Dict],
    default_source: str = "ai",
    turn_id: str = None,
) -> bool:
    applied_turns = tasks_data.setdefault("applied_turn_ids", [])
    if turn_id and turn_id in applied_turns:
        return False
    active = tasks_data.setdefault("active_tasks", [])
    completed = tasks_data.setdefault("completed_tasks", [])
    changed = False
    for update in updates or []:
        if not isinstance(update, dict):
            continue
        task_id = update.get("task_id")
        action = update.get("action")
        info = str(update.get("info") or "")
        task = next((item for item in active if item.get("id") == task_id), None)
        if action in ("update", "complete") and task:
            task["description"] = info
            changed = True
            if action == "complete":
                active.remove(task)
                task["completed_at"] = datetime.now().isoformat()
                task["completion_description"] = info
                if not any(item.get("id") == task.get("id") for item in completed):
                    completed.append(task)
        elif action == "add":
            new_id = task_id or f"task_{int(datetime.now().timestamp() * 1000)}_{len(active)}"
            if any(item.get("id") == new_id for item in active + completed):
                continue
            active.append({
                "id": new_id,
                "name": update.get("name") or update.get("task_name") or "新线索",
                "description": info,
                "priority": _safe_priority(update.get("priority"), 100),
                "created_at": datetime.now().isoformat(),
                "source": update.get("source") or default_source
            })
            changed = True
        elif action == "update_priority" and task:
            task["priority"] = _safe_priority(update.get("priority"), 100)
            changed = True
    if changed:
        active.sort(key=lambda item: _safe_priority(item.get("priority"), 100))
        if turn_id:
            tasks_data["applied_turn_ids"] = (applied_turns + [turn_id])[-100:]
    return changed
