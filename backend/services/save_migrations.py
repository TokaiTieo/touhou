"""Explicit additive save migrations. Existing fields are never removed."""

import copy
import uuid
from datetime import datetime
from typing import Dict
from backend.version import SAVE_SCHEMA_VERSION


LATEST_SAVE_VERSION = SAVE_SCHEMA_VERSION


def _parse_schema_int(value, default: int = 1) -> int:
    if value is None or isinstance(value, bool):
        return int(default)
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return int(default)


def _ensure_dict(character: Dict, key: str, default: Dict = None) -> Dict:
    val = character.get(key)
    if not isinstance(val, dict):
        val = copy.deepcopy(default) if default is not None else {}
        character[key] = val
    return val


def _ensure_list(character: Dict, key: str) -> list:
    val = character.get(key)
    if not isinstance(val, list):
        val = []
        character[key] = val
    return val


def migrate_save_schema(character: Dict) -> bool:
    from backend.services.storage_paths import require_supported_save
    require_supported_save(character)
    changed = False
    version = _parse_schema_int(character.get("save_version"), 1)

    if version < 5:
        experience = _ensure_dict(character, "skill_experience")
        for name in ("弹幕熟练度", "调查熟练度", "交涉熟练度", "生存熟练度"):
            experience.setdefault(name, 0)
        incident = character.get("incident_state")
        if isinstance(incident, dict):
            incident.setdefault("resolution_path", None)
            incident.setdefault("resolution_path_title", "")
            incident.setdefault("aftermath", "")
        history = _ensure_list(character, "migration_history")
        if not any(item.get("version") == 5 for item in history if isinstance(item, dict)):
            history.append({
                "version": 5,
                "applied_at": datetime.now().isoformat(),
                "summary": "成长经验、异变解决路径与安全运行数据升级"
            })
        character["content_schema_version"] = max(
            2,
            _parse_schema_int(character.get("content_schema_version"), 1)
        )
        character["save_version"] = 5
        changed = True
        version = 5

    if version < 6:
        from backend.services.story_summary_service import default_story_summary

        character.setdefault("story_summary", default_story_summary())
        character.setdefault("inventory_state", {"items": [], "capacity": 30, "currency": 0})
        character.setdefault("reputation_history", [])
        character.setdefault("relationship_progress", {})
        character.setdefault("npc_runtime", {})
        character.setdefault("event_flags", {})
        character.setdefault("usage_stats", {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "estimated_tokens": 0,
            "last_error": None,
        })
        history = _ensure_list(character, "migration_history")
        if not any(item.get("version") == 6 for item in history if isinstance(item, dict)):
            history.append({
                "version": 6,
                "applied_at": datetime.now().isoformat(),
                "summary": "长期剧情摘要、物品声望关系闭环、动态事件与用量诊断升级",
            })
        try:
            content_version = int(character.get("content_schema_version", 1) or 1)
        except (TypeError, ValueError):
            content_version = 1
        character["content_schema_version"] = max(6, content_version)
        character["save_version"] = 6
        changed = True
        version = 6

    if version < 7:
        character.setdefault("world_state", {
            "flags": {}, "locations": {}, "factions": {}, "rumors": [],
        })
        character.setdefault("consequence_log", [])
        character.setdefault("deferred_consequences", [])
        character.setdefault("relationship_boundaries", {})
        character.setdefault("memory_index_meta", {})
        character.setdefault("semantic_memory_index", {})
        character.setdefault("model_runtime", {})
        character.setdefault("spellcard_mastery", {})
        character.setdefault("opponent_adaptation", {})
        character.setdefault("npc_simulation", {"last_simulated_hour": 0, "events": []})
        history = _ensure_list(character, "migration_history")
        if not any(item.get("version") == 7 for item in history if isinstance(item, dict)):
            history.append({
                "version": 7,
                "applied_at": datetime.now().isoformat(),
                "summary": "世界后果链、离屏人物、语义记忆、关系边界与符卡成长升级",
            })
        try:
            content_version = int(character.get("content_schema_version", 1) or 1)
        except (TypeError, ValueError):
            content_version = 1
        character["content_schema_version"] = max(7, content_version)
        character["save_version"] = 7
        changed = True
        version = 7

    if version < 8:
        incident = character.get("incident_state") or {}
        incident_history = character.setdefault("incident_history", [])
        if isinstance(incident, dict) and incident.get("status") == "resolved" and not incident_history:
            incident_history.append({
                "id": incident.get("id"),
                "title": incident.get("title", "旧存档异变"),
                "cycle": 1,
                "sequence_index": incident.get("sequence_index", 0),
                "path": incident.get("resolution_path"),
                "path_title": incident.get("resolution_path_title", "旧存档迁移"),
                "summary": incident.get("resolution_summary", ""),
                "aftermath": incident.get("aftermath", ""),
                "resolved_at": incident.get("resolved_at"),
                "migrated": True,
            })
        character.setdefault("campaign_state", {
            "version": 1,
            "cycle": 1,
            "status": "roaming" if incident.get("status") == "resolved" else "active",
            "completed_incident_ids": [item.get("id") for item in incident_history if item.get("id")],
            "epilogues": [],
            "started_at": character.get("created_at"),
        })
        character.setdefault("npc_agency", {"version": 1, "npcs": {}, "social_graph": {}, "rumor_receipts": {}})
        character.setdefault("memory_maintenance", {
            "version": 1, "runs": 0, "last_run_at": None, "last_report": {}, "last_history_count": 0,
        })
        character.setdefault("turn_diagnostics_history", [])
        character.setdefault("onboarding", {
            "version": 1, "enabled": False, "dismissed": True, "completed_steps": [], "current_step": None,
        })
        history = _ensure_list(character, "migration_history")
        if not any(item.get("version") == 8 for item in history if isinstance(item, dict)):
            history.append({
                "version": 8,
                "applied_at": datetime.now().isoformat(),
                "summary": "运行诊断、异变周期、人物主动性、记忆维护与可选引导升级",
            })
        try:
            content_version = int(character.get("content_schema_version", 1) or 1)
        except (TypeError, ValueError):
            content_version = 1
        character["content_schema_version"] = max(8, content_version)
        character["save_version"] = 8
        changed = True
        version = 8

    if version < 9:
        character["save_version"] = 9
        _ensure_list(character, "migration_history").append({
            "version": 9, "applied_at": datetime.now().isoformat(),
            "summary": "记忆档案、操作回执、人物计划与历史消息定位升级",
        })
        changed = True

    if version < 10:
        character["save_version"] = 10
        _ensure_list(character, "migration_history").append({
            "version": 10, "applied_at": datetime.now().isoformat(),
            "summary": "帕秋莉身份合并，旧记忆与关系冲突快照保留",
        })
        changed = True

    if version < 11:
        from backend.services.character_view_service import command_result
        for receipt in character.get("command_receipts", []):
            if isinstance(receipt, dict) and isinstance(receipt.get("result"), dict):
                receipt["result"] = command_result(receipt["result"])
        character["save_version"] = 11
        _ensure_list(character, "migration_history").append({
            "version": 11, "applied_at": datetime.now().isoformat(),
            "summary": "完整剧情分块归档、跨人物记忆排序与统一身份映射升级",
        })
        changed = True

    from backend.services.npc_identity_service import migrate_npc_identities
    changed = migrate_npc_identities(character) or changed

    if version < 12:
        from backend.services.npc_memory_service import upgrade_npc_memory_metadata
        upgrade_npc_memory_metadata(character)
        character.setdefault("npc_memory_corrections", {})
        if character.get("story_summary"):
            character.setdefault("attribution_legacy_story_summary", copy.deepcopy(character["story_summary"]))
            if isinstance(character["story_summary"], dict):
                character["story_summary"]["version"] = 1
        character["save_version"] = 12
        _ensure_list(character, "migration_history").append({
            "version": 12, "applied_at": datetime.now().isoformat(),
            "summary": "人物归属、记忆来源标记及纠错回档保护；保留全部旧原文",
        })
        changed = True

    if version < 13:
        from backend.services.life_simulation_service import ensure_life_state, register_event, upgrade_legacy_discoveries
        from backend.services.relationship_dynamics_service import relationship_dimensions
        from backend.services.npc_memory_service import upgrade_npc_memory_metadata
        upgrade_npc_memory_metadata(character)
        if character.get("story_summary"):
            character.setdefault("attribution_legacy_story_summary", copy.deepcopy(character["story_summary"]))
        ensure_life_state(character)
        rel_progress = _ensure_dict(character, "relationship_progress")
        rel_map = _ensure_dict(character, "relationships_map")
        names = set(rel_progress) | set(rel_map)
        for name in names:
            progress = rel_progress.get(name) if isinstance(rel_progress.get(name), dict) else {}
            dimensions = relationship_dimensions(character, name)
            label = str(progress.get("stage", "")) + str(rel_map.get(name, ""))
            if any(word in label for word in ("恋人", "伴侣", "热恋", "深爱")):
                dimensions["status"] = "legacy_confirmed"
        for event in _ensure_list(character, "open_events"):
            if isinstance(event, dict):
                register_event(character, event)
        upgrade_legacy_discoveries(character)
        _ensure_list(character, "relationship_proposals")
        character["save_version"] = 13
        _ensure_list(character, "migration_history").append({
            "version": 13, "applied_at": datetime.now().isoformat(),
            "summary": "日常生活、人物实际计划、多维关系与主动邀约、事件状态和归属日记；保留旧关系原值",
        })
        changed = True

    if version < 14:
        from backend.services.agent_contracts import default_agent_state
        from backend.services.npc_memory_service import upgrade_npc_memory_metadata
        upgrade_npc_memory_metadata(character)
        if character.get("story_summary"):
            character.setdefault("attribution_legacy_story_summary", copy.deepcopy(character["story_summary"]))
        character.setdefault("agent_state", default_agent_state())
        character["save_version"] = 14
        _ensure_list(character, "migration_history").append({
            "version": 14, "applied_at": datetime.now().isoformat(),
            "summary": "可选 NPC 独立协作、权限版本与待处理互动；默认保持原模式，保留旧存档全部内容",
        })
        changed = True

    # Early V6 development saves may carry the version flag while missing a
    # newly introduced optional field. Keep this repair additive and idempotent.
    from backend.services.story_summary_service import default_story_director, default_story_summary
    v6_defaults = {
        "agent_state": {"version": 1, "mode": "legacy", "permission_version": 1, "events": [], "consumed_events": [], "last_turn": {}},
        "life_state": {"version": 1, "activities": [], "appointments": [], "events": {}, "diaries": {},
                       "shared_experiences": [], "known_preferences": {}, "npc_resources": {}},
        "relationship_dimensions": {},
        "relationship_proposals": [],
        "conversation_archive": {"version": 1, "chunks": []},
        "npc_memory_archive": {},
        "npc_memory_layers": {},
        "npc_memory_legacy_summaries": {},
        "command_receipts": [],
        "state_revision": 0,
        "story_summary": default_story_summary(),
        "story_director": default_story_director(),
        "inventory_state": {"items": [], "capacity": 30, "currency": 0},
        "reputation_history": [],
        "relationship_progress": {},
        "npc_runtime": {},
        "event_flags": {},
        "usage_stats": {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "estimated_tokens": 0,
            "last_error": None,
            "estimated_cost": None,
            "cost_currency": None,
        },
        "world_state": {"flags": {}, "locations": {}, "factions": {}, "rumors": []},
        "consequence_log": [],
        "deferred_consequences": [],
        "relationship_boundaries": {},
        "memory_index_meta": {},
        "semantic_memory_index": {},
        "model_runtime": {},
        "spellcard_mastery": {},
        "spellcard_loadout": [],
        "progression_milestones": {},
        "opponent_adaptation": {},
        "npc_simulation": {"last_simulated_hour": 0, "events": []},
        "relationship_turn_receipts": [],
        "resolved_turn_ids": [],
        "incident_history": [],
        "campaign_state": {
            "version": 1, "cycle": 1, "status": "active",
            "completed_incident_ids": [], "epilogues": [], "started_at": None,
        },
        "npc_agency": {"version": 1, "npcs": {}, "social_graph": {}, "rumor_receipts": {}},
        "memory_maintenance": {
            "version": 1, "runs": 0, "last_run_at": None, "last_report": {}, "last_history_count": 0,
        },
        "turn_diagnostics_history": [],
        "onboarding": {
            "version": 1, "enabled": False, "dismissed": True,
            "completed_steps": [], "current_step": None,
        },
    }
    for key, default in v6_defaults.items():
        if key not in character:
            character[key] = copy.deepcopy(default)
            changed = True

    def repair_mapping(key: str, defaults: Dict) -> Dict:
        nonlocal changed
        value = character.get(key)
        if not isinstance(value, dict):
            value = {}
            character[key] = value
            changed = True
        for field, default in defaults.items():
            if field not in value:
                value[field] = copy.deepcopy(default)
                changed = True
        return value

    inventory = repair_mapping(
        "inventory_state", {"items": [], "capacity": 30, "currency": 0, "equipped": [], "history": []}
    )
    if not isinstance(inventory.get("items"), list):
        inventory["items"] = []
        changed = True
    if not isinstance(inventory.get("equipped"), list):
        inventory["equipped"] = []
        changed = True
    repair_mapping(
        "campaign_state",
        {"version": 1, "cycle": 1, "status": "active", "completed_incident_ids": [], "epilogues": [], "started_at": None},
    )
    repair_mapping("npc_agency", {"version": 1, "npcs": {}, "social_graph": {}, "rumor_receipts": {}})
    repair_mapping(
        "memory_maintenance",
        {"version": 1, "runs": 0, "last_run_at": None, "last_report": {}, "last_history_count": 0},
    )
    repair_mapping(
        "onboarding",
        {"version": 1, "enabled": False, "dismissed": True, "completed_steps": [], "current_step": None},
    )
    for key in ("incident_history", "turn_diagnostics_history"):
        if not isinstance(character.get(key), list):
            character[key] = []
            changed = True
    seen = set()
    for message in character.get("conversation_history", []):
        if not isinstance(message, dict):
            continue
        identity = message.get("message_id")
        if not isinstance(identity, str) or not identity or identity in seen:
            identity = "msg_" + uuid.uuid4().hex
            message["message_id"] = identity
            changed = True
        seen.add(identity)
    return changed
