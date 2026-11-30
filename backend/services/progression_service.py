"""Deterministic inventory and faction reputation progression."""

from datetime import datetime
from typing import Dict, Iterable, List
from backend.services.item_effects import EFFECT_LABELS, definition, equipment_effects, gift_response


SCENE_FACTIONS = {
    "博丽神社": "博丽神社", "人间之里": "人间之里", "红魔馆": "红魔馆",
    "雾之湖": "红魔馆周边", "永远亭": "永远亭", "迷途竹林": "竹林居民",
    "白玉楼": "白玉楼", "守矢神社": "守矢神社", "妖怪之山": "妖怪之山",
    "地灵殿": "地灵殿", "旧地狱": "旧地狱", "命莲寺": "命莲寺",
    "神灵庙": "神灵庙", "太阳花田": "太阳花田", "地狱": "是非曲直厅",
    "虹龙洞集市": "虹龙洞集市", "月之都": "月之都", "畜生界": "畜生界",
}
HELPFUL_WORDS = ("帮助", "救助", "修复", "稳定", "调停", "保护", "完成", "归还", "道歉")
HARMFUL_WORDS = ("破坏", "偷窃", "抢夺", "袭击无辜", "欺骗居民", "纵火")


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value, low=-100, high=100):
    return max(low, min(high, value))


def _item_name(value) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or value.get("id") or "").strip()
    return str(value or "").strip()


REPUTATION_TIERS = ((80, "敬仰"), (50, "信赖"), (20, "友善"), (-19, "中立"), (-49, "疏远"), (-100, "敌视"))


def ensure_progression_profile(character: Dict) -> Dict:
    loadout = character.setdefault("spellcard_loadout", [])
    if not isinstance(loadout, list):
        loadout = []
        character["spellcard_loadout"] = loadout
    character["spellcard_loadout"] = list(dict.fromkeys(
        str(name).strip() for name in loadout if str(name).strip()
    ))[:6]
    milestones = character.setdefault("progression_milestones", {})
    if not isinstance(milestones, dict):
        milestones = {}
        character["progression_milestones"] = milestones
    return {"loadout": character["spellcard_loadout"], "milestones": milestones}


def _reputation_tier(value: float) -> str:
    for threshold, title in REPUTATION_TIERS:
        if value >= threshold:
            return title
    return "敌视"


def _milestone(character: Dict, key: str, title: str, detail: str, notifications: List[Dict]) -> None:
    milestones = ensure_progression_profile(character)["milestones"]
    if key in milestones:
        return
    entry = {"key": key, "title": title, "detail": detail, "unlocked_at": datetime.now().isoformat()}
    milestones[key] = entry
    notifications.append({"type": "milestone", **entry})


def collect_progression_feedback(character: Dict, result: Dict, progression: Dict) -> List[Dict]:
    state = ensure_progression_profile(character)
    notifications = []
    for key, progress in (result.get("skill_progress_delta") or {}).items():
        if not isinstance(progress, dict) or not progress.get("experience_gained"):
            continue
        level_gain = _number((result.get("player_state_delta") or {}).get(key), 0)
        if level_gain > 0:
            level = int(_number(character.get("player_state", {}).get(key), 0))
            title = f"{key}提升至 {level}"
            notifications.append({"type": "level_up", "title": title, "detail": f"当前阶段：{progress.get('tier', '成长中')}"})
            _milestone(character, f"skill:{key}:{level}", title, f"通过实际行动获得 {progress['experience_gained']} 点经验", notifications)

    mastery = result.get("spellcard_mastery_delta") or {}
    spell_name = str(mastery.get("spellcard_name") or "").strip()
    if spell_name:
        loadout = state["loadout"]
        if spell_name not in loadout and len(loadout) < 6:
            loadout.append(spell_name)
        before = int(_number(mastery.get("level_before"), mastery.get("level", 1)))
        level = int(_number(mastery.get("level"), before))
        detail = (
            f"{mastery.get('tier', '熟练')} Lv.{level} · "
            f"熟练经验 +{mastery.get('experience_gained', 0)}"
        )
        if mastery.get("new_traits"):
            detail += " · 新特性：" + "、".join(mastery["new_traits"])
        notifications.append({"type": "spellcard", "title": f"符卡成长：{spell_name}", "detail": detail})
        _milestone(character, f"spell:first:{spell_name}", f"首次使用：{spell_name}", detail, notifications)
        if level > before or mastery.get("new_traits"):
            _milestone(character, f"spell:{spell_name}:{level}", f"掌握 {spell_name} Lv.{level}", detail, notifications)

    for item in progression.get("inventory", []):
        if item.get("action") == "add":
            _milestone(character, f"item:{item.get('name')}", f"首次获得：{item.get('name')}", f"数量 {item.get('quantity', 1)}", notifications)
    for item in progression.get("reputation", []):
        old_value = _number(item.get("value"), 0) - _number(item.get("delta"), 0)
        old_tier = _reputation_tier(old_value)
        new_tier = _reputation_tier(_number(item.get("value"), 0))
        if old_tier != new_tier:
            _milestone(character, f"reputation:{item.get('faction')}:{new_tier}", f"{item.get('faction')}声望：{new_tier}", item.get("reason") or "行动改变了当地评价", notifications)
    result["progression_notifications"] = notifications
    progression["notifications"] = notifications
    progression["spellcard_loadout"] = list(state["loadout"])
    return notifications


def ensure_inventory_state(character: Dict) -> Dict:
    state = character.setdefault("inventory_state", {"items": [], "capacity": 30, "currency": 0})
    if not isinstance(state, dict):
        state = {"items": [], "capacity": 30, "currency": 0}
        character["inventory_state"] = state
    items = state.setdefault("items", [])
    state.setdefault("capacity", 30)
    state.setdefault("currency", 0)
    equipped = state.setdefault("equipped", [])
    if not isinstance(equipped, list):
        equipped = []
        state["equipped"] = equipped
    known = {_item_name(item) for item in items if _item_name(item)}
    imported = state.setdefault("legacy_imported_names", [])
    legacy_values: List = list(character.get("inventory", []) or [])
    resources = character.get("resources", {}) or {}
    legacy_values.extend(resources.get("道具", []) or [])
    legacy_values.extend(resources.get("药材", []) or [])
    for value in legacy_values:
        name = _item_name(value)
        if not name or name in imported:
            continue
        imported.append(name)
        if name in known:
            continue
        if isinstance(value, dict):
            item = {**value}
            item.setdefault("name", name)
            item.setdefault("quantity", 1)
        else:
            item = {"name": name, "quantity": 1, "category": "旧版物品", "description": "从旧存档自动索引"}
        items.append(item)
        known.add(name)
    for item in items:
        if isinstance(item, dict):
            item.setdefault("definition_id", definition(item).get("id"))
            item["effect_description"] = "；".join(
                [f"使用：{key} {value:+}" for key, value in definition(item).get("use", {}).items()]
                + [f"装备：{EFFECT_LABELS[key]} +{value}" for key, value in definition(item).get("equip", {}).items()]
            )
            item["equippable"] = bool(definition(item).get("equip"))
    return state


def _find_item(items: Iterable[Dict], name: str):
    return next((item for item in items if isinstance(item, dict) and _item_name(item) == name), None)


def _apply_known_item_effect(character: Dict, name: str, result: Dict) -> bool:
    state = character.setdefault("player_state", {})
    delta = result.setdefault("player_state_delta", {})

    def change(key, amount, ceiling=100):
        old = _number(state.get(key), 0)
        new = max(0, min(ceiling, old + amount))
        if new != old:
            state[key] = int(new) if float(new).is_integer() else round(new, 2)
            delta[key] = round(_number(delta.get(key), 0) + new - old, 2)

    effects = definition(name).get("use", {})
    for key, amount in effects.items():
        if key == "灵力":
            old = _number(state.get(key), 0)
            ceiling = 999999 if character.get("gm_mode") else max(old, 160)
            change(key, amount, ceiling)
        else:
            change(key, amount, 100)
    return bool(effects)


def _apply_inventory_updates(character: Dict, updates: List[Dict], result: Dict) -> List[Dict]:
    state = ensure_inventory_state(character)
    items = state["items"]
    applied = []
    for update in updates or []:
        if not isinstance(update, dict):
            continue
        action = str(update.get("action") or "add")
        name = _item_name(update)
        quantity = max(1, min(999, int(_number(update.get("quantity"), 1))))
        if not name:
            continue
        existing = _find_item(items, name)
        if action == "add":
            if existing:
                existing["quantity"] = int(_number(existing.get("quantity"), 1)) + quantity
            elif character.get("gm_mode") or len(items) < int(_number(state.get("capacity"), 30)):
                items.append({
                    "name": name,
                    "quantity": quantity,
                    "category": str(update.get("category") or "道具"),
                    "description": str(update.get("description") or ""),
                    "acquired_at": datetime.now().isoformat(),
                })
            else:
                applied.append({"action": "rejected", "name": name, "reason": "行囊已满"})
                continue
        elif action in ("remove", "use"):
            if not existing or _number(existing.get("quantity"), 0) < quantity:
                applied.append({"action": "rejected", "name": name, "reason": "数量不足"})
                continue
            existing["quantity"] = int(_number(existing.get("quantity"), 0)) - quantity
            if action == "use":
                _apply_known_item_effect(character, name, result)
            if existing["quantity"] <= 0:
                items.remove(existing)
                state["equipped"] = [item for item in state["equipped"] if item != name]
        applied.append({"action": action, "name": name, "quantity": quantity})
    return applied


def _change_reputation(character: Dict, faction: str, delta: float, reason: str, source: str) -> Dict:
    reputation = character.setdefault("reputation", {})
    old = _number(reputation.get(faction), 0)
    new = _clamp(old + delta)
    reputation[faction] = int(new) if float(new).is_integer() else round(new, 2)
    record = {
        "faction": faction, "delta": round(new - old, 2), "value": reputation[faction],
        "reason": reason, "source": source, "created_at": datetime.now().isoformat(),
    }
    history = character.setdefault("reputation_history", [])
    history.append(record)
    character["reputation_history"] = history[-80:]
    return record


def apply_progression_updates(character: Dict, result: Dict, scene: str, action_text: str) -> Dict:
    """Validate and apply model updates plus a small deterministic local reputation effect."""
    ensure_progression_profile(character)
    inventory_delta = _apply_inventory_updates(character, result.get("inventory_updates", []), result)
    reputation_delta = []
    for update in result.get("reputation_updates", []) or []:
        if not isinstance(update, dict):
            continue
        faction = str(update.get("faction") or "").strip()
        delta = _clamp(_number(update.get("delta"), 0), -12, 12)
        if faction and delta:
            reputation_delta.append(_change_reputation(
                character, faction, delta, str(update.get("reason") or "本回合行为"), "ai_validated"
            ))

    faction = SCENE_FACTIONS.get(scene)
    text = str(action_text or "")
    deterministic = 0
    reason = ""
    if faction and any(item.get("action") == "complete" for item in result.get("task_updates", []) if isinstance(item, dict)):
        deterministic, reason = 3, "在当地完成重要线索"
    elif faction and any(word in text for word in HARMFUL_WORDS):
        deterministic, reason = -2, "公开行为损害当地利益"
    elif faction and any(word in text for word in HELPFUL_WORDS):
        deterministic, reason = 1, "主动帮助当地居民"
    if deterministic and not any(item.get("faction") == faction for item in reputation_delta):
        reputation_delta.append(_change_reputation(character, faction, deterministic, reason, "deterministic"))

    progression = {"inventory": inventory_delta, "reputation": reputation_delta}
    collect_progression_feedback(character, result, progression)
    value = _number(character.get("reputation", {}).get(faction), 0)
    if faction and value >= 50 and any(word in text for word in ("求助", "请协助", "请求援助", "请帮忙")):
        day = character.get("time", {}).get("current_day", 1)
        aid_key = f"{faction}:{day}"
        receipts = character.setdefault("reputation_aid_receipts", [])
        if aid_key not in receipts:
            amount = 4 if value >= 80 else 2
            player = character.setdefault("player_state", {})
            old = _number(player.get("疲劳"), 0)
            player["疲劳"] = max(0, old - amount)
            delta = result.setdefault("player_state_delta", {})
            delta["疲劳"] = delta.get("疲劳", 0) + player["疲劳"] - old
            experience = character.setdefault("skill_experience", {})
            experience["调查熟练度"] = _number(experience.get("调查熟练度"), 0) + amount
            support = {"type": "support", "title": f"{faction}提供协助", "detail": f"当地信任带来调查经验 +{amount}、疲劳减轻 {old - player['疲劳']:g}"}
            result["progression_notifications"].append(support)
            progression["support"] = support
            character["reputation_aid_receipts"] = (receipts + [aid_key])[-80:]
    result["progression_delta"] = progression
    return progression


def format_progression_for_ai(character: Dict) -> str:
    inventory = ensure_inventory_state(character)
    item_lines = [
        f"{item.get('name')}×{int(_number(item.get('quantity'), 1))}"
        for item in inventory.get("items", [])[-12:] if isinstance(item, dict)
    ]
    reputation = reputation_profile(character)
    relation_progress = character.get("relationship_progress", {}) or {}
    spellcards = character.get("spellcard_mastery", {}) or {}
    loadout = ensure_progression_profile(character)["loadout"]
    relations = [
        f"{name}:{value.get('stage', '未定')}({value.get('score', 0)})"
        for name, value in list(relation_progress.items())[-10:] if isinstance(value, dict)
    ]
    return "\n".join([
        "随身装备效果：" + ("；".join(equipment_effects(character)["sources"]) or "无"),
        "异变承接：" + str(character.get("incident_state", {}).get("variant", {}).get("summary") or "尚无旧轮次影响"),
        "持有物品：" + ("、".join(item_lines) if item_lines else "无"),
        "势力声望：" + (
            "、".join(
                f"{name}:{value['tier']}({value['value']})；{value['benefit']}"
                for name, value in reputation.items()
            ) if reputation else "尚未建立"
        ),
        "关系阶段：" + ("、".join(relations) if relations else "尚未建立"),
        "常用符卡栏：" + ("、".join(loadout) if loadout else "尚未配置；临场使用不受限制"),
        "符卡熟练：" + (
            "、".join(
                f"{name}:{value.get('tier', '初学')}Lv.{value.get('level', 1)}"
                for name, value in list(spellcards.items())[-8:]
                if isinstance(value, dict)
            )
            if spellcards else "尚未形成个人符卡记录"
        ),
    ])


REPUTATION_BENEFITS = {
    "敬仰": "会主动提供高价值情报、援助与更坦率的回应",
    "信赖": "更愿意协助调查、交换消息或提供日常便利",
    "友善": "初次交涉更自然，也更容易听到当地传闻",
    "中立": "按玩家本次行为正常回应",
    "疏远": "保持距离，但不会封锁地点或人物",
    "敌视": "会警惕或反驳玩家，但仍保留自由交涉与探索",
}


def reputation_profile(character: Dict) -> Dict:
    return {
        faction: {
            "value": value,
            "tier": _reputation_tier(_number(value, 0)),
            "benefit": REPUTATION_BENEFITS[_reputation_tier(_number(value, 0))],
            "gates_exploration": False,
        }
        for faction, value in (character.get("reputation", {}) or {}).items()
    }


def perform_inventory_action(
    character: Dict,
    *,
    action: str,
    item_name: str,
    npc_name: str = "",
) -> Dict:
    """Perform explicit local inventory actions without an AI round trip."""
    action = str(action or "").strip().lower()
    name = str(item_name or "").strip()
    if action not in ("use", "discard", "gift", "equip", "unequip"):
        raise ValueError("不支持的行囊操作")
    state = ensure_inventory_state(character)
    item = _find_item(state["items"], name)
    if not item or _number(item.get("quantity"), 0) < 1:
        raise ValueError("行囊中没有该物品")

    equipped = state.setdefault("equipped", [])
    result = {"action": action, "name": name, "quantity": 1, "player_state_delta": {}}
    if action == "equip":
        if not definition(item).get("equip"):
            raise ValueError(f"「{name}」没有可装备的随身效果，无法装备")
        if name not in equipped:
            if len(equipped) >= 4:
                raise ValueError("随身装备最多配置 4 件")
            equipped.append(name)
        result["message"] = f"已将「{name}」设为随身装备"
    elif action == "unequip":
        if name in equipped:
            equipped.remove(name)
        result["message"] = f"已卸下「{name}」"
    elif action == "use":
        if not _apply_known_item_effect(character, name, result):
            raise ValueError("该物品没有可直接使用的确定效果，可在行动中描述其他用法")
        _apply_inventory_updates(character, [{"action": "remove", "name": name, "quantity": 1}], result)
        result["message"] = f"已使用「{name}」"
    else:
        if action == "gift" and not npc_name.strip():
            raise ValueError("赠送物品时需要选择人物")
        _apply_inventory_updates(character, [{"action": "remove", "name": name, "quantity": 1}], result)
        if action == "gift":
            from backend.services.relationship_service import apply_relationship_delta
            from backend.services.npc_memory_service import record_npc_memories

            amount, reason = gift_response(character, npc_name.strip(), item)
            result["relationship"] = apply_relationship_delta(
                character, npc_name.strip(), amount, f"收到玩家赠送的{name}：{reason}"
            )
            record_npc_memories(character, [{"npc_name": npc_name.strip(), "summary": f"收到玩家赠送的{name}，{reason}", "tags": ["赠礼", "关系"], "attribution_status": "confirmed"}], "gift")
            result["message"] = f"已将「{name}」赠给{npc_name.strip()}（{reason}）"
        else:
            result["message"] = f"已丢弃「{name}」"

    result["equipped"] = list(state.get("equipped", []))
    history = state.setdefault("history", [])
    history.append({**result, "created_at": datetime.now().isoformat()})
    state["history"] = history[-80:]
    return result
