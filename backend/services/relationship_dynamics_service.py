"""Personality-aware proposals; affection never establishes a relationship."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from backend.services.npc_attribution_service import npc_identity
from backend.services.npc_identity_service import canonical_npc_name, resolve_npc
from backend.services.turn_service import absolute_hour as _turn_absolute_hour


@lru_cache(maxsize=8)
def _load_content(path, modified):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def life_content():
    from backend.config import BASE_DIR, WORLDS_DIR, DEFAULT_WORLD_ID
    path = WORLDS_DIR / DEFAULT_WORLD_ID / "life_content.json"
    if not path.is_file():
        path = BASE_DIR / "worlds" / DEFAULT_WORLD_ID / "life_content.json"
    return _load_content(str(path), path.stat().st_mtime_ns)


def absolute_hour(character):
    return _turn_absolute_hour(character, default_hour=8.0)


def traits_for(name):
    name = canonical_npc_name(name)
    record = resolve_npc(name) or {}
    profile = record.get("profile", {})
    traits = dict(life_content()["npc_traits"].get(name, {}))
    personality = str(profile.get("personality", ""))
    traits.setdefault("style", "主动" if any(word in personality for word in ("外向", "主动", "直率")) else "含蓄")
    return traits


BOND_ARCHETYPES = {
    "confidant": {
        "id": "confidant",
        "label": "知己 / 茶友",
        "tier1_title": "投契茶友",
        "tier2_title": "忘年知己",
        "perk": "日常同游与茶话额外恢复疲劳，并容易听见独家传闻",
    },
    "danmaku_rival": {
        "id": "danmaku_rival",
        "label": "弹幕宿敌 / 切磋搭档",
        "tier1_title": "切磋对手",
        "tier2_title": "弹幕宿敌",
        "perk": "切磋与符卡战获得额外弹幕熟练度经验，更容易领悟派生符卡",
    },
    "faction_ally": {
        "id": "faction_ally",
        "label": "势力盟友",
        "tier1_title": "信赖同道",
        "tier2_title": "铁杆盟友",
        "perk": "异变调查时提供阵营线索援助与声望联动加成",
    },
    "romance": {
        "id": "romance",
        "label": "恋心相许",
        "tier1_title": "心意相通",
        "tier2_title": "一生相伴",
        "perk": "专属私密邀约、告白与长久相伴剧情",
    },
}


def relationship_dimensions(character, name):
    name = canonical_npc_name(name)
    state = character.setdefault("relationship_dimensions", {}).setdefault(name, {})
    score = character.get("relationship_progress", {}).get(name, {}).get("score", 0)
    defaults = {**npc_identity(name), "familiarity": max(0, min(100, float(score or 0))),
                "trust": 0, "closeness": 0, "romantic_interest": 0, "mood": 0,
                "status": "unconfirmed", "bond_archetype": "", "bond_tier": 0,
                "shared_events": 0, "receipts": [], "last_proposal_hour": -999}
    for key, value in defaults.items():
        state.setdefault(key, value)
    return state


def set_bond_archetype(character, npc_name, archetype):
    """Unlock or switch an explicit relationship track (confidant/danmaku_rival/faction_ally/romance)."""
    if archetype not in BOND_ARCHETYPES:
        raise ValueError(f"不支持的关系路线：{archetype}")
    name = canonical_npc_name(npc_name)
    state = relationship_dimensions(character, name)
    score = max(
        float(character.get("relationship_progress", {}).get(name, {}).get("score", 0) or 0),
        float(state.get("familiarity", 0) or 0),
    )
    if score < 45 and not character.get("gm_mode"):
        raise ValueError(f"与{name}的好感/熟悉度达到 45 后才可确立「{BOND_ARCHETYPES[archetype]['label']}」路线（当前 {int(score)}）")
    boundary = character.setdefault("relationship_boundaries", {}).setdefault(name, {})
    if archetype == "romance" and boundary.get("romance") == "closed":
        raise ValueError(f"你此前已与{name}约定保持非恋爱关系；如需发展知己/切磋/盟友关系可直接选择其他路线")
    tier = 2 if score >= 75 else 1
    state["bond_archetype"] = archetype
    state["bond_tier"] = tier
    info = BOND_ARCHETYPES[archetype]
    title = info["tier2_title"] if tier >= 2 else info["tier1_title"]
    if archetype != "romance" and state.get("status") == "unconfirmed":
        state["status"] = archetype
    try:
        from backend.services.codex_service import record_bond_milestone
        record_bond_milestone(name, f"{archetype}:tier{tier}", character=character)
    except Exception as exc:
        from backend.utils.runtime_diagnostics import record_suppressed_error
        record_suppressed_error("relationship_dynamics.codex_bond", exc)
    return {
        "npc_name": name,
        "bond_archetype": archetype,
        "bond_tier": tier,
        "title": title,
        "label": info["label"],
        "perk": info["perk"],
    }


def get_bond_summary(character, npc_name):
    from backend.services.relationship_service import (
        _stage_for_score,
        ensure_relationship_progress,
        high_bond_payoff,
    )

    name = canonical_npc_name(npc_name)
    progress = ensure_relationship_progress(character).get(name, {})
    state = relationship_dimensions(character, name)
    score = max(
        float(progress.get("score", 0) or 0),
        float(state.get("familiarity", 0) or 0),
    )
    stage = str(progress.get("stage") or _stage_for_score(score))
    if state.get("status") in ("lover", "partner", "legacy_confirmed"):
        stage = "伴侣" if state.get("status") == "partner" else ("恋人" if state.get("status") == "lover" else (stage or "恋人"))
    payoff = high_bond_payoff(stage, score)
    archetype = str(state.get("bond_archetype") or "")
    tier = (2 if score >= 75 else 1) if (archetype and score >= 45) else int(state.get("bond_tier") or 0)
    if archetype and tier != state.get("bond_tier"):
        state["bond_tier"] = tier
    info = BOND_ARCHETYPES.get(archetype)
    return {
        "npc_name": name,
        "score": int(score),
        "stage": stage,
        "bond_archetype": archetype,
        "bond_tier": tier,
        "title": (info["tier2_title"] if tier >= 2 else info["tier1_title"]) if info else "",
        "perk": info["perk"] if info else "",
        "can_choose_track": score >= 45 or bool(character.get("gm_mode")),
        "high_bond_unlocked": payoff["unlocked"],
        "high_bond_badge": payoff["badge"],
        "high_bond_note": payoff["note"],
    }


def record_shared_experience(character, name, event_id, kind="shared"):
    state = relationship_dimensions(character, name)
    if event_id in state["receipts"]:
        return
    state["receipts"] = (state["receipts"] + [event_id])[-100:]
    state["shared_events"] += 1
    for key, gain in (("familiarity", 2), ("trust", 3), ("closeness", 2)):
        state[key] = min(100, state[key] + gain)
    state["mood"] = min(20, state["mood"] + 1)


def propose_relationship(character, names):
    hour = absolute_hour(character)
    proposals = character.setdefault("relationship_proposals", [])
    for raw in names:
        name = canonical_npc_name(raw)
        state = relationship_dimensions(character, name)
        boundary = character.get("relationship_boundaries", {}).get(name, {})
        if float(boundary.get("cooldown_until_hour", -1)) >= hour:
            continue
        if any(item.get("npc_name") == name and item.get("status") == "pending" for item in proposals):
            continue
        if hour - state["last_proposal_hour"] < 24 or state["mood"] < -5:
            continue
        style = traits_for(name)["style"]
        score = max(float(character.get("relationship_progress", {}).get(name, {}).get("score", 0)), state["familiarity"])
        romance_closed = boundary.get("romance") == "closed"
        bond_track = str(state.get("bond_archetype") or "")

        # Non-romance track invitations remain available when the player opts into a non-romance track,
        # even if romance is closed; if romance is closed and no non-romance track is chosen, stay silent.
        if bond_track in ("confidant", "danmaku_rival", "faction_ally"):
            if score < 45:
                continue
            track = bond_track
            kind = "bond_invite"
            seed = f"{character.get('character_id')}|{name}|{hour}|{kind}|{track}"
            track_text = {
                "confidant": f"{name}沏好新茶，约你找个清闲时刻坐下来聊聊近来的奇闻趣事。",
                "danmaku_rival": f"{name}跃跃欲试地向你发出非正式符卡切磋邀约，想看看你最近的新招。",
                "faction_ally": f"{name}希望与你交换近期异变线索，商讨后续联手协作的打算。",
            }[track]
            track_title = {
                "confidant": "知己茶叙之约",
                "danmaku_rival": "弹幕切磋邀约",
                "faction_ally": "盟友会商之约",
            }[track]
            proposal = {**npc_identity(name), "id": "rel_" + hashlib.sha256(seed.encode()).hexdigest()[:16],
                        "kind": kind, "bond_archetype": track, "style": style, "status": "pending", "hour": hour,
                        "title": track_title, "description": track_text}
            proposals.append(proposal)
            character["relationship_proposals"] = proposals[-60:]
            state["last_proposal_hour"] = hour
            return proposal

        if romance_closed:
            continue

        threshold = 65 if style == "主动" else 72 if style == "直率" else 80
        if score < threshold:
            continue
        state["romantic_interest"] = max(state["romantic_interest"], min(100, score - 20))
        if state["status"] in ("lover", "partner"):
            kind = "deepen" if state["shared_events"] >= 3 and state["closeness"] >= 8 else "invitation"
        elif state["shared_events"] >= (2 if style == "主动" else 3) and state["trust"] >= 6:
            kind = "confession"
        else:
            kind = "invitation"
        seed = f"{character.get('character_id')}|{name}|{hour}|{kind}"
        invitations = {
            "主动": f"{name}笑着向你发出邀请，想挑个时间和你一起出门。",
            "直率": f"{name}直接问你，今天是否愿意陪自己单独待一会儿。",
            "含蓄": f"{name}提起一个想去的地方，轻声问你是否有空同行。",
        }
        description = invitations.get(style, invitations["含蓄"])
        if kind == "confession":
            description = f"{name}认真地向你表达了超出朋友的心意，希望知道你是否愿意交往。"
        elif kind == "deepen":
            description = f"{name}与你商量今后更长久的相伴，等待你的回应。"
        proposal = {**npc_identity(name), "id": "rel_" + hashlib.sha256(seed.encode()).hexdigest()[:16],
                    "kind": kind, "style": style, "status": "pending", "hour": hour,
                    "title": {"invitation": "想和你单独相处", "confession": "想认真说出的心意", "deepen": "关于今后的约定"}[kind],
                    "description": description}
        proposals.append(proposal)
        character["relationship_proposals"] = proposals[-60:]
        state["last_proposal_hour"] = hour
        return proposal
    return None


def respond_relationship(character, proposal_id, choice):
    if choice not in ("accept", "decline", "friendship"):
        raise ValueError("请选择回应")
    proposal = next((item for item in character.get("relationship_proposals", []) if item.get("id") == proposal_id), None)
    if not proposal or proposal.get("status") != "pending":
        raise ValueError("这份心意已经回应或不在当前时间线")
    name = proposal.get("npc_storage_key") or proposal["npc_name"]
    state = relationship_dimensions(character, name)
    proposal["status"] = {"accept": "accepted", "decline": "declined", "friendship": "friendship"}[choice]
    proposal["responded_hour"] = absolute_hour(character)
    boundary = character.setdefault("relationship_boundaries", {}).setdefault(name, {})
    if choice == "accept":
        record_shared_experience(character, name, proposal_id, "relationship_response")
        score = max(
            float(character.get("relationship_progress", {}).get(name, {}).get("score", 0) or 0),
            float(state.get("familiarity", 0) or 0),
        )
        computed_tier = 2 if score >= 75 else 1
        if proposal["kind"] == "bond_invite":
            track = proposal.get("bond_archetype") or state.get("bond_archetype") or "confidant"
            state["bond_archetype"] = track
            state["bond_tier"] = max(int(state.get("bond_tier") or 0), computed_tier)
            if state.get("status") == "unconfirmed":
                state["status"] = track
            try:
                from backend.services.codex_service import record_bond_milestone
                record_bond_milestone(name, track, character=character)
            except Exception as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("relationship_dynamics.codex_invite", exc)
        elif proposal["kind"] in ("confession", "deepen"):
            state["status"] = "partner" if proposal["kind"] == "deepen" else "lover"
            state["bond_archetype"] = "romance"
            state["bond_tier"] = max(int(state.get("bond_tier") or 0), 2 if proposal["kind"] == "deepen" else computed_tier)
            boundary.update(romance="open", last_signal="consent")
            label = "伴侣" if state["status"] == "partner" else "恋人"
            character.setdefault("relationships_map", {})[name] = label
            character.setdefault("relationship_progress", {}).setdefault(name, {}).update(stage=label, attitude=label)
            try:
                from backend.services.codex_service import record_bond_milestone
                record_bond_milestone(name, "romance:" + state["status"], character=character)
            except Exception as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("relationship_dynamics.codex_romance", exc)
    else:
        boundary.update(cooldown_until_hour=absolute_hour(character) + 24, last_signal="refusal")
        if choice == "friendship":
            boundary["romance"] = "closed"
    # Accepting a date/relationship is never consent to a different intimate act.
    return proposal


def relationship_context(character, names):
    from backend.services.relationship_service import (
        TOP_BOND_THRESHOLD,
        _stage_for_score,
        ensure_relationship_progress,
        high_bond_payoff,
    )

    progress_map = ensure_relationship_progress(character)
    lines = ["高好感不是恋人确认。人物可按性格主动示好、邀约、告白或商量更长久的相伴；等待玩家回应，不替玩家接受。"]
    for name in dict.fromkeys(filter(None, names)):
        state = relationship_dimensions(character, name)
        prog = progress_map.get(name, {}) if isinstance(progress_map, dict) else {}
        score = max(float(prog.get("score", 0) or 0), float(state.get("familiarity", 0) or 0))
        stage = str(prog.get("stage") or _stage_for_score(score))
        bond_label = BOND_ARCHETYPES.get(state.get("bond_archetype") or "", {}).get("label", "未定向")
        lines.append(f"{name} [NPC ID: {state['npc_id'] or '未登记'}]：关系阶段={stage}；性格表达={traits_for(name)['style']}；"
                     f"熟悉={state['familiarity']}，信任={state['trust']}，亲近={state['closeness']}，"
                     f"恋爱意愿={state['romantic_interest']}，当前心情={state['mood']}；确认状态={state['status']}；羁绊路线={bond_label}")
        payoff = high_bond_payoff(stage, score)
        if payoff["unlocked"] and score >= TOP_BOND_THRESHOLD:
            lines.append(
                f"【最高羁绊·{stage}（{payoff['badge']}）】{name}与你已是幻想乡中难得的{stage}（好感 {int(score)}）："
                f"可自然分享平日不对外人道的心事与隐秘传闻、在危急时主动援手；未确认恋爱前仍须严守恋爱边界。"
            )
    for proposal in character.get("relationship_proposals", []):
        if proposal.get("status") == "pending" and proposal.get("npc_name") in names:
            lines.append(f"待回应心意：{proposal['npc_name']} {proposal['title']}；尚未接受。")
    return "\n".join(lines)


def respond_from_text(character, text, npc_name):
    """A selected addressee and explicit player response are required."""
    import re
    if not npc_name:
        return None
    name = canonical_npc_name(npc_name)
    pending = [item for item in character.get("relationship_proposals", [])
               if item.get("npc_name") == name and item.get("status") == "pending"]
    if len(pending) != 1:
        return None
    text = str(text or "")
    if any(word in text for word in ("如果", "假如", "是否", "能否", "她说", "他说")):
        return None
    if re.search(r"只做朋友|保持朋友|普通朋友", text):
        choice = "friendship"
    elif re.search(r"暂不接受|不接受|拒绝.*(?:邀约|告白)|还没准备好", text):
        choice = "decline"
    elif re.search(r"我也喜欢你|接受(?:你|这份|这次|这场)?(?:的)?(?:邀约|邀请|告白|心意)|我愿意(?:和你|与你|成为|做你)", text):
        choice = "accept"
    else:
        return None
    return respond_relationship(character, pending[0]["id"], choice)
