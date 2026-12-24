"""Coordinated offline actions using the same duel, world clock and relationship records."""

import uuid
from datetime import datetime

from backend.services.character_fields_service import sync_derived_player_status
from backend.services.conversation_archive_service import ensure_message_metadata
from backend.services.game_rules import _active_duel_for, _duel_assist_usage, _resolve_eligible_assist_ally
from backend.services.kites import album, combat
from backend.services.kites.stories import INVITES
from backend.services.npc_identity_service import npc_registry
from backend.services.npc_memory_service import record_spellcard_result
from backend.services.npc_schedule_service import meeting_conflict
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.progression_service import publish_spellcard_unlock
from backend.services.turn_resolution_service import apply_turn_resolution
from backend.services.turn_service import absolute_hour
from backend.services.world_economy_service import _scene_present_npc_names
from backend.utils.numbers import safe_float, safe_int

HOURS = 0.25


class StaleBout(Exception):
    pass


def _hall(character):
    here = (character.get("status") or {}).get("current_scene") or "博丽神社"
    nearby = _scene_present_npc_names(character, here)
    records, ids, *_ = npc_registry()
    now = absolute_hour(character)
    duel = _active_duel_for(character) or {}
    hours = max(0, 3 - safe_int(duel.get("phase"))) * HOURS
    present = []
    unavailable = {}
    for name in sorted(nearby):
        reason = meeting_conflict(character, name, now, ids, hours)
        if reason:
            unavailable[name] = reason
        else:
            present.append(records.get(ids.get(name)) or {"name": name})
    actor = duel.get("opponent")
    block = ""
    if (character.get("status") or {}).get("is_dead"):
        block = "请先接受救护或回溯存档。"
    elif duel:
        # An agreed bout lasts three phases, including across a schedule
        # boundary. An old duel without that agreement may always be exited.
        if duel.get("kite_scene") == here and actor not in nearby and actor in ids:
            reason = meeting_conflict(character, actor, now, ids, 0)
            if not reason:
                present.append(records[ids[actor]])
                nearby.add(actor)
            else:
                unavailable[actor] = reason
        if actor not in nearby:
            block = "对手已离开，可以按符卡规则收手。"
        elif actor in unavailable:
            block = unavailable[actor]
    return here, duel, present, nearby, unavailable, block


def view(character):
    here, duel, present, nearby, unavailable, block = _hall(character)
    saved = album.read(character)
    actor = duel.get("opponent")
    people = []
    for who, invitation in INVITES.items():
        people.append({
            "name": who, "title": invitation.title, "greeting": invitation.greeting,
            "present": who in nearby, "reason": unavailable.get(who, ""),
            "duel": invitation.duel.guest, "peace": invitation.peace.guest,
        })
    options = combat.tactics(character, present)
    risk = "" if duel or safe_float((character.get("player_state") or {}).get("受伤")) < 92 else "先疗伤，再来约战。"
    if block or risk:
        options = [item for item in options if item["id"] == "leave"]
    prep = character.get("duel_preparation") or {}
    ally_info = _resolve_eligible_assist_ally(character, present, actor) if duel else None
    assist_count, assist_limit = _duel_assist_usage(duel, ally_info) if duel else (0, 1)
    return {
        "current": here, "people": people, "spool": album.shelf(saved), "epilogues": album.epilogues(saved),
        "active": duel or None,
        "ally": ally_info["name"] if ally_info else None,
        "ally_multiplier": int(ally_info["multiplier"]) if ally_info else 0,
        "ally_stage": str(ally_info["stage"]) if ally_info else "",
        "ally_assist_count": assist_count,
        "ally_assist_limit": assist_limit,
        "minutes": round(HOURS * 60), "blocked": block, "risk": risk, "options": options, "cards": combat.cards(character),
        "prepared": bool(prep.get("observed_pattern") and safe_int(prep.get("turns_left")) > 0),
        "revision": character.get("state_revision", 0), "epoch": str(character.get("timeline_epoch") or ""),
    }


def _bout(character, tasks, here, present, actor, move, card):
    action, ruling = combat.prepare(character, present, actor, move, card)
    what = combat.ACTIONS[move][0]
    opening = f"与{actor}过招，{what}。"
    result = {"time_cost": HOURS, "description": opening, "spellcard_result": {
        "spellcard_name": ruling["spellcard_name"], "summary": opening + ruling["outcome"]}}
    turn = "kite-" + uuid.uuid4().hex
    apply_turn_resolution(
        character, result, action, here, tasks, present, actor, rule_preview=ruling,
        turn_id=turn, publish_unlock=False,
    )
    spell = result["spellcard_result"]
    if spell.get("outcome") != ruling["outcome"]:
        raise ValueError("战术未被裁定。没有消耗时间。")
    record_spellcard_result(character, spell, here, turn_id=turn)
    sync_derived_player_status(character)
    if _active_duel_for(character) and actor in INVITES:
        character["active_duel"]["kite_scene"] = here

    key = ""
    if not ruling["duel_continues"] and move != "leave":
        ending_kind = "peace" if move == "peace" else "duel"
        if actor in INVITES:
            key = album.send(character, here, actor, ending_kind)
        mode_label = "边打边谈达成停云和解" if ending_kind == "peace" else f"完成三幕符卡对决（{ruling['outcome']}）"
        record_offline_memory(
            character,
            npc_name=actor,
            source_event_id=f"offline:kites:finish:{actor}:{ending_kind}",
            summary=f"《纸鸢会》：在{here}与{actor}{mode_label}。{combat.describe(actor, move, ruling)}",
            subsystem="kites",
            tags=["纸鸢会", "符卡", "谈和" if ending_kind == "peace" else "对决", actor],
            importance=8,
        )
        if ending_kind == "peace":
            award_offline_keepsake(
                character,
                keepsake_id="keepsake:kites:peace",
                name="纸鸢会·停云和鸣线轴",
                description=f"在{here}与{actor}于纸鸢会半空停战谈和后互换的纪念线轴。",
                subsystem="kites",
                npc_name=actor,
                tags=["纸鸢会", "谈和", "纪念"],
            )
        else:
            award_offline_keepsake(
                character,
                keepsake_id="keepsake:kites:duel",
                name="纸鸢会·决胜线轴",
                description=f"在{here}与{actor}于纸鸢会完成三幕符卡对决后收存的纪念线轴。",
                subsystem="kites",
                npc_name=actor,
                tags=["纸鸢会", "符卡", "纪念"],
            )
    lines = [f"{actor} · {what} · {ruling['outcome']}", combat.describe(actor, move, ruling)]
    if key:
        tail = album.TAILS[key][2]
        lines.append(f"给{tail.guest}的线头《{tail.title}》。{tail.handoff}")
    if ruling.get("countered_intent"):
        lines.append("破招成功。你赶在了对方的弹道前面。")
    if result.get("incident_escalation"):
        lines.append(result["incident_escalation"]["note"])
    if result.get("incident_aftermath"):
        lines.append(result["incident_aftermath"]["description"])
    delta = {k: v for k, v in result["player_state_delta"].items() if v}
    costs = [f"{name} {value:+g}" for name, value in delta.items()]
    lines.append(" · ".join([f"{round(HOURS * 60)} 分钟", *costs]))
    return "\n".join(filter(None, lines)), spell, key


def settle(character, *, tasks, revision, epoch, actor, move, card=None, thread=None):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleBout("战况已有变化，已重新核对。请确认对方起势再选。")
    here, duel, present, nearby, unavailable, block = _hall(character)
    leave = bool(duel and move == "leave" and not (character.get("status") or {}).get("is_dead"))
    if block and not leave:
        raise ValueError(block)
    if not leave:
        if actor not in nearby:
            raise ValueError("先在行旅图上找到她，当面约战或交还纸鸢线。")
        if actor in unavailable:
            raise ValueError(unavailable[actor])
    if move == "deliver":
        if duel or card or not thread:
            raise ValueError("请在对决结束后选一截线交给收件人。")
        detail, spell, key = album.receive(character, here, actor, thread), None, thread
    else:
        if thread:
            raise ValueError("只有交线时才需要指定线头。")
        if not duel and safe_float((character.get("player_state") or {}).get("受伤")) >= 92:
            raise ValueError("伤势太重。先去休息，等伤愈些再来。")
        detail, spell, key = _bout(character, tasks, here, present, actor, move, card)

    entry = {
        "message_id": uuid.uuid4().hex, "speaker": "系统", "role": "system", "scene": here,
        "content": "〔纸鸢会〕" + detail, "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    if spell:
        entry["cards"] = {"spellcard": spell}
    ensure_message_metadata([entry])
    character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "move": move, "thread": key}


def after_commit(character):
    receipt = character["command_receipts"][-1]["result"]
    learned = receipt["entry"].get("cards", {}).get("spellcard", {}).get("learned_spellcard")
    if learned:
        publish_spellcard_unlock(learned)
