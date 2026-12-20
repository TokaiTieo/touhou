"""Server-authoritative record of a walk, ink and an eventual reunion."""

import uuid
from datetime import datetime

from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.npc_identity_service import npc_registry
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
        note = f"{partner} · 好感 {change['delta']:+g}" if change["delta"] else "留下共同经历"

    entry = {
        "message_id": uuid.uuid4().hex, "role": "system", "speaker": "系统",
        "content": f"〔同游 · {title}〕{result['detail']}" + ("\n" + note if note else ""),
        "scene": here, "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "note": note, "command": command, "key": key}
