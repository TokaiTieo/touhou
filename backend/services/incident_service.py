"""Deterministic Touhou incident lifecycle with escalation, banquet, and legacy-save compatibility."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


INCIDENT_VERSION = 2
STAT_SOFT_CAP = 160.0
MAIN_INCIDENT_ID = "main_touhou_rift_01"
INVESTIGATION_WORDS = ("调查", "搜索", "观察", "线索", "结界", "裂隙", "追踪", "询问", "分析")
NEXT_INCIDENT_WORDS = ("新异变", "新的异变", "传闻", "下一次异变", "继续调查")
BANQUET_WORDS = ("庆功宴", "神社宴会", "开宴", "庆祝异变解决")
RESOLUTION_KEYWORDS = {
    "negotiation": ("交涉", "说服", "谈判", "和解", "请求", "合作"),
    "spellcard": ("符卡", "弹幕", "决斗", "战斗", "击败", "退治"),
    "ritual": ("仪式", "结界", "封印", "祈祷", "净化", "修复"),
    "investigation": ("调查", "推理", "分析", "线索", "真相", "追踪"),
}

FALLBACK_INCIDENTS = [{
    "id": "touhou_rift", "title": "结界裂隙异变", "completion_task_id": MAIN_INCIDENT_ID,
    "task_name": "稳定博丽大结界的裂隙", "task_description": "自由调查结界裂隙。",
    "rumor": "博丽神社附近出现了结界波纹。", "base_hours": 72,
    "rewards": {"灵力": 10, "结界共鸣": 10, "弹幕熟练度": 5, "异变污染": -15}
}]


def load_incident_definitions(path: Optional[Path] = None) -> list:
    candidates = []
    if path is not None:
        candidates.append(Path(path))
    else:
        try:
            from backend.config import BASE_DIR, DEFAULT_WORLD_ID, WORLDS_DIR
            candidates.append(WORLDS_DIR / DEFAULT_WORLD_ID / "incidents.json")
            bundled = BASE_DIR / "worlds" / DEFAULT_WORLD_ID / "incidents.json"
            if bundled not in candidates:
                candidates.append(bundled)
        except ImportError:
            candidates.append(Path(__file__).resolve().parents[2] / "worlds" / "world_touhou" / "incidents.json")
    for candidate in candidates:
        try:
            with open(candidate, encoding="utf-8-sig") as handle:
                incidents = json.load(handle).get("incidents", [])
            if incidents:
                return incidents
        except (OSError, json.JSONDecodeError, AttributeError, TypeError):
            continue
    return FALLBACK_INCIDENTS


def _definition(incident_id: str, definitions=None) -> Dict:
    definitions = definitions or load_incident_definitions()
    return next((item for item in definitions if item.get("id") == incident_id), definitions[0])


def _next_definition(sequence_index: int, definitions=None) -> Optional[Dict]:
    definitions = definitions or load_incident_definitions()
    nxt = int(sequence_index or 0) + 1
    if 0 <= nxt < len(definitions):
        return definitions[nxt]
    return None


from backend.utils.numbers import clamp as _clamp, safe_float as _number


def _base_hours(definition: Dict) -> float:
    return max(24.0, _number(definition.get("base_hours"), 72.0))


def _completed_ids(tasks_data: Optional[Dict]) -> set:
    return {
        str(task.get("id") or task.get("task_id"))
        for task in (tasks_data or {}).get("completed_tasks", [])
        if isinstance(task, dict) and (task.get("id") or task.get("task_id"))
    }


def _sync_legacy_time(character: Dict, incident: Dict) -> None:
    time_info = character.setdefault("time", {})
    if incident["status"] == "resolved":
        time_info["chapter_status"] = "resolved"
        time_info["anomaly_state"] = "waiting"
        time_info["chapter_node_name"] = "等待新的异变传闻"
        time_info["chapter_time_remaining"] = max(0, _number(time_info.get("chapter_time_remaining"), 0))
    else:
        time_info.setdefault("chapter_status", "active")
        time_info.setdefault("anomaly_state", "active")


def _build_banquet_info(incident: Dict, definitions=None) -> Dict[str, Any]:
    definitions = definitions or load_incident_definitions()
    current_def = _definition(incident.get("id"), definitions)
    nxt = _next_definition(incident.get("sequence_index", 0), definitions)
    guests = list(current_def.get("related_npcs", []) or [])
    for default_guest in ("博丽灵梦", "雾雨魔理沙"):
        if default_guest not in guests:
            guests.append(default_guest)
    return {
        "available": True,
        "held": False,
        "scene": "博丽神社",
        "guests": guests[:6],
        "next_incident_id": nxt.get("id") if nxt else None,
        "next_incident_title": nxt.get("title") if nxt else None,
        "next_incident_rumor": nxt.get("rumor", "") if nxt else "",
    }


def build_chronicle_summary(character: Dict) -> Dict[str, Any]:
    """Build a Touhou Finale Chronicle summary upon clearing the final chapter."""
    time_info = character.get("time") or {}
    campaign = character.get("campaign_state") or {}
    cycle = max(1, int(_number(campaign.get("cycle"), 1)))
    total_days = max(1, int(_number(time_info.get("current_day"), 1)))
    history = [
        item for item in (character.get("incident_history") or [])
        if isinstance(item, dict) and int(_number(item.get("cycle"), 1)) == cycle
    ]
    current = character.get("incident_state") if isinstance(character.get("incident_state"), dict) else {}
    if current.get("status") == "resolved" and current.get("id") and not any(item.get("id") == current.get("id") for item in history):
        history.append({
            "id": current.get("id"),
            "title": current.get("title", "终章异变"),
            "path_title": current.get("resolution_path_title") or "自由解决",
            "summary": current.get("resolution_summary", ""),
        })

    progress = character.get("relationship_progress") or {}
    top_bonds = sorted(
        (
            {
                "name": name,
                "stage": str(info.get("stage") or "相识"),
                "score": round(_number(info.get("score"), 0), 1),
            }
            for name, info in progress.items()
            if isinstance(info, dict)
        ),
        key=lambda item: item["score"],
        reverse=True,
    )[:3]

    mastery = character.get("spellcard_mastery") or {}
    top_spellcards = sorted(
        (
            {
                "name": name,
                "level": int(_number(info.get("level"), 1)),
                "tier": str(info.get("tier") or "初学"),
                "wins": int(_number(info.get("wins"), 0)),
            }
            for name, info in mastery.items()
            if isinstance(info, dict)
        ),
        key=lambda item: (item["level"], item["wins"]),
        reverse=True,
    )[:3]

    chapter_lines = [
        f"{item.get('title', '异变')}（{item.get('path_title') or '自由解决'}）"
        for item in history
    ]
    bond_text = "、".join(f"{b['name']}（{b['stage']}）" for b in top_bonds) if top_bonds else "幻想乡的诸多住民"
    card_text = "、".join(f"「{c['name']}」Lv.{c['level']}" for c in top_spellcards) if top_spellcards else "无名幻想符"
    summary = (
        f"第 {cycle} 周目·全 {len(load_incident_definitions())} 章异变悉数平息！历时 {total_days} 日，"
        f"你与{bond_text}结下深厚羁绊，以{card_text}在幻想乡留下了属于自己的传说。"
        "你既可以开启「二周目·异变再临（NG+）」携带成长与羁绊迎接新轮回，也可以留在和平日常模式继续漫游幻想乡。"
    )
    return {
        "cycle": cycle,
        "total_days": total_days,
        "resolved_count": len(history),
        "chapters": chapter_lines,
        "top_bonds": top_bonds,
        "top_spellcards": top_spellcards,
        "summary": summary,
    }


def _build_incident_clues_view(definition: Dict, discovered_ids) -> list:
    discovered = {str(item) for item in (discovered_ids or []) if item}
    views = []
    for clue in definition.get("clues") or []:
        if not isinstance(clue, dict) or not clue.get("id"):
            continue
        cid = str(clue["id"])
        views.append({
            "id": cid,
            "title": str(clue.get("title") or cid),
            "scene": str(clue.get("scene") or ""),
            "npc": str(clue.get("npc") or ""),
            "summary": str(clue.get("summary") or ""),
            "press_milestone": str(clue.get("press_milestone") or ""),
            "discovered": cid in discovered,
        })
    return views


def _sync_incident_clues_view(incident: Dict, definition: Dict) -> None:
    raw_discovered = incident.get("discovered_clues")
    if not isinstance(raw_discovered, list):
        raw_discovered = []
    valid_ids = {
        str(clue["id"])
        for clue in (definition.get("clues") or [])
        if isinstance(clue, dict) and clue.get("id")
    }
    deduped = []
    for item in raw_discovered:
        cid = str(item or "").strip()
        if cid and cid not in deduped and (not valid_ids or cid in valid_ids):
            deduped.append(cid)
    incident["discovered_clues"] = deduped
    clues_view = _build_incident_clues_view(definition, deduped)
    incident["clues"] = clues_view
    incident["clues_discovered_count"] = sum(1 for item in clues_view if item["discovered"])
    incident["clues_total"] = len(clues_view)
    beat = definition.get("escalation_beat")
    if isinstance(beat, dict):
        incident["escalation_beat"] = {
            "threshold": _number(beat.get("threshold"), 80.0),
            "weather": str(beat.get("weather") or ""),
            "sender": str(beat.get("sender") or ""),
            "letter_title": str(beat.get("letter_title") or ""),
        }


def discover_incident_clue(
    character: Dict,
    incident: Dict,
    clue_id: str,
    *,
    source: str = "free_play",
) -> Optional[Dict[str, Any]]:
    """Idempotently unlock one structured incident clue and raise progress floors."""
    if not isinstance(incident, dict) or not clue_id:
        return None
    definition = _definition(incident.get("id"))
    clue = next(
        (
            item
            for item in (definition.get("clues") or [])
            if isinstance(item, dict) and str(item.get("id")) == str(clue_id)
        ),
        None,
    )
    if not clue:
        return None
    discovered = incident.setdefault("discovered_clues", [])
    if not isinstance(discovered, list):
        discovered = []
        incident["discovered_clues"] = discovered
    cid = str(clue["id"])
    if cid in discovered:
        _sync_incident_clues_view(incident, definition)
        return None
    discovered.append(cid)
    _sync_incident_clues_view(incident, definition)
    return {
        "id": cid,
        "title": str(clue.get("title") or cid),
        "scene": str(clue.get("scene") or ""),
        "npc": str(clue.get("npc") or ""),
        "summary": str(clue.get("summary") or ""),
        "press_milestone": str(clue.get("press_milestone") or ""),
        "discovered": True,
        "source": source,
    }


def sync_incident_clues_from_press(
    character: Dict,
    incident: Dict,
    press_page: Optional[Dict] = None,
) -> list:
    """Share structured clue progress with 《明日勘误》 without duplicating state."""
    if not isinstance(incident, dict) or incident.get("status") != "active":
        return []
    if isinstance(press_page, dict):
        page_key = str(press_page.get("key") or "").strip()
        if page_key and page_key != str(incident.get("id") or ""):
            return []
    definition = _definition(incident.get("id"))
    milestones = set()
    if press_page is None:
        milestones.update({"inspect", "interview", "prove"})
    elif isinstance(press_page, dict):
        if press_page.get("inspected"):
            milestones.add("inspect")
        if press_page.get("interview"):
            milestones.add("interview")
        if press_page.get("proved"):
            milestones.add("prove")
    unlocked = []
    for clue in definition.get("clues") or []:
        if not isinstance(clue, dict):
            continue
        if str(clue.get("press_milestone") or "") in milestones:
            item = discover_incident_clue(character, incident, str(clue.get("id") or ""), source="press")
            if item:
                unlocked.append(item)
    return unlocked


def _fire_escalation_beat_if_due(
    character: Dict,
    incident: Dict,
    definition: Dict,
    threat: float,
    result: Optional[Dict] = None,
) -> Optional[Dict[str, Any]]:
    """Idempotently fire the 80% countdown escalation beat at most once per incident cycle."""
    if not isinstance(incident, dict) or incident.get("status") != "active" or incident.get("peace_mode"):
        return None
    beat = definition.get("escalation_beat")
    if not isinstance(beat, dict):
        return None
    threshold = _number(beat.get("threshold"), 80.0)
    if threat < threshold:
        return None
    cycle = max(1, int(_number((character.get("campaign_state") or {}).get("cycle"), 1)))
    receipt_key = f"escalation:{cycle}:{incident.get('id')}"
    receipts = character.setdefault("incident_escalation_receipts", [])
    if not isinstance(receipts, list):
        receipts = []
        character["incident_escalation_receipts"] = receipts
    if incident.get("escalation_beat_fired") or receipt_key in receipts:
        incident["escalation_beat_fired"] = True
        return None

    weather = str(beat.get("weather") or "").strip()
    atmosphere = str(beat.get("atmosphere") or "").strip()
    sender = str(beat.get("sender") or "").strip()
    letter_title = str(beat.get("letter_title") or f"{incident.get('title', '异变')}紧急来信").strip()
    letter_body = str(beat.get("letter_body") or "").strip()
    time_info = character.get("time") or {}
    dispatch = {
        "id": receipt_key,
        "incident_id": incident.get("id"),
        "cycle": cycle,
        "threshold": threshold,
        "weather": weather,
        "atmosphere": atmosphere,
        "sender": sender,
        "title": letter_title,
        "body": letter_body,
        "day": int(_number(time_info.get("current_day"), 1)),
        "hour": round(_number(time_info.get("current_hour"), 8), 2),
        "dispatched_at": datetime.now().isoformat(),
    }
    incident["escalation_beat_fired"] = True
    incident["escalation_weather"] = weather
    incident["escalation_dispatch"] = dispatch
    if atmosphere:
        incident["escalation_note"] = atmosphere
    receipts.append(receipt_key)
    if len(receipts) > 60:
        character["incident_escalation_receipts"] = receipts[-60:]

    from backend.services.npc_memory_service import record_open_event

    letter_scene = (incident.get("related_locations") or ["博丽神社"])[0]
    record_open_event(
        character,
        {
            "id": receipt_key,
            "type": "来信与邀约",
            "title": letter_title,
            "npc_name": sender,
            "scene": letter_scene,
            "description": f"{atmosphere} {letter_body}".strip(),
            "hooks": [],
            "source": "incident_escalation_beat",
        },
        letter_scene,
    )

    if result is not None:
        esc = result.setdefault("incident_escalation", {
            "level": max(1, int(_number(incident.get("escalation_level"), 1))),
            "note": incident.get("escalation_note") or atmosphere,
        })
        esc["beat"] = dict(dispatch)
        result["incident_escalation_beat"] = dict(dispatch)
    return dispatch


def format_incident_context_for_ai(character: Dict) -> str:
    """Concise dynamic-only summary of structured incident clues and active 80% escalation beat."""
    incident = character.get("incident_state")
    if not isinstance(incident, dict) or incident.get("status") != "active":
        return ""
    definition = _definition(incident.get("id"))
    clues_view = _build_incident_clues_view(definition, incident.get("discovered_clues"))
    parts = []
    if clues_view:
        found = [c for c in clues_view if c["discovered"]]
        remaining = [c for c in clues_view if not c["discovered"]]
        if found:
            found_text = "、".join(c["title"] for c in found[:3])
            parts.append(f"异变线索进度 {len(found)}/{len(clues_view)}（已掌握：{found_text}）")
        else:
            parts.append(f"异变线索进度 0/{len(clues_view)}")
        if remaining:
            nxt = remaining[0]
            parts.append(f"可追查方向：{nxt['scene']}·{nxt['npc']}（{nxt['title']}）")
    dispatch = incident.get("escalation_dispatch")
    if incident.get("escalation_beat_fired") and isinstance(dispatch, dict):
        parts.append(
            f"危急天象「{dispatch.get('weather') or '异象'}」：{dispatch.get('atmosphere', '')}"
            f"；已收到{dispatch.get('sender', '相关人物')}紧急来信《{dispatch.get('title', '')}》"
        )
    return "；".join(parts)


def ensure_incident_state(character: Dict, tasks_data: Optional[Dict] = None) -> Dict[str, Any]:
    """Add the incident model without deleting or renaming any legacy fields."""
    time_info = character.setdefault("time", {})
    completed = _completed_ids(tasks_data)
    definitions = load_incident_definitions()
    legacy_resolved = (
        MAIN_INCIDENT_ID in completed
        or time_info.get("chapter_status") == "resolved"
        or time_info.get("anomaly_state") == "waiting"
    )
    existing = character.get("incident_state")
    if not isinstance(existing, dict):
        base_hours = _base_hours(definitions[0])
        remaining = _clamp(_number(time_info.get("chapter_time_remaining"), base_hours), 0, base_hours)
        existing = {
            "version": INCIDENT_VERSION,
            "id": definitions[0]["id"],
            "title": definitions[0]["title"],
            "sequence_index": 0,
            "completion_task_id": definitions[0].get("completion_task_id", MAIN_INCIDENT_ID),
            "status": "resolved" if legacy_resolved else "active",
            "stage": "aftermath" if legacy_resolved else "discovery",
            "investigation_progress": 100 if legacy_resolved else 0,
            "threat_progress": 100 if legacy_resolved else round((base_hours - remaining) / base_hours * 100, 1),
            "base_hours": base_hours,
            "escalation_level": 0,
            "escalation_note": "",
            "route_weights": {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0},
            "clue_ids": sorted(completed - {MAIN_INCIDENT_ID}),
            "started_at": character.get("created_at") or datetime.now().isoformat(),
            "resolved_at": time_info.get("resolved_at") if legacy_resolved else None,
            # Old resolved saves must not receive or duplicate a new reward during migration.
            "rewards_claimed": bool(legacy_resolved),
            "resolution_summary": "旧存档已完成的异变" if legacy_resolved else "",
            "resolution_path": "legacy" if legacy_resolved else None,
            "resolution_path_title": "旧存档迁移" if legacy_resolved else "",
            "aftermath": "",
            "_migration_pending": True,
        }
        character["incident_state"] = existing

    current_definition = _definition(existing.get("id"), definitions)
    matching_index = next(
        (idx for idx, item in enumerate(definitions) if item.get("id") == existing.get("id")),
        None,
    )
    if matching_index is not None:
        existing["sequence_index"] = matching_index
    defaults = {
        "version": INCIDENT_VERSION,
        "id": definitions[0]["id"],
        "title": definitions[0]["title"],
        "sequence_index": 0,
        "completion_task_id": definitions[0].get("completion_task_id", MAIN_INCIDENT_ID),
        "status": "active",
        "stage": "discovery",
        "investigation_progress": 0,
        "threat_progress": 0,
        "base_hours": _base_hours(current_definition),
        "escalation_level": 0,
        "escalation_note": "",
        "route_weights": {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0},
        "clue_ids": [],
        "discovered_clues": [],
        "escalation_beat_fired": False,
        "escalation_dispatch": None,
        "escalation_weather": "",
        "started_at": character.get("created_at") or datetime.now().isoformat(),
        "resolved_at": None,
        "rewards_claimed": False,
        "resolution_summary": "",
        "resolution_path": None,
        "resolution_path_title": "",
        "aftermath": "",
    }
    for key, value in defaults.items():
        existing.setdefault(key, value)
    if not isinstance(existing.get("route_weights"), dict):
        existing["route_weights"] = {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0}
    existing["version"] = INCIDENT_VERSION
    existing["title"] = current_definition.get("title", existing.get("title"))
    if existing.get("hard_mode"):
        existing["base_hours"] = max(24.0, round(_base_hours(current_definition) * 0.85, 1))
    else:
        existing["base_hours"] = _base_hours(current_definition)
    existing.setdefault("completion_task_id", current_definition.get("completion_task_id", MAIN_INCIDENT_ID))
    existing["related_locations"] = list(current_definition.get("related_locations", []) or [])
    existing["related_npcs"] = list(current_definition.get("related_npcs", []) or [])
    existing["available_incidents"] = [item.get("id") for item in definitions]
    existing["total_incidents"] = len(definitions)
    nxt = _next_definition(existing.get("sequence_index", 0), definitions)
    existing["has_next_incident"] = nxt is not None
    existing["next_incident_title"] = nxt.get("title") if nxt else None
    existing["next_incident_rumor"] = nxt.get("rumor", "") if nxt else ""
    is_final = int(existing.get("sequence_index", 0)) >= max(0, len(definitions) - 1)
    existing["final_chapter"] = is_final
    existing.setdefault("peace_mode", bool((character.get("campaign_state") or {}).get("peace_mode", False)))
    if existing.get("status") == "resolved":
        if not isinstance(existing.get("banquet"), dict):
            existing["banquet"] = _build_banquet_info(existing, definitions)
        if is_final and not isinstance(existing.get("chronicle"), dict):
            existing["chronicle"] = build_chronicle_summary(character)
    if not isinstance(existing.get("clue_ids"), list):
        existing["clue_ids"] = []
    _sync_incident_clues_view(existing, current_definition)
    _sync_legacy_time(character, existing)
    return existing


def _apply_resolution_reward(character: Dict, incident: Dict) -> Dict[str, float]:
    if incident.get("rewards_claimed"):
        return {}
    player_state = character.setdefault("player_state", {})
    rewards = _definition(incident.get("id")).get("rewards", {})
    delta = {}
    is_gm = bool(character.get("gm_mode"))
    for key, amount in rewards.items():
        old = _number(player_state.get(key), 0)
        if key in ("灵力", "结界共鸣"):
            high = 999999.0 if is_gm else max(old, STAT_SOFT_CAP)
        elif key == "弹幕熟练度":
            high = 999999.0
        else:
            high = 100.0
        new = max(0.0, min(high, old + amount))
        if new != old:
            player_state[key] = int(new) if float(new).is_integer() else round(new, 2)
            delta[key] = round(new - old, 2)
    reputation = character.setdefault("reputation", {})
    reputation["博丽神社"] = _number(reputation.get("博丽神社"), 0) + 5
    incident["rewards_claimed"] = True
    return delta


def _resolve_final_ending(character: Dict, incident: Dict) -> Optional[str]:
    if not incident.get("final_chapter") or incident.get("status") != "resolved":
        return None
    try:
        from backend.services.codex_service import resolve_final_ending_id
        ending_id = resolve_final_ending_id(character, incident)
    except Exception as exc:
        from backend.utils.runtime_diagnostics import record_suppressed_error
        record_suppressed_error("incident_service.codex_final_ending", exc)
        return None
    prev_ending = incident.get("ending_id")
    incident["ending_id"] = ending_id
    unlocked_endings = character.setdefault("unlocked_endings", [])
    if isinstance(unlocked_endings, list):
        if prev_ending and prev_ending != ending_id and prev_ending in unlocked_endings:
            unlocked_endings.remove(prev_ending)
        if ending_id not in unlocked_endings:
            unlocked_endings.append(ending_id)
    return ending_id


def sync_investigation_stage(incident: Dict) -> None:
    """NPC schedules use this stage immediately, including before the next trip."""
    if incident.get("status") == "active":
        progress = _number(incident.get("investigation_progress"))
        incident["stage"] = "confrontation" if progress >= 70 else "investigation" if progress >= 20 else "discovery"


def sync_incident_from_tasks(
    character: Dict,
    tasks_data: Dict,
    result: Optional[Dict] = None,
    *,
    action_text: Optional[str] = None,
    resolution_path: Optional[str] = None,
) -> Dict[str, Any]:
    incident = ensure_incident_state(character, tasks_data)
    completed = _completed_ids(tasks_data)
    completion_task_id = incident.get("completion_task_id", MAIN_INCIDENT_ID)
    migration_pending = bool(incident.pop("_migration_pending", False))
    clue_ids = sorted(completed - {completion_task_id} - set(incident.get("task_baseline_ids", [])))
    incident["clue_ids"] = sorted(set(incident.get("clue_ids", [])) | set(clue_ids))
    incident["investigation_progress"] = max(
        _clamp(_number(incident.get("investigation_progress"), 0.0)),
        min(95, len(incident["clue_ids"]) * 20),
    )
    sync_investigation_stage(incident)
    reward_delta = {}
    if completion_task_id in completed and incident.get("status") != "resolved":
        definitions = load_incident_definitions()
        is_final = int(incident.get("sequence_index", 0)) >= max(0, len(definitions) - 1)
        incident.update({
            "status": "resolved",
            "stage": "aftermath",
            "investigation_progress": 100,
            "threat_progress": 100,
            "escalation_weather": "",
            "resolved_at": datetime.now().isoformat(),
            "resolution_summary": _definition(incident.get("id")).get(
                "resolution_summary",
                f"{incident.get('title', '异变')}已经解决，幻想乡进入余波阶段。",
            ),
            "banquet": _build_banquet_info(incident),
            "final_chapter": is_final,
        })
        if migration_pending:
            incident["rewards_claimed"] = True
        else:
            reward_delta = _apply_resolution_reward(character, incident)
        if action_text is not None or resolution_path is not None:
            apply_resolution_path(character, result if result is not None else {}, action_text or "", path=resolution_path)
        if is_final:
            incident["chronicle"] = build_chronicle_summary(character)
            is_hard = bool(incident.get("hard_mode") or (character.get("campaign_state") or {}).get("hard_mode"))
            if is_hard:
                titles = character.setdefault("titles", [])
                if isinstance(titles, list) and "异变征服者·极" not in titles:
                    titles.append("异变征服者·极")
                incident["hard_mode_title"] = "异变征服者·极"
            _resolve_final_ending(character, incident)
    _sync_legacy_time(character, incident)
    if result is not None:
        result["incident_state"] = dict(incident)
        if reward_delta:
            state_delta = result.setdefault("player_state_delta", {})
            for key, value in reward_delta.items():
                state_delta[key] = round(_number(state_delta.get(key), 0) + value, 2)
            result["incident_resolution"] = {
                **(result.get("incident_resolution") or {}),
                "status": "resolved",
                "title": incident.get("title", ""),
                "summary": incident["resolution_summary"],
                "rewards": reward_delta,
                "reputation": {"博丽神社": 5},
                "banquet": incident.get("banquet"),
                "final_chapter": bool(incident.get("final_chapter")),
                "chronicle": incident.get("chronicle"),
                **({"ending_id": incident["ending_id"]} if incident.get("ending_id") else {}),
            }
    return incident


def apply_resolution_path(character: Dict, result: Dict, action_text: str, *, path: Optional[str] = None) -> Optional[Dict]:
    """Record how an incident was solved using final action + accumulated incident route weights."""
    incident = character.get("incident_state")
    if not isinstance(incident, dict) or incident.get("status") != "resolved":
        return None
    if incident.get("resolution_path") not in (None, ""):
        return None
    text = str(action_text or "")
    explicit_path = next(
        (name for name, words in RESOLUTION_KEYWORDS.items() if any(word in text for word in words)),
        None,
    )
    weights = dict(incident.get("route_weights") or {})
    if path in RESOLUTION_KEYWORDS:
        # A trusted server rule can select a route without fabricating player dialogue.
        path_id = path
    elif explicit_path:
        path_id = explicit_path
    else:
        best_route, best_weight = max(
            ((name, _number(weights.get(name), 0)) for name in RESOLUTION_KEYWORDS),
            key=lambda item: item[1],
            default=("freeform", 0),
        )
        path_id = best_route if best_weight > 0 else "freeform"

    definition = _definition(incident.get("id"))
    paths = definition.get("resolution_paths", {})
    selected = paths.get(path_id) or paths.get("freeform") or {
        "title": "自由解决",
        "summary": "你用自己的方式结束了这场异变。",
    }
    aftermaths = definition.get("aftermaths", [])
    aftermath = aftermaths[0] if aftermaths else "幻想乡开始消化这次异变留下的影响。"
    incident["resolution_path"] = path_id
    incident["resolution_path_title"] = selected.get("title", "自由解决")
    incident["resolution_summary"] = selected.get("summary", incident.get("resolution_summary", ""))
    incident["aftermath"] = aftermath
    if not isinstance(incident.get("banquet"), dict):
        incident["banquet"] = _build_banquet_info(incident)
    if incident.get("final_chapter"):
        incident["chronicle"] = build_chronicle_summary(character)
        _resolve_final_ending(character, incident)
    result["incident_resolution"] = {
        **(result.get("incident_resolution") or {}),
        "status": "resolved",
        "title": incident.get("title", ""),
        "path": path_id,
        "path_title": incident["resolution_path_title"],
        "summary": incident["resolution_summary"],
        "aftermath": aftermath,
        "banquet": incident.get("banquet"),
        "final_chapter": bool(incident.get("final_chapter")),
        "chronicle": incident.get("chronicle"),
        **({"ending_id": incident["ending_id"]} if incident.get("ending_id") else {}),
    }
    result["incident_state"] = dict(incident)
    return result["incident_resolution"]


def hold_incident_banquet(
    character: Dict,
    tasks_data: Optional[Dict] = None,
    *,
    travel_to_shrine: bool = False,
) -> Dict[str, Any]:
    """Host the post-incident Hakurei Shrine celebration banquet and deliver the next chapter rumor."""
    incident = ensure_incident_state(character, tasks_data)
    if incident.get("status") != "resolved":
        raise ValueError("当前异变尚未解决，还不能在博丽神社举办庆功宴")
    banquet = incident.get("banquet")
    if not isinstance(banquet, dict):
        banquet = _build_banquet_info(incident)
        incident["banquet"] = banquet
    if banquet.get("held"):
        return {
            "already_held": True,
            "summary": "这场异变的神社庆功宴已经办过了，新的传闻正在风中流传。",
            "banquet": dict(banquet),
        }

    current_scene = str((character.get("status") or {}).get("current_scene") or "")
    travel_note = ""
    if current_scene != "博丽神社":
        if travel_to_shrine:
            from backend.services.world_economy_service import perform_travel
            travel_res = perform_travel(character, "博丽神社", tasks_data=tasks_data)
            travel_note = f"（已从「{current_scene or '原处'}」动身前往博丽神社，{travel_res.get('summary', '')}）"
        else:
            raise ValueError("举办庆功宴需要身处「博丽神社」（可先前往博丽神社，或选择「前往博丽神社并开宴」）")

    state = character.setdefault("player_state", {})
    delta = {}
    if not character.get("gm_mode"):
        for key, change, high in (
            ("疲劳", -35, 100.0),
            ("灵力", 25, STAT_SOFT_CAP),
            ("异变污染", -15, 100.0),
            ("结界共鸣", 5, STAT_SOFT_CAP),
        ):
            old = _number(state.get(key), 0)
            cap = max(old, float(high)) if key in ("灵力", "结界共鸣") else float(high)
            new = max(0.0, min(cap, old + change))
            if new != old:
                state[key] = int(new) if float(new).is_integer() else round(new, 2)
                delta[key] = round(new - old, 2)

    from backend.services.world_economy_service import _add_inventory_items
    from backend.services.relationship_service import apply_relationship_delta
    from backend.services.life_simulation_service import record_experience

    _add_inventory_items(character, [{"name": "御神酒", "delta": 1, "note": "博丽神社庆功宴赠饮"}])
    guests = list(banquet.get("guests") or ["博丽灵梦", "雾雨魔理沙"])
    bond_updates = []
    for guest in guests[:4]:
        bond_updates.append(apply_relationship_delta(character, guest, 3, f"共同参加「{incident.get('title')}」庆功宴"))
    record_experience(
        character,
        f"banquet:{incident.get('id')}",
        "神社庆功宴",
        guests[:4],
        "博丽神社",
        f"在博丽神社的樱树下庆祝「{incident.get('title')}」圆满解决",
        bond=True,
    )
    banquet["held"] = True
    banquet["held_at"] = datetime.now().isoformat()
    rumor = banquet.get("next_incident_rumor") or "席间有人低声议论起幻想乡某处新近泛起的异常。"
    next_title = banquet.get("next_incident_title")
    hook = (
        f"席间传来下一章风声——「{next_title}」：{rumor}"
        if next_title
        else "神社檐下清风拂过，全 12 章异变已悉数平息。你可在异变面板选择「开启二周目（NG+）」或留在和平日常模式。"
    )
    return {
        "already_held": False,
        "summary": f"{travel_note}博丽神社举行了「{incident.get('title')}」庆功宴！酒盏交错间，你的身心焕然一新，获赠「御神酒」。{hook}",
        "guests": guests[:4],
        "state_delta": delta,
        "bond_updates": bond_updates,
        "banquet": dict(banquet),
    }


def start_next_incident(character: Dict, tasks_data: Dict) -> Optional[Dict[str, Any]]:
    from backend.services.campaign_service import apply_incident_variant, finalize_incident_history
    definitions = load_incident_definitions()
    incident = ensure_incident_state(character, tasks_data)
    if incident.get("status") != "resolved" and not character.get("gm_mode"):
        raise ValueError("当前异变尚未解决，无法开启下一章异变")
    finalize_incident_history(character)
    next_index = int(incident.get("sequence_index", 0)) + 1
    if next_index >= len(definitions):
        return None
    definition = definitions[next_index]
    completion_task_id = definition.get("completion_task_id") or f"main_{definition['id']}_01"
    cycle = int(character.get("campaign_state", {}).get("cycle", 1) or 1)
    hard_mode = bool((character.get("campaign_state") or {}).get("hard_mode") or incident.get("hard_mode"))
    if cycle > 1:
        completion_task_id = f"{completion_task_id}_cycle_{cycle}"
    raw_base_hours = _base_hours(definition)
    base_hours = max(24.0, round(raw_base_hours * 0.85, 1)) if hard_mode else raw_base_hours
    nxt = _next_definition(next_index, definitions)
    incident.update({
        "version": INCIDENT_VERSION,
        "id": definition["id"],
        "title": definition["title"],
        "sequence_index": next_index,
        "completion_task_id": completion_task_id,
        "status": "active",
        "stage": "discovery",
        "investigation_progress": 0,
        "threat_progress": 0,
        "base_hours": base_hours,
        "hard_mode": hard_mode,
        "escalation_level": 0,
        "escalation_note": "",
        "escalation_beat_fired": False,
        "escalation_dispatch": None,
        "escalation_weather": "",
        "route_weights": {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0},
        "clue_ids": [],
        "discovered_clues": [],
        "task_baseline_ids": sorted(_completed_ids(tasks_data)),
        "started_at": datetime.now().isoformat(),
        "resolved_at": None,
        "rewards_claimed": False,
        "resolution_summary": "",
        "resolution_path": None,
        "resolution_path_title": "",
        "aftermath": "",
        "aftermath_turns": 0,
        "banquet": None,
        "variant": {},
        "related_locations": list(definition.get("related_locations", []) or []),
        "related_npcs": list(definition.get("related_npcs", []) or []),
        "has_next_incident": nxt is not None,
        "final_chapter": nxt is None,
        "next_incident_title": nxt.get("title") if nxt else None,
        "next_incident_rumor": nxt.get("rumor", "") if nxt else "",
    })
    time_info = character.setdefault("time", {})
    time_info.update({
        "chapter_status": "active", "anomaly_state": "active",
        "chapter_node_name": definition["title"],
        "chapter_time_remaining": base_hours,
    })
    active = tasks_data.setdefault("active_tasks", [])
    if not any(task.get("id") == completion_task_id for task in active):
        active.append({
            "id": completion_task_id,
            "name": definition.get("task_name", definition["title"]),
            "description": definition.get("task_description", definition.get("rumor", "")),
            "priority": 20,
            "source": "二周目高难异变传闻" if hard_mode else "异变传闻",
            "incident_id": definition["id"],
            "campaign_cycle": cycle,
            "created_at": datetime.now().isoformat(),
        })
    _sync_incident_clues_view(incident, definition)
    apply_incident_variant(character, definition, tasks_data)
    return definition


def advance_incident_state(
    character: Dict,
    result: Dict,
    action_text: str,
    tasks_data: Optional[Dict] = None,
    battle_ruling: Optional[Dict] = None,
    scene_npcs: Optional[list] = None,
) -> Dict[str, Any]:
    """Advance investigation, cumulative route weights, and base_hours threat escalation."""
    incident = ensure_incident_state(character, tasks_data)
    text = str(action_text or "")
    if incident.get("status") == "resolved":
        if any(word in text for word in BANQUET_WORDS):
            banquet = incident.get("banquet")
            current_scene = str((character.get("status") or {}).get("current_scene") or "")
            if isinstance(banquet, dict) and not banquet.get("held") and current_scene == "博丽神社":
                result["banquet_event"] = hold_incident_banquet(character, tasks_data or {})
        if not incident.get("peace_mode") and any(word in text for word in NEXT_INCIDENT_WORDS):
            next_definition = start_next_incident(character, tasks_data or {})
            if next_definition:
                result["new_incident"] = {
                    "id": next_definition["id"], "title": next_definition["title"],
                    "rumor": next_definition.get("rumor", ""),
                }
                result["tasks_dirty"] = True
                result["incident_state"] = dict(character["incident_state"])
                return character["incident_state"]
        result["incident_state"] = dict(incident)
        return incident

    # Track cumulative route weights across the incident
    weights = incident.setdefault("route_weights", {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0})
    state = character.get("player_state", {}) or {}
    for route, words in RESOLUTION_KEYWORDS.items():
        if any(word in text for word in words):
            bonus = 0.0
            if route == "negotiation":
                bonus = min(1.5, _number(state.get("交涉熟练度"), 0) / 50.0)
            elif route == "ritual":
                bonus = min(1.5, _number(state.get("结界共鸣"), 0) / 60.0)
            weights[route] = round(_number(weights.get(route), 0) + 1.0 + bonus, 2)

    investigation_gain = 0
    if any(word in text for word in INVESTIGATION_WORDS):
        skill = _number(state.get("调查熟练度"), 0)
        investigation_gain += 6 + min(6, skill / 20)
        from backend.services.relationship_service import resolve_bond_bonuses

        best_bond_bonus = 0
        best_bond_name = ""
        best_bond_stage = ""
        if scene_npcs is not None:
            candidate_names = [
                str(npc.get("name") if isinstance(npc, dict) else npc).strip()
                for npc in scene_npcs
                if (isinstance(npc, dict) and npc.get("name")) or (isinstance(npc, str) and npc.strip())
            ]
        else:
            candidate_names = list(
                dict.fromkeys(
                    list((character.get("relationship_progress") or {}).keys())
                    + list((character.get("relationship_dimensions") or {}).keys())
                )
            )
        for cand_name in candidate_names:
            bonuses = resolve_bond_bonuses(character, cand_name)
            inv_bonus = int(bonuses.get("investigation_bonus") or 0)
            if inv_bonus > best_bond_bonus:
                best_bond_bonus = inv_bonus
                best_bond_name = cand_name
                best_bond_stage = str(bonuses.get("stage") or "")

        # G-P1-2 faction_ally bond perk: +4 investigation progress when a faction ally is active
        # Unified with 1x (+4%) / 2x (+8%) top/ultimate bond bonuses without double-stacking.
        faction_bonus = 0
        faction_ally_name = ""
        dynamics = character.get("relationship_dimensions") or {}
        if isinstance(dynamics, dict):
            allies = [
                npc for npc, dyn in dynamics.items()
                if isinstance(dyn, dict) and dyn.get("bond_archetype") == "faction_ally" and int(_number(dyn.get("bond_tier"), 0)) >= 1
            ]
            if allies:
                faction_bonus = 4
                faction_ally_name = allies[0]

        if best_bond_bonus >= 8:
            investigation_gain += best_bond_bonus
            result.setdefault("bond_perk_notes", []).append(
                f"挚爱「{best_bond_name}」与你心意相通并肩查案，异变调查度双倍额外 +{best_bond_bonus}%。"
            )
        elif best_bond_bonus >= 4 and best_bond_bonus >= faction_bonus:
            investigation_gain += best_bond_bonus
            if faction_ally_name and best_bond_name == faction_ally_name:
                result.setdefault("bond_perk_notes", []).append(
                    f"势力盟友「{faction_ally_name}」暗中调动情报网支援调查，异变调查度额外 +4%。"
                )
            else:
                result.setdefault("bond_perk_notes", []).append(
                    f"{best_bond_stage or '挚友'}「{best_bond_name}」并肩协查线索，异变调查度额外 +{best_bond_bonus}%。"
                )
        elif faction_bonus > 0:
            investigation_gain += faction_bonus
            result.setdefault("bond_perk_notes", []).append(
                f"势力盟友「{faction_ally_name}」暗中调动情报网支援调查，异变调查度额外 +4%。"
            )
    for update in result.get("task_updates") or []:
        if isinstance(update, dict) and update.get("action") in ("add", "update", "complete"):
            investigation_gain += 4
    if (battle_ruling or {}).get("is_battle") and "胜利" in str((battle_ruling or {}).get("outcome")):
        investigation_gain += 8

    incident["investigation_progress"] = _clamp(
        _number(incident.get("investigation_progress")) + min(investigation_gain, 18)
    )

    # Unlock structured incident clues via free-play scene/keyword/NPC investigation or progress milestones
    definition = _definition(incident.get("id"))
    current_scene = str((character.get("status") or {}).get("current_scene") or "")
    has_inv_intent = any(word in text for word in INVESTIGATION_WORDS)
    newly_discovered = []
    for clue in definition.get("clues") or []:
        if not isinstance(clue, dict) or not clue.get("id"):
            continue
        cid = str(clue["id"])
        if cid in (incident.get("discovered_clues") or []):
            continue
        keywords = clue.get("keywords") or ()
        kw_hit = any(str(kw) and str(kw) in text for kw in keywords)
        scene_hit = bool(current_scene and current_scene == str(clue.get("scene") or ""))
        npc_hit = bool(clue.get("npc") and str(clue["npc"]) in text)
        if (kw_hit and (scene_hit or npc_hit or has_inv_intent)) or (scene_hit and has_inv_intent and not newly_discovered):
            unlocked = discover_incident_clue(character, incident, cid, source="free_play")
            if unlocked:
                newly_discovered.append(unlocked)
    # Catch-up unlock if investigation_progress crossed a 30/60/85 tier without hitting specific keywords
    inv_prog = _number(incident.get("investigation_progress"), 0.0)
    target_clue_count = 3 if inv_prog >= 85 else (2 if inv_prog >= 60 else (1 if inv_prog >= 30 else 0))
    if target_clue_count > len(incident.get("discovered_clues") or []):
        for clue in definition.get("clues") or []:
            if len(incident.get("discovered_clues") or []) >= target_clue_count:
                break
            if isinstance(clue, dict) and clue.get("id"):
                unlocked = discover_incident_clue(character, incident, str(clue["id"]), source="progress")
                if unlocked:
                    newly_discovered.append(unlocked)
    if newly_discovered:
        result["incident_clues_discovered"] = newly_discovered

    # Use actual incident base_hours (respecting NG+ hard_mode override if set)
    hard_mode = bool(incident.get("hard_mode") or (character.get("campaign_state") or {}).get("hard_mode"))
    base_hours = max(24.0, _number(incident.get("base_hours"), _base_hours(definition)))
    time_info = character.setdefault("time", {})
    remaining_after_turn = _clamp(
        _number(time_info.get("chapter_time_remaining"), base_hours) - _number(result.get("time_cost"), 0),
        0,
        base_hours,
    )
    raw_threat = round((base_hours - remaining_after_turn) / base_hours * 100, 1)
    if hard_mode:
        raw_threat = min(100.0, round(raw_threat * 1.15, 1))
    threat = max(_clamp(_number(incident.get("threat_progress"), 0.0)), raw_threat)
    incident["threat_progress"] = threat

    # Threat escalation at 80% and 100%
    old_escalation = int(_number(incident.get("escalation_level"), 0))
    new_escalation = 2 if threat >= 100 else (1 if threat >= 80 else 0)
    if new_escalation > old_escalation:
        incident["escalation_level"] = new_escalation
        if new_escalation == 2:
            incident["escalation_note"] = f"「{incident['title']}」已逼近临界点！幻想乡各地异象加剧，异变污染正在蔓延。"
        else:
            incident["escalation_note"] = f"「{incident['title']}」态势升级，相关地点与居民已开始出现不安波动。"
        if not character.get("gm_mode"):
            old_pol = _number(state.get("异变污染"), 5)
            pol_gain = (5 if new_escalation == 2 else 3) + (2 if hard_mode else 0)
            new_pol = _clamp(old_pol + pol_gain)
            state["异变污染"] = int(new_pol) if float(new_pol).is_integer() else round(new_pol, 2)
            result.setdefault("player_state_delta", {})["异变污染"] = round(
                _number(result.get("player_state_delta", {}).get("异变污染"), 0) + (new_pol - old_pol), 2
            )
        result["incident_escalation"] = {
            "level": new_escalation,
            "note": incident["escalation_note"],
        }

    sync_incident_from_tasks(character, tasks_data or {}, result)
    if _fire_escalation_beat_if_due(character, incident, definition, threat, result) is not None and result is not None:
        result["incident_state"] = dict(incident)
    return incident
