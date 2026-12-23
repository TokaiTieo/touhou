"""Settle a sound walk in the character transaction. Travel remains a separate command."""

import uuid
from datetime import datetime

from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.relationship_service import apply_relationship_delta
from backend.services.soundwalk import game, presentation
from backend.services.soundwalk.score import TITLE, VOICES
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
    previous = presentation.read_state(character)
    before_shows = set((previous.get("shows") or {}).keys())
    state, effect = game.advance(previous, scene, command, voice, notes, present)
    ensure_life_state(character)["soundwalk"] = state

    partner = effect["partner"]
    note = ""
    if partner:
        result = apply_relationship_delta(character, partner, 2, "采音 · " + effect["title"])
        record_experience(character, "soundwalk:" + voice, TITLE, [partner], scene, effect["detail"])
        track = VOICES[voice]
        record_offline_memory(
            character,
            npc_name=partner,
            source_event_id=f"offline:soundwalk:meet:{voice}",
            summary=f"《{TITLE}》采音回声：在{scene}向{partner}放出录下的「{track.title}」，{effect['detail']}",
            subsystem="soundwalk",
            tags=["窗外有多远", "采音", "回声", track.title],
            importance=7,
        )
        award_offline_keepsake(
            character,
            keepsake_id="keepsake:soundwalk:recording",
            name="窗外留声木片",
            description=f"留存着与{partner}在{scene}共听回声「{track.title}」的留声木片。",
            subsystem="soundwalk",
            npc_name=partner,
            tags=["窗外有多远", "采音", "音乐"],
        )
        note = f"{partner} · 好感 {result['delta']:+g}" if result["delta"] else "留下共同经历"
    if command == "perform":
        for kind, cast in (state.get("shows") or {}).items():
            if kind in before_shows:
                continue
            for v_key in cast:
                track = VOICES[v_key]
                record_offline_memory(
                    character,
                    npc_name=track.name,
                    source_event_id=f"offline:soundwalk:perform:{kind}:{v_key}",
                    summary=f"《{TITLE}》五区合奏「{effect['title']}」：在{scene}以{track.name}的「{track.title}」入谱合奏，{effect['detail']}",
                    subsystem="soundwalk",
                    tags=["窗外有多远", "采音", "合奏", effect["title"]],
                    importance=8,
                )
            award_offline_keepsake(
                character,
                keepsake_id="keepsake:soundwalk:ensemble",
                name="五区采音合奏谱",
                description=f"集齐幻想乡五区回声并在{scene}初演「{effect['title']}」后装订的纪念乐谱。",
                subsystem="soundwalk",
                tags=["窗外有多远", "采音", "合奏", "书籍"],
            )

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
