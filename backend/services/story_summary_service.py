"""Deterministic long-term player story summaries without an extra AI request."""

import json
from datetime import datetime
from typing import Dict, Iterable, List
from backend.services.conversation_archive_service import history_count
from backend.services.history_context_service import (
    content_in_history_window,
    format_history_record,
    history_window_signatures,
)


SUMMARY_INTERVAL = 12
IMPORTANT_WORDS = (
    "完成", "异变", "约定", "承诺", "背叛", "秘密", "符卡", "击败",
    "恋爱", "亲密", "死亡", "复活", "真相", "加入", "离开",
)
PROMISE_WORDS = (
    "约定", "承诺", "答应", "保证", "发誓", "借书", "保密", "秘密",
    "说好了", "不见不散", "一定回来", "记仇", "宿怨", "欠你",
)
MAX_PROMISES = 12

NARRATIVE_STYLES = {
    "balanced": "保持东方幻想乡日常与异变并存的细腻叙事风格",
    "light": "偏向轻松明快、日常吐槽与温馨互动的东方轻喜剧基调",
    "epic": "偏向紧凑悬疑、异变张力与庄重仪式感的正剧基调",
    "slice_of_life": "偏向和风慢日常、物哀意象与生活细节细腻描摹的基调",
}
_STYLE_ALIASES = {
    "lighthearted": "light",
    "serious": "epic",
    "literary": "slice_of_life",
}
NARRATIVE_LENGTHS = {
    "concise": "篇幅精炼（约 120-200 字），直入重点不拖沓",
    "medium": "篇幅适中（约 220-360 字），兼顾动作反馈与对话质感",
    "detailed": "篇幅充实（约 360-520 字），细致铺陈光影氛围与人物神态",
}
_LENGTH_ALIASES = {"balanced": "medium"}
NPC_INITIATIVE_LEVELS = {
    "restrained": "NPC 以回应玩家为主，保持克制不抢戏",
    "normal": "NPC 自然接话并在合适时机提出小建议或见闻",
    "proactive": "NPC 更加主动活泼，会主动插话、抛话题或邀约互动",
}
_INITIATIVE_ALIASES = {"low": "restrained", "medium": "normal", "high": "proactive"}


def default_narrative_preferences() -> Dict:
    return {
        "style": "balanced",
        "length": "medium",
        "npc_initiative": "normal",
    }


def ensure_narrative_preferences(character: Dict) -> Dict:
    prefs = character.get("narrative_preferences")
    if not isinstance(prefs, dict):
        prefs = default_narrative_preferences()
        character["narrative_preferences"] = prefs
    for key, default_val in default_narrative_preferences().items():
        prefs.setdefault(key, default_val)
    prefs["style"] = _STYLE_ALIASES.get(prefs["style"], prefs["style"])
    prefs["length"] = _LENGTH_ALIASES.get(prefs["length"], prefs["length"])
    prefs["npc_initiative"] = _INITIATIVE_ALIASES.get(prefs["npc_initiative"], prefs["npc_initiative"])
    if prefs["style"] not in NARRATIVE_STYLES:
        prefs["style"] = "balanced"
    if prefs["length"] not in NARRATIVE_LENGTHS:
        prefs["length"] = "medium"
    if prefs["npc_initiative"] not in NPC_INITIATIVE_LEVELS:
        prefs["npc_initiative"] = "normal"
    return prefs


def update_narrative_preferences(
    character: Dict,
    *,
    style: str = None,
    length: str = None,
    npc_initiative: str = None,
) -> Dict:
    prefs = ensure_narrative_preferences(character)
    if style is not None:
        canonical = _STYLE_ALIASES.get(style, style)
        if canonical not in NARRATIVE_STYLES:
            raise ValueError(f"不支持的叙事文风：{style}")
        prefs["style"] = canonical
    if length is not None:
        canonical = _LENGTH_ALIASES.get(length, length)
        if canonical not in NARRATIVE_LENGTHS:
            raise ValueError(f"不支持的篇幅设置：{length}")
        prefs["length"] = canonical
    if npc_initiative is not None:
        canonical = _INITIATIVE_ALIASES.get(npc_initiative, npc_initiative)
        if canonical not in NPC_INITIATIVE_LEVELS:
            raise ValueError(f"不支持的 NPC 主动度：{npc_initiative}")
        prefs["npc_initiative"] = canonical
    return prefs


def default_story_summary() -> Dict:
    return {
        "version": 2,
        "recent_arc": "",
        "player_choices": [],
        "key_events": [],
        "unresolved_threads": [],
        "relationship_highlights": [],
        "promises_ledger": [],
        "last_message_id": None,
        "history_count": 0,
        "updated_at": None,
    }


def ensure_promises_ledger(character: Dict) -> List[Dict]:
    summary = character.get("story_summary")
    if not isinstance(summary, dict):
        summary = default_story_summary()
        character["story_summary"] = summary
    ledger = summary.get("promises_ledger")
    if not isinstance(ledger, list):
        top = character.get("promises_ledger")
        ledger = list(top) if isinstance(top, list) else []
    summary["promises_ledger"] = ledger
    character["promises_ledger"] = ledger
    for item in ledger:
        if isinstance(item, dict):
            npc_val = str(item.get("npc") or item.get("npc_name") or "").strip()[:40]
            item["npc"] = npc_val
            item["npc_name"] = npc_val
            resolved = bool(item.get("resolved") or item.get("status") == "fulfilled")
            item["resolved"] = resolved
            item["status"] = "fulfilled" if resolved else "active"
    return ledger


def add_promise_entry(
    character: Dict,
    text: str,
    *,
    npc: str = "",
    pinned: bool = False,
    source: str = "manual",
) -> Dict:
    clean = _compact(text, 140)
    if not clean:
        raise ValueError("约定/秘密内容不能为空")
    ledger = ensure_promises_ledger(character)
    npc_clean = str(npc or "").strip()[:40]
    for existing in ledger:
        if isinstance(existing, dict) and existing.get("text") == clean:
            if pinned:
                existing["pinned"] = True
            existing["resolved"] = False
            existing["status"] = "active"
            return existing
    entry = {
        "id": f"prom_{int(datetime.now().timestamp() * 1000)}_{len(ledger)}",
        "text": clean,
        "npc": npc_clean,
        "npc_name": npc_clean,
        "pinned": bool(pinned),
        "resolved": False,
        "status": "active",
        "source": source,
        "created_at": datetime.now().isoformat(),
    }
    ledger.append(entry)
    _trim_promises_ledger(ledger)
    return entry


def _trim_promises_ledger(ledger: List[Dict]) -> None:
    if len(ledger) <= MAX_PROMISES:
        return
    pinned = [item for item in ledger if isinstance(item, dict) and item.get("pinned")]
    active = [item for item in ledger if isinstance(item, dict) and not item.get("pinned") and not item.get("resolved")]
    resolved = [item for item in ledger if isinstance(item, dict) and not item.get("pinned") and item.get("resolved")]
    if len(pinned) < MAX_PROMISES:
        slots = MAX_PROMISES - len(pinned)
        keep = pinned + (active + resolved)[-slots:]
    else:
        keep = pinned[-MAX_PROMISES:]
    ledger[:] = keep


def manage_promise_entry(
    character: Dict,
    action: str,
    *,
    entry_id: str = "",
    promise_id: str = "",
    text: str = "",
    npc: str = "",
    npc_name: str = "",
) -> Dict:
    ledger = ensure_promises_ledger(character)
    effective_id = promise_id or entry_id
    effective_npc = npc_name or npc
    if action == "add":
        entry = add_promise_entry(character, text, npc=effective_npc, pinned=True, source="manual")
        return {"entry": entry, "promises": list(ledger)}
    target = next((item for item in ledger if isinstance(item, dict) and item.get("id") == effective_id), None)
    if target is None:
        raise ValueError("未找到对应的约定或秘密记录")
    if action == "pin":
        target["pinned"] = True
    elif action == "unpin":
        target["pinned"] = False
    elif action in ("resolve", "complete"):
        target["resolved"] = True
        target["status"] = "fulfilled"
    elif action == "reopen":
        target["resolved"] = False
        target["status"] = "active"
    elif action in ("delete", "dismiss"):
        ledger.remove(target)
        return {"entry": target, "promises": list(ledger)}
    else:
        raise ValueError(f"不支持的账本操作：{action}")
    return {"entry": target, "promises": list(ledger)}


def _extract_auto_promises(history: List[Dict], existing_ledger: List[Dict]) -> List[Dict]:
    ledger = [dict(item) for item in existing_ledger if isinstance(item, dict)]
    known_texts = {str(item.get("text") or "") for item in ledger}
    for entry in history[-20:]:
        if not isinstance(entry, dict):
            continue
        content = _content(entry)
        if not content or not any(word in content for word in PROMISE_WORDS):
            continue
        speaker = _speaker(entry)
        compact = _compact(content, 110)
        line = f"{speaker}：{compact}" if speaker and speaker not in ("旁白", "系统", "assistant", "user") else compact
        if line in known_texts:
            continue
        known_texts.add(line)
        npc_val = speaker if speaker not in ("旁白", "系统", "玩家", "assistant", "user") else ""
        ledger.append({
            "id": f"prom_auto_{entry.get('message_id') or len(ledger)}",
            "text": line,
            "npc": npc_val,
            "npc_name": npc_val,
            "pinned": False,
            "resolved": False,
            "status": "active",
            "source": "auto",
            "created_at": entry.get("timestamp") or datetime.now().isoformat(),
        })
    _trim_promises_ledger(ledger)
    return ledger


def format_narrative_guidance(character: Dict) -> str:
    """Build compact prompt guidance from narrative preferences, anti-repetition, and liked messages."""
    prefs = ensure_narrative_preferences(character)
    lines = [
        f"- 叙事风格：{NARRATIVE_STYLES[prefs['style']]}",
        f"- 回复篇幅：{NARRATIVE_LENGTHS[prefs['length']]}",
        f"- NPC 主动度：{NPC_INITIATIVE_LEVELS[prefs['npc_initiative']]}",
    ]
    history = [item for item in (character.get("conversation_history") or []) if isinstance(item, dict)]
    player_name = str((character.get("profile") or {}).get("name") or "").strip()

    def _is_assistant_msg(item: Dict) -> bool:
        role = item.get("role")
        if role:
            return role == "assistant"
        spk = _speaker(item)
        return bool(spk and spk not in ("系统", "玩家", "user", player_name))

    last_assistant = next((item for item in reversed(history) if _is_assistant_msg(item) and _content(item).strip()), None)
    if last_assistant:
        raw = _content(last_assistant).strip()
        tail_sentences = [seg.strip() for seg in raw.replace("！", "。").replace("？", "。").split("。") if seg.strip()]
        if tail_sentences:
            closing = _compact(tail_sentences[-1], 48)
            lines.append(f"- 反重复提醒：本回合结尾请换用新的收束方式，避免复述上一回合尾句「{closing}」的结构或用词。")

    liked = [
        _content(item)
        for item in reversed(history[-30:])
        if _is_assistant_msg(item) and item.get("rating") in ("good", "up") and _content(item).strip()
    ][:2]
    if liked:
        avg_len = sum(len(t) for t in liked) // len(liked)
        has_dialogue = sum(("「" in t or "“" in t or '"' in t) for t in liked) >= 1
        multi_para = sum(("\n" in t) for t in liked) >= 1
        traits = [f"参考长度约 {max(120, min(480, avg_len))} 字"]
        if has_dialogue:
            traits.append("偏好穿插鲜明人物台词")
        if multi_para:
            traits.append("偏好分段明晰、动静相间")
        lines.append("- 玩家好评风格倾向：" + "，".join(traits) + "。")
    return "\n".join(lines)


def _compact(value, limit: int = 180) -> str:
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _unique_recent(values: Iterable[str], limit: int) -> List[str]:
    result = []
    seen = set()
    for value in reversed([_compact(item) for item in values if _compact(item)]):
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
        if len(result) >= limit:
            break
    return list(reversed(result))


def _speaker(entry: Dict) -> str:
    return str(entry.get("speaker") or entry.get("role") or "")


def _content(entry: Dict) -> str:
    return str(entry.get("content") or entry.get("text") or "")


def _needs_refresh(character: Dict, force: bool) -> bool:
    if force:
        return True
    history = character.get("conversation_history", []) or []
    if not history:
        return False
    summary = character.get("story_summary") or {}
    if int(summary.get("version", 1) or 1) < 2:
        return True
    last_id = summary.get("last_message_id")
    current_id = history[-1].get("message_id") if isinstance(history[-1], dict) else None
    if current_id and current_id == last_id:
        return False
    previous_count = int(summary.get("history_count", 0) or 0)
    count = history_count(character)
    if count - previous_count >= SUMMARY_INTERVAL or count < previous_count:
        return True
    return any(word in _content(history[-1]) for word in IMPORTANT_WORDS)


def rebuild_story_summary(character: Dict, tasks_data: Dict = None, force: bool = False) -> bool:
    """Rebuild from current save state so restored branches cannot retain future facts."""
    if not _needs_refresh(character, force):
        return False
    history = [item for item in (character.get("conversation_history", []) or []) if isinstance(item, dict)]
    tasks_data = tasks_data or {}
    active_tasks = tasks_data.get("active_tasks", []) or character.get("active_tasks", []) or []
    completed_tasks = tasks_data.get("completed_tasks", []) or character.get("completed_tasks", []) or []

    narrative = [
        format_history_record(item, content_limit=150)
        for item in history[-12:] if _content(item).strip()
    ]
    choices = [
        format_history_record(item, content_limit=150) for item in history[-40:]
        if item.get("role") == "user" or _speaker(item) in ("玩家", "user", "你")
    ]
    completed = [
        f"完成线索「{item.get('name') or item.get('task_name') or item.get('id', '未命名')}」"
        for item in completed_tasks[-8:] if isinstance(item, dict)
    ]
    events = [
        f"{item.get('title', '事件')}：{item.get('description', '')}"
        for item in (character.get("open_events", []) or [])[-8:] if isinstance(item, dict)
    ]
    battles = [
        f"与{item.get('opponent', '对手')}的符卡战：{item.get('outcome', '未裁定')}"
        for item in (character.get("spellcard_history", []) or [])[-5:] if isinstance(item, dict)
    ]
    incident = character.get("incident_state", {}) or {}
    campaign = character.get("campaign_state", {}) or {}
    incident_events = []
    if incident.get("status") in ("resolved", "aftermath", "waiting"):
        title = incident.get("title") or incident.get("incident_title") or "异变"
        path = incident.get("resolution_path_title") or incident.get("resolution_path") or "自由解决"
        incident_events.append(f"{title}已通过「{path}」解决")
    if campaign.get("epilogues"):
        incident_events.append(str(campaign["epilogues"][-1].get("summary") or ""))

    unresolved = [
        f"{item.get('name') or item.get('task_name') or item.get('id', '未命名')}：{_compact(item.get('description') or item.get('info'), 120)}"
        for item in active_tasks[-10:] if isinstance(item, dict)
    ]
    relationships = character.get("relationships_map", {}) or {}
    relationship_lines = [f"{name}：{attitude}" for name, attitude in list(relationships.items())[-12:]]

    last_entry = history[-1] if history else {}
    existing_ledger = (character.get("story_summary") or {}).get("promises_ledger") or []
    promises_ledger = _extract_auto_promises(history, existing_ledger)
    new_summary = {
        "version": 2,
        "recent_arc": "\n".join(narrative[-8:]),
        "player_choices": choices[-8:],
        "key_events": _unique_recent(completed + events + battles + incident_events, 16),
        "unresolved_threads": _unique_recent(unresolved, 10),
        "relationship_highlights": _unique_recent(relationship_lines, 12),
        "promises_ledger": promises_ledger,
        "last_message_id": last_entry.get("message_id") if isinstance(last_entry, dict) else None,
        "history_count": history_count(character),
        "updated_at": datetime.now().isoformat(),
    }
    character["story_summary"] = new_summary
    character["promises_ledger"] = promises_ledger
    return True


def _entry_in_history(entry: str, message_ids, contents) -> bool:
    raw = str(entry or "").strip()
    if not raw:
        return False
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        message_id = parsed.get("message_id")
        if message_id and str(message_id) in message_ids:
            return True
        return content_in_history_window(parsed.get("content", ""), contents)
    return content_in_history_window(raw, contents)


def format_story_summary_for_ai(character: Dict, exclude_history=None) -> str:
    summary = character.get("story_summary") or {}
    active_promises = [
        item for item in (summary.get("promises_ledger") or [])
        if isinstance(item, dict) and not item.get("resolved") and item.get("text")
    ]
    if not summary.get("recent_arc") and not summary.get("key_events") and not active_promises:
        return "暂无长期剧情摘要"
    message_ids, _turn_ids, contents = (
        history_window_signatures(exclude_history) if exclude_history else (set(), set(), ())
    )
    sections = []
    if active_promises:
        promise_lines = [
            f"{'[置顶] ' if item.get('pinned') else ''}{item.get('text')}"
            for item in active_promises[-MAX_PROMISES:]
        ]
        sections.append("重要约定、秘密与宿怨账本（高优先牢记）：\n- " + "\n- ".join(promise_lines))
    if summary.get("key_events"):
        sections.append("重要经历：\n- " + "\n- ".join(summary["key_events"][-12:]))
    if summary.get("player_choices"):
        choices = [
            line for line in summary["player_choices"][-6:]
            if not (exclude_history and _entry_in_history(line, message_ids, contents))
        ]
        if choices:
            sections.append("玩家近期选择：\n- " + "\n- ".join(choices))
    if summary.get("unresolved_threads"):
        sections.append("尚未解决：\n- " + "\n- ".join(summary["unresolved_threads"][-8:]))
    if summary.get("relationship_highlights"):
        sections.append("关系要点：\n- " + "\n- ".join(summary["relationship_highlights"][-8:]))
    if summary.get("recent_arc"):
        arc_lines = [
            line for line in str(summary["recent_arc"]).splitlines()
            if line.strip() and not (exclude_history and _entry_in_history(line, message_ids, contents))
        ]
        if arc_lines:
            sections.append("近期故事弧：\n" + "\n".join(arc_lines))
    if not sections:
        return "暂无长期剧情摘要"
    header = "摘要是历史摘录，不是独立事实核验；归属未知或旧代词不得绑定当前人物，亦不代表所有 NPC 知情。"
    return "\n\n".join([header, *sections])


# The director is stored beside the deterministic summary because both are
# compact, save-resident long-story context and require no extra model call.
DIRECTOR_VERSION = 1


def default_story_director() -> Dict:
    return {
        "version": DIRECTOR_VERSION,
        "exploration_policy": "open",
        "current_arc": {
            "title": "幻想乡自由巡游",
            "status": "roaming",
            "focus": "依照玩家当前选择自然展开",
        },
        "beats": [],
        "unresolved_threads": [],
        "world_clocks": {},
        "suggested_focus": [],
        "applied_turn_ids": [],
        "updated_at": None,
    }


def ensure_story_director(character: Dict) -> Dict:
    director = character.get("story_director")
    if not isinstance(director, dict):
        director = default_story_director()
        character["story_director"] = director
    for key, value in default_story_director().items():
        director.setdefault(key, value)
    director["version"] = DIRECTOR_VERSION
    director["exploration_policy"] = "open"
    return director


def _task_threads(tasks_data: Dict) -> List[Dict]:
    threads = []
    for task in (tasks_data or {}).get("active_tasks", []) or []:
        if not isinstance(task, dict):
            continue
        threads.append({
            "id": str(task.get("id") or ""),
            "title": str(task.get("name") or task.get("task_name") or "未命名线索"),
            "summary": _compact(task.get("description") or task.get("info"), 120),
            "priority": task.get("priority", 100),
            "status": "open",
        })
    return threads[:12]


def update_story_director(
    character: Dict,
    result: Dict,
    action_text: str,
    scene: str,
    tasks_data: Dict,
    npc_name: str = None,
    turn_id: str = None,
) -> Dict:
    """Record continuity hints without creating progression gates."""
    director = ensure_story_director(character)
    applied = director.setdefault("applied_turn_ids", [])
    if turn_id and turn_id in applied:
        return director

    incident = character.get("incident_state", {}) or {}
    campaign = character.get("campaign_state", {}) or {}
    incident_status = str(incident.get("status") or "active")
    incident_title = str(incident.get("title") or "幻想乡异变")
    if incident_status in ("resolved", "aftermath", "waiting"):
        director["current_arc"] = {
            "title": "幻想乡自由巡游",
            "status": "roaming",
            "focus": "异变告一段落，等待玩家选择新的方向",
        }
    else:
        director["current_arc"] = {
            "title": incident_title,
            "status": incident_status,
            "focus": f"留意{incident.get('stage') or '当前阶段'}产生的世界变化",
        }
    director["unresolved_threads"] = _task_threads(tasks_data)

    incident_id = str(incident.get("id") or "current_incident")
    director.setdefault("world_clocks", {})[f"incident:{incident_id}"] = {
        "label": incident_title,
        "value": incident.get("threat_progress", 0),
        "stage": incident.get("stage", "discovery"),
        "status": incident_status,
        "updated_at": datetime.now().isoformat(),
        "gates_exploration": False,
        "campaign_cycle": campaign.get("cycle", 1),
    }
    focus = []
    if npc_name:
        focus.append(f"延续与{npc_name}的当前互动")
    if director["unresolved_threads"]:
        focus.append(f"可继续追查「{director['unresolved_threads'][0]['title']}」")
    if incident_status in ("resolved", "aftermath", "waiting"):
        focus.append("也可完全离开当前线索，自由旅行或发展关系")
    else:
        focus.append("可随时转向其他地点、人物或个人目标")
    director["suggested_focus"] = focus[:3]

    time_info = character.get("time", {}) or {}
    beat = {
        "turn_id": turn_id,
        "day": time_info.get("current_day", 1),
        "hour": time_info.get("current_hour", 8),
        "scene": scene,
        "npc_name": npc_name,
        "player_action": _compact(action_text, 120),
        "outcome": _compact(result.get("description"), 180),
        "recorded_at": datetime.now().isoformat(),
    }
    director["beats"] = (director.get("beats", []) + [beat])[-32:]
    if turn_id:
        director["applied_turn_ids"] = (applied + [turn_id])[-100:]
    director["updated_at"] = datetime.now().isoformat()
    result["story_direction"] = {
        "current_arc": director["current_arc"],
        "suggested_focus": director["suggested_focus"],
        "exploration_policy": "open",
    }
    return director


def format_story_director_for_ai(character: Dict) -> str:
    director = ensure_story_director(character)
    arc = director.get("current_arc", {})
    lines = [
        "以下内容仅用于保持长篇叙事连贯，绝不能作为地点、人物或行动的开放条件。",
        "探索政策：完全开放；玩家可以忽略建议并转向任何合理目标。",
        f"当前故事弧：{arc.get('title', '自由巡游')}（{arc.get('status', 'roaming')}）",
        f"当前焦点：{arc.get('focus', '依照玩家选择展开')}",
    ]
    from backend.services.incident_service import format_incident_context_for_ai

    incident_note = format_incident_context_for_ai(character)
    if incident_note:
        lines.append(f"异变线索与危机动态：{incident_note}")
    threads = director.get("unresolved_threads", []) or []
    if threads:
        lines.append("未解线索：" + "；".join(item.get("title", "线索") for item in threads[:6]))
    suggestions = director.get("suggested_focus", []) or []
    if suggestions:
        lines.append("可选延续方向：" + "；".join(suggestions[:3]))
    return "\n".join(lines)
