"""Gensokyo world services: shrine donation, location shops, NPC barter, travel, Aya News, and origin presets."""

from datetime import datetime
import hashlib
import logging
import uuid
from typing import Any, Dict, List, Optional

from backend.services.progression_service import ensure_inventory_state
from backend.services.item_effects import definition as item_definition, equipment_effects, EFFECT_LABELS

logger = logging.getLogger(__name__)


STAT_SOFT_CAP = 160.0


def _add_inventory_items(character: Dict, updates: List[Dict[str, Any]]) -> None:
    inventory = ensure_inventory_state(character)
    items = inventory.setdefault("items", [])
    capacity = int(float(inventory.get("capacity", 30) or 30))
    for upd in updates or []:
        name = str(upd.get("name") or "").strip()
        qty = int(upd.get("delta", upd.get("quantity", 1)) or 1)
        if not name or qty <= 0:
            continue
        existing = next((it for it in items if isinstance(it, dict) and it.get("name") == name), None)
        if existing:
            existing["quantity"] = int(float(existing.get("quantity", 0) or 0)) + qty
        else:
            if not character.get("gm_mode") and len(items) >= capacity:
                raise ValueError(f"行囊已满（上限 {capacity} 格），请先整理或使用部分物品")
            defn = item_definition(name)
            effect_desc = "；".join(
                [f"使用：{k} {v:+}" for k, v in defn.get("use", {}).items()]
                + [f"装备：{EFFECT_LABELS[k]} +{v}" for k, v in defn.get("equip", {}).items()]
            )
            items.append({
                "name": name,
                "quantity": qty,
                "category": "幻想乡道具",
                "description": str(upd.get("note") or ""),
                "definition_id": defn.get("id"),
                "effect_description": effect_desc,
                "equippable": bool(defn.get("equip")),
            })
from backend.services.life_simulation_service import (
    active_festival_for_day,
    ensure_life_state,
    is_full_moon_day,
    record_experience,
)
from backend.services.relationship_service import apply_relationship_delta


ORIGIN_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "outsider_shrine",
        "title": "外界迷途者",
        "subtitle": "在博丽神社鸟居下醒来，身怀外界直觉与好奇心",
        "badge": "调查+10 · 铜钱20 · 博丽神社",
        "starting_location": "博丽神社",
        "initial_spellcard": "灵光微闪",
        "description": "我是误入幻想乡的外界迷途者，在博丽神社鸟居下醒来，带着外界直觉、红茶与护身符札，渴望查清异变并结识幻想乡众人。",
        "profile_defaults": {
            "identity": "误入幻想乡的外界旅人",
            "personality": "冷静敏锐、乐于观察、对未知充满好奇",
            "background": "在薄雾散尽后于博丽神社境内的石阶醒来，随身带着外界笔记本与几片护身符札。",
        },
        "state_bonus": {"调查熟练度": 10, "灵力": 50, "结界共鸣": 40, "异变污染": 5},
        "currency": 20,
        "items": [
            {"name": "红茶", "delta": 2, "note": "随身携带的暖茶"},
            {"name": "护身符札", "delta": 1, "note": "神社阶梯旁拾得的灵符"},
        ],
        "reputation": {"博丽神社": 5},
        "relationships": {"博丽灵梦": "好奇(刚在神社醒来的外界来客)"},
    },
    {
        "id": "village_scholar",
        "title": "人里私塾学徒",
        "subtitle": "熟悉人间之里风土与传闻，擅长交涉与梳理线索",
        "badge": "交涉+12 · 铜钱35 · 人间之里",
        "starting_location": "人间之里",
        "initial_spellcard": "文墨护符",
        "description": "我是人间之里寺子屋出身的学徒，曾协助上白泽慧音整理地方志，熟悉人里风土与传闻，擅长交涉与收集线索。",
        "profile_defaults": {
            "identity": "寺子屋出身的人里书生",
            "personality": "温和有礼、善于倾听、条理分明",
            "background": "曾在人间之里的寺子屋协助上白泽慧音整理幻想乡地方志，熟悉各路商贩与妖怪传闻。",
        },
        "state_bonus": {"交涉熟练度": 12, "调查熟练度": 8, "灵力": 45, "结界共鸣": 35, "异变污染": 3},
        "currency": 35,
        "items": [
            {"name": "便当", "delta": 2, "note": "人里茶屋打包的便当"},
            {"name": "调查手册", "delta": 1, "note": "写满人里见闻的手抄本"},
        ],
        "reputation": {"人间之里": 15},
        "relationships": {"上白泽慧音": "友善(曾在寺子屋协助整理典籍)"},
    },
    {
        "id": "forest_magician",
        "title": "见习魔法使",
        "subtitle": "在魔法之森研习弹幕与魔导术，灵力充沛",
        "badge": "灵力68 · 弹幕+18 · 魔法之森",
        "starting_location": "魔法之森",
        "initial_spellcard": "星屑微弹",
        "description": "我是隐居在魔法之森边缘的见习魔法使，带着魔导书与灵力药，常与雾雨魔理沙切磋弹幕与魔法研究。",
        "profile_defaults": {
            "identity": "独居魔法之森边缘的见习魔法使",
            "personality": "直率好胜、痴迷魔法与绚丽弹幕",
            "background": "常在魔法之森采摘光蘑菇、借阅魔导书，偶尔会去雾雨魔法店或人偶馆串门切磋弹幕。",
        },
        "state_bonus": {"灵力": 68, "弹幕熟练度": 18, "调查熟练度": 6, "结界共鸣": 42, "异变污染": 8},
        "currency": 18,
        "items": [
            {"name": "魔导书", "delta": 1, "note": "入门魔导笔记"},
            {"name": "灵力药", "delta": 1, "note": "自调魔力药水"},
            {"name": "研究笔记", "delta": 1, "note": "未整理完的弹幕构想"},
        ],
        "reputation": {"魔法之森": 12},
        "relationships": {"雾雨魔理沙": "友善(魔法之森的同好邻居)"},
    },
    {
        "id": "moriya_acolyte",
        "title": "守矢见习祝官",
        "subtitle": "来自妖怪之山守矢神社，深谙结界共鸣与风祝祈祷",
        "badge": "结界58 · 早苗友善 · 守矢神社",
        "starting_location": "守矢神社",
        "initial_spellcard": "清风祈阵",
        "description": "我是妖怪之山守矢神社的见习祝官，与东风谷早苗一同修行风祝祈祷与结界术，奉命下山调查异变。",
        "profile_defaults": {
            "identity": "守矢神社见习祝官",
            "personality": "认真负责、充满干劲、敬畏神明与风土",
            "background": "在妖怪之山山顶的守矢神社修行祈祷与结界术，奉命下山体察幻想乡异变。",
        },
        "state_bonus": {"结界共鸣": 58, "灵力": 60, "交涉熟练度": 8, "异变污染": 2},
        "currency": 25,
        "items": [
            {"name": "御守", "delta": 1, "note": "守矢神社的护身御守"},
            {"name": "御札", "delta": 1, "note": "祈风灵符"},
        ],
        "reputation": {"守矢神社": 15},
        "relationships": {"东风谷早苗": "友善(同在守矢神社修行的伙伴)"},
    },
    {
        "id": "tainted_hanyou",
        "title": "异变染身的半妖",
        "subtitle": "生于雾之湖畔的半妖，弹幕犀利却背负异变污染张力",
        "badge": "弹幕22 · 高张力 · 雾之湖",
        "starting_location": "雾之湖",
        "initial_spellcard": "妖雾碎波",
        "description": "我是栖身雾之湖畔、被异变余波侵染的半妖，身手敏捷、弹幕犀利，但时刻需要化解体内躁动的异变污染。",
        "profile_defaults": {
            "identity": "被结界余波侵染的雾之湖半妖",
            "personality": "外冷内热、警觉敏感、渴望掌控自身力量",
            "background": "常年栖身于雾之湖畔，体内流动着微弱却躁动的妖力，异变爆发时比常人更早感受到灵气失衡。",
        },
        "state_bonus": {"弹幕熟练度": 22, "灵力": 64, "生存熟练度": 10, "结界共鸣": 45, "异变污染": 22},
        "currency": 15,
        "items": [
            {"name": "急救药", "delta": 1, "note": "备用草药绷带"},
            {"name": "轻便木屐", "delta": 1, "note": "适合林间赶路的木屐"},
        ],
        "reputation": {"雾之湖": 10},
        "relationships": {"琪露诺": "好奇(经常在湖边碰面的半妖邻居)"},
    },
    {
        "id": "onmyoji_traveler",
        "title": "游历见习阴阳师",
        "subtitle": "能窥见结界裂隙与灵脉流动，擅长符纸净化与稳健应对",
        "badge": "结界52 · 灵力58 · 博丽神社",
        "starting_location": "博丽神社",
        "initial_spellcard": "破邪四方符",
        "description": "我是擅长符纸与净化术的见习阴阳师，能辨识结界裂隙与异变灵脉，正沿着博丽大结界游历修行。",
        "profile_defaults": {
            "identity": "游历幻想乡的见习阴阳师",
            "personality": "认真沉稳、讲究礼节、对亲密话题略显青涩",
            "background": "随身携带朱砂笔与灵符，能看见常人难以察觉的结界波动与异变残响。",
        },
        "state_bonus": {"结界共鸣": 52, "灵力": 58, "弹幕熟练度": 14, "异变污染": 0},
        "currency": 22,
        "items": [
            {"name": "御札", "delta": 1, "note": "亲手绘制的净化御札"},
            {"name": "神社茶叶", "delta": 1, "note": "旅途备用的清茶"},
        ],
        "reputation": {"博丽神社": 8},
        "relationships": {"博丽灵梦": "好奇(略懂结界术的同行旅人)"},
    },
    {
        "id": "moon_fugitive",
        "title": "月都流亡者",
        "subtitle": "流落迷途竹林的月之来客，与永远亭存在微妙渊源",
        "badge": "调查+12 · 永琳好奇 · 永远亭",
        "starting_location": "永远亭",
        "initial_spellcard": "静月残影",
        "description": "我是从月之都流落至幻想乡的来客，掌握微弱月术与灵药常识，在永远亭附近醒来并与竹林众人产生牵引。",
        "profile_defaults": {
            "identity": "流落幻想乡的月之来客",
            "personality": "冷静克制、警惕却重情义、对地上日常暗怀好奇",
            "background": "因故脱离月之都流落至迷途竹林深处，随身留有月药配方碎片与几份药草。",
        },
        "state_bonus": {"调查熟练度": 12, "灵力": 62, "生存熟练度": 8, "结界共鸣": 44, "异变污染": 4},
        "currency": 24,
        "items": [
            {"name": "恢复药", "delta": 1, "note": "贴身备用的精制灵药"},
            {"name": "药材", "delta": 2, "note": "竹林沿途采收的草药"},
        ],
        "reputation": {"永远亭": 12},
        "relationships": {"八意永琳": "好奇(察觉到了月之气息的访客)"},
    },
]

ORIGIN_PRESET_MAP = {item["id"]: item for item in ORIGIN_PRESETS}


SHOP_CATALOGS: Dict[str, List[Dict[str, Any]]] = {
    "博丽神社": [
        {"id": "shrine_tea", "name": "神社茶叶", "price": 8, "desc": "恢复疲劳 -12，适合赠予喜茶之人"},
        {"id": "shrine_ofuda", "name": "御札", "price": 16, "desc": "可装备：符卡裁定 +8"},
        {"id": "shrine_charm", "name": "御守", "price": 18, "desc": "可装备：战斗伤势减免 +3"},
    ],
    "人间之里": [
        {"id": "village_bento", "name": "便当", "price": 10, "desc": "恢复疲劳 -12，人里茶屋招牌"},
        {"id": "village_ingredient", "name": "食材", "price": 6, "desc": "用于制作便当的新鲜食材"},
        {"id": "village_medicine", "name": "急救药", "price": 14, "desc": "恢复伤势 -20"},
        {"id": "village_boots", "name": "轻便木屐", "price": 24, "desc": "可装备：赶路疲劳减免 +2"},
        {"id": "village_book", "name": "调查手册", "price": 22, "desc": "可装备：调查经验 +2"},
    ],
    "永远亭": [
        {"id": "eientei_med", "name": "恢复药", "price": 12, "desc": "八意永琳调配的伤药（伤势 -20）"},
        {"id": "eientei_spirit", "name": "灵力药", "price": 15, "desc": "补充灵力 +15"},
        {"id": "eientei_herb", "name": "药材", "price": 7, "desc": "竹林精炼药材，可用于配药或赠礼"},
    ],
    "雾雨魔法店": [
        {"id": "magic_book", "name": "魔导书", "price": 24, "desc": "可装备：调查经验 +2"},
        {"id": "magic_spirit", "name": "灵力药", "price": 14, "desc": "补充灵力 +15"},
        {"id": "magic_hakkero", "name": "迷你八卦炉", "price": 45, "desc": "可装备：符卡裁定 +12，灵力消耗减免 +2"},
    ],
    "魔法之森": [
        {"id": "forest_book", "name": "魔导书", "price": 24, "desc": "可装备：调查经验 +2"},
        {"id": "forest_spirit", "name": "灵力药", "price": 14, "desc": "补充灵力 +15"},
    ],
    "守矢神社": [
        {"id": "moriya_charm", "name": "护身符", "price": 16, "desc": "可装备：战斗伤势减免 +3"},
        {"id": "moriya_sake", "name": "御神酒", "price": 18, "desc": "补充灵力 +15"},
    ],
}

BARTER_ITEM_MAP = {
    "御札": ("御札", 10),
    "魔法素材": ("灵力药", 12),
    "药材": ("恢复药", 10),
    "茶点": ("点心", 8),
    "研究笔记": ("研究笔记", 12),
    "人偶": ("手作人偶", 14),
}

OMIKUJI_TABLE = [
    ("大吉", "清风拂过注连绳，灵脉顺畅！额外恢复灵力 +8。", {"灵力": 8, "结界共鸣": 3}),
    ("中吉", "神社铃声清越，心境渐明。疲劳 -8。", {"疲劳": -8, "结界共鸣": 2}),
    ("小吉", "茶香袅袅，今日宜与旧识叙旧。结界共鸣 +2。", {"结界共鸣": 2}),
    ("末吉", "风中带着一丝微弱异变气息，切莫大意。调查直觉微涨。", {"灵力": 4}),
]

REGION_GROUPS = {
    "博丽神社": "shrine",
    "博丽神社后山": "shrine",
    "人间之里": "village",
    "命莲寺": "village",
    "雾之湖": "lake",
    "红魔馆": "lake",
    "魔法之森": "forest",
    "雾雨魔法店": "forest",
    "迷途竹林": "bamboo",
    "永远亭": "bamboo",
    "妖怪之山": "mountain",
    "守矢神社": "mountain",
    "白玉楼": "nether",
    "冥界": "nether",
    "地灵殿": "underground",
    "旧地狱": "underground",
}

HIGH_DANGER_SCENES = {"红魔馆", "魔法之森", "迷途竹林", "地灵殿", "旧地狱", "妖怪之山", "梦境世界"}


def get_origin_presets() -> List[Dict[str, Any]]:
    return [{**item, "name": item.get("title", "")} for item in ORIGIN_PRESETS]


def apply_origin_preset(character_data: Dict[str, Any], profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    preset_id = str(profile.get("origin_preset") or "").strip()
    preset = ORIGIN_PRESET_MAP.get(preset_id)
    if not preset:
        return None
    if not character_data.get("gm_mode"):
        state = character_data.setdefault("player_state", {})
        for key, value in preset.get("state_bonus", {}).items():
            state[key] = value
    inventory = ensure_inventory_state(character_data)
    inventory["currency"] = float(inventory.get("currency", 0) or 0) + float(preset.get("currency", 0) or 0)
    if preset.get("items"):
        _add_inventory_items(character_data, preset["items"])
    rep = character_data.setdefault("reputation", {})
    for faction, amount in preset.get("reputation", {}).items():
        rep[faction] = float(rep.get(faction, 0) or 0) + float(amount)
    rel_map = character_data.setdefault("relationships_map", {})
    rel_prog = character_data.setdefault("relationship_progress", {})
    for npc_name, attitude in preset.get("relationships", {}).items():
        rel_map[npc_name] = attitude
        rel_prog[npc_name] = {
            "score": 25 if "友善" in attitude else 12,
            "stage": "友善" if "友善" in attitude else "好奇",
            "attitude": attitude,
            "reason": "初始出身渊源",
            "updated_at": datetime.now().isoformat(),
        }
    if preset.get("initial_spellcard"):
        loadout = character_data.setdefault("spellcard_loadout", [])
        if isinstance(loadout, list) and preset["initial_spellcard"] not in loadout:
            loadout.insert(0, preset["initial_spellcard"])
    return preset


SEASONS = (
    {"id": "spring", "name": "春", "label": "花信春风", "weathers": ("晴朗", "樱吹雪", "阵雨", "浓雾")},
    {"id": "summer", "name": "夏", "label": "蝉鸣盛夏", "weathers": ("晴朗", "阵雨", "浓雾", "晴朗")},
    {"id": "autumn", "name": "秋", "label": "红叶清秋", "weathers": ("晴朗", "浓雾", "阵雨", "晴朗")},
    {"id": "winter", "name": "冬", "label": "霜雪寒冬", "weathers": ("寒雪", "晴朗", "浓雾", "寒雪")},
)

WEATHER_META = {
    "晴朗": {"css": "clear", "travel_fatigue_mod": 0, "duel_bonus": 0, "note": "天光澄澈，适合远行与调查"},
    "浓雾": {"css": "fog", "travel_fatigue_mod": 1, "duel_bonus": 2, "note": "雾霭弥漫，隐匿与擦弹更易借势"},
    "樱吹雪": {"css": "sakura", "travel_fatigue_mod": -1, "duel_bonus": 1, "note": "落英缤纷，结界灵气轻盈舒畅"},
    "阵雨": {"css": "rain", "travel_fatigue_mod": 1, "duel_bonus": 0, "note": "山雨淅沥，赶路稍费脚力"},
    "寒雪": {"css": "snow", "travel_fatigue_mod": 1, "duel_bonus": 2, "note": "飞雪微寒，冰霜与结界系弹幕格外清冽"},
    "绯想天异象": {"css": "scarlet_sky", "travel_fatigue_mod": 1, "duel_bonus": 3, "note": "绯云压境，幻想乡灵脉躁动，弹幕威势微增"},
}


def get_season_and_weather(character: Dict) -> Dict[str, Any]:
    """Deterministic 14-day four-season cycle and daily weather influenced by active incident."""
    day = max(1, int((character.get("time") or {}).get("current_day", 1) or 1))
    season_idx = ((day - 1) // 14) % 4
    season = SEASONS[season_idx]
    day_in_season = ((day - 1) % 14) + 1

    incident = character.get("incident_state") or {}
    inc_id = str(incident.get("id") or "")
    inc_status = str(incident.get("status") or "")
    inc_title = str(incident.get("title") or "")
    seed = int(hashlib.sha256(f"{day}:{season['id']}:{inc_id}".encode()).hexdigest()[:8], 16)

    weather = season["weathers"][seed % len(season["weathers"])]
    if inc_status == "active":
        if "红雾" in inc_title and seed % 2 == 0:
            weather = "浓雾"
        elif ("春雪" in inc_title or "妖妖梦" in inc_title) and seed % 2 == 0:
            weather = "寒雪"
        elif int(incident.get("escalation_level", 0) or 0) >= 2 and seed % 3 == 0:
            weather = "绯想天异象"

    meta = WEATHER_META.get(weather, WEATHER_META["晴朗"])
    return {
        "season_id": season["id"],
        "season": season["name"],
        "season_name": season["name"],
        "season_label": season["label"],
        "day_in_season": day_in_season,
        "weather": weather,
        "css": meta["css"],
        "css_filter": meta["css"],
        "travel_fatigue_mod": meta["travel_fatigue_mod"],
        "duel_bonus": meta["duel_bonus"],
        "note": meta["note"],
    }


def format_weather_context_for_ai(character: Dict) -> str:
    info = get_season_and_weather(character)
    return (
        f"当前节令：{info['season_name']}季第 {info['day_in_season']} 日（{info['season_label']}） · "
        f"天气：{info['weather']}（{info['note']}）。可在景物描摹与人物开场白中自然融入此刻季节与天象。"
    )


def time_period_for_hour(hour: float) -> str:
    h = float(hour or 0) % 24
    if 5 <= h < 9:
        return "morning"
    if 9 <= h < 17:
        return "day"
    if 17 <= h < 20:
        return "evening"
    return "night"


def _add_player_stat(character: Dict, key: str, delta: float, high: float = 100.0) -> float:
    state = character.setdefault("player_state", {})
    old = float(state.get(key, 0) or 0)
    effective_high = 999999.0 if character.get("gm_mode") else max(old, float(high))
    new = max(0.0, min(effective_high, old + delta))
    state[key] = int(new) if float(new).is_integer() else round(new, 2)
    return round(new - old, 2)


def _advance_character_time(character: Dict, hours: float) -> tuple[int, float]:
    time_info = character.setdefault("time", {})
    current_hour = float(time_info.get("current_hour", 8) or 8)
    current_day = int(time_info.get("current_day", 1) or 1)
    total_hour = current_hour + max(0.0, float(hours or 0.0))
    new_day = current_day + int(total_hour // 24)
    new_hour = round(total_hour % 24, 4)
    time_info["current_day"] = new_day
    time_info["current_hour"] = new_hour
    if time_info.get("anomaly_state") != "waiting" and hours > 0:
        remaining = float(time_info.get("chapter_time_remaining", 72) or 72)
        time_info["chapter_time_remaining"] = max(0.0, round(remaining - hours, 4))
    return new_day, new_hour


def _scene_present_npc_names(character: Dict, scene: str) -> set[str]:
    """Return canonical NPC names currently present in `scene`."""
    present: set[str] = set()
    hour = float((character.get("time") or {}).get("current_hour", 8) or 8)
    try:
        from backend.world_manager import get_locations_dir, get_npcs_dir
        from backend.location_manager import get_location_manager
        from backend.services.npc_identity_service import canonical_npc_name, load_npc_document
        from backend.services.npc_schedule_service import scheduled_location

        lm = get_location_manager(get_locations_dir())
        loc = lm.get_location_by_name(scene)
        scene_aliases = {scene}
        if loc:
            scene_aliases.add(loc.id)
            scene_aliases.add(loc.name)
            if getattr(loc, "type", None) == "region":
                for child in lm.get_all_locations().values():
                    if getattr(child, "parent", None) == loc.id:
                        scene_aliases.update((child.id, child.name))

        npc_index_path = get_npcs_dir() / "npc_index.json"
        if npc_index_path.exists():
            doc = load_npc_document(npc_index_path)
            for npc in doc.get("npcs", []):
                if not isinstance(npc, dict) or npc.get("dead") or npc.get("active") is False:
                    continue
                name = canonical_npc_name(str(npc.get("name") or "").strip())
                if not name:
                    continue
                default_loc = str(npc.get("location_id") or "")
                loc_obj = lm.get_location_by_name(default_loc) if default_loc else None
                default_scene = loc_obj.name if loc_obj else default_loc
                actual_scene, _ = scheduled_location(name, hour, default_scene, character)
                if actual_scene in scene_aliases or default_loc in scene_aliases or default_scene in scene_aliases:
                    present.add(name)
        for custom_npc in (character.get("custom_npcs") or []):
            if not isinstance(custom_npc, dict) or custom_npc.get("dead") or custom_npc.get("active") is False:
                continue
            cname = str(custom_npc.get("name") or "").strip()
            cloc = str(custom_npc.get("location_name") or custom_npc.get("location_id") or "").strip()
            if cname and cloc in scene_aliases:
                present.add(cname)
    except Exception:
        pass
    return present


def get_world_services_view(character: Dict) -> Dict[str, Any]:
    scene = str((character.get("status") or {}).get("current_scene") or "博丽神社")
    inventory = ensure_inventory_state(character)
    currency = float(inventory.get("currency", 0) or 0)
    life = ensure_life_state(character)
    day = int((character.get("time") or {}).get("current_day", 1) or 1)
    hour = float((character.get("time") or {}).get("current_hour", 8) or 8)
    festival = active_festival_for_day(day)
    full_moon = is_full_moon_day(day)
    flags = character.get("event_flags") or {}
    shrine_donated_today = bool(flags.get(f"shrine_donate_day:{day}")) and not character.get("gm_mode")

    season_weather = get_season_and_weather(character)
    from backend.services.progression_service import get_active_faction_perks, faction_shop_multiplier
    faction_mult = faction_shop_multiplier(character, scene)
    faction_discount_label = f"阵营 {int(round(faction_mult * 100))} 折" if faction_mult < 1.0 else ""

    is_festival_here = bool(festival and festival.get("scene") == scene)
    shop_items = []
    for entry in SHOP_CATALOGS.get(scene, []):
        orig_price = int(entry["price"])
        multiplier = 1.0
        labels = []
        if is_festival_here:
            multiplier *= 0.8
            labels.append("节庆 8 折")
        if faction_mult < 1.0:
            multiplier *= faction_mult
            labels.append(faction_discount_label)
        final_price = max(1, round(orig_price * multiplier)) if multiplier < 1.0 else orig_price
        shop_items.append({
            **entry,
            "original_price": orig_price,
            "price": final_price,
            "discounted": final_price < orig_price,
            "discount_label": " · ".join(labels),
        })

    present_npcs = _scene_present_npc_names(character, scene)
    barters = []
    for npc_name, stock in (life.get("npc_resources") or {}).items():
        if not isinstance(stock, dict):
            continue
        if present_npcs and npc_name not in present_npcs:
            continue
        for resource_name, qty in stock.items():
            if float(qty or 0) <= 0:
                continue
            item_name, price = BARTER_ITEM_MAP.get(resource_name, (resource_name, 10))
            barters.append({
                "npc_name": npc_name,
                "resource": resource_name,
                "available": int(qty),
                "item_name": item_name,
                "price": price,
                "in_scene": True,
            })

    return {
        "scene": scene,
        "day": day,
        "hour": hour,
        "period": time_period_for_hour(hour),
        "currency": int(currency) if currency.is_integer() else round(currency, 2),
        "shrine_available": scene in ("博丽神社", "守矢神社"),
        "shrine_donated_today": shrine_donated_today,
        "eientei_available": scene == "永远亭",
        "eientei_brew_available": scene == "永远亭",
        "stat_soft_cap": int(STAT_SOFT_CAP),
        "shop_items": shop_items,
        "npc_barters": barters[:12],
        "active_festival": festival,
        "is_full_moon": full_moon,
        "season_weather": season_weather,
        "faction_perks": get_active_faction_perks(character),
        "aya_news": list(character.get("aya_news") or [])[-10:],
    }


def perform_world_service_action(
    character: Dict,
    action: str,
    item_id: str = "",
    npc_name: str = "",
    amount: int = 10,
) -> Dict[str, Any]:
    scene = str((character.get("status") or {}).get("current_scene") or "博丽神社")
    inventory = ensure_inventory_state(character)
    currency = float(inventory.get("currency", 0) or 0)
    day = int((character.get("time") or {}).get("current_day", 1) or 1)
    festival = active_festival_for_day(day)
    delta: Dict[str, float] = {}

    if action == "shrine_donate":
        if scene not in ("博丽神社", "守矢神社"):
            raise ValueError("只有在博丽神社或守矢神社才能投塞钱祈愿")
        try:
            cost = int(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError("塞钱金额必须为整数") from exc
        if cost < 1 or cost > 100:
            raise ValueError("塞钱金额须在 1～100 铜钱之间")
        flags = character.setdefault("event_flags", {})
        donate_key = f"shrine_donate_day:{day}"
        if flags.get(donate_key) and not character.get("gm_mode"):
            raise ValueError("今日已在神社参拜祈愿过，明日再来投塞钱吧")
        if not character.get("gm_mode"):
            if currency < cost:
                raise ValueError(f"铜钱不足（需要 {cost}，当前 {int(currency)}）")
            inventory["currency"] = round(currency - cost, 2)
        flags[donate_key] = True
        _advance_character_time(character, 0.25)
        bonus_mult = 1.5 if (festival and festival.get("scene") == scene) else 1.0
        purify = -round((8 + cost * 0.4) * bonus_mult)
        resonance = round((4 + cost * 0.2) * bonus_mult)
        spirit = round((6 + cost * 0.4) * bonus_mult)
        delta["异变污染"] = _add_player_stat(character, "异变污染", purify, 100)
        delta["结界共鸣"] = _add_player_stat(character, "结界共鸣", resonance, STAT_SOFT_CAP)
        delta["灵力"] = _add_player_stat(character, "灵力", spirit, STAT_SOFT_CAP)

        seed = f"{character.get('character_id')}|{day}|{scene}|{cost}|{len(character.get('conversation_history', []))}"
        fortune_title, fortune_desc, fortune_bonus = OMIKUJI_TABLE[int(hashlib.sha256(seed.encode()).hexdigest()[:6], 16) % len(OMIKUJI_TABLE)]
        for stat_key, stat_val in fortune_bonus.items():
            high = STAT_SOFT_CAP if stat_key in ("灵力", "结界共鸣") else 100.0
            d = _add_player_stat(character, stat_key, stat_val, high)
            if d:
                delta[stat_key] = round(delta.get(stat_key, 0) + d, 2)

        rep = character.setdefault("reputation", {})
        rep[scene] = float(rep.get(scene, 0) or 0) + (2 if cost >= 10 else 1)
        if festival and festival.get("scene") == scene:
            _add_inventory_items(character, [{"name": "神社茶叶", "delta": 1, "note": "神社节庆赠茶"}])
        summary = f"在{scene}赛钱箱投入 {cost} 铜钱祈愿（耗时15分钟），抽中【{fortune_title}】——{fortune_desc}"
        return {
            "action": action,
            "fortune": fortune_title,
            "summary": summary,
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "buy_item":
        from backend.services.progression_service import faction_shop_multiplier
        catalog = SHOP_CATALOGS.get(scene, [])
        entry = next((item for item in catalog if item["id"] == item_id or item["name"] == item_id), None)
        if not entry:
            raise ValueError(f"当前地点（{scene}）没有出售该物品")
        festival_mult = 0.8 if (festival and festival.get("scene") == scene) else 1.0
        faction_mult = faction_shop_multiplier(character, scene)
        price = max(1, round(entry["price"] * festival_mult * faction_mult))
        if not character.get("gm_mode") and currency < price:
            raise ValueError(f"铜钱不足（需要 {price}，当前 {int(currency)}）")
        _add_inventory_items(character, [{"name": entry["name"], "delta": 1, "note": f"购自{scene}"}])
        if not character.get("gm_mode"):
            inventory["currency"] = round(currency - price, 2)
        return {
            "action": action,
            "item": entry["name"],
            "price": price,
            "original_price": entry["price"],
            "summary": f"在{scene}花费 {price} 铜钱购得「{entry['name']}」。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "eientei_purify":
        if scene != "永远亭":
            raise ValueError("只有在永远亭才能接受八意永琳的诊治与净化")
        items = inventory.get("items", [])
        herb = next((it for it in items if it.get("name") == "药材" and float(it.get("quantity", 0) or 0) >= 1), None)
        paid_desc = ""
        if herb:
            fee = 8
            if not character.get("gm_mode"):
                if currency < fee:
                    raise ValueError(f"诊费不足（自备药材时仍需 {fee} 铜钱诊费，当前 {int(currency)}）")
                inventory["currency"] = round(currency - fee, 2)
            herb["quantity"] = float(herb["quantity"]) - 1
            if herb["quantity"] <= 0:
                items.remove(herb)
            paid_desc = f"以药材×1 与诊费 {fee} 铜钱"
        else:
            fee = 16
            if not character.get("gm_mode"):
                if currency < fee:
                    raise ValueError(f"诊费不足（需要 药材×1+8铜钱 或 {fee} 铜钱）")
                inventory["currency"] = round(currency - fee, 2)
            paid_desc = f"以诊费 {fee} 铜钱"
        _advance_character_time(character, 0.5)
        delta["受伤"] = _add_player_stat(character, "受伤", -25, 100)
        delta["异变污染"] = _add_player_stat(character, "异变污染", -15, 100)
        delta["疲劳"] = _add_player_stat(character, "疲劳", -10, 100)
        return {
            "action": action,
            "summary": f"{paid_desc}接受了永远亭的药理诊治（耗时30分钟），伤势、疲劳与异变污染明显缓解。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "eientei_brew":
        if scene != "永远亭":
            raise ValueError("只有在永远亭才能委托配制恢复药")
        items = inventory.get("items", [])
        herb = next((it for it in items if it.get("name") == "药材" and float(it.get("quantity", 0) or 0) >= 2), None)
        if not herb and not character.get("gm_mode"):
            raise ValueError("炼药委托需要至少 2 份「药材」")
        _add_inventory_items(character, [{"name": "恢复药", "delta": 1, "note": "永远亭炼药委托"}])
        if herb and not character.get("gm_mode"):
            herb["quantity"] = float(herb["quantity"]) - 2
            if herb["quantity"] <= 0:
                items.remove(herb)
        _advance_character_time(character, 0.25)
        return {
            "action": action,
            "item": "恢复药",
            "summary": "在永远亭以药材×2 委托调配出「恢复药」×1（耗时15分钟）。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "npc_barter":
        present_npcs = _scene_present_npc_names(character, scene)
        if present_npcs and npc_name not in present_npcs:
            raise ValueError(f"{npc_name}目前不在{scene}，请先前往对方所在地点再进行互惠交换")
        life = ensure_life_state(character)
        stock = (life.get("npc_resources") or {}).get(npc_name)
        if not isinstance(stock, dict) or not stock.get(item_id):
            raise ValueError(f"{npc_name}目前手头没有可交换的「{item_id}」")
        out_item, price = BARTER_ITEM_MAP.get(item_id, (item_id, 10))
        if not character.get("gm_mode") and currency < price:
            raise ValueError(f"铜钱不足（需要 {price} 铜钱作为答谢）")
        _add_inventory_items(character, [{"name": out_item, "delta": 1, "note": f"与{npc_name}交换"}])
        if not character.get("gm_mode"):
            inventory["currency"] = round(currency - price, 2)
        stock[item_id] = max(0, int(stock[item_id]) - 1)
        if stock[item_id] <= 0:
            del stock[item_id]
        apply_relationship_delta(character, npc_name, 2, f"互惠交换了{out_item}")
        return {
            "action": action,
            "item": out_item,
            "summary": f"与在场的{npc_name}达成互惠交换，获得「{out_item}」×1（支付答谢 {price} 铜钱）。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "festival_activity":
        if not festival:
            raise ValueError("今天不是幻想乡节庆日")
        if festival.get("scene") != scene:
            raise ValueError(f"今日节庆「{festival['title']}」在{festival['scene']}举办，请先前往该地点")
        flags = character.setdefault("event_flags", {})
        fest_key = f"festival_done:{festival['id']}:{day}"
        if flags.get(fest_key):
            raise ValueError("今日的节庆庆典已经参加过了")
        flags[fest_key] = True
        delta["疲劳"] = _add_player_stat(character, "疲劳", -20, 100)
        delta["灵力"] = _add_player_stat(character, "灵力", 15, STAT_SOFT_CAP)
        delta["异变污染"] = _add_player_stat(character, "异变污染", -8, 100)
        inventory["currency"] = round(float(inventory.get("currency", 0) or 0) + 12, 2)
        record_experience(character, fest_key, festival["title"], [], scene, f"参加{festival['title']}，与幻想乡众人同乐")
        return {
            "action": action,
            "summary": f"你在{scene}尽情参加了「{festival['title']}」，身心舒畅并获得节庆贺礼 12 铜钱！",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    raise ValueError(f"不支持的世界服务操作：{action}")


def perform_travel(
    character: Dict,
    target_scene: str,
    tasks_data: Optional[Dict] = None,
    retreat_duel: bool = True,
) -> Dict[str, Any]:
    """Non-blocking Gensokyo travel with duel disengage, time/fatigue cost, and world/incident sync."""
    target = str(target_scene or "").strip()
    if not target:
        raise ValueError("目标地点不能为空")
    status = character.setdefault("status", {})
    if status.get("is_dead"):
        raise ValueError("角色当前处于昏迷/死亡状态，请先执行救护休养或回溯历史后再行旅")
    origin = str(status.get("current_scene") or "博丽神社")
    if origin == target:
        time_info = character.setdefault("time", {})
        hour = float(time_info.get("current_hour", 8) or 8)
        day = int(time_info.get("current_day", 1) or 1)
        return {
            "moved": False,
            "from_scene": origin,
            "to_scene": target,
            "time_cost": 0,
            "fatigue_delta": 0,
            "period": time_period_for_hour(hour),
            "is_full_moon": is_full_moon_day(day),
            "active_festival": active_festival_for_day(day),
            "travel_note": f"你本就在{target}。",
            "danger_note": "",
            "retreat_note": "",
        }

    active_duel = character.get("active_duel")
    retreat_note = ""
    if isinstance(active_duel, dict) and active_duel.get("status") == "active":
        if not retreat_duel:
            raise ValueError("当前正处于符卡对决中，请先结束对决或选择停战撤离后再移动")
        opponent = str(active_duel.get("opponent") or "对手")
        character["active_duel"] = None
        character["duel_preparation"] = None
        retreat_note = f"你主动撤离并脱离了与{opponent}的符卡对决。"

    same_region = REGION_GROUPS.get(origin) and REGION_GROUPS.get(origin) == REGION_GROUPS.get(target)
    time_cost = 0.5 if same_region else 1.0

    new_day, new_hour = _advance_character_time(character, time_cost)

    state = character.setdefault("player_state", {})
    survival = float(state.get("生存熟练度", 0) or 0)
    equip = equipment_effects(character)["effects"]
    weather_info = get_season_and_weather(character)
    weather_fatigue_mod = int(weather_info.get("travel_fatigue_mod", 0) or 0)
    base_fatigue = (2 if same_region else 4) + weather_fatigue_mod
    fatigue_cost = 0 if character.get("gm_mode") else max(0, round(max(0, base_fatigue) * (1 - min(0.5, survival / 200.0))) - int(equip.get("travel_reduction", 0)))
    fatigue_delta = _add_player_stat(character, "疲劳", fatigue_cost, 100) if fatigue_cost else 0

    period = time_period_for_hour(new_hour)
    full_moon = is_full_moon_day(new_day)
    festival = active_festival_for_day(new_day)
    danger_note = ""
    pollution_delta = 0.0
    if period == "night" and target in HIGH_DANGER_SCENES and not character.get("gm_mode"):
        if float(state.get("结界共鸣", 35) or 35) < 60:
            pollution_delta = _add_player_stat(character, "异变污染", 2, 100)
            danger_note = f"夜色深沉，{target}一带妖气翻涌，异变污染微增。"
        else:
            danger_note = f"夜色深沉，{target}一带妖气翻涌，但你的结界共鸣护住了心神。"
    elif full_moon and period == "night":
        danger_note = "今夜恰逢满月，月华洒落林间，妖怪与灵气格外活跃。"

    status["current_scene"] = target
    unlocked = character.setdefault("unlocked_locations", {})
    now_iso = datetime.now().isoformat()
    if target not in unlocked:
        unlocked[target] = {"status": "entered", "first_visited": now_iso}
    elif isinstance(unlocked[target], dict):
        unlocked[target]["status"] = "entered"
    character["last_played"] = now_iso

    # Synchronize incident threat escalation, offscreen NPC simulation, and calendar appointments
    incident_escalation = None
    try:
        from backend.services.incident_service import advance_incident_state, sync_incident_from_tasks
        from backend.services.life_simulation_service import advance_calendar
        from backend.services.npc_simulation_service import simulate_offscreen_npcs

        travel_sync: Dict[str, Any] = {"time_cost": 0, "player_state_delta": {}}
        if tasks_data is not None:
            sync_incident_from_tasks(character, tasks_data, travel_sync)
        advance_incident_state(character, travel_sync, f"行旅前往{target}", tasks_data or {})
        incident_escalation = travel_sync.get("incident_escalation")
        simulate_offscreen_npcs(character, elapsed_hours=time_cost)
        advance_calendar(character, target, [])
    except Exception:
        logger.warning("Travel world simulation sync failed for %s", target, exc_info=True)

    time_label = "30分钟" if time_cost < 1 else "1小时"
    period_cn = {"morning": "清晨", "day": "白昼", "evening": "黄昏", "night": "深夜"}[period]
    travel_note = f"〔足迹〕行至{target}（耗时{time_label} · {period_cn}）"
    if festival and festival.get("scene") == target:
        travel_note += f" · 今日恰逢「{festival['title']}」"
    if retreat_note:
        travel_note = f"{retreat_note}\n{travel_note}"

    news_issue = ensure_aya_news_edition(character)
    return {
        "moved": True,
        "from_scene": origin,
        "to_scene": target,
        "time_cost": time_cost,
        "fatigue_delta": fatigue_delta,
        "pollution_delta": pollution_delta,
        "period": period,
        "is_full_moon": full_moon,
        "season_weather": weather_info,
        "active_festival": festival,
        "travel_note": travel_note,
        "danger_note": danger_note,
        "retreat_note": retreat_note,
        "duel_retreated": bool(retreat_note),
        "incident_escalation": incident_escalation,
        "incident_state": character.get("incident_state"),
        "new_aya_news": news_issue,
    }


def recover_from_defeat(character: Dict, destination: str = "永远亭") -> Dict[str, Any]:
    """Touhou-style rescue loop: recover from defeat/fainting at Eientei or Hakurei Shrine."""
    dest = destination if destination in ("永远亭", "博丽神社") else "永远亭"
    status = character.setdefault("status", {})
    state = character.setdefault("player_state", {})
    is_fainted = (
        bool(status.get("is_dead"))
        or float(state.get("受伤", 0) or 0) >= 100
        or float(state.get("异变污染", 0) or 0) >= 100
    )
    if not is_fainted:
        raise ValueError("当前角色并未昏迷或退场，无需接受救护")

    inventory = ensure_inventory_state(character)
    currency = float(inventory.get("currency", 0) or 0)
    fee = 0 if character.get("gm_mode") else int(round(currency * 0.15))
    if fee > 0:
        inventory["currency"] = round(max(0.0, currency - fee), 2)

    _advance_character_time(character, 6.0)
    state["受伤"] = 35
    state["异变污染"] = min(float(state.get("异变污染", 0) or 0), 20)
    if float(state["异变污染"]).is_integer():
        state["异变污染"] = int(state["异变污染"])
    state["疲劳"] = min(float(state.get("疲劳", 0) or 0), 30)
    if float(state["疲劳"]).is_integer():
        state["疲劳"] = int(state["疲劳"])
    status["is_dead"] = False
    status["death_cause"] = None
    status["health"] = 65
    status["current_scene"] = dest
    character["active_duel"] = None
    character["duel_preparation"] = None

    now_iso = datetime.now().isoformat()
    unlocked = character.setdefault("unlocked_locations", {})
    unlocked.setdefault(dest, {"status": "entered", "first_visited": now_iso})
    if isinstance(unlocked.get(dest), dict):
        unlocked[dest]["status"] = "entered"
    character["last_played"] = now_iso

    try:
        from backend.services.life_simulation_service import advance_calendar
        from backend.services.npc_simulation_service import simulate_offscreen_npcs

        simulate_offscreen_npcs(character, elapsed_hours=6.0)
        advance_calendar(character, dest, [])
    except Exception:
        logger.warning("Defeat recovery simulation sync failed for %s", dest, exc_info=True)

    fee_text = f"（支付{fee}铜钱{'诊费' if dest == '永远亭' else '赛钱'}）" if fee > 0 else ""
    if dest == "永远亭":
        narration = (
            f"你在浓重的药草香中缓缓睁开眼。八意永琳放下手中的药杵，神色平静地替你调匀了最后一剂蓬莱草汤——"
            f"「昏倒在结界边上可不是明智之举。我已经帮你压住了伤势与异变污染，歇息六个时辰后便无大碍了。」"
            f"{fee_text}你重新振作起来，准备继续幻想乡的旅程。"
        )
    else:
        narration = (
            f"檐下风铃轻响，你醒来时正躺在博丽神社的走廊席垫上。博丽灵梦端着一杯温热的粗茶递过来，略带无奈地叹了口气——"
            f"「真是的，再怎么调查异变也别把自己折腾到昏过去啊。结界净化符已经给你贴好了，喝完茶就慢慢缓过来吧。」"
            f"{fee_text}你在鸟居的微风中重新恢复了行动能力。"
        )

    history = character.setdefault("conversation_history", [])
    history.append({
        "message_id": f"rescue_{uuid.uuid4().hex[:12]}",
        "role": "assistant",
        "speaker": "旁白",
        "content": narration,
        "scene": dest,
        "is_dead": False,
        "timestamp": now_iso,
        "game_hour": (character.get("time") or {}).get("current_hour", 8),
    })

    return {
        "destination": dest,
        "hours_elapsed": 6,
        "fee": fee,
        "currency": inventory["currency"],
        "narration": narration,
        "summary": narration,
        "is_dead": False,
        "player_state": dict(state),
    }


def ensure_aya_news_edition(character: Dict, force: bool = False) -> Optional[Dict[str, Any]]:
    """Publish a periodic 《文文。新闻》 extra every 2 in-game days or after incident resolution."""
    news_list = character.setdefault("aya_news", [])
    if not isinstance(news_list, list):
        news_list = []
        character["aya_news"] = news_list
    day = int((character.get("time") or {}).get("current_day", 1) or 1)
    incident = character.get("incident_state") or {}
    inc_id = str(incident.get("id") or "touhou_rift")
    inc_title = str(incident.get("title") or "结界裂隙异变")
    inc_status = str(incident.get("status") or "active")

    last_issue = news_list[-1] if news_list else None
    last_day = int((last_issue or {}).get("day", -99))
    resolved_trigger = (
        inc_status == "resolved"
        and not any(item.get("trigger_key") == f"resolved:{inc_id}" for item in news_list)
    )
    periodic_trigger = (day >= 2 and day - last_day >= 2) or (not news_list and day >= 1 and force)

    if not force and not resolved_trigger and not periodic_trigger:
        return None

    issue_no = len(news_list) + 1
    player_name = str((character.get("profile") or {}).get("name") or "旅人")
    scene = str((character.get("status") or {}).get("current_scene") or "博丽神社")
    spell_history = character.get("spellcard_history") or []

    if resolved_trigger:
        headline = f"【号外】{inc_title}圆满落幕！{player_name}获幻想乡多方称道"
        lead = (
            f"本报记者射命丸文直击现场！持续搅动幻想乡的「{inc_title}」已宣告平息。"
            f"{incident.get('resolution_summary') or '结界灵气已重归平稳。'}"
            + (f" 据传博丽神社近日将设下庆功宴，下一桩风声「{incident.get('next_incident_title')}」亦已在坊间流传。" if incident.get("next_incident_title") else "")
        )
        trigger_key = f"resolved:{inc_id}"
    else:
        progress = int(float(incident.get("investigation_progress", 0) or 0))
        threat = int(float(incident.get("threat_progress", 0) or 0))
        headline = f"【幻想乡速报】{inc_title}最新进展：调查度 {progress}%"
        lead = (
            f"第{day}日，本报记者于{scene}上空掠过时捕捉到最新动向——"
            f"外界来客{player_name}正活跃于异变一线（当前威胁态势 {threat}%）。"
        )
        if spell_history:
            last_battle = spell_history[-1]
            lead += f" 此前{player_name}以「{last_battle.get('spellcard_name', '无名符')}」迎战{last_battle.get('opponent', '强敌')}，战果为「{last_battle.get('outcome', '平分秋色')}」，弹幕光影堪称头条绝佳素材！"
        trigger_key = f"day:{day}:issue:{issue_no}"

    # Collect offscreen NPC gossip
    briefs: List[str] = []
    life = ensure_life_state(character)
    for npc_name, stock in list((life.get("npc_resources") or {}).items())[:2]:
        if isinstance(stock, dict) and stock:
            res_text = "、".join(f"{k}×{v}" for k, v in stock.items())
            briefs.append(f"据闻{npc_name}近日备下了不少{res_text}，有兴趣的旅人不妨登门互惠交换。")
    npc_sim = character.get("npc_simulation") or {}
    offscreen_log = npc_sim.get("events") or npc_sim.get("recent_events") or []
    location_manager = None
    for ev in offscreen_log[-2:]:
        if not isinstance(ev, dict):
            continue
        summary = str(ev.get("summary") or "").strip()
        if not summary:
            npc_name = str(ev.get("npc_name") or "").strip()
            location = str(ev.get("location") or "").strip()
            activity = str(ev.get("activity") or "").strip()
            if npc_name and activity:
                for sep in ("：", ":"):
                    prefix = f"{npc_name}{sep}"
                    if activity.startswith(prefix):
                        activity = activity[len(prefix):].strip()
                        break
            if location.startswith(("loc_", "region_")):
                try:
                    if location_manager is None:
                        from backend.location_manager import get_location_manager
                        from backend.world_manager import get_locations_dir
                        location_manager = get_location_manager(get_locations_dir())
                    resolved_loc = location_manager.get_location(location)
                    if resolved_loc is not None:
                        location = str(
                            resolved_loc.name if hasattr(resolved_loc, "name") else resolved_loc.get("name", "")
                        ).strip()
                except Exception:
                    logger.debug("Failed to resolve location id %s for Aya News", location, exc_info=True)
                if not location or location.startswith(("loc_", "region_")):
                    location = "幻想乡各地"
            if npc_name and activity:
                summary = f"{npc_name}在{location}{activity}" if location else f"{npc_name}{activity}"
        if summary:
            briefs.append(summary)
    if not briefs:
        briefs.append("博丽神社赛钱箱依旧清冷，灵梦似乎正期待有缘人前来参拜喝茶。")
        briefs.append("人间之里商贩透露，近来木屐与便当颇受四处调查异变的旅人欢迎。")

    festival = active_festival_for_day(day)
    if festival:
        briefs.append(f"节庆预告：今日恰逢「{festival['title']}」（{festival['scene']}），不容错过！")
    elif is_full_moon_day(day):
        briefs.append("天象提醒：今夜满月当空，永远亭与红魔馆一带妖力活跃，夜行请留心结界共鸣。")

    edition = {
        "issue_no": issue_no,
        "day": day,
        "headline": headline,
        "lead": lead,
        "briefs": briefs[:4],
        "author": "射命丸文",
        "trigger_key": trigger_key,
        "published_at": datetime.now().isoformat(),
        "read": False,
    }
    news_list.append(edition)
    character["aya_news"] = news_list[-20:]
    return edition
