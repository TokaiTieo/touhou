import logging
"""Incremental NPC relationships with V6 numeric stages and legacy strings."""

from datetime import datetime
from typing import Dict
from backend.services.relationship_policy_service import relationship_update_policy
from backend.services.npc_identity_service import canonical_npc_name

logger = logging.getLogger(__name__)


TOP_BOND_STAGE = "挚友"
TOP_BOND_THRESHOLD = 88
ULTIMATE_BOND_STAGE = "挚爱"
ULTIMATE_BOND_THRESHOLD = 96
CONFIRMED_ROMANCE_STAGES = ("恋人", "伴侣", "道侣", ULTIMATE_BOND_STAGE)
CONFIRMED_ROMANCE_STATUSES = ("lover", "partner", "beloved", "legacy_confirmed")

ATTITUDE_SCORES = (
    (("不共戴天", "死敌"), -100, "死敌"),
    (("仇恨", "敌对"), -75, "敌对"),
    (("蔑视", "轻视", "警惕"), -30, "疏离"),
    (("挚爱",), ULTIMATE_BOND_THRESHOLD, ULTIMATE_BOND_STAGE),
    (("恋人", "热恋", "深爱", "伴侣", "道侣"), 90, "恋人"),
    (("挚友", "莫逆", "生死之交"), 88, TOP_BOND_STAGE),
    (("亲密", "两肋插刀"), 70, "亲密"),
    (("崇拜", "信任"), 55, "信赖"),
    (("友好", "熟悉"), 30, "友好"),
    (("中立",), 0, "相识"),
)


def parse_relationship_changes(content: str) -> Dict[str, str]:
    result = {}
    if not content or content.strip() in ("", "null", "None"):
        return result
    for part in [value.strip() for value in content.split(",")]:
        if ":" not in part:
            continue
        name, attitude = part.split(":", 1)
        if name.strip() and attitude.strip():
            result[canonical_npc_name(name.strip())] = attitude.strip()
    return result


def build_relationship_string(rel_map: Dict[str, str]) -> str:
    return ",".join(f"{name}:{attitude}" for name, attitude in (rel_map or {}).items())


def _progress_for_attitude(attitude: str):
    for words, score, stage in ATTITUDE_SCORES:
        if any(word in str(attitude or "") for word in words):
            return score, stage
    return 10, "相识"


def _stage_for_score(score: float) -> str:
    if score <= -75:
        return "死敌"
    if score <= -40:
        return "敌对"
    if score < 0:
        return "疏离"
    if score < 25:
        return "相识"
    if score < 50:
        return "友好"
    if score < 70:
        return "信赖"
    if score < TOP_BOND_THRESHOLD:
        return "亲密"
    return TOP_BOND_STAGE


def high_bond_payoff(stage: str, score: float, status: str = "") -> Dict:
    """Return high-bond badge, tier, multiplier, and unlockable narrative note for top/ultimate bonds."""
    numeric_score = float(score or 0)
    is_ultimate = (
        (stage == ULTIMATE_BOND_STAGE or status == "beloved")
        and numeric_score >= ULTIMATE_BOND_THRESHOLD
    )
    if is_ultimate:
        return {
            "unlocked": True,
            "stage": ULTIMATE_BOND_STAGE,
            "tier": "ultimate",
            "multiplier": 2,
            "affinity_locked": True,
            "badge": "此生挚爱",
            "note": (
                "已缔结终极誓约「挚爱」（双倍羁绊 2x · 好感锁定不降）：好感度只增不减；符卡对决每场可援护 2 次（中段 +12 / 终符 +16 / 疲劳 1）、"
                "休憩疲劳恢复提升至 -32、同场每回合 +6 结界共鸣、异变调查额外 +8%。"
            ),
        }
    unlocked = numeric_score >= TOP_BOND_THRESHOLD or stage in (TOP_BOND_STAGE, "恋人", "伴侣", "道侣")
    if not unlocked:
        return {"unlocked": False, "stage": stage, "tier": "none", "multiplier": 0, "affinity_locked": False, "badge": "", "note": ""}
    mult = 1 if numeric_score >= TOP_BOND_THRESHOLD else 0
    if stage in ("伴侣", "道侣"):
        badge = "一生相伴"
        note = (
            "已缔结长久相伴之约（顶阶羁绊 1x）：在场可发动符卡援护×1（中段 +6 / 终符 +8 / 疲劳 2）、"
            "休憩疲劳恢复至 -25、每回合 +3 结界共鸣、调查 +4%；好感达 96 后可许下「终极誓约」晋升挚爱。"
            if mult == 1
            else "已缔结长久相伴之约：在日常同游、心事吐露与危机协战中彼此无条件托付。"
        )
    elif stage == "恋人":
        badge = "心意相许"
        note = (
            "已确认恋心（顶阶羁绊 1x）：可触发专属私密对话，并在符卡援护×1、休憩恢复（-25）、每回合 +3 结界共鸣与调查 +4% 中获得协力加成。"
            if mult == 1
            else "已确认恋心：可触发专属私密对话与更亲近的日常回应。"
        )
    else:
        badge = "莫逆之交"
        note = (
            "已达幻想乡最高普通羁绊「挚友」（顶阶羁绊 1x）：会主动吐露平日不对外人道的心事与隐秘传闻，"
            "并在场提供符卡援护×1（中段 +6 / 终符 +8 / 疲劳 2）、休憩恢复至 -25、每回合 +3 结界共鸣与异变调查 +4%。"
        )
    return {
        "unlocked": True,
        "stage": stage,
        "tier": "top" if mult >= 1 else "romance",
        "multiplier": mult,
        "affinity_locked": False,
        "badge": badge,
        "note": note,
    }


def _npc_bond_snapshot(character: Dict, npc_name: str) -> Dict:
    name = canonical_npc_name(npc_name)
    progress_map = character.get("relationship_progress") or {}
    progress = progress_map.get(name) if isinstance(progress_map, dict) else None
    progress = progress if isinstance(progress, dict) else {}
    dims_map = character.get("relationship_dimensions") or {}
    dims = dims_map.get(name) if isinstance(dims_map, dict) else None
    dims = dims if isinstance(dims, dict) else {}
    boundaries = character.get("relationship_boundaries") or {}
    boundary = boundaries.get(name) if isinstance(boundaries, dict) else None
    boundary = boundary if isinstance(boundary, dict) else {}
    rel_map = character.get("relationships_map") or {}
    map_att = str(rel_map.get(name) or "").strip() if isinstance(rel_map, dict) else ""
    entry_att = str(progress.get("attitude") or "").strip()

    score = max(
        float(progress.get("score", 0) or 0),
        float(dims.get("familiarity", 0) or 0),
    )
    stage = str(progress.get("stage") or "")
    if not progress and map_att:
        inferred_score, inferred_stage = _progress_for_attitude(map_att)
        score = max(score, float(inferred_score))
        if not stage:
            stage = inferred_stage

    has_dims = bool(dims)
    status = str(dims.get("status") or "unconfirmed")
    romance_closed = boundary.get("romance") == "closed"
    has_ultimate_text = (
        stage == ULTIMATE_BOND_STAGE
        or entry_att.startswith(ULTIMATE_BOND_STAGE)
        or map_att.startswith(ULTIMATE_BOND_STAGE)
    )
    has_ultimate_marker = (
        status == "beloved"
        or ((status == "legacy_confirmed" or not has_dims) and has_ultimate_text)
    )
    is_beloved = bool(not romance_closed and has_ultimate_marker and score >= ULTIMATE_BOND_THRESHOLD)
    has_romance_text = (
        stage in CONFIRMED_ROMANCE_STAGES
        or entry_att.startswith(CONFIRMED_ROMANCE_STAGES)
        or map_att.startswith(CONFIRMED_ROMANCE_STAGES)
    )
    is_confirmed_romance = bool(
        not romance_closed
        and (
            status in CONFIRMED_ROMANCE_STATUSES
            or (not has_dims and has_romance_text)
        )
    )

    if is_beloved:
        effective_stage = ULTIMATE_BOND_STAGE
    elif romance_closed:
        effective_stage = _stage_for_score(score)
    elif status == "beloved":
        # Score dropped below 96 while status remained beloved -> gracefully step down
        effective_stage = "伴侣" if score >= 70 else _stage_for_score(score)
    elif status == "partner":
        effective_stage = "伴侣"
    elif status == "lover":
        effective_stage = "恋人"
    elif status == "legacy_confirmed":
        if stage == ULTIMATE_BOND_STAGE and score < ULTIMATE_BOND_THRESHOLD:
            effective_stage = "伴侣" if score >= 70 else _stage_for_score(score)
        elif stage in CONFIRMED_ROMANCE_STAGES:
            effective_stage = stage
        elif map_att.startswith(("伴侣", "道侣")):
            effective_stage = "道侣" if map_att.startswith("道侣") else "伴侣"
        else:
            effective_stage = "恋人"
    elif is_confirmed_romance and stage in CONFIRMED_ROMANCE_STAGES:
        effective_stage = ("伴侣" if score >= 70 else _stage_for_score(score)) if (
            stage == ULTIMATE_BOND_STAGE and score < ULTIMATE_BOND_THRESHOLD
        ) else stage
    else:
        effective_stage = _stage_for_score(score)

    return {
        "npc_name": name,
        "score": score,
        "status": status,
        "stage": effective_stage,
        "romance_closed": romance_closed,
        "is_beloved": is_beloved,
        "is_confirmed_romance": is_confirmed_romance,
    }


def is_beloved_locked(character: Dict, npc_name: str) -> bool:
    """Return True when the NPC is in active 挚爱 and their affinity score cannot decay."""
    if not isinstance(character, dict) or not npc_name:
        return False
    return bool(_npc_bond_snapshot(character, npc_name)["is_beloved"])


def beloved_score_floor(character: Dict, npc_name: str) -> float:
    """Return the non-decaying score floor for an active 挚爱 NPC, or -100.0 otherwise."""
    if not isinstance(character, dict) or not npc_name:
        return -100.0
    snap = _npc_bond_snapshot(character, npc_name)
    if not snap["is_beloved"]:
        return -100.0
    return min(100.0, max(float(snap["score"] or 0), float(ULTIMATE_BOND_THRESHOLD)))


def bond_tier_multiplier(character: Dict, npc_name: str) -> int:
    """Unified bond gameplay multiplier: 2 for confirmed 挚爱 (>=96), 1 for 挚友 or >=88 confirmed romance, else 0."""
    if not isinstance(character, dict) or not npc_name:
        return 0
    snap = _npc_bond_snapshot(character, npc_name)
    if snap["is_beloved"]:
        return 2
    if snap["score"] >= TOP_BOND_THRESHOLD:
        return 1
    return 0


def resolve_bond_bonuses(character: Dict, npc_name: str) -> Dict:
    """Single source of truth for 1x (挚友 / >=88 top bond) and 2x (挚爱 >=96 ultimate bond) gameplay buffs."""
    snap = _npc_bond_snapshot(character, npc_name) if (isinstance(character, dict) and npc_name) else {
        "npc_name": canonical_npc_name(npc_name) if npc_name else "",
        "score": 0.0,
        "status": "unconfirmed",
        "stage": "相识",
        "romance_closed": False,
        "is_beloved": False,
        "is_confirmed_romance": False,
    }
    mult = bond_tier_multiplier(character, npc_name) if (isinstance(character, dict) and npc_name) else 0
    if mult >= 2:
        tier = "ultimate"
        summary = "双倍羁绊（2x · 好感锁定不降）：对决援护×2（+12中段/+16终符/疲劳1）、休憩-32疲劳、每回合+6共鸣、调查+8%"
    elif mult == 1:
        tier = "top"
        summary = "顶阶羁绊（1x）：对决援护×1（+6中段/+8终符/疲劳2）、休憩-25疲劳、每回合+3共鸣、调查+4%"
    else:
        tier = "none"
        summary = ""
    return {
        "npc_name": snap["npc_name"],
        "stage": snap["stage"],
        "score": snap["score"],
        "status": snap["status"],
        "tier": tier,
        "multiplier": mult,
        "affinity_locked": mult >= 2,
        "duel_assist_eligible": mult >= 1,
        "duel_assist_limit": 2 if mult >= 2 else (1 if mult == 1 else 0),
        "duel_midphase_margin": 16.0 if mult >= 2 else (10.0 if mult == 1 else 4.0),
        "duel_finale_bonus": 16.0 if mult >= 2 else (8.0 if mult == 1 else 0.0),
        "duel_fatigue_cost": 1 if mult >= 2 else (2 if mult == 1 else 3),
        "duel_defeat_injury": 0 if mult >= 1 else 8,
        "rest_fatigue_extra": -14 if mult >= 2 else (-7 if mult == 1 else 0),
        "rest_fatigue_total": -32 if mult >= 2 else (-25 if mult == 1 else -18),
        "resonance_per_turn": 6 if mult >= 2 else (3 if mult == 1 else 0),
        "investigation_bonus": 8 if mult >= 2 else (4 if mult == 1 else 0),
        "summary": summary,
    }


def _upgrade_leading_intimate_prefix(text: str) -> str:
    raw = str(text or "")
    stripped = raw.strip()
    if stripped == "亲密":
        return TOP_BOND_STAGE
    if stripped.startswith(("亲密(", "亲密（", "亲密 ", "亲密-", "亲密：", "亲密:")):
        return f"{TOP_BOND_STAGE}{stripped[2:]}"
    return raw


def _apply_high_bond_metadata(entry: Dict, stage: str, score: float, status: str = "") -> Dict:
    payoff = high_bond_payoff(stage, score, status=status)
    if payoff["unlocked"]:
        entry["high_bond_unlocked"] = True
        entry["high_bond_badge"] = payoff["badge"]
        entry["high_bond_note"] = payoff["note"]
        entry["high_bond_tier"] = payoff["tier"]
        entry["high_bond_multiplier"] = payoff["multiplier"]
        entry["high_bond_affinity_locked"] = bool(payoff.get("affinity_locked"))
    else:
        entry.pop("high_bond_unlocked", None)
        entry.pop("high_bond_badge", None)
        entry.pop("high_bond_note", None)
        entry.pop("high_bond_tier", None)
        entry.pop("high_bond_multiplier", None)
        entry.pop("high_bond_affinity_locked", None)
    return payoff


def _rewrite_leading_stage_prefix(attitude: str, target_stage: str) -> str:
    """Rewrite a stale leading stage prefix to target_stage while preserving parenthetical notes."""
    text = str(attitude or "").strip()
    if not text or not target_stage or text.startswith(target_stage):
        return text
    for prefix in (
        "挚爱", "道侣", "伴侣", "恋人", "热恋", "深爱",
        "挚友", "莫逆", "生死之交", "亲密", "信赖", "崇拜", "信任",
        "友好", "友善", "熟悉", "相识", "中立", "冷淡", "疏离", "警惕",
        "轻视", "蔑视", "厌恶", "敌对", "仇恨", "死敌", "不共戴天",
    ):
        if text.startswith(prefix):
            rest = text[len(prefix):]
            if not rest or rest[0] in ("(", "（", " ", ":", "：", "·", "-"):
                return f"{target_stage}{rest}"
    return text


def ensure_relationship_progress(character: Dict) -> Dict:
    progress = character.setdefault("relationship_progress", {})
    dims_map = character.get("relationship_dimensions") or {}
    boundaries = character.get("relationship_boundaries") or {}
    rel_map = character.get("relationships_map")
    for name, attitude in (rel_map or {}).items():
        if name not in progress:
            score, stage = _progress_for_attitude(attitude)
            dims = dims_map.get(name) if isinstance(dims_map, dict) else None
            status = dims.get("status") if isinstance(dims, dict) else "unconfirmed"
            entry = {
                "score": score, "stage": stage, "attitude": attitude,
                "reason": "从旧关系记录自动索引", "updated_at": None,
            }
            _apply_high_bond_metadata(entry, stage, score, status=status)
            progress[name] = entry
    for name, entry in list(progress.items()):
        if not isinstance(entry, dict):
            continue
        score = float(entry.get("score", 0) or 0)
        dims = dims_map.get(name) if isinstance(dims_map, dict) else None
        has_dims = isinstance(dims, dict) and bool(dims)
        status = str(dims.get("status") or "unconfirmed") if has_dims else "unconfirmed"
        fam_score = float(dims.get("familiarity", 0) or 0) if has_dims else 0.0
        boundary = boundaries.get(name) if isinstance(boundaries, dict) else None
        romance_closed = isinstance(boundary, dict) and boundary.get("romance") == "closed"
        stage = str(entry.get("stage") or "")
        entry_att = str(entry.get("attitude") or "").strip()
        map_att = str(rel_map.get(name) or "").strip() if isinstance(rel_map, dict) else ""
        has_ultimate_text = (
            stage == ULTIMATE_BOND_STAGE
            or entry_att.startswith(ULTIMATE_BOND_STAGE)
            or map_att.startswith(ULTIMATE_BOND_STAGE)
        )
        has_ultimate_marker = (
            status == "beloved"
            or ((status == "legacy_confirmed" or not has_dims) and has_ultimate_text)
        )
        is_active_beloved = bool(
            not romance_closed
            and has_ultimate_marker
            and max(score, fam_score) >= ULTIMATE_BOND_THRESHOLD
        )
        if is_active_beloved:
            locked_score = min(100.0, max(score, fam_score, float(ULTIMATE_BOND_THRESHOLD)))
            if score < locked_score:
                score = locked_score
                entry["score"] = locked_score
            if has_dims and fam_score < locked_score:
                dims["familiarity"] = locked_score
        has_romance_text = (
            stage in CONFIRMED_ROMANCE_STAGES
            or entry_att.startswith(CONFIRMED_ROMANCE_STAGES)
            or map_att.startswith(CONFIRMED_ROMANCE_STAGES)
        )
        is_confirmed_romance = (
            not romance_closed
            and (
                status in CONFIRMED_ROMANCE_STATUSES
                or (not has_dims and has_romance_text)
            )
        )
        # Backward-compat for V8-V14 saves where >=88 was previously stored as duplicate "亲密"
        if score >= TOP_BOND_THRESHOLD and not is_confirmed_romance and stage in ("", "亲密"):
            stage = TOP_BOND_STAGE
            entry["stage"] = stage
            if entry_att:
                entry_att = _upgrade_leading_intimate_prefix(entry_att)
                entry["attitude"] = entry_att
            if isinstance(rel_map, dict) and name in rel_map and map_att:
                map_att = _upgrade_leading_intimate_prefix(map_att)
                rel_map[name] = map_att

        effective_stage = stage or _stage_for_score(score)
        needs_prefix_sync = False
        if is_active_beloved:
            if (
                effective_stage != ULTIMATE_BOND_STAGE
                or (entry_att and not entry_att.startswith(ULTIMATE_BOND_STAGE))
                or (map_att and not map_att.startswith(ULTIMATE_BOND_STAGE))
            ):
                effective_stage = ULTIMATE_BOND_STAGE
                needs_prefix_sync = True
        elif (romance_closed or (has_dims and status not in CONFIRMED_ROMANCE_STATUSES)) and (
            effective_stage in CONFIRMED_ROMANCE_STAGES
            or entry_att.startswith(CONFIRMED_ROMANCE_STAGES)
            or map_att.startswith(CONFIRMED_ROMANCE_STAGES)
        ):
            effective_stage = _stage_for_score(score)
            needs_prefix_sync = True
        elif has_dims and status in ("lover", "partner") and (
            effective_stage == ULTIMATE_BOND_STAGE
            or entry_att.startswith(ULTIMATE_BOND_STAGE)
            or map_att.startswith(ULTIMATE_BOND_STAGE)
        ):
            effective_stage = "伴侣" if status == "partner" else "恋人"
            needs_prefix_sync = True
        elif (
            effective_stage == ULTIMATE_BOND_STAGE
            or entry_att.startswith(ULTIMATE_BOND_STAGE)
            or map_att.startswith(ULTIMATE_BOND_STAGE)
        ) and score < ULTIMATE_BOND_THRESHOLD:
            effective_stage = "伴侣" if score >= 70 else _stage_for_score(score)
            needs_prefix_sync = True

        if needs_prefix_sync:
            entry["stage"] = effective_stage
            if entry_att:
                entry_att = _rewrite_leading_stage_prefix(entry_att, effective_stage)
                entry["attitude"] = entry_att
            if isinstance(rel_map, dict) and name in rel_map and map_att:
                map_att = _rewrite_leading_stage_prefix(map_att, effective_stage)
                rel_map[name] = map_att
        _apply_high_bond_metadata(entry, effective_stage, score, status="" if romance_closed else status)
    return progress


def _has_reason_paren(text: str) -> bool:
    s = str(text or "")
    return "(" in s or "（" in s


def _extract_reason(attitude: str) -> str:
    s = str(attitude or "")
    if "(" in s:
        return s.split("(", 1)[1].rstrip("）)")
    if "（" in s:
        return s.split("（", 1)[1].rstrip("）)")
    return "本回合关系变化"


from backend.services.turn_service import absolute_hour as _absolute_hour


def _history_sort_key(item: Dict):
    if not isinstance(item, dict):
        return (0.0, "")
    abs_h = item.get("absolute_hour")
    if abs_h is not None:
        try:
            key_hour = float(abs_h)
        except (TypeError, ValueError):
            key_hour = 0.0
    elif item.get("day") is not None:
        try:
            key_hour = (max(1, int(float(item.get("day") or 1))) - 1) * 24.0 + float(item.get("hour", 0) or 0)
        except (TypeError, ValueError):
            key_hour = float(item.get("hour", 0) or 0)
    else:
        try:
            key_hour = float(item.get("hour", 0) or 0)
        except (TypeError, ValueError):
            key_hour = 0.0
    return (key_hour, str(item.get("timestamp") or ""))


def get_current_relationships(character: Dict) -> str:
    rel_map = character.get("relationships_map")
    if rel_map is None:
        history = character.get("relationships_history", [])
        if history:
            latest = sorted(history, key=_history_sort_key, reverse=True)[0]
            rel_map = parse_relationship_changes(latest.get("content", ""))
        else:
            rel_map = {}
        character["relationships_map"] = rel_map
    ensure_relationship_progress(character)
    return build_relationship_string(rel_map)


def update_relationships(
    character: Dict,
    new_content: str,
    current_hour: int,
    max_history: int = 20,
    interaction_text: str = "",
    turn_id: str = None,
    confirmation_override: bool = False,
):
    if not new_content or new_content.strip() in ("", "null", "None"):
        return {}
    applied_turns = character.setdefault("relationship_turn_receipts", [])
    if turn_id and turn_id in applied_turns:
        return {}
    get_current_relationships(character)
    rel_map = character["relationships_map"]
    progress = ensure_relationship_progress(character)
    accepted = {}
    for name, attitude in parse_relationship_changes(new_content).items():
        old_attitude = rel_map.get(name, "")
        if _has_reason_paren(old_attitude) and not _has_reason_paren(attitude):
            logger.warning(f"⛔ 关系更新被拒绝（旧有原因未提供新依据）：{name}: {old_attitude} → {attitude}")
            continue
        requested_score, requested_stage = _progress_for_attitude(attitude)
        old_progress = progress.get(name, {})
        old_score = float(old_progress.get("score", 0) or 0)
        pre_snap = _npc_bond_snapshot(character, name)
        beloved_active = bool(pre_snap["is_beloved"])
        old_effective_score = max(old_score, float(pre_snap["score"] or 0)) if beloved_active else old_score
        beloved_floor = min(100.0, max(old_effective_score, float(ULTIMATE_BOND_THRESHOLD))) if beloved_active else None
        policy = relationship_update_policy(
            character, name, old_effective_score, requested_score, interaction_text
        )
        score = float(policy["score"])
        if score > old_effective_score and not character.get("gm_mode"):
            negotiation = float((character.get("player_state") or {}).get("交涉熟练度", 0) or 0)
            bonus_mult = 1.0 + min(0.5, int(negotiation // 25) * 0.1)
            if bonus_mult > 1.0:
                boosted = round(old_effective_score + (score - old_effective_score) * bonus_mult, 2)
                score = min(policy.get("gain_ceiling", 100), boosted)
        beloved_drop_prevented = False
        if beloved_active and beloved_floor is not None:
            if score < beloved_floor or requested_score < beloved_floor or policy.get("reason") == "beloved_affinity_locked":
                score = max(score, beloved_floor)
                beloved_drop_prevented = score == beloved_floor and requested_score < beloved_floor
            score = min(100.0, max(score, beloved_floor))
        stage = _stage_for_score(score)
        from backend.services.relationship_dynamics_service import relationship_dimensions
        dimensions = relationship_dimensions(character, name)
        boundary = (character.get("relationship_boundaries") or {}).get(name) or {}
        romance_closed = isinstance(boundary, dict) and boundary.get("romance") == "closed"
        if confirmation_override and character.get("gm_mode") and requested_stage == "恋人" and not beloved_active:
            if str(attitude or "").strip().startswith(("伴侣", "道侣")):
                dimensions["status"] = "partner"
                dimensions["bond_archetype"] = "romance"
                dimensions["bond_tier"] = max(int(dimensions.get("bond_tier") or 0), 2)
            else:
                dimensions["status"] = "lover"
        elif confirmation_override and character.get("gm_mode") and requested_stage == ULTIMATE_BOND_STAGE:
            dimensions["status"] = "beloved"
            dimensions["bond_archetype"] = "romance"
            dimensions["bond_tier"] = 3
        if beloved_active and not romance_closed:
            dimensions["familiarity"] = min(100.0, max(float(dimensions.get("familiarity", 0) or 0), score))
            stage = ULTIMATE_BOND_STAGE
        else:
            dimensions["familiarity"] = max(0, min(100, score))
            if not romance_closed and dimensions["status"] == "beloved":
                stage = ULTIMATE_BOND_STAGE if score >= ULTIMATE_BOND_THRESHOLD else ("伴侣" if score >= 70 else _stage_for_score(score))
            elif not romance_closed and dimensions["status"] in ("lover", "partner", "legacy_confirmed"):
                if dimensions["status"] == "legacy_confirmed":
                    prior_stage = old_progress.get("stage") or "恋人"
                    stage = ("伴侣" if score >= 70 else _stage_for_score(score)) if (
                        prior_stage == ULTIMATE_BOND_STAGE and score < ULTIMATE_BOND_THRESHOLD
                    ) else prior_stage
                else:
                    stage = "伴侣" if dimensions["status"] == "partner" else "恋人"
        reason = _extract_reason(attitude)
        effective_attitude = attitude
        status_now = str(dimensions.get("status") or "unconfirmed")
        old_stage = str(old_progress.get("stage") or "")
        legacy_was_beloved = status_now == "legacy_confirmed" and old_stage == ULTIMATE_BOND_STAGE
        unauthorized_romance = (
            requested_stage == "恋人"
            and (romance_closed or status_now not in CONFIRMED_ROMANCE_STATUSES)
        ) or (
            status_now == "lover" and str(attitude or "").strip().startswith(("伴侣", "道侣"))
        )
        unauthorized_ultimate = requested_stage == ULTIMATE_BOND_STAGE and (
            romance_closed
            or (status_now != "beloved" and not legacy_was_beloved)
            or score < ULTIMATE_BOND_THRESHOLD
        )
        if beloved_active and not romance_closed:
            if not str(attitude or "").strip().startswith(ULTIMATE_BOND_STAGE):
                if beloved_drop_prevented:
                    effective_attitude = f"{ULTIMATE_BOND_STAGE}({reason}；终极誓约好感锁定不降)"
                else:
                    effective_attitude = f"{ULTIMATE_BOND_STAGE}({reason})"
        elif policy["clamped"] or unauthorized_romance or unauthorized_ultimate:
            effective_attitude = f"{stage}({reason}；关系按既有经历逐步发展)"
        rel_map[name] = effective_attitude
        effective_clamped = bool(policy["clamped"] or beloved_drop_prevented)
        effective_pacing_reason = "beloved_affinity_locked" if beloved_drop_prevented else policy["reason"]
        effective_delta = round(score - old_effective_score, 4)
        progress_entry = {
            "score": score, "stage": stage, "attitude": effective_attitude,
            "reason": reason, "updated_at": datetime.now().isoformat(),
            "requested_stage": requested_stage,
            "pacing_reason": effective_pacing_reason,
        }
        payoff = _apply_high_bond_metadata(progress_entry, stage, score, status="" if romance_closed else status_now)
        progress[name] = progress_entry
        entered_top_bond = payoff["unlocked"] and float(old_score or 0) < TOP_BOND_THRESHOLD
        entered_ultimate_bond = (
            payoff.get("tier") == "ultimate"
            and (float(old_score or 0) < ULTIMATE_BOND_THRESHOLD or old_stage != ULTIMATE_BOND_STAGE)
        )
        if entered_top_bond or entered_ultimate_bond:
            try:
                from backend.services.codex_service import record_bond_milestone
                milestone_stage = ULTIMATE_BOND_STAGE if entered_ultimate_bond else stage
                record_bond_milestone(name, f"top_bond:{milestone_stage}", character=character)
            except Exception as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("relationship_service.codex_top_bond", exc)
        accepted[name] = {
            "attitude": effective_attitude,
            "score": score,
            "delta": effective_delta,
            "stage": stage,
            "requested_stage": requested_stage,
            "clamped": effective_clamped,
            "pacing_reason": effective_pacing_reason,
            "high_bond_unlocked": payoff["unlocked"],
            "high_bond_badge": payoff["badge"],
            "affinity_locked": bool(payoff.get("affinity_locked")),
        }

    full_content = build_relationship_string(rel_map)
    history = character.get("relationships_history", [])
    day = max(1, int(float((character.get("time") or {}).get("current_day", 1) or 1)))
    abs_hour = _absolute_hour(character, current_hour=current_hour, day=day)
    history.append({
        "day": day,
        "hour": current_hour,
        "absolute_hour": abs_hour,
        "content": full_content,
        "timestamp": datetime.now().isoformat(),
    })
    history.sort(key=_history_sort_key, reverse=True)
    character["relationships_history"] = history[:max_history]
    if turn_id:
        character["relationship_turn_receipts"] = (applied_turns + [turn_id])[-80:]
    return accepted


def apply_relationship_delta(
    character: Dict,
    npc_name: str,
    delta: float,
    reason: str,
) -> Dict:
    """Apply a small deterministic relationship change for local systems."""
    npc_name = canonical_npc_name(npc_name)
    get_current_relationships(character)
    progress = ensure_relationship_progress(character)
    current = progress.get(npc_name, {})
    old_score = float(current.get("score", 0) or 0)
    old_stage = str(current.get("stage") or "")
    pre_snap = _npc_bond_snapshot(character, npc_name)
    beloved_active = bool(pre_snap["is_beloved"])
    old_effective_score = max(old_score, float(pre_snap["score"] or 0)) if beloved_active else old_score
    new_score = max(-100, min(100, old_effective_score + float(delta or 0)))
    if new_score > old_effective_score and not character.get("gm_mode"):
        # Server-authored gifts, shared errands and festival rewards are
        # ordinary friendly gestures, never a request to lift a boundary.
        policy = relationship_update_policy(character, npc_name, old_effective_score, new_score, "")
        new_score = min(new_score, policy.get("gain_ceiling", 100))
    beloved_drop_prevented = False
    if beloved_active:
        beloved_floor = min(100.0, max(old_effective_score, float(ULTIMATE_BOND_THRESHOLD)))
        if new_score < beloved_floor:
            new_score = beloved_floor
            beloved_drop_prevented = True
        new_score = min(100.0, max(new_score, beloved_floor))
    stage = _stage_for_score(new_score)
    from backend.services.relationship_dynamics_service import relationship_dimensions
    dimensions = relationship_dimensions(character, npc_name)
    boundary = (character.get("relationship_boundaries") or {}).get(npc_name) or {}
    romance_closed = isinstance(boundary, dict) and boundary.get("romance") == "closed"
    if beloved_active and not romance_closed:
        dimensions["familiarity"] = min(100.0, max(float(dimensions.get("familiarity", 0) or 0), new_score))
        stage = ULTIMATE_BOND_STAGE
    else:
        dimensions["familiarity"] = max(0, new_score)
        if not romance_closed and dimensions["status"] == "beloved":
            stage = ULTIMATE_BOND_STAGE if new_score >= ULTIMATE_BOND_THRESHOLD else ("伴侣" if new_score >= 70 else _stage_for_score(new_score))
        elif not romance_closed and dimensions["status"] in ("lover", "partner", "legacy_confirmed"):
            if dimensions["status"] == "legacy_confirmed":
                prior_stage = current.get("stage") or "恋人"
                stage = ("伴侣" if new_score >= 70 else _stage_for_score(new_score)) if (
                    prior_stage == ULTIMATE_BOND_STAGE and new_score < ULTIMATE_BOND_THRESHOLD
                ) else prior_stage
            else:
                stage = "伴侣" if dimensions["status"] == "partner" else "恋人"
    attitude = f"{stage}({reason})"
    character["relationships_map"][npc_name] = attitude
    effective_delta = round(new_score - old_effective_score, 4)
    progress_entry = {
        "score": new_score,
        "stage": stage,
        "attitude": attitude,
        "reason": reason,
        "updated_at": datetime.now().isoformat(),
        "pacing_reason": "beloved_affinity_locked" if beloved_drop_prevented else "deterministic_local_action",
    }
    payoff = _apply_high_bond_metadata(progress_entry, stage, new_score, status="" if romance_closed else dimensions["status"])
    progress[npc_name] = progress_entry
    entered_top_bond = payoff["unlocked"] and old_score < TOP_BOND_THRESHOLD
    entered_ultimate_bond = (
        payoff.get("tier") == "ultimate"
        and (old_score < ULTIMATE_BOND_THRESHOLD or old_stage != ULTIMATE_BOND_STAGE)
    )
    if entered_top_bond or entered_ultimate_bond:
        try:
            from backend.services.codex_service import record_bond_milestone
            milestone_stage = ULTIMATE_BOND_STAGE if entered_ultimate_bond else stage
            record_bond_milestone(npc_name, f"top_bond:{milestone_stage}", character=character)
        except Exception as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("relationship_service.codex_top_bond_delta", exc)
    history = character.setdefault("relationships_history", [])
    time_info = character.get("time") or {}
    day = max(1, int(float(time_info.get("current_day", 1) or 1)))
    hour = time_info.get("current_hour", 0)
    history.append({
        "day": day,
        "hour": hour,
        "absolute_hour": _absolute_hour(character, current_hour=hour, day=day),
        "content": build_relationship_string(character["relationships_map"]),
        "timestamp": datetime.now().isoformat(),
    })
    character["relationships_history"] = sorted(
        history, key=_history_sort_key, reverse=True
    )[:20]
    return {
        "npc_name": npc_name,
        "delta": effective_delta,
        "score": new_score,
        "stage": stage,
        "affinity_locked": bool(payoff.get("affinity_locked")),
    }


def rollback_relationships_to_hour(character: Dict, target_hour: int, target_day: int = None):
    history = character.get("relationships_history", [])
    if not history:
        character["relationships_map"] = {}
        character["relationship_progress"] = {}
        return
    if target_day is not None:
        cutoff = (max(1, int(target_day)) - 1) * 24.0 + float(target_hour)
    else:
        cutoff = float(target_hour)
    sorted_history = sorted(history, key=_history_sort_key, reverse=True)
    target = next((item for item in sorted_history if _history_sort_key(item)[0] <= cutoff), None)
    if target:
        character["relationships_history"] = [
            item for item in sorted_history if _history_sort_key(item)[0] <= cutoff
        ]
        character["relationships_map"] = parse_relationship_changes(target.get("content", ""))
    else:
        character["relationships_history"] = []
        character["relationships_map"] = {}
    character["relationship_progress"] = {}
    ensure_relationship_progress(character)
    logger.info(f"🔄 关系已回滚到游戏时间 {cutoff}，保留 {len(character.get('relationships_history', []))} 条记录，字典含 {len(character.get('relationships_map', {}))} 个NPC")
