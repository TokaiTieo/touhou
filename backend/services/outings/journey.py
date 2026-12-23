"""Server-authoritative record of a walk, ink and an eventual reunion."""

import uuid
from datetime import datetime

from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.npc_identity_service import npc_registry
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.outings import presentation, rules
from backend.services.outings.stories import WALKS
from backend.services.relationship_service import apply_relationship_delta
from backend.services.turn_service import absolute_hour
from backend.services.world_economy_service import _scene_present_npc_names


class StaleWalk(ValueError):
    pass


def settle(character, *, revision, epoch, command, key, answer, ink, swaps=None):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleWalk("手帖或行程已经改变，请先查看最新一页。")
    reason = presentation.blocked(character)
    if reason or key not in WALKS:
        raise ValueError(reason or "找不到这条行程。")
    here, now = presentation.scene(character), absolute_hour(character)
    present = _scene_present_npc_names(character, here)
    actor = rules.person(key).name
    busy = presentation.availability(character, actor, now, npc_registry()[1]) if command == "invite" else ""
    record, result = rules.advance(
        rules.read(character), now=now, here=here, present=present, key=key, command=command,
        answer=answer, ink=ink, swaps=swaps,
        inks=presentation.inks(character) if command == "draw" else (), unavailable=busy,
    )
    ensure_life_state(character)["outings"] = record

    partner, note = result["partner"], ""
    title = WALKS[key].title
    if partner:
        change = apply_relationship_delta(character, partner, 2 if command == "answer" else 1, "同游 · " + title)
        record_experience(character, f"walk:{key}:{command}", title, [partner], here, result["detail"])
        if command == "answer":
            record_offline_memory(
                character,
                npc_name=partner,
                source_event_id=f"offline:outings:answer:{key}",
                summary=f"《同游手帖 · {title}》：与{partner}同行至{here}完成这趟散步，{result['detail']}",
                subsystem="outings",
                tags=["同游手帖", "同游", title, here],
                importance=8,
            )
            award_offline_keepsake(
                character,
                keepsake_id="keepsake:outings:walk",
                name="同游手帖·风景明信片",
                description=f"记录与{partner}在{here}完成《{title}》同游时夹入手帖的手绘明信片。",
                subsystem="outings",
                npc_name=partner,
                tags=["同游手帖", "明信片", "旅行"],
            )
        elif command == "meet":
            record_offline_memory(
                character,
                npc_name=partner,
                source_event_id=f"offline:outings:meet:{key}",
                summary=f"《同游手帖 · {title}》后话重逢：在{here}与{partner}聊起同游往事，{result['detail']}",
                subsystem="outings",
                tags=["同游手帖", "后话", "重逢", title],
                importance=7,
            )
            award_offline_keepsake(
                character,
                keepsake_id="keepsake:outings:afterword",
                name="同游手帖·重逢回响卡",
                description=f"在{here}与{partner}补写《{title}》后话时留下的纪念回响卡。",
                subsystem="outings",
                npc_name=partner,
                tags=["同游手帖", "后话", "纪念"],
            )
        note = f"{partner} · 好感 {change['delta']:+g}" if change["delta"] else "留下共同经历"
    elif command == "restore":
        record_offline_memory(
            character,
            npc_name=actor,
            source_event_id=f"offline:outings:restore:{key}",
            summary=f"《同游手帖 · {title}》明信片拼合：在{here}将与{actor}同游的风景明信片拼复完整。",
            subsystem="outings",
            tags=["同游手帖", "明信片", title],
            importance=7,
        )
        award_offline_keepsake(
            character,
            keepsake_id="keepsake:outings:afterword",
            name="同游手帖·重逢回响卡",
            description=f"在{here}将与{actor}的《{title}》明信片拼合完整后珍藏的回响卡。",
            subsystem="outings",
            npc_name=actor,
            tags=["同游手帖", "明信片", "纪念"],
        )

    entry = {
        "message_id": uuid.uuid4().hex, "role": "system", "speaker": "系统",
        "content": f"〔同游 · {title}〕{result['detail']}" + ("\n" + note if note else ""),
        "scene": here, "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "note": note, "command": command, "key": key}
