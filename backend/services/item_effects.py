"""Explicit item effects; unknown custom items remain usable through narration."""

ITEMS = {
    "tea": {"names": ["茶", "红茶", "绿茶", "神社茶叶", "红魔特调红茶", "禅院清茶"], "use": {"疲劳": -12}, "tags": ["茶", "茶点"]},
    "food": {"names": ["饭团", "便当", "点心", "幽冥樱饼", "天狗风干柿"], "use": {"疲劳": -12}, "tags": ["食物", "茶点"]},
    "medicine": {"names": ["恢复药", "急救药", "绷带", "伤药", "小恢复药", "月都灵丹"], "use": {"受伤": -20}, "tags": ["药品"]},
    "spirit": {"names": ["灵力药", "御神酒", "魔力药", "蓬莱玉露", "地底灵火酒"], "use": {"灵力": 15}, "tags": ["灵力", "喧闹"]},
    "ofuda": {"names": ["御札", "灵符", "符纸", "护身符札"], "equip": {"battle_score": 8}, "tags": ["御札"]},
    "charm": {"names": ["御守", "护身符", "结界护符"], "equip": {"injury_reduction": 3}, "tags": ["御守"]},
    "boots": {"names": ["旅行鞋", "轻便木屐"], "equip": {"travel_reduction": 2}, "tags": ["旅行"]},
    "book": {"names": ["魔导书", "调查手册", "魔法书"], "equip": {"investigation_experience": 2}, "tags": ["书籍"]},
    "hakkero": {"names": ["八卦炉", "迷你八卦炉"], "equip": {"battle_score": 12, "spirit_reduction": 2}, "tags": ["魔法", "喧闹"]},
    "silver_watch": {"names": ["银质怀表"], "equip": {"battle_score": 10, "travel_reduction": 1}, "tags": ["茶", "魔法"]},
    "kappa_cloak": {"names": ["河童光学迷彩"], "equip": {"injury_reduction": 4, "travel_reduction": 2}, "tags": ["旅行", "科技"]},
    "third_eye_pendant": {"names": ["第三只眼挂坠"], "equip": {"investigation_experience": 4, "battle_score": 6}, "tags": ["书籍", "灵视"]},
    "myoren_beads": {"names": ["飞仓念珠"], "equip": {"injury_reduction": 4, "spirit_reduction": 2}, "tags": ["御守", "佛法"]},
    "roukan_tassel": {"names": ["楼观剑穗"], "equip": {"battle_score": 11}, "tags": ["御札", "剑术"]},
    "lunar_pestle": {"names": ["月兔玉杵护符"], "equip": {"spirit_reduction": 3, "injury_reduction": 3}, "tags": ["药品", "月华"]},
    "card_yinyang": {"names": ["能力卡「阴阳玉」"], "equip": {"battle_score": 14}, "tags": ["御札", "能力卡"]},
    "card_hakkero": {"names": ["能力卡「八卦炉星尘」"], "equip": {"battle_score": 12, "spirit_reduction": 3}, "tags": ["魔法", "能力卡"]},
    "card_watch": {"names": ["能力卡「时停怀表残片」"], "equip": {"battle_score": 10, "injury_reduction": 4}, "tags": ["茶", "能力卡"]},
    "card_tengu_fan": {"names": ["能力卡「疾风团扇」"], "equip": {"travel_reduction": 4, "investigation_experience": 3}, "tags": ["旅行", "能力卡"]},
    "card_hourai_box": {"names": ["能力卡「蓬莱药箱」"], "equip": {"injury_reduction": 5, "spirit_reduction": 2}, "tags": ["药品", "能力卡"]},
    "card_gap_mirror": {"names": ["能力卡「隙间万华镜」"], "equip": {"battle_score": 13, "investigation_experience": 3}, "tags": ["书籍", "能力卡"]},
    "herb": {"names": ["药材"], "tags": ["素材", "药品", "花"]},
    "flower": {"names": ["花束", "太阳花", "向日葵", "干花"], "tags": ["花", "素材"]},
    "research": {"names": ["研究笔记"], "tags": ["书籍", "魔法", "研究笔记"]},
    "doll": {"names": ["手作人偶"], "tags": ["手作", "人偶"]},
    "ingredient": {"names": ["食材"], "tags": ["食物", "素材", "食材"]},
}
EFFECT_LABELS = {"battle_score": "符卡裁定", "injury_reduction": "战斗伤势减免",
                 "travel_reduction": "旅行疲劳减免", "investigation_experience": "调查经验",
                 "spirit_reduction": "符卡灵力消耗减免"}
PREFERENCES = {
    "博丽灵梦": ["御札", "御守"], "雾雨魔理沙": ["书籍", "魔法"],
    "帕秋莉": ["书籍", "茶"], "帕秋莉·诺蕾姬": ["书籍", "茶"],
    "十六夜咲夜": ["茶"], "西行寺幽幽子": ["食物"], "八意永琳": ["药品"],
    "爱丽丝": ["魔法"], "爱丽丝·玛格特罗依德": ["魔法"], "东风谷早苗": ["御守"],
}


def definition(item):
    name = item.get("name", "") if isinstance(item, dict) else str(item)
    return next(({"id": key, **value} for key, value in ITEMS.items() if name in value["names"]), {})


def equipment_effects(character):
    inventory = character.get("inventory_state", {}) or {}
    equipped = set(inventory.get("equipped", []) or [])
    effects, sources = {}, []
    for item in inventory.get("items", []):
        if not isinstance(item, dict) or item.get("name") not in equipped or float(item.get("quantity", 1) or 0) <= 0:
            continue
        for key, value in definition(item).get("equip", {}).items():
            effects[key] = min(40, effects.get(key, 0) + value)
            sources.append(f"{item['name']}：{EFFECT_LABELS[key]} +{value}")
    return {"effects": effects, "sources": sources}


def gift_response(character, npc_name, item):
    from backend.services.npc_identity_service import canonical_npc_name
    from backend.services.relationship_dynamics_service import traits_for
    from backend.services.life_simulation_service import ensure_life_state, record_experience
    npc_name = canonical_npc_name(npc_name)
    day = int(character.get("time", {}).get("current_day", 1) or 1)
    log = character.setdefault("gift_history", [])
    repeats = sum(1 for entry in log if entry.get("npc_name") == npc_name and entry.get("day") == day)
    traits = traits_for(npc_name)
    tags = set(definition(item).get("tags", [])) | set(item.get("tags", []))
    if item.get("quality") == "粗劣":
        tags.add("粗劣")
    likes = tags & set(traits.get("likes", PREFERENCES.get(npc_name, [])))
    dislikes = tags & set(traits.get("dislikes", []))
    preferred = bool(likes)
    life = ensure_life_state(character)
    shared = any(any(person["npc_name"] == npc_name for person in event.get("participants", [])) for event in life["shared_experiences"])
    quality = 1 if item.get("quality") in ("精良", "上等", "手作") else -2 if item.get("quality") == "粗劣" else 0
    needed = traits.get("need") in tags
    base = -2 if dislikes else 4 + 2 * preferred + int(shared) + int(needed) + quality
    amount = round(base / (1 + repeats)) if repeats < 5 else 0
    reason = "投其所好" if preferred else "赠礼心意"
    if shared:
        reason += "、已有共同经历"
    if repeats:
        reason += "、今日已多次赠礼"
    if dislikes:
        reason = "不合对方喜好"
    if needed:
        reason += "、正好用得上"
    known = life["known_preferences"].setdefault(npc_name, {"likes": [], "dislikes": []})
    known["likes"] = sorted(set(known["likes"]) | likes)
    known["dislikes"] = sorted(set(known["dislikes"]) | dislikes)
    record_experience(character, f"gift:{npc_name}:{day}:{len(log)}:{item['name']}", "赠礼", [npc_name],
                      character.get("status", {}).get("current_scene", ""), f"赠送{item['name']}：{reason}", bond=amount > 0)
    log.append({"npc_name": npc_name, "day": day, "item": item["name"], "delta": amount, "reason": reason})
    character["gift_history"] = log[-200:]
    return amount, reason
