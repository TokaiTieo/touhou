"""Data-driven deterministic NPC schedules; exploration always remains open."""

import json
import hashlib
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, Optional, Tuple
from backend.services.companion_service import is_active_companion
from backend.services.npc_identity_service import normalize_npcs, npc_aliases, npc_registry
from backend.services.turn_service import absolute_hour as _absolute_hour
from backend.services.outings.rules import follows
from backend.services.waymarks import visits
from backend.utils.numbers import safe_float


FALLBACK_SCHEDULES = {
    "博丽灵梦": {"morning": "博丽神社", "day": "博丽神社", "evening": "人间之里", "night": "博丽神社"},
    "雾雨魔理沙": {"morning": "雾雨魔法店", "day": "魔法之森", "evening": "博丽神社", "night": "雾雨魔法店"},
    "东风谷早苗": {"morning": "守矢神社", "day": "妖怪之山", "evening": "守矢神社", "night": "守矢神社"},
    "上白泽慧音": {"morning": "人间之里", "day": "人间之里", "evening": "人间之里", "night": "迷途竹林"},
    "射命丸文": {"morning": "妖怪之山", "day": "人间之里", "evening": "博丽神社", "night": "妖怪之山"},
    "十六夜咲夜": {"morning": "红魔馆", "day": "红魔馆", "evening": "红魔馆", "night": "雾之湖"},
    "魂魄妖梦": {"morning": "白玉楼", "day": "白玉楼", "evening": "人间之里", "night": "白玉楼"},
    "藤原妹红": {"morning": "迷途竹林", "day": "人间之里", "evening": "迷途竹林", "night": "迷途竹林"},
}

TRAVELLING_TO_MEET = "正在赴约"
MEETING_IN_PROGRESS = "刚刚如约相见"
WALKING_TOGETHER = "与你同行"
COMPANION_TRAVELING = "结伴同行"
WAYMARK_VISIT = "正在照看路口"
AT_STALL = "正在合摊"

LOCATION_ALIASES = {
    "迷途竹林": "永远亭",
    "旧地狱": "地灵殿",
}


@lru_cache(maxsize=16)
def _load_location_id_map_cached(path_str: str, mtime_ns: int) -> dict:
    with open(path_str, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    mapping = {}
    for row in data.get("locations", []):
        if isinstance(row, dict) and row.get("id") and row.get("name"):
            mapping[str(row["id"])] = str(row["name"])
    return mapping


def _load_location_id_map() -> dict:
    candidates = []
    try:
        from backend.config import BASE_DIR, DEFAULT_WORLD_ID, WORLDS_DIR
        candidates.append(WORLDS_DIR / DEFAULT_WORLD_ID / "locations" / "location_base.json")
        bundled = BASE_DIR / "worlds" / DEFAULT_WORLD_ID / "locations" / "location_base.json"
        if bundled not in candidates:
            candidates.append(bundled)
    except ImportError:
        candidates.append(Path(__file__).resolve().parents[2] / "worlds" / "world_touhou" / "locations" / "location_base.json")
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            stat_result = resolved.stat()
            return _load_location_id_map_cached(str(resolved), stat_result.st_mtime_ns)
        except (OSError, TypeError, json.JSONDecodeError, AttributeError):
            continue
    return {}


def resolve_location_name(value: Optional[str], *, locations=None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    resolved = (_load_location_id_map() if locations is None else locations).get(raw, raw)
    return LOCATION_ALIASES.get(resolved, resolved)


@lru_cache(maxsize=16)
def _load_schedules_cached(path_str: str, mtime_ns: int) -> dict:
    with open(path_str, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    schedules = data.get("schedules", {})
    if not isinstance(schedules, dict) or not schedules:
        return FALLBACK_SCHEDULES
    return schedules


def load_schedules(path: Path = None, *, aliases=None) -> dict:
    # Cache raw JSON only. A changed identity table can rename an otherwise
    # untouched schedule file on the very next placement.
    if aliases is None:
        aliases = npc_aliases()
    candidates = []
    if path is not None:
        candidates.append(Path(path))
    else:
        try:
            from backend.config import BASE_DIR, DEFAULT_WORLD_ID, WORLDS_DIR
            candidates.append(WORLDS_DIR / DEFAULT_WORLD_ID / "npc_schedules.json")
            bundled = BASE_DIR / "worlds" / DEFAULT_WORLD_ID / "npc_schedules.json"
            if bundled not in candidates:
                candidates.append(bundled)
        except ImportError:
            candidates.append(Path(__file__).resolve().parents[2] / "worlds" / "world_touhou" / "npc_schedules.json")
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            stat_result = resolved.stat()
            schedules = _load_schedules_cached(str(resolved), stat_result.st_mtime_ns)
            canonical = {k: v for k, v in schedules.items() if aliases.get(k, k) == k}
            for key, value in schedules.items():
                canonical.setdefault(aliases.get(key, key), value)
            return deepcopy(canonical)
        except (OSError, TypeError, json.JSONDecodeError, AttributeError):
            continue
    return deepcopy(FALLBACK_SCHEDULES)


def period_for_hour(hour: float) -> str:
    hour = float(hour or 0) % 24
    if 5 <= hour < 10:
        return "morning"
    if 10 <= hour < 17:
        return "day"
    if 17 <= hour < 21:
        return "evening"
    return "night"


class ScheduleSnapshot(NamedTuple):
    registry: tuple
    schedules: dict
    locations: dict


def schedule_snapshot() -> ScheduleSnapshot:
    """One coherent set of reference tables per synchronous placement pass."""
    registry = npc_registry()
    return ScheduleSnapshot(registry, load_schedules(aliases=registry[2]), dict(_load_location_id_map()))


def scheduled_location(name: str, hour: float, default_location: str, character: dict = None,
                       *, tables: ScheduleSnapshot | None = None, shifts=None) -> Tuple[str, Optional[str]]:
    tables = tables or schedule_snapshot()
    name = tables.registry[2].get(name, name)
    if character:
        now = _absolute_hour(character)
        person_id = tables.registry[1].get(name)
        if not person_id:
            person_id = next((row.get("id") for row in character.get("custom_npcs", []) if row.get("name") == name), None)
        for event in character.get("agent_state", {}).get("events", []):
            if (event.get("kind") == "invite" and event.get("status") in ("accepted", "completed")
                    and person_id and person_id in (event.get("actor_id"), event.get("target_id"))
                    and event["hour"] - 1 <= now <= event["hour"] + 2):
                return event["scene"], TRAVELLING_TO_MEET
        # Stay at the meeting until its window ends. A later appointment
        # takes precedence over lingering at one that already happened.
        met = None
        for appointment in character.get("life_state", {}).get("appointments", []):
            if appointment.get("npc_name") != name:
                continue
            when = appointment.get("hour", -10)
            if appointment.get("status") == "scheduled" and when - 1 <= now <= when + 2:
                return appointment["scene"], TRAVELLING_TO_MEET
            if appointment.get("status") == "completed" and when <= now <= when + 2:
                met = appointment["scene"]
        if met:
            return met, MEETING_IN_PROGRESS
        if follows(character, name, now):
            # Existing commitments win. A forecast without a fixed destination
            # keeps the companion apart from the roster of stationary guests.
            return (character.get("status") or {}).get("current_scene") or "", WALKING_TOGETHER
        if is_active_companion(character, name):
            return (character.get("status") or {}).get("current_scene") or "", COMPANION_TRAVELING
        post, shared = visits.post(character, name, now, shifts)
        if post:
            return post, AT_STALL if shared else WAYMARK_VISIT
    schedule = tables.schedules.get(name) or {}
    period = period_for_hour(hour)
    location = resolve_location_name(schedule.get(period, default_location), locations=tables.locations)
    labels = {"morning": "清晨", "day": "白天", "evening": "黄昏", "night": "夜间"}
    note = f"{labels[period]}通常在{location}活动" if schedule else None
    if character:
        runtime = character.get("npc_runtime", {}).get(name, {})
        if (
            runtime.get("simulated_location")
            and _absolute_hour(character) <= float(runtime.get("simulated_until_hour", -1))
        ):
            return runtime["simulated_location"], str(runtime.get("simulated_activity") or "正在处理自己的事务")
        if runtime.get("temporary_location") and _absolute_hour(character) <= float(runtime.get("until_hour", -1)):
            temporary = runtime["temporary_location"]
            return LOCATION_ALIASES.get(temporary, temporary), str(runtime.get("reason") or "临时外出")

        # A current personal event can move its NPC to the recorded event scene.
        for event in reversed(character.get("open_events", []) or []):
            if (
                isinstance(event, dict)
                and event.get("npc_name") == name
                and event.get("source") == "dynamic_event_v1"
                and event.get("status") not in ("completed", "abandoned")
            ):
                event_scene = event.get("scene") or location
                return LOCATION_ALIASES.get(event_scene, event_scene), f"正在关注「{event.get('title', '个人事件')}」"

        incident = character.get("incident_state", {}) or {}
        if name in (incident.get("related_npcs") or []) and incident.get("stage") in ("investigation", "confrontation"):
            related = incident.get("related_locations") or []
            if related:
                index = int(hashlib.sha256(name.encode("utf-8")).hexdigest()[:4], 16) % len(related)
                incident_scene = related[index]
                return LOCATION_ALIASES.get(incident_scene, incident_scene), f"正在调查「{incident.get('title', '当前异变')}」"

        progress = (character.get("relationship_progress", {}) or {}).get(name, {})
        score = float(progress.get("score", 0) or 0) if isinstance(progress, dict) else 0
        player_scene = character.get("status", {}).get("current_scene")
        if score >= 55 and player_scene:
            seed = f"{character.get('character_id')}|{name}|{int(_absolute_hour(character) // 6)}"
            if int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6], 16) % 100 < 18:
                return player_scene, "因与你的关系主动前来"
    return LOCATION_ALIASES.get(location, location), note


def place_scheduled_npcs(npcs: list, scene_name: str, hour: float, static_matches: list = None,
                         character: dict = None, *, scene_ids=()) -> list:
    """A live scene may be empty. Only the save-independent catalogue falls back to residents."""
    tables = schedule_snapshot()
    npcs = normalize_npcs(npcs, registry=tables.registry)
    scenes = {scene_name}
    if character:
        # A region includes its children, but an individual stop has one roster.
        for key in scene_ids:
            scenes.update((key, resolve_location_name(key, locations=tables.locations)))

    def available(item):
        return not item.get("dead") and item.get("active") is not False

    shifts = visits.duties(character)
    scheduled = []
    relocated_ids = set()
    for npc in npcs:
        if not available(npc):
            continue
        default = npc.get("location_name") or npc.get("location_id") or ""
        location, note = scheduled_location(npc.get("name", ""), hour, default, character, tables=tables, shifts=shifts)
        if location in scenes:
            item = dict(npc)
            if note:
                item["schedule_status"] = note
            scheduled.append(item)
        elif note:
            relocated_ids.add(npc.get("id") or npc.get("name"))

    residents = normalize_npcs(static_matches or [], registry=tables.registry)
    residents = [npc for npc in residents if available(npc)]
    placed = []
    placed_ids = set()
    for item in scheduled:
        identity = item.get("id") or item.get("name")
        if identity not in placed_ids:
            placed_ids.add(identity)
            placed.append(item)
    for npc in residents:
        if npc.get("name") in tables.schedules:
            continue
        identity = npc.get("id") or npc.get("name")
        if identity in placed_ids or (character and identity in relocated_ids):
            continue
        placed_ids.add(identity)
        placed.append(dict(npc))
    return placed if character else (placed or residents)


def meeting_conflict(character, name, now, ids, hours):
    boundaries = character.get("relationship_boundaries") or {}
    if safe_float((boundaries.get(name) or {}).get("cooldown_until_hour"), -1) >= now:
        return "她想独处一会儿，改日再约吧。"

    def overlaps(event):
        # The same early arrival and two-hour grace period as scheduled_location.
        when = safe_float(event.get("hour"), -10)
        return when + 2 >= now and when - 1 <= now + hours

    for date in (character.get("life_state") or {}).get("appointments", []):
        if (date.get("npc_name") == name and date.get("status") in ("scheduled", "completed")
                and overlaps(date)):
            return "她在这段时间已有约定，等她回来自由活动再约吧。"
    identity = ids.get(name)
    for event in (character.get("agent_state") or {}).get("events", []):
        if (identity and event.get("kind") == "invite" and event.get("status") in ("accepted", "completed")
                and identity in (event.get("actor_id"), event.get("target_id")) and overlaps(event)):
            return "她另有约定，等她赴完约再来吧。"
    return ""
