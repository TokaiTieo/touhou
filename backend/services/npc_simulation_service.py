"""Deterministic lightweight NPC activity while the player is elsewhere."""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from backend.services.npc_schedule_service import period_for_hour, schedule_snapshot, scheduled_location
from backend.services.npc_agency_service import record_npc_activity
from backend.services.outings.rules import follows
from backend.services.npc_identity_service import load_npc_document, normalize_npcs


ACTIVITIES = {
    "博丽神社": ("检查结界的细微波动", "整理神社附近的异变传闻"),
    "人间之里": ("与里民交换消息", "处理自己的日常事务"),
    "红魔馆": ("处理红魔馆内的日常", "留意馆外的异常气息"),
    "魔法之森": ("采集带有魔力的素材", "研究森林里的异常"),
    "永远亭": ("整理药材与来访记录", "巡视竹林边缘"),
    "守矢神社": ("回应参拜者的愿望", "观察妖怪之山的信仰变化"),
    "妖怪之山": ("巡查山中的动静", "与山中居民交换情报"),
    "白玉楼": ("照看庭院与幽灵", "关注冥界边缘的变化"),
    "地灵殿": ("巡视旧地狱的热源", "处理地底居民带来的消息"),
    "命莲寺": ("参与寺内修行", "调解来访者之间的小冲突"),
    "神灵庙": ("观察欲望与灵气的流向", "整理道场事务"),
    "太阳花田": ("照料花田", "观察季节与妖力的变化"),
}
DEFAULT_ACTIVITIES = ("沿途收集新的见闻", "处理自己的日常计划")


from backend.services.turn_service import absolute_hour as _absolute_hour
from backend.services.waymarks import visits
from backend.utils.numbers import safe_float as _number


def _load_npcs(path: Optional[Path] = None) -> List[Dict]:
    if path is None:
        try:
            from backend.config import DEFAULT_WORLD_ID, WORLDS_DIR
            path = WORLDS_DIR / DEFAULT_WORLD_ID / "npcs" / "npc_index.json"
        except ImportError:
            return []
    try:
        document = load_npc_document(path)
        return [
            item for item in document.get("npcs", [])
            if isinstance(item, dict) and item.get("active", True) and not item.get("dead", False)
        ]
    except (OSError, json.JSONDecodeError, AttributeError):
        return []


def _pick_activity(name: str, location: str, tick_hour: int) -> str:
    options = ACTIVITIES.get(location, DEFAULT_ACTIVITIES)
    digest = hashlib.sha256(f"{name}|{location}|{tick_hour}".encode()).hexdigest()
    return options[int(digest[:4], 16) % len(options)]


DEFAULT_EVENTS_PER_TICK = 4


def _assignments(character, tick_hour, candidates, tables, max_events_per_tick, events):
    """Pure movement plan shared by the atlas and the actual six-hour update."""
    ranked = sorted(
        candidates,
        key=lambda npc: hashlib.sha256(
            f"{character.get('character_id')}|{tick_hour}|{npc.get('name')}".encode()
        ).hexdigest(),
    )
    shifts = visits.duties(character)
    for npc in ranked[:max_events_per_tick]:
        name = str(npc.get("name") or "").strip()
        if not name or follows(character, name, tick_hour) or visits.destination(character, name, tick_hour, shifts):
            continue
        default_location = npc.get("location_name") or npc.get("location_id") or "幻想乡"
        location, _ = scheduled_location(name, tick_hour % 24, default_location, tables=tables)
        event_id = f"npcsim_{tick_hour}_{npc.get('id') or hashlib.sha1(name.encode()).hexdigest()[:8]}"
        if any(item.get("id") == event_id for item in events):
            continue
        yield npc, name, location, event_id


def forecast_runtime(character, arrival, tables):
    """Project at most one activity tick for a direct trip, without running NPC side effects."""
    runtime = character.get("npc_runtime") or {}
    tick = int(arrival // 6)
    if tick <= int(_absolute_hour(character) // 6):
        return runtime
    candidates = [p for p in tables.registry[0].values() if p.get("active", True) and not p.get("dead")]
    events = (character.get("npc_simulation") or {}).get("events", [])
    projected = dict(runtime)
    for _, name, location, _ in _assignments(character, tick * 6, candidates, tables, DEFAULT_EVENTS_PER_TICK, events):
        projected[name] = {
            **runtime.get(name, {}), "simulated_location": location,
            "simulated_until_hour": tick * 6 + 6, "simulated_activity": "预计在此活动",
        }
    return projected


def simulate_offscreen_npcs(
    character: Dict,
    elapsed_hours: float,
    npcs: Optional[List[Dict]] = None,
    npc_index_path: Optional[Path] = None,
    max_events_per_tick: int = DEFAULT_EVENTS_PER_TICK,
) -> List[Dict]:
    """Advance crossed six-hour ticks and persist a bounded activity ledger."""
    elapsed = max(0, min(48, _number(elapsed_hours, 0)))
    current_hour = _absolute_hour(character)
    start_hour = max(0, current_hour - elapsed)
    simulation = character.setdefault("npc_simulation", {
        "last_simulated_hour": start_hour,
        "events": [],
    })
    simulation.setdefault("events", [])
    simulation["last_simulated_hour"] = max(
        _number(simulation.get("last_simulated_hour"), start_hour),
        start_hour,
    )
    if elapsed <= 0:
        simulation["last_simulated_hour"] = current_hour
        return []

    first_tick = int(start_hour // 6) + 1
    last_tick = int(current_hour // 6)
    tables = schedule_snapshot()
    candidates = normalize_npcs(npcs, registry=tables.registry) if npcs is not None else _load_npcs(npc_index_path)
    runtime = character.setdefault("npc_runtime", {})
    generated = []
    for tick in range(first_tick, last_tick + 1):
        tick_hour = tick * 6
        for npc, name, location, event_id in _assignments(
            character, tick_hour, candidates, tables, max_events_per_tick, simulation["events"]
        ):
            activity = _pick_activity(name, location, tick_hour)
            event = {
                "id": event_id,
                "npc_id": npc.get("id"),
                "npc_name": name,
                "location": location,
                "activity": activity,
                "period": period_for_hour(tick_hour),
                "game_hour": tick_hour,
                "created_at": datetime.now().isoformat(),
                "profile": npc.get("profile", {}),
            }
            record_npc_activity(character, event)
            event.pop("profile", None)
            generated.append(event)
            simulation["events"].append(event)
            runtime_state = runtime.setdefault(name, {})
            runtime_state["simulated_location"] = location
            runtime_state["simulated_activity"] = event["activity"]
            runtime_state["simulated_until_hour"] = tick_hour + 6
            runtime_state["last_simulated_at"] = event["created_at"]
    simulation["events"] = simulation["events"][-160:]
    simulation["last_simulated_hour"] = current_hour
    return generated


def format_npc_simulation_context(
    character: Dict,
    scene: str = "",
    npc_name: str = "",
    limit: int = 8,
) -> str:
    events = (character.get("npc_simulation", {}) or {}).get("events", [])
    relevant = [
        item for item in events
        if isinstance(item, dict)
        and (not scene or item.get("location") == scene or item.get("npc_name") == npc_name)
    ]
    if not relevant:
        relevant = [item for item in events if isinstance(item, dict)]
    lines = [
        f"- {item.get('npc_name')}在{item.get('location')}：{item.get('activity')}"
        + (f"；当前目标：{item.get('goal')}" if item.get("goal") else "")
        + (f"；听闻：{item.get('rumor')}" if item.get("rumor") else "")
        for item in relevant[-limit:]
    ]
    return "\n".join(lines) if lines else "暂无新的离屏人物动向。"
