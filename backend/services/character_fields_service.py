"""Character save field initialization and V8-V14 forward-compatible normalization."""

from datetime import datetime
import json
from typing import Dict

from backend.config import DEFAULT_WORLD_ID
from backend.services.save_migrations import LATEST_SAVE_VERSION, migrate_save_schema
from backend.utils.numbers import clamp, safe_float


def energy_from_fatigue(fatigue: float) -> str:
    value = safe_float(fatigue, 0.0)
    if value >= 90:
        return "灵力枯竭"
    if value >= 70:
        return "疲惫不堪"
    if value >= 45:
        return "感到疲倦"
    if value >= 20:
        return "略有疲惫"
    return "精力充沛"


def sync_derived_player_status(character: Dict, *, sync_health: bool = True) -> Dict:
    """Keep time.energy_state and (optionally) status.health aligned with player_state."""
    player_state = character.setdefault("player_state", {})
    if not isinstance(player_state, dict):
        player_state = {}
        character["player_state"] = player_state
    time_info = character.setdefault("time", {})
    if not isinstance(time_info, dict):
        time_info = {}
        character["time"] = time_info
    status = character.setdefault("status", {})
    if not isinstance(status, dict):
        status = {}
        character["status"] = status

    fatigue = safe_float(player_state.get("疲劳"), 0.0)
    time_info["energy_state"] = energy_from_fatigue(fatigue)
    if sync_health:
        injury = safe_float(player_state.get("受伤"), 0.0)
        status["health"] = (
            999999
            if character.get("gm_mode")
            else int(round(clamp(100.0 - injury, 0.0, 100.0)))
        )
    return status


def adjust_player_stat(
    character: Dict,
    key: str,
    delta: float,
    high: float = 100.0,
    low: float = 0.0,
) -> float:
    """Mutate a numeric player_state stat with GM cap handling and derived status sync."""
    state = character.setdefault("player_state", {})
    old = safe_float(state.get(key), 0.0)
    effective_high = 999999.0 if character.get("gm_mode") else max(old, safe_float(high, 100.0))
    new = clamp(old + safe_float(delta, 0.0), safe_float(low, 0.0), effective_high)
    state[key] = int(new) if float(new).is_integer() else round(new, 2)
    if key == "疲劳":
        sync_derived_player_status(character, sync_health=False)
    elif key == "受伤":
        sync_derived_player_status(character, sync_health=True)
    return round(new - old, 2)


def ensure_character_fields(character: Dict) -> Dict:
    """确保角色 JSON 包含所有必要字段（向前兼容 V8-V14）"""
    migrated = migrate_save_schema(character)
    from backend.services.relationship_policy_service import profile_age

    profile = character.setdefault("profile", {})
    if "adult_verified" not in profile:
        age = profile_age(profile)
        profile["adult_verified"] = bool(age is not None and age >= 18)
        migrated = True

    if not character.get("world_id"):
        character["world_id"] = DEFAULT_WORLD_ID
        migrated = True

    if character.get("save_version", 0) < LATEST_SAVE_VERSION:
        character["save_version"] = LATEST_SAVE_VERSION
        migrated = True

    if "status" not in character:
        character["status"] = {
            "is_dead": False,
            "death_cause": None,
            "health": 100,
            "current_scene": "unknown",
        }
        migrated = True
    else:
        character["status"].setdefault("is_dead", False)
        character["status"].setdefault("death_cause", None)
        character["status"].setdefault("health", 100)
        character["status"].setdefault("current_scene", "unknown")

    character.setdefault("unlocked_locations", {})
    character.setdefault("relationships", {})
    character.setdefault("npc_memories", {})
    if "npc_memory_summaries" not in character:
        character["npc_memory_summaries"] = {}
        migrated = True

    for npc_name, items in list(character.get("npc_memories", {}).items()):
        if not isinstance(items, list):
            character["npc_memories"][npc_name] = []
            migrated = True
            continue
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                items[idx] = {
                    "id": f"mem_migrated_{idx}",
                    "summary": str(item),
                    "tags": [],
                    "source": "migrated",
                    "importance": 5,
                    "emotion": "中性",
                    "created_at": datetime.now().isoformat(),
                    "last_used_at": None,
                    "used_count": 0,
                }
                migrated = True
                continue
            if "id" not in item:
                item["id"] = f"mem_migrated_{idx}_{len(str(item))}"
                migrated = True
            if "importance" not in item:
                item["importance"] = 5
                migrated = True
            if "emotion" not in item:
                item["emotion"] = "中性"
                migrated = True
            if "last_used_at" not in item:
                item["last_used_at"] = None
                migrated = True
            if "used_count" not in item:
                item["used_count"] = 0
                migrated = True

    from backend.services.npc_memory_service import upgrade_npc_memory_metadata

    if upgrade_npc_memory_metadata(character):
        migrated = True

    for field, default_factory in (
        ("open_events", list),
        ("spellcard_history", list),
        ("conversation_history", list),
    ):
        if field not in character:
            character[field] = default_factory()
            migrated = True

    character.setdefault("inventory", [])

    for msg in character.get("conversation_history", []):
        if isinstance(msg, dict):
            if "message_id" not in msg:
                msg["message_id"] = f"msg_{datetime.now().timestamp()}_{len(str(msg))}"
                migrated = True
            if "rating" not in msg:
                msg["rating"] = None
                migrated = True
            if "reroll_of" not in msg:
                msg["reroll_of"] = None
                migrated = True
            if not isinstance(msg.get("rewrite_candidates"), list):
                msg["rewrite_candidates"] = []
                migrated = True

    if not isinstance(character.get("model_runtime"), dict):
        character["model_runtime"] = {}
        migrated = True

    if "time" not in character:
        character["time"] = {
            "current_day": 1,
            "current_hour": 8,
            "energy_state": "精力充沛",
            "chapter_time_remaining": 72,
            "chapter_node_name": "下个关键节点",
            "last_rest_day": 1,
            "last_rest_hour": 20,
            "chapter_status": "active",
            "anomaly_state": "active",
        }
        migrated = True
    else:
        character["time"].setdefault("current_day", 1)
        character["time"].setdefault("current_hour", 8)
        character["time"].setdefault("energy_state", "精力充沛")
        for key, default in (
            ("chapter_time_remaining", 72),
            ("chapter_node_name", "结界裂隙扩散"),
            ("chapter_status", "active"),
            ("anomaly_state", "active"),
        ):
            if key not in character["time"]:
                character["time"][key] = default
                migrated = True

    character.setdefault("system_helper_history", [])
    character.setdefault("resources", {"灵石": 0, "药材": [], "道具": []})

    if "player_state" not in character:
        character["player_state"] = {
            "灵力": 50,
            "结界共鸣": 35,
            "弹幕熟练度": 10,
            "调查熟练度": 0,
            "交涉熟练度": 0,
            "生存熟练度": 0,
            "疲劳": 0,
            "受伤": 0,
            "异变污染": 5,
        }
        migrated = True
    else:
        if "弹幕熟练度" not in character["player_state"] and "符卡熟练度" in character["player_state"]:
            character["player_state"]["弹幕熟练度"] = character["player_state"]["符卡熟练度"]
            migrated = True
        defaults = {
            "灵力": 50,
            "结界共鸣": 35,
            "弹幕熟练度": 10,
            "调查熟练度": 0,
            "交涉熟练度": 0,
            "生存熟练度": 0,
            "疲劳": 0,
            "受伤": 0,
            "异变污染": 5,
        }
        for key, value in defaults.items():
            if key not in character["player_state"]:
                character["player_state"][key] = value
                migrated = True
        if character.get("gm_mode"):
            for key in ("调查熟练度", "交涉熟练度", "生存熟练度"):
                if character["player_state"].get(key) != 999999:
                    character["player_state"][key] = 999999
                    migrated = True

    character.setdefault("active_duel", None)
    character.setdefault("duel_preparation", None)
    if not isinstance(character.get("aya_news"), list):
        character["aya_news"] = []
    if not isinstance(character.get("promises_ledger"), list):
        character["promises_ledger"] = []
    if not isinstance(character.get("narrative_preferences"), dict):
        character["narrative_preferences"] = {"style": "balanced", "length": "medium", "npc_initiative": "normal"}
    else:
        character["narrative_preferences"].setdefault("style", "balanced")
        character["narrative_preferences"].setdefault("length", "medium")
        character["narrative_preferences"].setdefault("npc_initiative", "normal")
    if not isinstance(character.get("custom_spellcards"), list):
        character["custom_spellcards"] = []
    if not isinstance(character.get("learned_spellcards"), list):
        character["learned_spellcards"] = []
    if not isinstance(character.get("custom_npcs"), list):
        character["custom_npcs"] = []

    sync_derived_player_status(character, sync_health=False)

    if not isinstance(character.get("skill_experience"), dict):
        character["skill_experience"] = {}
        migrated = True
    for skill_name in ("弹幕熟练度", "调查熟练度", "交涉熟练度", "生存熟练度"):
        if skill_name not in character["skill_experience"]:
            character["skill_experience"][skill_name] = 0
            migrated = True

    character.setdefault("reputation", {})
    character.setdefault("current_goals", [])
    character.setdefault("active_tasks", [])
    character.setdefault("completed_tasks", [])

    if "relationships_history" not in character:
        character["relationships_history"] = []
        migrated = True

    if "relationships_map" not in character:
        if character.get("relationships_history"):
            from backend.services.relationship_service import get_current_relationships

            get_current_relationships(character)
        else:
            character["relationships_map"] = {}
            migrated = True

    if "gm_mode" not in character:
        character["gm_mode"] = False
        migrated = True

    if "world_info_hits" not in character:
        character["world_info_hits"] = {}
        migrated = True

    incident_before = json.dumps(character.get("incident_state"), ensure_ascii=False, sort_keys=True, default=str)
    from backend.services.incident_service import ensure_incident_state

    ensure_incident_state(character)
    incident_after = json.dumps(character.get("incident_state"), ensure_ascii=False, sort_keys=True, default=str)
    if incident_before != incident_after:
        migrated = True

    character["_migrated"] = migrated
    return character
