"""Settle a sound walk in the character transaction. Travel remains a separate command."""

import uuid
from datetime import datetime

from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.relationship_service import apply_relationship_delta
from backend.services.soundwalk import game, presentation
from backend.services.soundwalk.score import TITLE
from backend.services.world_economy_service import _scene_present_npc_names


class StaleScore(ValueError):
    pass


def settle(character, *, revision, epoch, command, voice, notes):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleScore("采音帖或地点已有变化，请重新查看。")
    reason = presentation.blocked(character)
    if reason:
        raise ValueError(reason)
    scene = presentation.current(character)
    present = _scene_present_npc_names(character, scene) if command == "meet" else set()
    state, effect = game.advance(presentation.read_state(character), scene, command, voice, notes, present)
    ensure_life_state(character)["soundwalk"] = state

    partner = effect["partner"]
    note = ""
    if partner:
        result = apply_relationship_delta(character, partner, 2, "采音 · " + effect["title"])
        record_experience(character, "soundwalk:" + voice, TITLE, [partner], scene, effect["detail"])
        note = f"{partner} · 好感 {result['delta']:+g}" if result["delta"] else "留下共同经历"

    entry = None
    if effect["detail"]:
        text = f"〔采音 · {effect['title']}〕{effect['detail']}"
        entry = {
            "message_id": uuid.uuid4().hex, "role": "system", "speaker": "系统",
            "content": text + ("\n" + note if note else ""),
            "scene": scene, "timestamp": datetime.now().isoformat(), "is_dead": False,
        }
        character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "note": note, "command": command}
