"""Deterministic turn resolution for player state and multi-phase spell-card duels."""

import hashlib
import re
from typing import Any, Dict, List, NamedTuple, Optional
from backend.services.item_effects import equipment_effects
from backend.services.action_resolution_service import classify_action, performed_text
from backend.services.character_fields_service import energy_from_fatigue, sync_derived_player_status
from backend.utils.numbers import clamp as _clamp, safe_float as _number


STAT_SOFT_CAP = 160.0

BATTLE_WORDS = ("战斗", "符卡", "弹幕", "决斗", "挑战", "退治", "攻击", "开战")
OPENING_ACTION = re.compile(
    r"(?:发起|发动|展开|开启|开始|进行|接受|提出|宣告|宣言|使用|释放|放出|打出|射出|施展|打响)"
    r".{0,8}?(?:攻击|战斗|符卡|弹幕|挑战|对决|决斗|退治)|(?:攻击|开战|退治|迎战|布阵迎敌|起手宣言)"
)
# Delimit an actual action after a conversation without discarding a whole
# sentence because of words like 商店 or 讨论 in a different clause.
ACTION_TRANSITION = re.compile(r"；|然后|随后|接着|转而|(?:之后|以后)|完(?:天|书|话)?后")
DISCOURSE_STUDY_WORDS = (
    "讨论", "聊", "聊天", "聊聊", "聊起", "谈论", "谈起",
    "回忆", "回顾", "说起", "提起", "讲起", "听闻", "打听",
    "询问", "请教", "记录", "写下", "笔记", "阅读", "翻阅",
    "查阅", "看书", "读一本", "关于", "历史", "昨天", "上次", "以前", "曾经",
    "如何", "怎样", "怎么", "讲解", "学习", "教学", "教程", "讲述", "复盘", "传说",
)
NON_COMBAT_CONTEXT_WORDS = (
    # Shopping / souvenirs / collecting / gifting
    "买", "购买", "卖", "出售", "纪念品", "收藏", "赠礼", "送给", "整理", "碎片", "卡册",
    "礼物", "空白符纸", "画一张", "描绘",
    # Non-combat games / contests
    "大胃王", "比赛", "猜拳", "下棋", "棋局", "料理", "厨艺", "喝酒", "猜谜", "竞速", "钓鱼",
    # Simile / metaphor / sightseeing
    "像弹幕", "如同弹幕", "仿佛弹幕", "宛如弹幕", "像符卡", "欣赏", "观赏", "比喻",
)
REST_WORDS = ("休息", "睡觉", "睡眠", "喝茶", "用餐", "治疗", "疗伤", "沐浴")
TRAVEL_WORDS = ("赶路", "奔跑", "搜索", "调查", "潜入", "飞行", "探索")
PREPARATION = re.compile(
    r"(?:观察|分析|识破|预判|看穿|研究).{0,12}?(?:弹幕|弹道|对手|敌人|敌方|起手|攻势|招式|出招|身法|攻击轨迹)"
    r"|(?:布置|练习|摆出|进入).{0,5}?(?:迎战|防御|闪避|战斗姿态)|(?:战前|对手|敌方).{0,8}?寻找破绽"
)
INVESTIGATION_WORDS = ("调查", "搜索", "观察", "分析", "追踪", "线索", "询问")
SOCIAL_WORDS = ("交涉", "说服", "安慰", "邀请", "聊天", "道歉", "谈判", "请教", "边打边谈")
SURVIVAL_WORDS = ("赶路", "探索", "潜入", "闪避", "防御", "治疗", "露营", "飞行")
RITUAL_WORDS = ("结界", "祈祷", "参拜", "净化", "仪式", "修补", "封印", "塞钱")

DUEL_GRAZE_WORDS = ("擦弹", "擦弹逼近", "贴近弹幕", "极限回避")
DUEL_READ_WORDS = ("识破", "识破弹道", "观察弹幕", "分析弹道", "寻找破绽")
DUEL_SWITCH_WORDS = ("切卡", "变阵", "切卡变阵", "换卡", "切换符卡")
DUEL_YIELD_WORDS = ("认输", "宣言认输", "边打边谈", "停手和谈", "休战", "停战撤离", "撤离", "脱离对决", "脱离战斗")
DUEL_FINAL_WORDS = ("终符", "决胜", "最后一击", "幻想收束")
DUEL_ASSIST_WORDS = ("盟友援护", "请求援护", "联手援护", "协力援护", "援护")
DUEL_START_WORDS = ("展开对决", "起手宣言", "符卡对决", "布阵迎敌")
# Unambiguous danmaku-specific maneuvers that may open Phase 1 even before active_duel exists.
DUEL_OPENING_TACTICS = ("识破弹道", "分析弹道", "观察弹幕", "擦弹逼近", "贴近弹幕")
TACTICAL_DUEL_WORDS = (
    DUEL_GRAZE_WORDS + DUEL_READ_WORDS + DUEL_SWITCH_WORDS + DUEL_YIELD_WORDS
    + DUEL_FINAL_WORDS + ("盟友援护",) + DUEL_START_WORDS
)
HIGH_DANGER_SCENES = (
    "红魔馆",
    "魔法之森",
    "永远亭",
    "地灵殿",
    "地狱",
    "妖怪之山",
    "畜生界",
    "后户之国",
    "梦境世界",
)
LEGACY_SCENE_ALIASES = {"迷途竹林": "永远亭", "旧地狱": "地灵殿"}

ENEMY_INTENT_ARCHETYPES = (
    {
        "id": "dense_stars",
        "archetype_family": "dense_stars",
        "label": "高密度星弹幕",
        "recommended_tactic": "graze",
        "recommended_label": "擦弹逼近",
        "hint": "对手正在铺设密集星弹幕，推荐「擦弹逼近」贴弹回灵并反制（+反制优势）",
    },
    {
        "id": "homing_laser",
        "archetype_family": "homing_laser",
        "label": "追踪激光阵",
        "recommended_tactic": "read_pattern",
        "recommended_label": "识破弹道",
        "hint": "对手蓄力追踪激光阵，推荐「识破弹道」锁定死角并反制（+反制优势）",
    },
    {
        "id": "barrier_counter",
        "archetype_family": "barrier_counter",
        "label": "结界防反阵",
        "recommended_tactic": "switch_card",
        "recommended_label": "切卡变阵",
        "hint": "对手布下结界防反阵，推荐「切卡变阵」打乱节奏并反制（+反制优势）",
    },
)

SIGNATURE_BOSS_INTENTS = (
    (
        ("琪露诺", "冰棱", "冰弹"),
        {
            "id": "ice_mirror",
            "archetype_family": "homing_laser",
            "label": "回折冰棱",
            "recommended_tactic": "read_pattern",
            "recommended_label": "识破弹道",
            "hint": "冰棱沿湖面折回。选「识破弹道」，看第一颗冰晶落进水里的位置。",
        },
    ),
    (
        ("咲夜", "时停", "时间", "飞刀", "银刃"),
        {
            "id": "time_stop_blitz",
            "archetype_family": "homing_laser",
            "label": "时停银刃突袭",
            "recommended_tactic": "read_pattern",
            "recommended_label": "识破弹道",
            "hint": "时停残影交错袭来，推荐「识破弹道」预判飞刃落点反制",
        },
    ),
    (
        ("帕秋莉", "五行", "七曜", "魔法", "图书"),
        {
            "id": "five_element_cycle",
            "archetype_family": "barrier_counter",
            "label": "七曜五行轮转",
            "recommended_tactic": "switch_card",
            "recommended_label": "切卡变阵",
            "hint": "五行属性循环屏障正在展开，推荐「切卡变阵」打破元素相生节奏",
        },
    ),
    (
        ("灵梦", "八云紫", "紫", "结界", "博丽", "隙间"),
        {
            "id": "boundary_seal",
            "archetype_family": "barrier_counter",
            "label": "双重结界封锁",
            "recommended_tactic": "switch_card",
            "recommended_label": "切卡变阵",
            "hint": "空间结界与御札封锁正在合拢，推荐「切卡变阵」突破封锁线",
        },
    ),
    (
        ("魔理沙", "星", "魔炮", "彗星", "火花"),
        {
            "id": "star_barrage_rush",
            "archetype_family": "dense_stars",
            "label": "高速星弹魔炮",
            "recommended_tactic": "graze",
            "recommended_label": "擦弹逼近",
            "hint": "星尘弹幕伴随魔炮预热倾泻而下，推荐「擦弹逼近」借势蓄灵突进",
        },
    ),
    (
        ("蕾米莉亚", "芙兰朵露", "红雾", "命运", "吸血鬼", "冈格尼尔"),
        {
            "id": "crimson_fate_spear",
            "archetype_family": "dense_stars",
            "label": "绯红命运枪阵",
            "recommended_tactic": "graze",
            "recommended_label": "擦弹逼近",
            "hint": "绯红弹幕与枪影封死外围，推荐「擦弹逼近」切入内圈瓦解威势",
        },
    ),
    (
        ("妖梦", "幽幽子", "剑", "斩", "冥界", "樱"),
        {
            "id": "phantom_blade_flash",
            "archetype_family": "homing_laser",
            "label": "冥界楼观一闪",
            "recommended_tactic": "read_pattern",
            "recommended_label": "识破弹道",
            "hint": "极速居合剑气伴随幽蝶直劈而来，推荐「识破弹道」捕捉收刀空隙",
        },
    ),
    (
        ("铃仙", "辉夜", "永琳", "月", "狂气", "幻觉"),
        {
            "id": "illusion_lunar_rain",
            "archetype_family": "homing_laser",
            "label": "月华幻影弹雨",
            "recommended_tactic": "read_pattern",
            "recommended_label": "识破弹道",
            "hint": "虚实难辨的月色弹道扰乱视界，推荐「识破弹道」看穿真弹轨迹",
        },
    ),
    (
        ("早苗", "神奈子", "诹访子", "射命丸文", "文", "风", "奇迹"),
        {
            "id": "wind_miracle_vortex",
            "archetype_family": "dense_stars",
            "label": "神风奇迹涡旋",
            "recommended_tactic": "graze",
            "recommended_label": "擦弹逼近",
            "hint": "疾风卷动星芒弹幕盘旋压迫，推荐「擦弹逼近」顺风借力反击",
        },
    ),
    (
        ("古明地", "灵乌路空", "空", "觉", "恋", "地底", "核", "圣白莲", "神子"),
        {
            "id": "subterranean_flare",
            "archetype_family": "barrier_counter",
            "label": "地底灵核耀斑",
            "recommended_tactic": "switch_card",
            "recommended_label": "切卡变阵",
            "hint": "高热灵压与心象防壁正在叠加，推荐「切卡变阵」错峰打断聚能",
        },
    ),
)


def _build_enemy_intent(
    opponent: str,
    phase: int,
    spellcard_name: str,
    turn_seed: int = 0,
    opponent_record: Optional[Dict] = None,
) -> Dict[str, str]:
    profile = (opponent_record or {}).get("profile", {}) if isinstance(opponent_record, dict) else {}
    # A named opponent outranks broad words in their profile. A single
    # character such as 空 is only meaningful as an exact alias, not in 空中.
    name = str(opponent or "").strip()
    signature_pool = [
        intent for keywords, intent in SIGNATURE_BOSS_INTENTS
        if any(kw == name or (len(kw) > 1 and kw in name) for kw in keywords)
    ]
    if not signature_pool:
        details = " ".join(str(profile.get(k) or "") for k in ("ability", "spellcard_style", "identity", "faction"))
        signature_pool = [
            intent for keywords, intent in SIGNATURE_BOSS_INTENTS
            if any(len(kw) > 1 and kw in details for kw in keywords)
        ]
    pool = signature_pool + list(ENEMY_INTENT_ARCHETYPES)
    seed = f"intent|{opponent}|{phase}|{spellcard_name}|{turn_seed}"
    idx = int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6], 16)
    if signature_pool and (phase == 1 or idx % 3 != 0):
        return dict(signature_pool[idx % len(signature_pool)])
    return dict(pool[idx % len(pool)])


def _is_hard_mode(character: Optional[Dict]) -> bool:
    if not isinstance(character, dict):
        return False
    campaign = character.get("campaign_state") or {}
    incident = character.get("incident_state") or {}
    return bool(campaign.get("hard_mode") or incident.get("hard_mode"))


def _resolve_eligible_assist_ally(
    character: Optional[Dict], scene_npcs: List[Dict], opponent_name: str
) -> Optional[Dict[str, Any]]:
    if not isinstance(character, dict):
        return None
    from backend.services.relationship_service import resolve_bond_bonuses

    dynamics = character.get("relationship_dimensions") or {}
    if not isinstance(dynamics, dict):
        dynamics = {}
    best: Optional[Dict[str, Any]] = None
    best_rank = -1.0
    for npc in scene_npcs or []:
        name = str(npc.get("name") or "").strip() if isinstance(npc, dict) else ""
        if not name or name == opponent_name:
            continue
        bonuses = resolve_bond_bonuses(character, name)
        mult = int(bonuses.get("multiplier") or 0)
        if mult >= 2:
            candidate = {
                "name": name,
                "multiplier": 2,
                "stage": str(bonuses.get("stage") or "挚爱"),
                "limit": int(bonuses["duel_assist_limit"]),
                "midphase_margin": float(bonuses["duel_midphase_margin"]),
                "finale_bonus": float(bonuses["duel_finale_bonus"]),
                "fatigue_cost": int(bonuses["duel_fatigue_cost"]),
                "defeat_injury": int(bonuses["duel_defeat_injury"]),
            }
            rank = 3.0
        elif mult == 1:
            candidate = {
                "name": name,
                "multiplier": 1,
                "stage": str(bonuses.get("stage") or "挚友"),
                "limit": int(bonuses["duel_assist_limit"]),
                "midphase_margin": float(bonuses["duel_midphase_margin"]),
                "finale_bonus": float(bonuses["duel_finale_bonus"]),
                "fatigue_cost": int(bonuses["duel_fatigue_cost"]),
                "defeat_injury": int(bonuses["duel_defeat_injury"]),
            }
            rank = 2.0
        else:
            state = dynamics.get(name)
            if isinstance(state, dict) and state.get("bond_archetype") in ("faction_ally", "confidant") and int(_number(state.get("bond_tier"), 0)) >= 1:
                candidate = {
                    "name": name,
                    "multiplier": 1,
                    "stage": str(bonuses.get("stage") or ""),
                    "limit": 1,
                    "midphase_margin": 10.0,
                    "finale_bonus": 8.0,
                    "fatigue_cost": 2,
                    "defeat_injury": 0,
                }
                rank = 1.0
            else:
                continue
        if rank > best_rank:
            best = candidate
            best_rank = rank
    return best


def _eligible_assist_ally(character: Optional[Dict], scene_npcs: List[Dict], opponent_name: str) -> Optional[str]:
    resolved = _resolve_eligible_assist_ally(character, scene_npcs, opponent_name)
    return resolved["name"] if resolved else None


def _best_present_bond(character: Optional[Dict], scene_npcs: List[Dict]) -> Optional[Dict[str, Any]]:
    if not isinstance(character, dict):
        return None
    from backend.services.relationship_service import resolve_bond_bonuses

    best: Optional[Dict[str, Any]] = None
    best_mult = 0
    for npc in scene_npcs or []:
        name = str(npc.get("name") or "").strip() if isinstance(npc, dict) else ""
        if not name:
            continue
        bonuses = resolve_bond_bonuses(character, name)
        mult = int(bonuses.get("multiplier") or 0)
        if mult > best_mult:
            best = {"name": name, **bonuses}
            best_mult = mult
    return best


def _duel_assist_usage(active_duel: Optional[Dict], ally_info: Optional[Dict[str, Any]]) -> tuple[int, int]:
    duel = active_duel if isinstance(active_duel, dict) else {}
    limit = int(ally_info["limit"]) if ally_info else 1
    if "ally_assist_limit" in duel:
        limit = max(limit, int(_number(duel.get("ally_assist_limit"), 1)))
    if "ally_assist_count" in duel:
        count = max(0, int(_number(duel.get("ally_assist_count"), 0)))
    else:
        count = limit if duel.get("ally_assist_used") else 0
    return count, limit


def _present_bond_tracks(character: Optional[Dict], scene_npcs: List[Dict]) -> Dict[str, List[str]]:
    tracks: Dict[str, List[str]] = {"confidant": [], "danmaku_rival": [], "faction_ally": [], "romance": []}
    if not isinstance(character, dict):
        return tracks
    dynamics = character.get("relationship_dimensions") or {}
    if not isinstance(dynamics, dict):
        return tracks
    for npc in scene_npcs or []:
        name = str(npc.get("name") or "").strip() if isinstance(npc, dict) else ""
        if not name:
            continue
        state = dynamics.get(name)
        if not isinstance(state, dict):
            continue
        arch = state.get("bond_archetype")
        if arch in tracks and int(_number(state.get("bond_tier"), 0)) >= 1:
            tracks[arch].append(name)
    return tracks


def _energy(fatigue: float) -> str:
    return energy_from_fatigue(fatigue)


def _skill_tier(value: float) -> str:
    if value >= 80:
        return "大师"
    if value >= 50:
        return "精通"
    if value >= 25:
        return "熟练"
    if value >= 10:
        return "入门"
    return "初学"


def _active_duel_for(character: Optional[Dict]) -> Optional[Dict[str, Any]]:
    if not isinstance(character, dict):
        return None
    duel = character.get("active_duel")
    if isinstance(duel, dict) and duel.get("status") == "active":
        return duel
    return None


class _BattleIntent(NamedTuple):
    engages: bool
    tactic: str = "clash"
    prepared: bool = False
    focus: str = ""


def _detect_duel_tactic(text: str, active_duel: Optional[Dict] = None) -> str:
    """Accept only the performed combat clauses selected by _battle_intent."""
    if active_duel is not None:
        tactics = (
            (DUEL_YIELD_WORDS, "yield"), (DUEL_ASSIST_WORDS, "ally_assist"),
            (DUEL_FINAL_WORDS, "final"), (DUEL_SWITCH_WORDS, "switch_card"),
            (DUEL_READ_WORDS, "read_pattern"), (DUEL_GRAZE_WORDS, "graze"),
        )
        for words, tactic in tactics:
            if any(word in text for word in words):
                return tactic
    else:
        if any(word in text for word in ("识破弹道", "分析弹道", "观察弹幕")):
            return "read_pattern"
        if any(word in text for word in ("擦弹逼近", "贴近弹幕")):
            return "graze"
    return "declare" if any(word in text for word in DUEL_START_WORDS) else "clash"


def _battle_intent(action_text, active_duel=None) -> _BattleIntent:
    raw = str(action_text or "")
    effective = performed_text(raw).removeprefix("【动作】").strip("； ")
    if not effective.strip("（）() "):
        # Spoken surrender is actionable in a duel. Plans, denials and quoted
        # attacks are not physical actions.
        speech = raw.split("【语言】", 1)[-1].removeprefix("语言：").removeprefix("语言:")
        speech = performed_text(speech.translate(str.maketrans("", "", '"“”「」')))
        yields = active_duel is not None and any(word in speech for word in DUEL_YIELD_WORDS)
        return _BattleIntent(yields, "yield" if yields else "clash")

    fighting = []
    prepared = False
    for clause in ACTION_TRANSITION.split(effective):
        if not clause.strip("（）() ") or any(word in clause for word in DISCOURSE_STUDY_WORDS):
            continue
        if any(word in clause for word in NON_COMBAT_CONTEXT_WORDS):
            continue
        prepared |= bool(PREPARATION.search(clause))
        opening = any(word in clause for word in DUEL_START_WORDS + DUEL_OPENING_TACTICS + BATTLE_WORDS)
        if active_duel is None:
            explicit = OPENING_ACTION.search(clause) or any(
                word in clause for word in DUEL_START_WORDS + DUEL_OPENING_TACTICS
            )
            if opening and "研究" not in clause and (explicit or not any(word in clause for word in ("商店", "摊位"))):
                fighting.append(clause)
        elif (opening or any(word in clause for word in TACTICAL_DUEL_WORDS + DUEL_ASSIST_WORDS)
              or not any(word in clause for word in REST_WORDS + SOCIAL_WORDS)):
            fighting.append(clause)
    if not fighting:
        return _BattleIntent(False, prepared=prepared)
    focus = "；".join(fighting)
    tactic = _detect_duel_tactic(focus, active_duel)
    return _BattleIntent(True, tactic, prepared or tactic == "read_pattern", focus)


def is_battle_action(action_text: str, result: Optional[Dict] = None, character: Optional[Dict] = None) -> bool:
    return _battle_intent(action_text, _active_duel_for(character)).engages


def _find_opponent(action_text: str, scene_npcs: List[Dict], explicit_name: str = None, active_duel: Optional[Dict] = None) -> Dict:
    if explicit_name:
        for npc in scene_npcs or []:
            if npc.get("name") == explicit_name:
                return npc
        return {"name": explicit_name, "profile": {}}
    text = str(action_text or "")
    for npc in scene_npcs or []:
        if npc.get("name") and npc.get("name") in text:
            return npc
    if active_duel and active_duel.get("opponent"):
        for npc in scene_npcs or []:
            if npc.get("name") == active_duel.get("opponent"):
                return npc
        return {"name": active_duel["opponent"], "profile": {}}
    return (scene_npcs or [{}])[0]


def _difficulty(npc: Dict, character: Optional[Dict] = None) -> float:
    profile = npc.get("profile", {}) if isinstance(npc, dict) else {}
    tier = str(profile.get("encounter_tier") or profile.get("power_level") or "")
    mapping = {
        "日常": 24, "普通": 32, "自由探索": 36, "注意": 44,
        "危险": 58, "高危": 72, "极危": 86, "贤者": 92, "顶级": 94
    }
    base = None
    for label, score in mapping.items():
        if label in tier:
            base = float(score)
            break
    if base is None:
        identity = str(profile.get("identity") or "")
        if any(word in identity for word in ("贤者", "神明", "最强", "吸血鬼", "鬼王")):
            base = 88.0
        elif any(word in identity for word in ("巫女", "大妖怪", "天狗", "仙人", "亡灵", "月人", "剑士", "魔女")):
            base = 56.0
        elif any(word in identity for word in ("妖精", "人类", "店员", "记者", "乐手", "书商")):
            base = 34.0
        else:
            base = 48.0
    if isinstance(character, dict):
        cycle = max(1, int(_number((character.get("campaign_state") or {}).get("cycle"), 1)))
        base += min(12.0, (cycle - 1) * 4.0)
        if _is_hard_mode(character):
            base += 8.0
    return base


def _stable_variance(character: Dict, action_text: str, stable_floor: bool = False) -> int:
    seed = f"{character.get('character_id', '')}|{action_text}|{len(character.get('spellcard_history', []))}"
    value = int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8], 16)
    raw = (value % 17) - 8
    return max(-2, raw) if stable_floor else raw


def _spellcard_name(action_text: str, result: Optional[Dict] = None, character: Optional[Dict] = None) -> str:
    existing = (result or {}).get("spellcard_result")
    if isinstance(existing, dict) and str(existing.get("spellcard_name") or "").strip():
        return str(existing["spellcard_name"]).strip()[:160]
    text = str(action_text or "")
    match = re.search(r"(?:符卡|符名|Spell\s*Card)\s*[：:]?\s*[「『【\"']([^」』】\"']+)", text, re.I)
    if match:
        return match.group(1).strip()[:160]
    loadout = (character or {}).get("spellcard_loadout") if isinstance(character, dict) else []
    for card in loadout or []:
        card_str = str(card or "").strip()
        if not card_str:
            continue
        inner_match = re.search(r"[「『]([^」』]+)[」』]", card_str)
        inner = inner_match.group(1).strip() if inner_match else ""
        if card_str in text or (inner and len(inner) >= 2 and inner in text):
            return card_str[:160]
    quoted = re.search(r"[「『]([^」』]{2,40})[」』]", text)
    if quoted:
        return quoted.group(1).strip()[:160]
    active_duel = _active_duel_for(character)
    if active_duel and active_duel.get("spellcard_name"):
        return str(active_duel["spellcard_name"])[:160]
    if loadout:
        return str(loadout[0])[:160]
    return "无名幻想符"


def _select_switched_spellcard(character: Dict, action_text: str, current_card: str) -> str:
    explicit = _spellcard_name(action_text, None, None)
    if explicit and explicit != "无名幻想符" and explicit != current_card:
        return explicit
    loadout = [str(item).strip() for item in (character.get("spellcard_loadout") or []) if str(item).strip()]
    for card in loadout:
        if card != current_card:
            return card
    return f"{current_card}·变阵" if not current_card.endswith("·变阵") else current_card


def _mastery_tier(level: int) -> str:
    if level >= 12:
        return "幻想级"
    if level >= 8:
        return "宗师"
    if level >= 5:
        return "精通"
    if level >= 2:
        return "熟练"
    return "初学"


def _mastery_traits(level: int) -> List[str]:
    traits = []
    if level >= 2:
        traits.append("稳定展开")
    if level >= 5:
        traits.append("灵力节制")
    if level >= 8:
        traits.append("强敌适应")
    if level >= 12:
        traits.append("幻想收束")
    return traits


def _battle_metrics(character: Dict, ruling: Dict, spell_name: str, duel_state: Optional[Dict] = None) -> Dict:
    state = character.get("player_state", {}) or {}
    margin = _number(ruling.get("score_margin"), 80 if character.get("gm_mode") else 0)
    skill = _number(state.get("弹幕熟练度", state.get("符卡熟练度", 10)), 10)
    fatigue = _number(state.get("疲劳"), 0)
    pollution = _number(state.get("异变污染"), 0)
    duel = duel_state or {}
    graze_stacks = int(_number(duel.get("graze_stacks"), 0))
    observed = bool(duel.get("observed_pattern") or ruling.get("observed_pattern"))
    seed = f"{character.get('character_id')}|{spell_name}|{ruling.get('opponent')}|{len(character.get('spellcard_history', []))}"
    variance = int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:6], 16) % 9 - 4
    if character.get("gm_mode"):
        accuracy, grazes, misses = 100.0, 99, 0
    else:
        obs_bonus = 7.5 if observed else 0.0
        pollution_penalty = 4.0 if pollution >= 40 else 0.0
        accuracy = round(_clamp(54 + margin * 0.65 + skill * 0.12 - fatigue * 0.08 + obs_bonus - pollution_penalty + variance, 5, 99), 1)
        grazes = max(0, round(4 + graze_stacks * 5 + skill * 0.16 - fatigue * 0.06 + max(0, -margin) * 0.1))
        misses = max(0, round(100 - accuracy))
    return {
        "accuracy": accuracy,
        "graze_count": grazes,
        "miss_rate": misses,
        "capture_rate": 100.0 if character.get("gm_mode") else round(_clamp(accuracy + margin * 0.25 + graze_stacks * 4, 0, 100), 1),
        "observed_pattern": observed,
        "graze_stacks": graze_stacks,
    }


def _update_spellcard_mastery(character: Dict, result: Dict, ruling: Dict, spell_name: str) -> Dict:
    mastery = character.setdefault("spellcard_mastery", {})
    entry = mastery.setdefault(spell_name, {
        "level": 1,
        "experience": 0,
        "uses": 0,
        "wins": 0,
        "current_streak": 0,
        "best_streak": 0,
        "traits": [],
    })
    old_level = int(_number(entry.get("level"), 1))
    outcome = str(ruling.get("outcome") or "")
    won = "胜利" in outcome or outcome == "轻松胜利"
    if character.get("gm_mode"):
        entry.update({
            "level": 999999,
            "experience": 999999,
            "uses": int(_number(entry.get("uses"), 0)) + 1,
            "wins": int(_number(entry.get("wins"), 0)) + 1,
            "current_streak": 999999,
            "best_streak": 999999,
            "traits": ["稳定展开", "灵力节制", "强敌适应", "幻想收束", "绝对压制"],
        })
        experience_gained = 999999
    else:
        experience_gained = {"low": 18, "medium": 26, "high": 34}.get(ruling.get("cost_level"), 22)
        if won:
            experience_gained += 8
        opponent_name_check = str(ruling.get("opponent") or "")
        rival_dyn = (character.get("relationship_dimensions") or {}).get(opponent_name_check) or {}
        if isinstance(rival_dyn, dict) and rival_dyn.get("bond_archetype") == "danmaku_rival":
            experience_gained = round(experience_gained * 1.5, 2)
        entry["experience"] = round(_number(entry.get("experience"), 0) + experience_gained, 2)
        entry["uses"] = int(_number(entry.get("uses"), 0)) + 1
        entry["wins"] = int(_number(entry.get("wins"), 0)) + (1 if won else 0)
        entry["current_streak"] = int(_number(entry.get("current_streak"), 0)) + 1 if won else 0
        entry["best_streak"] = max(int(_number(entry.get("best_streak"), 0)), entry["current_streak"])
        level = max(1, int((entry["experience"] / 60) ** 0.5) + 1)
        entry["level"] = level
        entry["traits"] = _mastery_traits(level)
    entry["tier"] = "制作人" if character.get("gm_mode") else _mastery_tier(entry["level"])
    entry["last_used_at"] = datetime_now()

    opponent = str(ruling.get("opponent") or "当前对手")
    adaptation = character.setdefault("opponent_adaptation", {}).setdefault(opponent, {
        "battles": 0, "player_wins": 0, "last_outcome": "",
    })
    adaptation["battles"] = int(_number(adaptation.get("battles"), 0)) + 1
    adaptation["player_wins"] = int(_number(adaptation.get("player_wins"), 0)) + (1 if won else 0)
    adaptation["last_outcome"] = outcome
    if _is_hard_mode(character):
        adaptation["adaptation_bonus"] = min(16, adaptation["battles"] * 2.5)
    else:
        adaptation["adaptation_bonus"] = min(12, adaptation["battles"] * 1.5)
    adaptation["updated_at"] = entry["last_used_at"]

    progress = {
        "spellcard_name": spell_name,
        "experience_gained": experience_gained,
        "level_before": old_level,
        "level": entry["level"],
        "tier": entry["tier"],
        "new_traits": [trait for trait in entry["traits"] if trait not in _mastery_traits(old_level)],
        "uses": entry["uses"],
        "wins": entry["wins"],
        "best_streak": entry["best_streak"],
    }
    result["spellcard_mastery_delta"] = progress
    return progress


def datetime_now() -> str:
    from datetime import datetime
    return datetime.now().isoformat()


def preview_turn_ruling(character: Dict, action_text: str, scene_npcs=None, npc_name: str = None,
                        *, selected_card: str = None) -> Dict[str, Any]:
    """Return a deterministic ruling that can be injected before narrative generation."""
    active_duel = _active_duel_for(character)
    intent = _battle_intent(action_text, active_duel)
    if not intent.engages:
        return {"is_battle": False, "prepared": True} if intent.prepared else {"is_battle": False}

    tactic = intent.tactic
    effective_npc_name = npc_name
    if not effective_npc_name and tactic == "ally_assist" and active_duel and active_duel.get("opponent"):
        effective_npc_name = str(active_duel["opponent"])
    opponent = _find_opponent(intent.focus, scene_npcs or [], effective_npc_name, active_duel=active_duel)
    opponent_name = opponent.get("name") or npc_name or "当前对手"
    # A validated loadout slot is data. A name containing quotes, "认输"
    # or "休息" must never change the chosen tactic or the fatigue cost.
    spell_name = selected_card or _spellcard_name(action_text, None, character)
    if tactic == "switch_card" and active_duel and not selected_card:
        spell_name = _select_switched_spellcard(character, action_text, active_duel.get("spellcard_name", spell_name))

    if character.get("gm_mode"):
        return {
            "is_battle": True,
            "opponent": opponent_name,
            "outcome": "轻松胜利",
            "cost_level": "none",
            "spellcard_name": spell_name,
            "score_margin": 999999,
            "tactic": tactic,
            "duel_phase": 3,
            "duel_continues": False,
            "active_traits": ["稳定展开", "灵力节制", "强敌适应", "幻想收束", "绝对压制"],
            "instruction": f"后端确定性裁定：玩家以绝对优势轻松战胜{opponent_name}，不得改写为失败、苦战或受伤。",
        }

    # Graceful yield / tactical retreat under Gensokyo Spell Card Rules (active duel only)
    if tactic == "yield" and active_duel is not None:
        raw_str = str(action_text or "")
        if any(w in raw_str for w in ("撤离", "脱离对决", "脱离战斗")):
            outcome = "停战撤离"
        elif "谈" in raw_str:
            outcome = "边打边谈"
        else:
            outcome = "体面认输"
        return {
            "is_battle": True,
            "opponent": opponent_name,
            "outcome": outcome,
            "cost_level": "low",
            "spellcard_name": spell_name,
            "score_margin": 0.0,
            "tactic": tactic,
            "duel_phase": (active_duel or {}).get("phase", 1),
            "duel_continues": False,
            "active_traits": [],
            "instruction": f"后端确定性裁定：玩家按符卡规则主动选择「{outcome}」，对决体面收束，双方无致命伤势并可转入对话或离开。",
        }

    current_phase = int((active_duel or {}).get("phase", 0))
    prev_intent = (active_duel or {}).get("enemy_intent") if isinstance((active_duel or {}).get("enemy_intent"), dict) else None
    countered_intent = bool(prev_intent and prev_intent.get("recommended_tactic") == tactic)
    ally_info = _resolve_eligible_assist_ally(character, scene_npcs or [], opponent_name)
    eligible_ally = ally_info["name"] if ally_info else None
    ally_multiplier = int(ally_info["multiplier"]) if ally_info else 0
    ally_stage = str(ally_info["stage"]) if ally_info else ""
    ally_assist_count, ally_assist_limit = _duel_assist_usage(active_duel, ally_info)
    ally_assist_active = bool(tactic == "ally_assist" and eligible_ally and ally_assist_count < ally_assist_limit)
    next_assist_count = ally_assist_count + (1 if ally_assist_active else 0)
    next_assist_used = bool(next_assist_count >= ally_assist_limit)

    is_tactical_midphase = (
        tactic in ("declare", "graze", "read_pattern", "switch_card", "ally_assist")
        and current_phase < 2
    )
    if is_tactical_midphase:
        next_phase = current_phase + 1
        next_intent = _build_enemy_intent(
            opponent_name,
            next_phase,
            spell_name,
            len(character.get("spellcard_history", [])) + len((active_duel or {}).get("tactics_used", [])),
            opponent_record=opponent,
        )
        tactic_desc = {
            "declare": f"宣告符卡「{spell_name}」展开弹幕对决",
            "graze": "以擦弹技巧贴近弹幕缝隙积攒灵力与攻势",
            "read_pattern": "沉着识破对手弹幕轨道与间隙，锁定后续破绽",
            "switch_card": f"果断切卡变阵为「{spell_name}」，打乱对手已有的适应节奏",
            "ally_assist": (
                (
                    f"挚爱「{eligible_ally}」倾力施展双倍弹幕援护，以无间默契瓦解对手适应并大幅压制攻势"
                    if ally_multiplier >= 2
                    else f"在场盟友「{eligible_ally}」果断施展弹幕援护，为你化解压力并打乱对手适应节奏"
                )
                if ally_assist_active
                else "尝试呼应场边同伴协同压制弹幕节奏"
            ),
        }[tactic]
        counter_note = f"（完美反制了对手的「{prev_intent['label']}」，积累反制优势！）" if countered_intent else ""
        if ally_assist_active and ally_info:
            midphase_margin = float(ally_info["midphase_margin"])
        elif countered_intent:
            midphase_margin = 10.0
        else:
            midphase_margin = 4.0
        assist_fatigue_cost = int(ally_info["fatigue_cost"]) if (ally_assist_active and ally_info) else 3
        return {
            "is_battle": True,
            "opponent": opponent_name,
            "outcome": "对决进行中",
            "cost_level": "low",
            "spellcard_name": spell_name,
            "score_margin": midphase_margin,
            "tactic": tactic,
            "duel_phase": next_phase,
            "duel_continues": True,
            "observed_pattern": bool((active_duel or {}).get("observed_pattern") or intent.prepared),
            "adaptation_reset": bool((active_duel or {}).get("adaptation_reset") or tactic == "switch_card" or ally_assist_active),
            "ally_assist_used": next_assist_used,
            "ally_assist_count": next_assist_count,
            "ally_assist_limit": ally_assist_limit,
            "assist_ally": eligible_ally if ally_assist_active else None,
            "assist_ally_multiplier": ally_multiplier if ally_assist_active else 0,
            "assist_ally_stage": ally_stage if ally_assist_active else "",
            "assist_fatigue_cost": assist_fatigue_cost,
            "eligible_ally": None if next_assist_used else eligible_ally,
            "eligible_ally_multiplier": 0 if next_assist_used else ally_multiplier,
            "eligible_ally_stage": "" if next_assist_used else ally_stage,
            "countered_intent": countered_intent,
            "enemy_intent": next_intent,
            "instruction": (
                f"后端确定性裁定：与{opponent_name}的符卡对决进入第{next_phase}/3阶段（{tactic_desc}）{counter_note}。"
                f"对手下一步蓄势「{next_intent['label']}」（{next_intent['hint']}）。"
                f"本回合尚未分出最终胜负，请描写绚丽的弹幕交锋、对手的应对姿态，并留出下一阶段反击或终符的空间。"
            ),
        }

    state = character.get("player_state", {}) or {}
    spirit = min(_number(state.get("灵力"), 50), STAT_SOFT_CAP)
    skill = min(_number(state.get("弹幕熟练度", state.get("符卡熟练度", 10)), 10), STAT_SOFT_CAP)
    resonance = min(_number(state.get("结界共鸣"), 35), STAT_SOFT_CAP)
    pollution = _clamp(_number(state.get("异变污染"), 5))
    fatigue = _clamp(_number(state.get("疲劳"), 0))
    injury = _clamp(_number(state.get("受伤"), 0))
    investigation_skill = min(_number(state.get("调查熟练度"), 0), 100)

    mastery = character.get("spellcard_mastery", {}).get(spell_name, {}) or {}
    mastery_level = min(20, int(_number(mastery.get("level"), 1)))
    active_traits = _mastery_traits(mastery_level)

    # Spellcard trait counter synergy + engraved secondary trait + gentle seasonal weather duel bonus
    card_trait = ""
    trait_counter_bonus = 0.0
    weather_bonus = 0.0
    engraving_bonus = 0.0
    engraving_trait = ""
    try:
        from backend.services.progression_service import SPELLCARD_TRAITS, spellcard_trait_for
        from backend.services.world_economy_service import get_season_and_weather

        card_trait = spellcard_trait_for(character, spell_name)
        trait_meta = SPELLCARD_TRAITS.get(card_trait) or {}
        enemy_intent_obj = (
            (active_duel or {}).get("enemy_intent")
            if isinstance((active_duel or {}).get("enemy_intent"), dict)
            else {}
        )
        enemy_intent_id = enemy_intent_obj.get("id", "")
        enemy_intent_family = enemy_intent_obj.get("archetype_family", enemy_intent_id)
        if trait_meta and trait_meta.get("counters_intent") in (enemy_intent_id, enemy_intent_family):
            trait_counter_bonus = 4.0
        weather_bonus = float(get_season_and_weather(character).get("duel_bonus", 0) or 0)
    except Exception as exc:
        from backend.utils.runtime_diagnostics import record_suppressed_error
        record_suppressed_error("game_rules.duel_bonus", exc)

    engravings = character.get("spellcard_engravings") or {}
    if isinstance(engravings, dict) and isinstance(engravings.get(spell_name), dict):
        engraving_trait = str(engravings[spell_name].get("trait") or "")
        if engraving_trait == "破阵":
            engraving_bonus = 5.0
        elif engraving_trait == "擦弹增幅":
            engraving_bonus = min(9.0, int(_number((active_duel or {}).get("graze_stacks"), 0)) * 3.0)

    prep_state = character.get("duel_preparation") if isinstance(character.get("duel_preparation"), dict) else {}
    observed_from_prior = bool(
        (active_duel or {}).get("observed_pattern")
        or tactic == "read_pattern"
        or (prep_state.get("observed_pattern") and int(_number(prep_state.get("turns_left"), 0)) > 0)
    )
    inline_prepare = intent.prepared
    preparation = (12.0 + investigation_skill * 0.1) if (observed_from_prior or inline_prepare) else 0.0

    graze_stacks = int(_number((active_duel or {}).get("graze_stacks"), 0)) + (1 if tactic == "graze" else 0)
    graze_bonus = min(15.0, graze_stacks * 5.0)

    final_burst_bonus = 0.0
    final_burst_triggered = False
    tactic_finale_bonus = 0.0
    adaptation = character.get("opponent_adaptation", {}).get(opponent_name, {}) or {}
    adaptation_reset = bool((active_duel or {}).get("adaptation_reset") or tactic == "switch_card" or ally_assist_active)
    if active_duel is not None:
        if tactic == "switch_card":
            tactic_finale_bonus += 4.0
        elif tactic == "ally_assist" and ally_assist_active and ally_info:
            tactic_finale_bonus += float(ally_info["finale_bonus"])
        elif tactic == "final":
            has_setup = sum(
                1
                for flag in (
                    observed_from_prior,
                    graze_stacks >= 2,
                    trait_counter_bonus > 0,
                    int(_number((active_duel or {}).get("switch_count"), 0)) >= 1,
                )
                if flag
            )
            if has_setup > 0:
                final_burst_triggered = True
                final_burst_bonus = min(15.0, 10.0 + (has_setup - 1) * 2.5 + (2.0 if graze_stacks >= 2 else 0.0))
                tactic_finale_bonus += final_burst_bonus
                adaptation_reset = True
            else:
                tactic_finale_bonus += 8.0

    raw_adapt_cap = 16.0 if _is_hard_mode(character) else 12.0
    if adaptation_reset:
        adaptation_bonus = 0.0
    elif tactic == "final":
        adaptation_bonus = min(raw_adapt_cap, _number(adaptation.get("adaptation_bonus"), 0)) * 0.5
    else:
        adaptation_bonus = min(raw_adapt_cap, _number(adaptation.get("adaptation_bonus"), 0))

    accumulated_counter = float(_number((active_duel or {}).get("counter_bonus"), 0))
    counter_bonus = accumulated_counter + (8.0 if countered_intent else 0.0)
    resonance_bonus = 4.0 if resonance >= 60 else 0.0
    pollution_penalty = 3.0 if pollution >= 50 else 0.0

    overdraft = spirit < 10 and "幻想收束" not in active_traits
    overdraft_penalty = 10.0 if overdraft else 0.0

    difficulty = _difficulty(opponent, character=character)
    if "强敌适应" in active_traits and difficulty >= 65:
        difficulty = 48.0 + (difficulty - 48.0) * 0.5

    final_convergence_bonus = 10.0 if "幻想收束" in active_traits else 0.0
    variance = _stable_variance(character, action_text, stable_floor=("稳定展开" in active_traits))

    player_score = (
        spirit * 0.34
        + skill * 0.66
        + preparation
        + graze_bonus
        + tactic_finale_bonus
        + counter_bonus
        + resonance_bonus
        + final_convergence_bonus
        + trait_counter_bonus
        + weather_bonus
        + engraving_bonus
        - fatigue * 0.32
        - injury * 0.42
        - overdraft_penalty
        - pollution_penalty
    )
    equipment = equipment_effects(character)
    player_score += equipment["effects"].get("battle_score", 0)
    margin = player_score + mastery_level * 1.8 - difficulty - adaptation_bonus + variance

    if margin >= 28:
        outcome, cost = "压制胜利", "low"
    elif margin >= 8:
        outcome, cost = "胜利", "medium"
    elif margin >= -8:
        outcome, cost = "平局", "medium"
    elif margin >= -28:
        outcome, cost = "惜败", "high"
    else:
        outcome, cost = "失败", "high"

    trait_note = f"（触发熟练特性：{'、'.join(active_traits)}）" if active_traits else ""
    counter_note = f"（成功反制对手「{prev_intent['label']}」）" if countered_intent else ""
    burst_note = f"（终符爆裂消耗前期铺垫，爆发 +{final_burst_bonus:.0f} 并无视对手适应！）" if final_burst_triggered else ""
    assist_note = (
        (
            f"（挚爱「{eligible_ally}」倾力双倍援护，瓦解对手适应并分担全部伤势）"
            if ally_multiplier >= 2
            else f"（在场盟友「{eligible_ally}」协力援护，瓦解对手适应并分担伤势）"
        )
        if ally_assist_active
        else ""
    )
    overdraft_note = "（灵力透支导致弹幕密度下滑）" if overdraft else ""
    return {
        "is_battle": True,
        "opponent": opponent_name,
        "outcome": outcome,
        "cost_level": cost,
        "spellcard_name": spell_name,
        "score_margin": round(margin, 1),
        "equipment": equipment,
        "tactic": tactic,
        "duel_phase": 3 if active_duel else 1,
        "duel_continues": False,
        "observed_pattern": observed_from_prior or inline_prepare,
        "adaptation_reset": adaptation_reset,
        "final_burst_triggered": final_burst_triggered,
        "final_burst_bonus": round(final_burst_bonus, 1),
        "ally_assist_used": next_assist_used,
        "ally_assist_count": next_assist_count,
        "ally_assist_limit": ally_assist_limit,
        "assist_ally": eligible_ally if ally_assist_active else None,
        "assist_ally_multiplier": ally_multiplier if ally_assist_active else 0,
        "assist_ally_stage": ally_stage if ally_assist_active else "",
        "countered_intent": countered_intent,
        "counter_bonus": round(counter_bonus, 1),
        "card_trait": card_trait,
        "trait_counter_bonus": round(trait_counter_bonus, 1),
        "engraving_trait": engraving_trait,
        "hard_mode": _is_hard_mode(character),
        "overdraft": overdraft,
        "active_traits": active_traits,
        "instruction": (
            f"后端确定性裁定：对{opponent_name}的符卡战结果为「{outcome}」"
            f"{trait_note}{counter_note}{burst_note}{assist_note}{overdraft_note}。"
            f"叙事必须遵守该结果，可以丰富弹幕过程但不得反转胜负。"
        ),
    }


def format_ruling_for_prompt(ruling: Dict[str, Any]) -> str:
    if not ruling.get("is_battle"):
        return "本回合没有预先锁定的符卡胜负，由叙事正常回应。"
    return str(ruling.get("instruction") or "")


def resolve_turn_rules(
    character: Dict,
    result: Dict,
    action_text: str,
    scene_npcs=None,
    npc_name: str = None,
    preview: Dict = None,
    *, publish_unlock: bool = True,
) -> Dict[str, Any]:
    """Apply deterministic state costs, dead-stat mechanics, and multi-phase battle rules."""
    state = character.setdefault("player_state", {})
    if "弹幕熟练度" not in state and "符卡熟练度" in state:
        state["弹幕熟练度"] = state["符卡熟练度"]
    defaults = {
        "灵力": 50, "结界共鸣": 35, "弹幕熟练度": 10, "调查熟练度": 0,
        "交涉熟练度": 0, "生存熟练度": 0, "疲劳": 0, "受伤": 0, "异变污染": 5,
    }
    for key, value in defaults.items():
        state.setdefault(key, value)
    delta = {}
    skill_experience = character.setdefault("skill_experience", {})
    skill_progress_delta = {}
    equipment = equipment_effects(character)
    effects = equipment["effects"]
    result["equipment_effects"] = equipment

    def add(key, amount, ceiling=100):
        old = _number(state.get(key), defaults.get(key, 0))
        effective_ceiling = ceiling
        if not character.get("gm_mode") and key in ("灵力", "结界共鸣") and ceiling > STAT_SOFT_CAP:
            effective_ceiling = max(old, STAT_SOFT_CAP)
        new = _clamp(old + amount, 0, effective_ceiling)
        if new != old:
            state[key] = int(new) if float(new).is_integer() else round(new, 2)
            delta[key] = round(delta.get(key, 0) + new - old, 2)

    def award_skill(key, experience):
        if character.get("gm_mode"):
            return
        level = max(0, _number(state.get(key), 0))
        old_experience = max(0, _number(skill_experience.get(key), 0))
        current_experience = old_experience + max(0, experience)
        gained = 0
        while level < 999999:
            threshold = 8 + min(level, 100) * 2
            if current_experience < threshold:
                break
            current_experience -= threshold
            level += 1
            gained += 1
        skill_experience[key] = round(current_experience, 2)
        if gained:
            add(key, gained, 999999)
        skill_progress_delta[key] = {
            "experience_gained": round(max(0, experience), 2),
            "experience": round(current_experience, 2),
            "next_level": round(8 + min(level, 100) * 2, 2),
            "tier": _skill_tier(level),
        }

    action = classify_action(action_text)
    result["action_resolution"] = action
    text = action["effective_text"] if not result.get("activity_resolution") else ""
    time_cost = _clamp(_number(result.get("time_cost"), 0), 0, 12)
    base_experience = 6 + min(6, time_cost * 2)

    if any(word in text for word in INVESTIGATION_WORDS):
        award_skill("调查熟练度", base_experience + effects.get("investigation_experience", 0))
    if any(word in text for word in SOCIAL_WORDS):
        award_skill("交涉熟练度", base_experience)
    if any(word in text for word in SURVIVAL_WORDS):
        award_skill("生存熟练度", base_experience)
    if any(word in text for word in RITUAL_WORDS) and not character.get("gm_mode"):
        add("结界共鸣", 3, 999999)
        if any(word in text for word in ("净化", "参拜", "塞钱")):
            add("异变污染", -6)

    # Cross-turn observation persistence for non-battle preparation turns
    ruling = preview or preview_turn_ruling(
        character, "" if result.get("activity_resolution") else action_text, scene_npcs or [], npc_name
    )
    if not ruling.get("is_battle"):
        prep = character.get("duel_preparation")
        if ruling.get("prepared"):
            character["duel_preparation"] = {"observed_pattern": True, "turns_left": 2}
        elif isinstance(prep, dict) and int(_number(prep.get("turns_left"), 0)) > 0:
            prep["turns_left"] = int(_number(prep.get("turns_left"), 0)) - 1
            if prep["turns_left"] <= 0:
                character["duel_preparation"] = None

    survival_reduction = min(0.5, _number(state.get("生存熟练度"), 0) / 200)
    pollution_extra_fatigue = 2 if (not character.get("gm_mode") and _number(state.get("异变污染"), 0) >= 40) else 0
    bond_tracks_present = _present_bond_tracks(character, scene_npcs or [])
    best_present_bond = _best_present_bond(character, scene_npcs or [])
    best_bond_mult = int(best_present_bond["multiplier"]) if best_present_bond else 0
    if any(word in text for word in REST_WORDS):
        time_cost = max(time_cost, 0.5)
        if best_bond_mult >= 2:
            rest_fatigue = int(best_present_bond["rest_fatigue_total"])
        elif best_bond_mult == 1 or bond_tracks_present["confidant"]:
            rest_fatigue = -25
        else:
            rest_fatigue = -18
        add("疲劳", rest_fatigue)
        add("受伤", -8)
        add("灵力", 8, 999999)
        if not character.get("gm_mode") and _number(state.get("异变污染"), 0) > 0:
            add("异变污染", -2)
        if best_bond_mult >= 2:
            result.setdefault("bond_perk_notes", []).append(
                f"挚爱「{best_present_bond['name']}」倾心照料，休憩疲劳额外双倍恢复（共 -32）。"
            )
        elif bond_tracks_present["confidant"]:
            result.setdefault("bond_perk_notes", []).append(
                f"知己「{bond_tracks_present['confidant'][0]}」同席品茶，疲劳额外多恢复 40% 并分享了坊间线索。"
            )
        elif best_bond_mult == 1:
            result.setdefault("bond_perk_notes", []).append(
                f"{best_present_bond['stage']}「{best_present_bond['name']}」同席相伴，休憩疲劳额外恢复（共 -25）。"
            )
    elif not result.get("activity_resolution"):
        add("疲劳", max(1, round(time_cost * 2.5 * (1 - survival_reduction))) + pollution_extra_fatigue)
    if not character.get("gm_mode"):
        if best_bond_mult >= 2:
            add("结界共鸣", int(best_present_bond["resonance_per_turn"]), STAT_SOFT_CAP + 20.0)
            result.setdefault("bond_perk_notes", []).append(
                f"挚爱「{best_present_bond['name']}」相伴左右，结界共鸣双倍回升（+6）。"
            )
        elif best_bond_mult == 1 or bond_tracks_present["romance"]:
            add("结界共鸣", 3, STAT_SOFT_CAP + 20.0)
            partner_name = (
                bond_tracks_present["romance"][0]
                if bond_tracks_present["romance"]
                else best_present_bond["name"]
            )
            result.setdefault("bond_perk_notes", []).append(
                f"羁绊「{partner_name}」相伴左右，结界共鸣自然回升。"
            )
    if any(word in text for word in TRAVEL_WORDS):
        add("疲劳", max(0, round(4 * (1 - survival_reduction)) - effects.get("travel_reduction", 0)))

    # Nighttime anomaly pollution drift in high-danger scenes
    current_hour = _number((character.get("time") or {}).get("current_hour"), 12)
    current_scene = str((character.get("status") or {}).get("current_scene") or "")
    canonical_scene = LEGACY_SCENE_ALIASES.get(current_scene, current_scene)
    if (
        not character.get("gm_mode")
        and (current_hour >= 21 or current_hour < 5)
        and canonical_scene in HIGH_DANGER_SCENES
        and _number(state.get("结界共鸣"), 35) < 60
        and not any(word in text for word in REST_WORDS)
    ):
        add("异变污染", 2)

    if ruling.get("is_battle"):
        existing = result.get("spellcard_result") if isinstance(result.get("spellcard_result"), dict) else {}
        tactic = ruling.get("tactic", "clash")
        ruling_spell = str(ruling.get("spellcard_name") or "").strip()
        spell_name = (
            ruling_spell
            if tactic == "switch_card" and ruling_spell
            else _spellcard_name(action_text, result, character)
        )
        duel_continues = bool(ruling.get("duel_continues"))
        active_duel = _active_duel_for(character)

        if duel_continues:
            duel_state = dict(active_duel or {
                "opponent": ruling.get("opponent") or "当前对手",
                "spellcard_name": spell_name,
                "phase": 0,
                "max_phases": 3,
                "observed_pattern": False,
                "graze_stacks": 0,
                "switch_count": 0,
                "adaptation_reset": False,
                "ally_assist_used": False,
                "ally_assist_count": 0,
                "ally_assist_limit": int(ruling.get("ally_assist_limit", 1) or 1),
                "tactics_used": [],
                "status": "active",
            })
            duel_state["opponent"] = ruling.get("opponent") or duel_state["opponent"]
            duel_state["spellcard_name"] = ruling.get("spellcard_name") or spell_name
            duel_state["phase"] = int(ruling.get("duel_phase", duel_state["phase"] + 1))
            if ruling.get("observed_pattern"):
                duel_state["observed_pattern"] = True
            if tactic == "graze":
                duel_state["graze_stacks"] = int(duel_state.get("graze_stacks", 0)) + 1
                if not character.get("gm_mode"):
                    add("灵力", 4, STAT_SOFT_CAP)
            elif tactic == "switch_card":
                duel_state["switch_count"] = int(duel_state.get("switch_count", 0)) + 1
                duel_state["adaptation_reset"] = True
            elif tactic == "ally_assist" and ruling.get("assist_ally"):
                duel_state["assist_ally"] = ruling["assist_ally"]
                duel_state["assist_ally_multiplier"] = int(ruling.get("assist_ally_multiplier") or 1)
                duel_state["assist_ally_stage"] = str(ruling.get("assist_ally_stage") or "")
                duel_state["adaptation_reset"] = True
            assist_limit = max(
                int(_number(duel_state.get("ally_assist_limit"), 1)),
                int(_number(ruling.get("ally_assist_limit"), 1)),
            )
            assist_count = int(_number(
                ruling.get("ally_assist_count"),
                int(_number(duel_state.get("ally_assist_count"), 1 if duel_state.get("ally_assist_used") else 0))
                + (1 if (tactic == "ally_assist" and ruling.get("assist_ally")) else 0),
            ))
            duel_state["ally_assist_limit"] = assist_limit
            duel_state["ally_assist_count"] = assist_count
            duel_state["ally_assist_used"] = bool(assist_count >= assist_limit)
            if duel_state["ally_assist_used"]:
                duel_state["eligible_ally"] = None
                duel_state["eligible_ally_multiplier"] = 0
                duel_state["eligible_ally_stage"] = ""
            elif "eligible_ally" in ruling:
                duel_state["eligible_ally"] = ruling.get("eligible_ally")
                duel_state["eligible_ally_multiplier"] = int(ruling.get("eligible_ally_multiplier") or 0)
                duel_state["eligible_ally_stage"] = str(ruling.get("eligible_ally_stage") or "")
            if ruling.get("countered_intent"):
                duel_state["counter_bonus"] = round(float(_number(duel_state.get("counter_bonus"), 0)) + 6.0, 1)
            if isinstance(ruling.get("enemy_intent"), dict):
                duel_state["enemy_intent"] = dict(ruling["enemy_intent"])
            duel_state.setdefault("tactics_used", []).append(tactic)
            character["active_duel"] = duel_state
            mid_fatigue_cost = int(
                ruling.get("assist_fatigue_cost")
                if ruling.get("assist_fatigue_cost") is not None
                else (2 if ruling.get("assist_ally") else 3)
            )
            if not character.get("gm_mode"):
                add("疲劳", mid_fatigue_cost)
                if tactic != "graze":
                    add("灵力", -2, STAT_SOFT_CAP)
                award_skill("弹幕熟练度", 6)
            metrics = _battle_metrics(character, ruling, duel_state["spellcard_name"], duel_state=duel_state)
            result["spellcard_result"] = {
                **existing,
                "opponent": duel_state["opponent"],
                "spellcard_name": duel_state["spellcard_name"],
                "outcome": "对决进行中",
                "phase": duel_state["phase"],
                "max_phases": duel_state["max_phases"],
                "tactic": tactic,
                "observed_pattern": duel_state["observed_pattern"],
                "graze_stacks": duel_state["graze_stacks"],
                "adaptation_reset": duel_state["adaptation_reset"],
                "ally_assist_used": bool(duel_state.get("ally_assist_used")),
                "ally_assist_count": duel_state["ally_assist_count"],
                "ally_assist_limit": duel_state["ally_assist_limit"],
                "assist_ally": ruling.get("assist_ally"),
                "assist_ally_multiplier": int(ruling.get("assist_ally_multiplier") or 0),
                "assist_ally_stage": str(ruling.get("assist_ally_stage") or ""),
                "eligible_ally": duel_state.get("eligible_ally"),
                "eligible_ally_multiplier": int(duel_state.get("eligible_ally_multiplier") or 0),
                "eligible_ally_stage": str(duel_state.get("eligible_ally_stage") or ""),
                "countered_intent": bool(ruling.get("countered_intent")),
                "enemy_intent": duel_state.get("enemy_intent"),
                "summary": existing.get("summary") or ruling.get("instruction", ""),
                "cost": {"level": "low", "灵力": 4 if tactic == "graze" else -2, "疲劳": mid_fatigue_cost, "受伤": 0},
                "metrics": metrics,
                "rule_source": "deterministic_v2",
            }
            result["active_duel"] = dict(duel_state)
        else:
            # Finalizing a duel (either 1-turn classic clash, phase 3 finale, or graceful yield)
            duel_snapshot = dict(active_duel) if active_duel else None
            if duel_snapshot is not None and tactic == "graze":
                duel_snapshot["graze_stacks"] = int(duel_snapshot.get("graze_stacks", 0)) + 1
            if duel_snapshot is not None and tactic == "read_pattern":
                duel_snapshot["observed_pattern"] = True
            character["active_duel"] = None
            character["duel_preparation"] = None
            mastery_before = character.get("spellcard_mastery", {}).get(spell_name, {}) or {}
            mastery_lvl = int(_number(mastery_before.get("level"), 1))
            cost_reduction = 2 if mastery_lvl >= 5 else 0
            engraving_spirit_reduction = 3 if ruling.get("engraving_trait") == "回灵" else 0
            spirit_cost = max(0, {"none": 0, "low": 3, "medium": 7, "high": 12}.get(ruling.get("cost_level"), 6) - cost_reduction - engraving_spirit_reduction)
            if tactic == "graze":
                spirit_cost = max(0, spirit_cost - 4)
            fatigue_cost = max(0, {"none": 0, "low": 5, "medium": 9, "high": 14}.get(ruling.get("cost_level"), 8) - cost_reduction)
            if ruling.get("overdraft"):
                fatigue_cost += 6
            injury_cost = 0
            outcome = str(ruling.get("outcome") or "")
            is_yield = tactic == "yield" or outcome in ("体面认输", "边打边谈", "停战撤离")
            if not character.get("gm_mode") and not is_yield and "胜利" not in outcome and outcome != "平局":
                injury_cost = 0 if ruling.get("assist_ally") else 8
            injury_cost = max(0, injury_cost - effects.get("injury_reduction", 0))
            spirit_cost = max(0, spirit_cost - effects.get("spirit_reduction", 0))
            metrics = _battle_metrics(character, ruling, spell_name, duel_state=duel_snapshot)
            result["spellcard_result"] = {
                **existing,
                "opponent": ruling.get("opponent"),
                "spellcard_name": spell_name,
                "outcome": outcome,
                "phase": ruling.get("duel_phase", 1),
                "tactic": tactic,
                "active_traits": ruling.get("active_traits", []),
                "overdraft": bool(ruling.get("overdraft")),
                "final_burst_triggered": bool(ruling.get("final_burst_triggered")),
                "final_burst_bonus": float(ruling.get("final_burst_bonus") or 0.0),
                "adaptation_reset": bool(ruling.get("adaptation_reset")),
                "assist_ally": ruling.get("assist_ally"),
                "assist_ally_multiplier": int(ruling.get("assist_ally_multiplier") or 0),
                "assist_ally_stage": str(ruling.get("assist_ally_stage") or ""),
                "ally_assist_used": bool(ruling.get("ally_assist_used")),
                "ally_assist_count": int(ruling.get("ally_assist_count") or 0),
                "ally_assist_limit": int(ruling.get("ally_assist_limit") or 1),
                "hard_mode": bool(ruling.get("hard_mode")),
                "summary": existing.get("summary") or ruling.get("instruction", ""),
                "cost": {
                    "level": ruling.get("cost_level"),
                    "灵力": -spirit_cost,
                    "疲劳": fatigue_cost,
                    "受伤": injury_cost,
                },
                "metrics": metrics,
                "rule_source": "deterministic_v2",
            }
            if not character.get("gm_mode"):
                add("疲劳", fatigue_cost)
                add("灵力", -spirit_cost, 999999)
                if is_yield:
                    award_skill("交涉熟练度", 10)
                    award_skill("弹幕熟练度", 6)
                elif "胜利" in outcome:
                    award_skill("弹幕熟练度", 18)
                elif outcome == "平局":
                    award_skill("弹幕熟练度", 13)
                else:
                    award_skill("弹幕熟练度", 9)
                    add("受伤", injury_cost)
                    add("异变污染", 4)
            mastery_progress = _update_spellcard_mastery(character, result, ruling, spell_name)
            result["spellcard_result"]["mastery"] = mastery_progress
            try:
                from backend.services.progression_service import maybe_learn_boss_spellcard
                learned_card = maybe_learn_boss_spellcard(
                    character, str(ruling.get("opponent") or ""), outcome, publish=publish_unlock,
                )
                if learned_card:
                    result["spellcard_result"]["learned_spellcard"] = learned_card
            except Exception as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("game_rules.learn_boss_spellcard", exc)
            result["active_duel"] = None

    if result.get("is_dead") is True and not character.get("gm_mode"):
        add("受伤", 100)
    elif character.get("gm_mode"):
        result["is_dead"] = False

    result["time_cost"] = time_cost
    if result.get("_activity_fatigue_delta"):
        delta["疲劳"] = round(delta.get("疲劳", 0) + result.pop("_activity_fatigue_delta"), 2)
    sync_derived_player_status(character, sync_health=False)
    result["new_energy_state"] = character.get("time", {}).get("energy_state", "精力充沛")
    result["player_state_delta"] = delta
    result["skill_progress_delta"] = skill_progress_delta
    result["rule_resolution"] = {
        "version": "deterministic_v2",
        "battle": ruling if ruling.get("is_battle") else None,
        "state_delta": delta,
    }
    return result["rule_resolution"]
