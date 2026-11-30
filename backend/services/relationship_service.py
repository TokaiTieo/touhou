import logging
"""Incremental NPC relationships with V6 numeric stages and legacy strings."""

from datetime import datetime
from typing import Dict
from backend.services.relationship_policy_service import relationship_update_policy
from backend.services.npc_identity_service import canonical_npc_name

logger = logging.getLogger(__name__)


ATTITUDE_SCORES = (
    (("不共戴天", "死敌"), -100, "死敌"),
    (("仇恨", "敌对"), -75, "敌对"),
    (("蔑视", "轻视", "警惕"), -30, "疏离"),
    (("热恋", "深爱", "伴侣"), 90, "恋人"),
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
    if score < 88:
        return "亲密"
    return "亲密"


def ensure_relationship_progress(character: Dict) -> Dict:
    progress = character.setdefault("relationship_progress", {})
    for name, attitude in (character.get("relationships_map", {}) or {}).items():
        if name not in progress:
            score, stage = _progress_for_attitude(attitude)
            progress[name] = {
                "score": score, "stage": stage, "attitude": attitude,
                "reason": "从旧关系记录自动索引", "updated_at": None,
            }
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


def _absolute_hour(character: Dict, current_hour=None, day=None) -> float:
    time_info = character.get("time") or {}
    raw_day = day if day is not None else time_info.get("current_day", 1)
    raw_hour = current_hour if current_hour is not None else time_info.get("current_hour", 0)
    try:
        day_num = max(1, int(float(raw_day or 1)))
    except (TypeError, ValueError):
        day_num = 1
    try:
        hour_num = float(raw_hour or 0)
    except (TypeError, ValueError):
        hour_num = 0.0
    return round((day_num - 1) * 24.0 + hour_num, 4)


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
        old_score = old_progress.get("score", 0)
        policy = relationship_update_policy(
            character, name, old_score, requested_score, interaction_text
        )
        score = policy["score"]
        if score > old_score and not character.get("gm_mode"):
            negotiation = float((character.get("player_state") or {}).get("交涉熟练度", 0) or 0)
            bonus_mult = 1.0 + min(0.5, int(negotiation // 25) * 0.1)
            if bonus_mult > 1.0:
                score = min(100, round(old_score + (score - old_score) * bonus_mult, 2))
        stage = _stage_for_score(score)
        from backend.services.relationship_dynamics_service import relationship_dimensions
        dimensions = relationship_dimensions(character, name)
        if confirmation_override and character.get("gm_mode") and requested_stage == "恋人":
            dimensions["status"] = "lover"
        dimensions["familiarity"] = max(0, min(100, score))
        if dimensions["status"] in ("lover", "partner", "legacy_confirmed"):
            stage = (old_progress.get("stage") or "恋人") if dimensions["status"] == "legacy_confirmed" else ("伴侣" if dimensions["status"] == "partner" else "恋人")
        reason = _extract_reason(attitude)
        effective_attitude = attitude
        if policy["clamped"] or (requested_stage == "恋人" and dimensions["status"] == "unconfirmed"):
            effective_attitude = f"{stage}({reason}；关系按既有经历逐步发展)"
        rel_map[name] = effective_attitude
        progress[name] = {
            "score": score, "stage": stage, "attitude": effective_attitude,
            "reason": reason, "updated_at": datetime.now().isoformat(),
            "requested_stage": requested_stage,
            "pacing_reason": policy["reason"],
        }
        accepted[name] = {
            "attitude": effective_attitude,
            "score": score,
            "stage": stage,
            "requested_stage": requested_stage,
            "clamped": policy["clamped"],
            "pacing_reason": policy["reason"],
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
    new_score = max(-100, min(100, old_score + float(delta or 0)))
    stage = _stage_for_score(new_score)
    from backend.services.relationship_dynamics_service import relationship_dimensions
    dimensions = relationship_dimensions(character, npc_name)
    dimensions["familiarity"] = max(0, new_score)
    if dimensions["status"] in ("lover", "partner", "legacy_confirmed"):
        stage = current.get("stage") or "恋人"
    attitude = f"{stage}({reason})"
    character["relationships_map"][npc_name] = attitude
    progress[npc_name] = {
        "score": new_score,
        "stage": stage,
        "attitude": attitude,
        "reason": reason,
        "updated_at": datetime.now().isoformat(),
        "pacing_reason": "deterministic_local_action",
    }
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
    return {"npc_name": npc_name, "delta": new_score - old_score, "score": new_score, "stage": stage}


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
