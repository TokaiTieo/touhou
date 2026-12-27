"""Gensokyo world services: shrine donation, location shops, NPC barter, travel, Aya News, and origin presets."""

from datetime import datetime
import hashlib
import logging
import uuid
from typing import Any, Dict, List, Optional

from backend.services.inventory_rules import has_free_slot, slot_limit
from backend.services.outings.rules import rest_stop
from backend.services.waymarks import marks as scenery, relay, tables, travel as roads
from backend.services.character_fields_service import adjust_player_stat, sync_derived_player_status
from backend.services.progression_service import ensure_inventory_state
from backend.services.item_effects import definition as item_definition, equipment_effects, EFFECT_LABELS
from backend.services.turn_service import advance_character_clock, format_time_cost, get_current_day, get_current_hour
from backend.utils.numbers import safe_float

logger = logging.getLogger(__name__)


STAT_SOFT_CAP = 160.0


def adjust_currency(character: Dict[str, Any], delta: float, *, allow_negative: bool = False) -> float:
    """Adjust player copper currency atomically with consistent rounding and optional zero floor."""
    inventory = ensure_inventory_state(character)
    current = safe_float(inventory.get("currency"), 0.0)
    updated = current + safe_float(delta, 0.0)
    if not allow_negative:
        updated = max(0.0, updated)
    updated = round(updated, 2)
    inventory["currency"] = updated
    return updated


def _add_inventory_items(character: Dict, updates: List[Dict[str, Any]]) -> None:
    inventory = ensure_inventory_state(character)
    items = inventory.setdefault("items", [])
    for upd in updates or []:
        name = str(upd.get("name") or "").strip()
        qty = int(upd.get("delta", upd.get("quantity", 1)) or 1)
        if not name or qty <= 0:
            continue
        existing = next((it for it in items if isinstance(it, dict) and it.get("name") == name), None)
        if existing:
            existing["quantity"] = int(float(existing.get("quantity", 0) or 0)) + qty
        else:
            if not has_free_slot(character):
                raise ValueError(f"行囊已满（上限 {slot_limit(inventory)} 格），请先整理或使用部分物品")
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
        "origin_type": "outsider",
        "opening": "薄雾散去，{name}在{place}的石阶上醒来。衣袋里多了一张回程车票，出发地和目的地都写着「这里」。\n\n你走下一级石阶，票面上的两个「这里」换了位置。山脚下传来第一声报时。",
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
        "origin_type": "resident",
        "opening": "{name}正在{place}的寺子屋里替乡志补最后一个地名。落笔的一刻，村口那座桥从地图上消失了。\n\n你推窗去看，桥还在。对岸站着个抱书的孩子，正朝你比划一个「回」字。",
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
        "origin_type": "resident",
        "opening": "{name}走出{place}的小屋，昨夜画在门槛上的防潮魔法阵竟长出了第二个圆。两个圆里各有一行你自己的脚印。\n\n你把一片光蘑菇放进右边的圆。左边亮了。屋外有人把一封信塞进门缝，又从里面抽了出去。",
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
        "origin_type": "resident",
        "opening": "清晨，{name}在{place}收拾祈愿用的纸签。一枚纸签背面写着下山的路，翻过来，正面也写着下山的路。\n\n你系上风铃，朝山脚走出第一步。背后的铃响了两声，像是另一个人先回到了这里。",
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
        "origin_type": "anomaly",
        "opening": "{name}在{place}掬起一捧水，掌心的倒影却迟了半拍。一直挥之不去的异变气息，今天竟比你先醒。\n\n你松开手，水里的影子还攥着拳。等它也肯松手时，湖面浮出一条细细的红线。",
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
        "reputation": {"红魔馆周边": 10},
        "relationships": {"琪露诺": "好奇(经常在湖边碰面的半妖邻居)"},
    },
    {
        "id": "onmyoji_traveler",
        "origin_type": "resident",
        "opening": "在{place}落脚的第一天，{name}用朱砂笔给裂开的旧御札补了一横。最后一滴朱砂从纸背坠落，在半空停住了。\n\n你循着那滴朱砂望去，鸟居两边各有一道笔锋。天地之间像夹着一张没有翻开的符纸。",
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
        "origin_type": "moon",
        "opening": "{name}在{place}廊下摊开从月都带来的残方。昨夜还缺了一角的纸，此刻像满月一样完整。\n\n新长出来的那一角写着药引：一滴故乡的露水。纸面凝出两滴。你第一次不确定故乡指的是哪里。",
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
        {"id": "eientei_elixir", "name": "蓬莱玉露", "price": 22, "desc": "上等灵液（灵力 +15，清神宁气）"},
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
    "红魔馆": [
        {"id": "scarlet_tea", "name": "红魔特调红茶", "price": 14, "desc": "女仆长秘制红茶（疲劳 -12，深得红魔馆喜爱）"},
        {"id": "scarlet_book", "name": "魔导书", "price": 24, "desc": "大图书馆复刻本（可装备：调查经验 +2）"},
        {"id": "scarlet_watch", "name": "银质怀表", "price": 52, "desc": "可装备：符卡裁定 +10，赶路疲劳减免 +1"},
    ],
    "妖怪之山": [
        {"id": "mountain_persimmon", "name": "天狗风干柿", "price": 10, "desc": "妖怪之山特产干果（疲劳 -12）"},
        {"id": "mountain_boots", "name": "轻便木屐", "price": 22, "desc": "可装备：赶路疲劳减免 +2"},
        {"id": "mountain_cloak", "name": "河童光学迷彩", "price": 56, "desc": "河童工坊杰作（可装备：伤势减免 +4，赶路疲劳减免 +2）"},
    ],
    "地灵殿": [
        {"id": "chireiden_sake", "name": "地底灵火酒", "price": 18, "desc": "炽热醇厚的旧地狱佳酿（灵力 +15）"},
        {"id": "chireiden_med", "name": "急救药", "price": 15, "desc": "旧都秘制药膏（伤势 -20）"},
        {"id": "chireiden_pendant", "name": "第三只眼挂坠", "price": 58, "desc": "可装备：调查经验 +4，符卡裁定 +6"},
    ],
    "命莲寺": [
        {"id": "myoren_tea", "name": "禅院清茶", "price": 10, "desc": "命莲寺禅茶（疲劳 -12）"},
        {"id": "myoren_charm", "name": "御守", "price": 16, "desc": "可装备：战斗伤势减免 +3"},
        {"id": "myoren_beads", "name": "飞仓念珠", "price": 54, "desc": "可装备：伤势减免 +4，灵力消耗减免 +2"},
    ],
    "虹龙洞集市": [
        {"id": "market_bento", "name": "便当", "price": 11, "desc": "集市现做热便当（疲劳 -12）"},
        {"id": "market_spirit", "name": "灵力药", "price": 16, "desc": "补充灵力 +15"},
        {"id": "market_notes", "name": "研究笔记", "price": 18, "desc": "旅商收录的弹幕与能力卡札记"},
    ],
    "白玉楼": [
        {"id": "nether_mochi", "name": "幽冥樱饼", "price": 12, "desc": "冥界名点（疲劳 -12，深得幽幽子喜爱）"},
        {"id": "nether_tea", "name": "神社茶叶", "price": 10, "desc": "清香花茶（疲劳 -12）"},
        {"id": "nether_tassel", "name": "楼观剑穗", "price": 50, "desc": "可装备：符卡裁定 +11"},
    ],
    "月之都": [
        {"id": "lunar_pill", "name": "月都灵丹", "price": 24, "desc": "月之秘方灵丹（伤势 -20）"},
        {"id": "lunar_elixir", "name": "蓬莱玉露", "price": 26, "desc": "月华精炼灵液（灵力 +15）"},
        {"id": "lunar_pestle", "name": "月兔玉杵护符", "price": 62, "desc": "可装备：灵力消耗减免 +3，伤势减免 +3"},
    ],
}

ABILITY_CARD_POOL: List[Dict[str, Any]] = [
    {"id": "card_yinyang", "name": "能力卡「阴阳玉」", "price": 120, "desc": "可装备：符卡裁定 +14（博丽巫女本源之力）"},
    {"id": "card_hakkero", "name": "能力卡「八卦炉星尘」", "price": 135, "desc": "可装备：符卡裁定 +12，灵力消耗减免 +3"},
    {"id": "card_watch", "name": "能力卡「时停怀表残片」", "price": 125, "desc": "可装备：符卡裁定 +10，伤势减免 +4"},
    {"id": "card_tengu_fan", "name": "能力卡「疾风团扇」", "price": 95, "desc": "可装备：赶路疲劳减免 +4，调查经验 +3"},
    {"id": "card_hourai_box", "name": "能力卡「蓬莱药箱」", "price": 115, "desc": "可装备：伤势减免 +5，灵力消耗减免 +2"},
    {"id": "card_gap_mirror", "name": "能力卡「隙间万华镜」", "price": 150, "desc": "可装备：符卡裁定 +13，调查经验 +3"},
]

ENGRAVING_TRAITS: Dict[str, Dict[str, Any]] = {
    "破阵": {"id": "破阵", "label": "破阵铭刻", "desc": "该符卡在决胜阶段额外获得 +5 裁定补正"},
    "回灵": {"id": "回灵", "label": "回灵铭刻", "desc": "施放该符卡时灵力消耗额外减免 3 点"},
    "擦弹增幅": {"id": "擦弹增幅", "label": "擦弹增幅", "desc": "每层擦弹层数额外提供 +3 决胜评分（上限 +9）"},
}

ENGRAVING_SCENES = ("雾雨魔法店", "守矢神社", "妖怪之山")


def get_rotating_ability_cards(day: int) -> List[Dict[str, Any]]:
    """Deterministic 7-day rotating stock of 3 rare ability cards at Rainbow Dragon Cave Market."""
    week_idx = max(0, (int(day or 1) - 1) // 7)
    n = len(ABILITY_CARD_POOL)
    start = (week_idx * 3) % n
    return [dict(ABILITY_CARD_POOL[(start + offset) % n]) for offset in range(3)]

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
    # 5 macro-regions matching worlds/world_touhou/locations/location_base.json (all 20 real locations, zero ghost names)
    "博丽神社": "reg_hakurei_village",
    "人间之里": "reg_hakurei_village",
    "命莲寺": "reg_hakurei_village",
    "神灵庙": "reg_hakurei_village",
    "雾之湖": "reg_lake_scarlet",
    "红魔馆": "reg_lake_scarlet",
    "雾雨魔法店": "reg_forest_bamboo",
    "魔法之森": "reg_forest_bamboo",
    "永远亭": "reg_forest_bamboo",
    "太阳花田": "reg_forest_bamboo",
    "妖怪之山": "reg_mountain_nether",
    "守矢神社": "reg_mountain_nether",
    "白玉楼": "reg_mountain_nether",
    "虹龙洞集市": "reg_mountain_nether",
    "地灵殿": "reg_underground_otherworld",
    "地狱": "reg_underground_otherworld",
    "月之都": "reg_underground_otherworld",
    "后户之国": "reg_underground_otherworld",
    "畜生界": "reg_underground_otherworld",
    "梦境世界": "reg_underground_otherworld",
}

HIGH_DANGER_SCENES = {"红魔馆", "魔法之森", "永远亭", "地灵殿", "地狱", "妖怪之山", "畜生界", "后户之国", "梦境世界"}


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
    adjust_currency(character_data, safe_float(preset.get("currency"), 0.0))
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
    "永夜满月": {"css": "full_moon", "travel_fatigue_mod": 0, "duel_bonus": 2, "note": "满月滞空不坠，月华与幻想系符卡共鸣增强"},
    "地热赤雾": {"css": "crimson_heat", "travel_fatigue_mod": 1, "duel_bonus": 2, "note": "地底热浪升腾，高爆发弹幕更具灼热威势"},
    "信仰骤风": {"css": "mountain_wind", "travel_fatigue_mod": 1, "duel_bonus": 2, "note": "山风呼啸卷起灵雾，神风与诱导弹幕顺势加速"},
}

INCIDENT_WEATHER_MAP: Dict[str, str] = {
    "touhou_rift": "绯想天异象",
    "scarlet_mist_echo": "浓雾",
    "eternal_night_fragment": "永夜满月",
    "phantom_spring_echo": "寒雪",
    "moriya_faith_storm": "信仰骤风",
    "underground_false_sun": "地热赤雾",
    "dream_leak": "浓雾",
    "hope_mask_resonance": "绯想天异象",
    "market_ownership": "樱吹雪",
    "animal_spirit_crossing": "地热赤雾",
    "backdoor_stage": "绯想天异象",
    "four_season_bloom": "樱吹雪",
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
    if inc_status == "active" and not incident.get("peace_mode"):
        esc_weather = str(incident.get("escalation_weather") or "").strip()
        mapped = INCIDENT_WEATHER_MAP.get(inc_id)
        if esc_weather and esc_weather in WEATHER_META:
            weather = esc_weather
        elif mapped:
            # Always trigger chapter signature weather on escalation >= 1 or 50% of active days;
            # Chapter 4 phantom_spring_echo ("反季樱花异变") reliably alternates spring snow ("寒雪") / cherry snow.
            if int(incident.get("escalation_level", 0) or 0) >= 1 or seed % 2 == 0:
                weather = mapped
            elif inc_id == "phantom_spring_echo":
                weather = "寒雪"
        elif "红雾" in inc_title and seed % 2 == 0:
            weather = "浓雾"
        elif ("春雪" in inc_title or "妖妖梦" in inc_title or "反季樱花" in inc_title) and seed % 2 == 0:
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
    return adjust_player_stat(character, key, delta, high=high)


def _advance_character_time(character: Dict, hours: float) -> tuple[int, float]:
    return advance_character_clock(character, hours)


def _scene_present_npc_names(character: Dict, scene: str) -> set[str]:
    """Return canonical NPC names currently present in `scene`."""
    present: set[str] = set()
    hour = get_current_hour(character, default=8.0)
    try:
        from backend.world_manager import get_locations_dir, get_npcs_dir
        from backend.location_manager import get_location_manager
        from backend.services.npc_identity_service import load_npc_document
        from backend.services.npc_schedule_service import scheduled_location, schedule_snapshot

        from backend.services.waymarks.visits import duties

        tables = schedule_snapshot()
        shifts = duties(character)
        aliases = tables.registry[2]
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
                name = str(npc.get("name") or "").strip()
                name = aliases.get(name, name)
                if not name:
                    continue
                default_loc = str(npc.get("location_id") or "")
                loc_obj = lm.get_location_by_name(default_loc) if default_loc else None
                default_scene = loc_obj.name if loc_obj else default_loc
                actual_scene, _ = scheduled_location(name, hour, default_scene, character, tables=tables, shifts=shifts)
                if actual_scene in scene_aliases:
                    present.add(name)
        for custom_npc in (character.get("custom_npcs") or []):
            if not isinstance(custom_npc, dict) or custom_npc.get("dead") or custom_npc.get("active") is False:
                continue
            cname = str(custom_npc.get("name") or "").strip()
            cloc = str(custom_npc.get("location_name") or custom_npc.get("location_id") or "").strip()
            if not cname or cname in tables.registry[1]:
                continue
            actual_scene, _ = scheduled_location(cname, hour, cloc, character, tables=tables, shifts=shifts)
            if actual_scene in scene_aliases:
                present.add(cname)
    except Exception as exc:
        from backend.utils.runtime_diagnostics import record_suppressed_error
        record_suppressed_error("world_economy.present_npc_names", exc)
    return present


def get_world_services_view(character: Dict) -> Dict[str, Any]:
    scene = str((character.get("status") or {}).get("current_scene") or "博丽神社")
    inventory = ensure_inventory_state(character)
    currency = float(inventory.get("currency", 0) or 0)
    life = ensure_life_state(character)
    day = get_current_day(character, default=1)
    hour = get_current_hour(character, default=8.0)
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
        if npc_name not in present_npcs:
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

    ability_cards = []
    if scene == "虹龙洞集市":
        for card in get_rotating_ability_cards(day):
            orig = int(card["price"])
            mult = (0.8 if is_festival_here else 1.0) * faction_mult
            final_p = max(1, round(orig * mult)) if mult < 1.0 else orig
            ability_cards.append({
                **card,
                "original_price": orig,
                "price": final_p,
                "discounted": final_p < orig,
            })

    eientei_mult = faction_shop_multiplier(character, "永远亭")
    engrave_fee = max(1, round(80 * faction_mult))
    banquet_fee = 60
    custom_gift_fee = 90
    scarlet_tea_fee = max(1, round(24 * faction_mult))
    myoren_sutra_fee = max(1, round(15 * faction_mult))
    kappa_workshop_fee = max(1, round(25 * faction_mult))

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
        "eientei_purify_fee": max(1, round(16 * eientei_mult)),
        "eientei_herb_fee": max(1, round(8 * eientei_mult)),
        "scarlet_tea_available": scene == "红魔馆",
        "scarlet_tea_fee": scarlet_tea_fee,
        "myoren_sutra_available": scene == "命莲寺",
        "myoren_sutra_fee": myoren_sutra_fee,
        "kappa_workshop_available": scene == "妖怪之山",
        "kappa_workshop_fee": kappa_workshop_fee,
        "engrave_available": scene in ENGRAVING_SCENES,
        "engrave_fee": engrave_fee,
        "engrave_traits": list(ENGRAVING_TRAITS.values()),
        "spellcard_engravings": dict(character.get("spellcard_engravings") or {}),
        "tea_banquet_fee": banquet_fee,
        "custom_gift_fee": custom_gift_fee,
        "ability_cards": ability_cards,
        "present_npcs": sorted(present_npcs),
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
    spellcard_name: str = "",
    trait: str = "",
) -> Dict[str, Any]:
    if (character.get("status") or {}).get("is_dead") is True:
        raise ValueError("角色当前处于重伤昏迷状态，无法进行地点服务或交易，请先接受救护休养")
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
            adjust_currency(character, -cost)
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

        from backend.utils.numbers import clamp as _clamp_bounds
        rep = character.setdefault("reputation", {})
        rep[scene] = _clamp_bounds(float(rep.get(scene, 0) or 0) + (2 if cost >= 10 else 1), -100.0, 100.0)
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
            adjust_currency(character, -price)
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
        from backend.services.progression_service import faction_shop_multiplier
        faction_mult = faction_shop_multiplier(character, "永远亭")
        items = inventory.get("items", [])
        herb = next((it for it in items if it.get("name") == "药材" and float(it.get("quantity", 0) or 0) >= 1), None)
        paid_desc = ""
        if herb:
            fee = max(1, round(8 * faction_mult))
            if not character.get("gm_mode"):
                if currency < fee:
                    raise ValueError(f"诊费不足（自备药材时仍需 {fee} 铜钱诊费，当前 {int(currency)}）")
                adjust_currency(character, -fee)
            herb["quantity"] = float(herb["quantity"]) - 1
            if herb["quantity"] <= 0:
                items.remove(herb)
            paid_desc = f"以药材×1 与诊费 {fee} 铜钱"
        else:
            fee = max(1, round(16 * faction_mult))
            if not character.get("gm_mode"):
                if currency < fee:
                    raise ValueError(f"诊费不足（需要 药材×1+{max(1, round(8 * faction_mult))}铜钱 或 {fee} 铜钱）")
                adjust_currency(character, -fee)
            paid_desc = f"以诊费 {fee} 铜钱"
        _advance_character_time(character, 0.5)
        delta["受伤"] = _add_player_stat(character, "受伤", -25, 100)
        delta["异变污染"] = _add_player_stat(character, "异变污染", -15, 100)
        delta["疲劳"] = _add_player_stat(character, "疲劳", -10, 100)
        return {
            "action": action,
            "fee": fee,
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
        removed_herb_index = None
        previous_herb_qty = None
        if herb and not character.get("gm_mode"):
            previous_herb_qty = herb["quantity"]
            herb["quantity"] = float(herb["quantity"]) - 2
            if herb["quantity"] <= 0:
                removed_herb_index = items.index(herb)
                items.pop(removed_herb_index)
        try:
            _add_inventory_items(character, [{"name": "恢复药", "delta": 1, "note": "永远亭炼药委托"}])
        except Exception:
            if herb and not character.get("gm_mode"):
                herb["quantity"] = previous_herb_qty
                if removed_herb_index is not None:
                    items.insert(removed_herb_index, herb)
            raise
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
        if npc_name not in present_npcs:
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
            adjust_currency(character, -price)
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
        adjust_currency(character, 12)
        record_experience(character, fest_key, festival["title"], [], scene, f"参加{festival['title']}，与幻想乡众人同乐")
        return {
            "action": action,
            "summary": f"你在{scene}尽情参加了「{festival['title']}」，身心舒畅并获得节庆贺礼 12 铜钱！",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "scarlet_tea_service":
        if scene != "红魔馆":
            raise ValueError("只有在红魔馆才能享用女仆长主持的红魔下午茶")
        from backend.services.progression_service import faction_shop_multiplier
        fee = max(1, round(24 * faction_shop_multiplier(character, "红魔馆")))
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"铜钱不足（需要 {fee}，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        _advance_character_time(character, 0.5)
        delta["疲劳"] = _add_player_stat(character, "疲劳", -24, 100)
        delta["灵力"] = _add_player_stat(character, "灵力", 14, STAT_SOFT_CAP)
        return {
            "action": action,
            "fee": fee,
            "summary": f"在红魔馆庭院支付 {fee} 铜钱享用了红茶与甜点茶席（耗时30分钟），疲劳大减且灵力充沛。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "myoren_sutra":
        if scene != "命莲寺":
            raise ValueError("只有在命莲寺才能静心抄经听讲")
        from backend.services.progression_service import faction_shop_multiplier
        fee = max(1, round(15 * faction_shop_multiplier(character, "命莲寺")))
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"香油钱不足（需要 {fee}，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        _advance_character_time(character, 0.5)
        delta["异变污染"] = _add_player_stat(character, "异变污染", -14, 100)
        delta["结界共鸣"] = _add_player_stat(character, "结界共鸣", 8, STAT_SOFT_CAP)
        delta["疲劳"] = _add_player_stat(character, "疲劳", -10, 100)
        return {
            "action": action,
            "fee": fee,
            "summary": f"在命莲寺添香油钱 {fee} 铜钱抄经听法（耗时30分钟），心境澄澈，异变污染消退。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "kappa_workshop":
        if scene != "妖怪之山":
            raise ValueError("只有在妖怪之山才能委托河童工坊保养法器")
        from backend.services.progression_service import faction_shop_multiplier
        fee = max(1, round(25 * faction_shop_multiplier(character, "妖怪之山")))
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"工坊费用不足（需要 {fee}，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        _advance_character_time(character, 0.5)
        delta["灵力"] = _add_player_stat(character, "灵力", 16, STAT_SOFT_CAP)
        delta["弹幕熟练度"] = _add_player_stat(character, "弹幕熟练度", 6, 999999)
        return {
            "action": action,
            "fee": fee,
            "summary": f"委托妖怪之山河童工坊（{fee} 铜钱）校准弹幕法器，灵力回充且弹幕熟练度提升。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "engrave_spellcard":
        if scene not in ENGRAVING_SCENES:
            raise ValueError(f"符卡灵力铭刻需在 {' / '.join(ENGRAVING_SCENES)} 进行")
        from backend.services.progression_service import faction_shop_multiplier
        fee = max(1, round(80 * faction_shop_multiplier(character, scene)))
        target_card = str(spellcard_name or item_id or "").strip()
        if not target_card:
            loadout = character.get("spellcard_loadout") or []
            target_card = str(loadout[0]).strip() if loadout else "灵符「基础弹幕」"
        chosen_trait = str(trait or "破阵").strip()
        if chosen_trait not in ENGRAVING_TRAITS:
            raise ValueError(f"不支持的铭刻副特性：{chosen_trait}（可选：{' / '.join(ENGRAVING_TRAITS)}）")
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"铭刻费用不足（需要 {fee} 铜钱，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        _advance_character_time(character, 0.5)
        engravings = character.setdefault("spellcard_engravings", {})
        engravings[target_card] = {
            "trait": chosen_trait,
            "desc": ENGRAVING_TRAITS[chosen_trait]["desc"],
            "engraved_at": datetime.now().isoformat(),
            "scene": scene,
        }
        return {
            "action": action,
            "spellcard_name": target_card,
            "trait": chosen_trait,
            "fee": fee,
            "summary": f"在{scene}花费 {fee} 铜钱为符卡「{target_card}」铭刻副特性【{chosen_trait}】——{ENGRAVING_TRAITS[chosen_trait]['desc']}。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "host_tea_banquet":
        fee = 60
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"宴请茶会费用不足（需要 {fee} 铜钱，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        _advance_character_time(character, 1.0)
        delta["疲劳"] = _add_player_stat(character, "疲劳", -22, 100)
        delta["结界共鸣"] = _add_player_stat(character, "结界共鸣", 6, STAT_SOFT_CAP)
        present = sorted(_scene_present_npc_names(character, scene))[:4]
        for guest in present:
            apply_relationship_delta(character, guest, 4, f"受邀参加{scene}幻想乡宴请茶会")
        if present:
            record_experience(
                character,
                f"tea_banquet:{scene}:{day}:{len(present)}",
                "幻想乡宴请茶会",
                present,
                scene,
                f"在{scene}设下茶席款待 {'、'.join(present)}",
                bond=True,
            )
        guest_text = f"（款待了 {'、'.join(present)}，好感与羁绊升温）" if present else "（独享一席清雅茶点，心神焕然一新）"
        return {
            "action": action,
            "fee": fee,
            "guests": present,
            "summary": f"在{scene}花费 {fee} 铜钱举办幻想乡宴请茶会{guest_text}。",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "custom_gift":
        target_npc = str(npc_name or "").strip()
        if not target_npc:
            raise ValueError("定制赠礼需要指定一位目标角色")
        from backend.services.npc_identity_service import canonical_npc_name, npc_registry
        from backend.services.relationship_dynamics_service import traits_for
        canonical = canonical_npc_name(target_npc)
        _, known_names, _, _ = npc_registry()
        custom_names = {
            str(item.get("name") or "").strip()
            for item in (character.get("custom_npcs") or [])
            if isinstance(item, dict) and item.get("name")
        }
        if canonical not in known_names and target_npc not in custom_names and canonical not in custom_names:
            raise ValueError(f"未找到角色「{target_npc}」，无法为其定制赠礼")
        fee = 90
        if not character.get("gm_mode"):
            if currency < fee:
                raise ValueError(f"定制赠礼费用不足（需要 {fee} 铜钱，当前 {int(currency)}）")
            adjust_currency(character, -fee)
        traits = traits_for(canonical)
        likes = list(traits.get("likes") or ["茶"])
        theme = likes[0]
        apply_relationship_delta(character, canonical, 8, f"收到投其所好的专属定制赠礼（{theme}主题）")
        life = ensure_life_state(character)
        known = life["known_preferences"].setdefault(canonical, {"likes": [], "dislikes": []})
        known["likes"] = sorted(set(known["likes"]) | {theme})
        record_experience(
            character,
            f"custom_gift:{canonical}:{day}:{len(life.get('shared_experiences', []))}",
            "定制赠礼",
            [canonical],
            scene,
            f"为{canonical}定制了「{theme}」主题专属礼物，令对方欣喜不已",
            bond=True,
        )
        return {
            "action": action,
            "npc_name": canonical,
            "theme": theme,
            "fee": fee,
            "summary": f"花费 {fee} 铜钱为{canonical}定制「{theme}」主题专属赠礼，对方好感大幅提升（+8）！",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    if action == "buy_ability_card":
        if scene != "虹龙洞集市":
            raise ValueError("只有在虹龙洞集市才能购入每周轮换的能力卡")
        from backend.services.progression_service import faction_shop_multiplier
        stock = get_rotating_ability_cards(day)
        card = next((c for c in stock if c["id"] == item_id or c["name"] == item_id), None)
        if not card:
            raise ValueError("本周虹龙洞集市未上架该能力卡")
        festival_mult = 0.8 if (festival and festival.get("scene") == scene) else 1.0
        faction_mult = faction_shop_multiplier(character, scene)
        price = max(1, round(card["price"] * festival_mult * faction_mult))
        if not character.get("gm_mode") and currency < price:
            raise ValueError(f"铜钱不足（需要 {price}，当前 {int(currency)}）")
        _add_inventory_items(character, [{"name": card["name"], "delta": 1, "note": "虹龙洞集市轮换能力卡"}])
        if not character.get("gm_mode"):
            adjust_currency(character, -price)
        return {
            "action": action,
            "item": card["name"],
            "price": price,
            "original_price": card["price"],
            "summary": f"在虹龙洞集市花费 {price} 铜钱购得稀有「{card['name']}」！",
            "currency": inventory["currency"],
            "state_delta": delta,
        }

    raise ValueError(f"不支持的世界服务操作：{action}")


def travel_hours(origin: str, target: str) -> float:
    """Shared by the travel command and pre-departure route previews."""
    if origin == target:
        return 0.0
    return 0.5 if REGION_GROUPS.get(origin) and REGION_GROUPS.get(origin) == REGION_GROUPS.get(target) else 1.0


def _apply_travel_cost(character, target, time_cost, marks, *, sheltered=False, calendar=None):
    """Clock and direct travel effects, shared by the preview and actual trip."""
    origin = (character.get("status") or {}).get("current_scene") or "博丽神社"
    same_region = travel_hours(origin, target) == 0.5

    new_day, new_hour = _advance_character_time(character, time_cost)

    state = character.setdefault("player_state", {})
    survival = safe_float(state.get("生存熟练度"), 0.0)
    equip = equipment_effects(character)["effects"]
    weather_info = get_season_and_weather(character)
    weather_fatigue_mod = int(weather_info.get("travel_fatigue_mod", 0) or 0)
    base_fatigue = (2 if same_region else 4) + weather_fatigue_mod
    fatigue_cost = 0 if character.get("gm_mode") else max(0, round(max(0, base_fatigue) * (1 - min(0.5, survival / 200.0))) - int(equip.get("travel_reduction", 0)))
    from backend.services.waymarks.market import pass_at

    lift = pass_at(character, target, calendar=calendar) if fatigue_cost and not sheltered else ""
    if sheltered or lift:
        fatigue_cost = 0
    stop = rest_stop(character, target) if not sheltered and not lift else ""
    if stop:
        fatigue_cost = max(0, fatigue_cost - 1)
    help_at = scenery.way_help(marks, origin, target) if fatigue_cost else ""
    if help_at:
        # Only claim savings the player can actually see, including the fatigue cap.
        room = max(0, 100 - safe_float(state.get("疲劳"), 0))
        saved = round(min(room, fatigue_cost) - min(room, fatigue_cost - 1), 2)
        fatigue_cost -= 1
        if not saved:
            help_at = ""
    fatigue_delta = _add_player_stat(character, "疲劳", fatigue_cost, 100) if fatigue_cost else 0

    period = time_period_for_hour(new_hour)
    full_moon = is_full_moon_day(new_day)
    danger_note = ""
    pollution_delta = 0.0
    if sheltered and period == "night" and target in HIGH_DANGER_SCENES:
        danger_note = "沿途有遮荫的结界，走夜路没有沾上污染。"
    elif period == "night" and target in HIGH_DANGER_SCENES and not character.get("gm_mode"):
        if safe_float(state.get("结界共鸣"), 35.0) < 60:
            pollution_delta = _add_player_stat(character, "异变污染", 2, 100)
            danger_note = f"夜色深沉，{target}一带妖气翻涌，异变污染微增。"
        else:
            danger_note = f"夜色深沉，{target}一带妖气翻涌，但你的结界共鸣护住了心神。"
    elif full_moon and period == "night":
        danger_note = "今夜恰逢满月，月华洒落林间，妖怪与灵气格外活跃。"

    return {
        "fatigue_delta": fatigue_delta, "pollution_delta": pollution_delta,
        **({"rest_stop": stop} if stop else {}),
        **({"market_lift": lift} if lift else {}),
        **({"way_help": help_at, "way_saved": saved} if help_at else {}),
        "period": period, "is_full_moon": full_moon, "season_weather": weather_info,
        "danger_note": danger_note,
    }


def _travel_time(character, origin, target, link, calendar=None):
    """A one-way sign applies to the ordinary route only, also after a reprint."""
    if link:
        return link["minutes"] / 60, None
    hours = travel_hours(origin, target) if target else 0
    arrow = relay.between(character, origin, target, calendar) if hours else None
    return (hours - arrow["minutes"] / 60 if arrow else hours), arrow


def preview_travel(character, target, *, marks=None, waymark=None, calendar=None):
    """Project direct arrival costs without running any world events or touching the save."""
    origin = (character.get("status") or {}).get("current_scene") or "博丽神社"
    link = roads.find(character, waymark, origin, target) if waymark is not None else None
    hours, arrow = _travel_time(character, origin, target, link, calendar)
    if not hours:
        return {"minutes": 0, "fatigue": 0, "pollution": 0}
    # Only the clock, player stats and derived status are mutable here.
    projected = {**character, "time": dict(character.get("time") or {}),
                 "player_state": dict(character.get("player_state") or {}),
                 "status": dict(character.get("status") or {})}
    direct = _apply_travel_cost(projected, target, hours, scenery.places(character) if marks is None else marks,
                                sheltered=bool(link and link["mode"] == "shade"), calendar=calendar)
    return {"minutes": round(hours * 60), "fatigue": direct["fatigue_delta"],
            "pollution": direct["pollution_delta"], "arrival_day": get_current_day(projected),
            "arrival_hour": get_current_hour(projected),
            **({"relay": arrow} if arrow else {}),
            **{k: direct[k] for k in ("rest_stop", "way_help", "way_saved", "market_lift") if k in direct}}


def _advance_arrival_calendar(character, scene):
    from backend.services.life_simulation_service import advance_calendar
    from backend.services.relationship_dynamics_service import absolute_hour

    # Most trips have no appointment to check. Never load the whole cast
    # just to expire an old invitation or to move the world clock forward.
    now = absolute_hour(character)
    pending = (character.get("life_state") or {}).get("appointments", [])
    due = any(item.get("status") in ("proposed", "scheduled") and item.get("scene") == scene
              and item["hour"] <= now <= item["hour"] + 2 for item in pending)
    present = _scene_present_npc_names(character, scene) if due else set()
    return advance_calendar(character, scene, present)


def _advance_journey_world(character, target, tasks_data, time_cost, action):
    from backend.services.incident_service import advance_incident_state, sync_incident_from_tasks
    from backend.services.npc_simulation_service import simulate_offscreen_npcs

    travel_sync: Dict[str, Any] = {"time_cost": 0, "player_state_delta": {}}
    if tasks_data is not None:
        sync_incident_from_tasks(character, tasks_data, travel_sync)
    advance_incident_state(character, travel_sync, action, tasks_data or {})
    incident_escalation = travel_sync.get("incident_escalation")
    simulate_offscreen_npcs(character, elapsed_hours=time_cost)
    met = _advance_arrival_calendar(character, target)
    return incident_escalation, met


def wait_step(character, tasks, hours):
    """Advance one shared waiting tick, without movement, fatigue refund or travel loot."""
    status = character.get("status") or {}
    if status.get("is_dead") or (character.get("active_duel") or {}).get("status") == "active":
        raise ValueError("请先接受救护或结束当前符卡对决，再在此等候。")
    scene = status.get("current_scene") or "博丽神社"
    _advance_character_time(character, hours)
    result = _advance_journey_world(character, scene, tasks, hours, "在原地等候")
    ensure_aya_news_edition(character)
    return result


def wait_in_place(character, tasks):
    escalation, met = wait_step(character, tasks, 0.5)
    scene = (character.get("status") or {}).get("current_scene") or "博丽神社"
    line = f"在{scene}等了半小时。"
    if met:
        line += "如约见到" + "、".join(met) + "。"
    if escalation:
        line += escalation["note"]
    return line


def perform_travel(
    character: Dict,
    target_scene: str,
    tasks_data: Optional[Dict] = None,
    retreat_duel: bool = True,
    waymark: str | None = None,
) -> Dict[str, Any]:
    """Non-blocking Gensokyo travel with duel disengage, time/fatigue cost, and world/incident sync."""
    target = str(target_scene or "").strip()
    if not target:
        raise ValueError("目标地点不能为空")
    status = character.setdefault("status", {})
    if status.get("is_dead"):
        raise ValueError("角色当前处于昏迷/死亡状态，请先执行救护休养或回溯历史后再行旅")
    origin = str(status.get("current_scene") or "博丽神社")
    link = roads.find(character, waymark, origin, target) if waymark is not None else None
    if origin == target:
        hour = get_current_hour(character, default=8.0)
        day = get_current_day(character, default=1)
        return {
            "moved": False,
            "met": [],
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
        if link or not retreat_duel:
            raise ValueError("当前正处于符卡对决中，请先结束对决或选择停战撤离后再移动")
        opponent = str(active_duel.get("opponent") or "对手")
        character["active_duel"] = None
        character["duel_preparation"] = None
        retreat_note = f"你主动撤离并脱离了与{opponent}的符卡对决。"

    time_cost, arrow = _travel_time(character, origin, target, link)
    marks = scenery.places(character)
    impact = _apply_travel_cost(character, target, time_cost, marks, sheltered=bool(link and link["mode"] == "shade"))
    period = impact["period"]
    festival = active_festival_for_day(get_current_day(character))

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
    met = []
    try:
        incident_escalation, met = _advance_journey_world(
            character, target, tasks_data, time_cost, f"行旅前往{target}"
        )
    except Exception:
        logger.warning("Travel world simulation sync failed for %s", target, exc_info=True)

    time_label = format_time_cost(time_cost)
    period_cn = {"morning": "清晨", "day": "白昼", "evening": "黄昏", "night": "深夜"}[period]
    travel_note = f"〔足迹〕行至{target}（耗时{time_label} · {period_cn}）"
    if impact.get("market_lift"):
        travel_note += f"\n〔赶集车〕凭{impact['market_lift']}的合印搭了一程，没添旅途疲劳。"
    if impact.get("rest_stop"):
        travel_note += f"\n〔歇脚〕又见「{impact['rest_stop']}」。"
    if festival and festival.get("scene") == target:
        travel_note += f" · 今日恰逢「{festival['title']}」"
    if link:
        news = roads.arrive(character, waymark, target)
        impact["via"] = link
        travel_note += f"\n〔{link['label']}〕途经「{link['title']}」。"
        if news:
            travel_note += f"\n〔第一趟〕{news}"
            impact["first_crossing"] = news
        elif link.get("table") and not link["table"]["opened"]:
            delivered = tables.deliver(character, waymark, target)
            if delivered:
                impact["tea_opened"] = delivered
                travel_note += (f"\n〔茶席开张〕你替{delivered['guest']}在{target}摆好「{delivered['name']}」。"
                                f"{delivered['outcome']}")
    if arrow:
        impact["relay"] = arrow
        travel_note += f"\n〔顺风签〕{arrow['guest']}的箭头朝着{target}。这一程快了一刻钟。"
        story = relay.arrive(character, arrow)
        if story:
            impact["relay_story"] = story
            travel_note += "\n〔草图背面〕" + story
    opened = None if link else scenery.discover(character, origin, target)
    if opened:
        travel_note += f"\n〔新风物〕{opened.view.title}。{opened.view.detail}"
    elif target in marks:
        place = marks[target]
        travel_note += f"\n〔风物〕{place.view.title}。{place.view.detail}"
    if impact.get("way_help"):
        travel_note += f"\n〔顺路〕{impact['way_help']}替你省下 {impact['way_saved']:g} 点旅途疲劳。"
    if retreat_note:
        travel_note = f"{retreat_note}\n{travel_note}"

    if met:
        travel_note += "\n〔如约相见〕" + "、".join(met)
    news_issue = ensure_aya_news_edition(character)
    return {
        "met": met,
        "moved": True,
        "from_scene": origin,
        "to_scene": target,
        "time_cost": time_cost,
        **impact,
        "active_festival": festival,
        "travel_note": travel_note,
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
        adjust_currency(character, -fee)

    _advance_character_time(character, 6.0)
    state["受伤"] = 35
    state["异变污染"] = min(safe_float(state.get("异变污染"), 0.0), 20.0)
    if float(state["异变污染"]).is_integer():
        state["异变污染"] = int(state["异变污染"])
    state["疲劳"] = min(safe_float(state.get("疲劳"), 0.0), 30.0)
    if float(state["疲劳"]).is_integer():
        state["疲劳"] = int(state["疲劳"])
    status["is_dead"] = False
    status["death_cause"] = None
    sync_derived_player_status(character)
    status["current_scene"] = dest
    character["active_duel"] = None
    character["duel_preparation"] = None

    now_iso = datetime.now().isoformat()
    unlocked = character.setdefault("unlocked_locations", {})
    unlocked.setdefault(dest, {"status": "entered", "first_visited": now_iso})
    if isinstance(unlocked.get(dest), dict):
        unlocked[dest]["status"] = "entered"
    character["last_played"] = now_iso

    met = []
    try:
        from backend.services.npc_simulation_service import simulate_offscreen_npcs

        simulate_offscreen_npcs(character, elapsed_hours=6.0)
        met = _advance_arrival_calendar(character, dest)
    except Exception:
        logger.warning("Defeat recovery simulation sync failed for %s", dest, exc_info=True)

    fee_text = f"（支付{fee}铜钱{'诊费' if dest == '永远亭' else '赛钱'}）" if fee > 0 else ""
    if dest == "永远亭":
        narration = (
            f"你在浓重的药草香中缓缓睁开眼。八意永琳放下手中的药杵，神色平静地替你调匀了最后一剂蓬莱草汤——"
            f"「昏倒在结界边上可不是明智之举。我已经帮你压住了伤势与异变污染，已经睡了六小时，可以下地走走了。」"
            f"{fee_text}你重新振作起来，准备继续幻想乡的旅程。"
        )
    else:
        narration = (
            f"檐下风铃轻响，你醒来时正躺在博丽神社的走廊席垫上。博丽灵梦端着一杯温热的粗茶递过来，略带无奈地叹了口气——"
            f"「真是的，再怎么调查异变也别把自己折腾到昏过去啊。结界净化符已经给你贴好了，喝完茶就慢慢缓过来吧。」"
            f"{fee_text}你在鸟居的微风中重新恢复了行动能力。"
        )

    if met:
        narration += "\n〔如约相见〕" + "、".join(met)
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
