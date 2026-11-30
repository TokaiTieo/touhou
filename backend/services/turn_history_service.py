"""Chat messages committed alongside a turn; legacy callers opt out by default."""

import hashlib
from datetime import datetime

from backend.services.conversation_archive_service import history_count
from backend.services.npc_attribution_service import interaction_targets, npc_identity


def _compact_history_cards(result):
    cards = {}
    spell = result.get("spellcard_result")
    if isinstance(spell, dict) and spell.get("spellcard_name"):
        cards["spellcard"] = {
            "opponent": spell.get("opponent"),
            "spellcard_name": spell.get("spellcard_name"),
            "outcome": spell.get("outcome"),
            "phase": spell.get("phase"),
            "max_phases": spell.get("max_phases"),
            "tactic": spell.get("tactic"),
            "active_traits": list(spell.get("active_traits") or []),
            "overdraft": bool(spell.get("overdraft")),
            "enemy_intent": spell.get("enemy_intent"),
            "cost": spell.get("cost"),
            "metrics": spell.get("metrics"),
            "learned_spellcard": spell.get("learned_spellcard"),
        }
    inc = result.get("incident_resolution")
    if isinstance(inc, dict) and inc.get("title"):
        cards["incident"] = {
            "status": inc.get("status", "resolved"),
            "title": inc.get("title"),
            "path_title": inc.get("path_title", ""),
            "summary": inc.get("summary", ""),
            "aftermath": inc.get("aftermath", ""),
        }
    ev = result.get("dynamic_event")
    if isinstance(ev, dict) and ev.get("title"):
        npc_val = str(ev.get("npc_name") or ev.get("npc") or "").strip()
        cards["event"] = {
            "id": ev.get("id", ""),
            "title": ev.get("title", ""),
            "description": ev.get("description", ""),
            "npc": npc_val,
            "npc_name": npc_val,
            "scene": str(ev.get("scene") or "").strip(),
            "activity_id": ev.get("activity_id", ""),
            "kind": ev.get("kind", "personal"),
        }
    return cards


def append_turn_history(context, result):
    turn, character = context.turn, context.character
    if not turn.record_history:
        return
    history = character.setdefault("conversation_history", [])
    saved = {}
    participants = [npc_identity(name) for name in interaction_targets(turn.action_text, turn.npc_name, turn.scene_npcs)]
    cards = _compact_history_cards(result)
    for role, speaker, content in (
        ("user", turn.player_name, turn.action_text),
        ("assistant", turn.npc_name if turn.kind == "npc_dialogue" else "旁白", result.get("description", "")),
    ):
        if not content:
            continue
        identity = hashlib.sha256(f"{character.get('timeline_epoch', '')}:{turn.turn_id}:{role}".encode()).hexdigest()
        message = {"message_id": f"turn_{identity}", "turn_id": turn.turn_id, "role": role,
                   "speaker": speaker, "content": content, "scene": turn.scene,
                   "npc_id": turn.npc_id if role == "assistant" and turn.kind == "npc_dialogue" else None,
                   "participants": participants,
                   "visibility": {"scope": "interaction_only", "audience": participants, "bystanders": "unknown"},
                   "is_dead": bool(result.get("is_dead")) if role == "assistant" else False,
                   "timestamp": datetime.now().isoformat(), "game_hour": character.get("time", {}).get("current_hour", 0),
                   "rating": None, "rewrite_candidates": []}
        if role == "assistant" and cards:
            message["cards"] = cards
        if (result.get("agent_turn") or {}).get("mode") == "collaborative":
            message["visibility"] = {"scope": "recipients", "audience": ["@player"]}
            message["participants"] = []
            if role == "assistant":
                message.update(speaker="旁白", npc_id=None)
            else:
                message["agent_inputs"] = result.get("agent_inputs", [])
        history.append(message)
        saved[role] = {"message_id": message["message_id"], "message_index": history_count(character) - 1,
                       "rewrite_candidates": []}
    saved["agents"] = []
    for event in result.get("agent_events", []):
        if "@player" not in event.get("visibility", {}).get("audience", []):
            continue
        if event.get("status") == "rejected":
            content = "动作未执行：" + str(event.get("reason", ""))
        else:
            content = event.get("text", "")
        if not content:
            continue
        message = {"message_id": event["id"], "turn_id": turn.turn_id, "role": "assistant",
                   "speaker": event["npc_name"], "npc_id": event["actor_id"], "content": content,
                   "scene": turn.scene, "participants": event["visibility"]["audience"],
                   "visibility": event["visibility"], "canonical_decision": True,
                   "truth_status": "speech_not_verified_fact" if event["kind"] == "speak" else "server_validated_result",
                   "timestamp": datetime.now().isoformat(), "rating": None, "rewrite_candidates": []}
        history.append(message)
        saved["agents"].append({"message_id": message["message_id"], "message_index": history_count(character) - 1})
    result["conversation"] = saved
