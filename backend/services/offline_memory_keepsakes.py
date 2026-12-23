"""Idempotent offline-to-AI long-term memories and named keepsakes helper.

Shared by all 5 offline subsystems (press, lantern, soundwalk, outings, kites)
so milestone completions persist structured, deduplicated memories into
``character["npc_memories"]`` and award lightweight keepsake items into
``character["inventory_state"]["items"]`` without ever duplicating on replay
or touching the static KV cache prefix.
"""

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from backend.services.life_simulation_service import ensure_life_state
from backend.services.npc_identity_service import canonical_npc_name
from backend.services.npc_memory_service import record_npc_memories
from backend.services.progression_service import ensure_inventory_state


def _clean_text(value: Any, limit: int = 280) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def record_offline_memory(
    character: Dict[str, Any],
    *,
    npc_name: str,
    source_event_id: str,
    summary: str,
    subsystem: str,
    tags: Optional[Iterable[str]] = None,
    importance: int = 7,
    emotion: Optional[str] = None,
    evidence_text: Optional[str] = None,
) -> bool:
    """Persist one deterministic, idempotent offline milestone memory for an NPC."""
    target = canonical_npc_name(str(npc_name or "").strip())
    event_id = str(source_event_id or "").strip()
    clean_summary = _clean_text(summary, 280)
    if not isinstance(character, dict) or not target or not event_id or not clean_summary:
        return False

    clean_tags: List[str] = []
    for raw in tags or ():
        tag = str(raw or "").strip()
        if tag and tag not in clean_tags:
            clean_tags.append(tag)
    if subsystem and subsystem not in clean_tags:
        clean_tags.append(subsystem)

    payload: Dict[str, Any] = {
        "npc_name": target,
        "summary": clean_summary,
        "tags": clean_tags,
        "source": f"system_offline:{subsystem}",
        "source_event_id": event_id,
        "knowledge_type": "direct",
        "confidence": 0.95,
        "importance": max(1, min(10, int(importance))),
        "attribution_status": "confirmed",
        "attribution_reason": f"offline_{subsystem}_milestone",
        "evidence_text": _clean_text(evidence_text or clean_summary, 240),
    }
    if emotion:
        payload["emotion"] = str(emotion).strip()
    return record_npc_memories(character, [payload], source=f"system_offline:{subsystem}")


def award_offline_keepsake(
    character: Dict[str, Any],
    *,
    keepsake_id: str,
    name: str,
    description: str,
    subsystem: str,
    npc_name: str = "",
    tags: Optional[Iterable[str]] = None,
) -> bool:
    """Award an idempotent named keepsake item into player inventory."""
    clean_id = str(keepsake_id or "").strip()
    clean_name = str(name or "").strip()
    if not isinstance(character, dict) or not clean_id or not clean_name:
        return False

    life = ensure_life_state(character)
    receipts = life.setdefault("keepsake_receipts", [])
    if not isinstance(receipts, list):
        receipts = []
        life["keepsake_receipts"] = receipts

    inventory = ensure_inventory_state(character)
    items = inventory["items"]
    already_owned = any(
        isinstance(item, dict)
        and (
            item.get("keepsake_id") == clean_id
            or str(item.get("name") or "").strip() == clean_name
        )
        and float(item.get("quantity", 1) or 0) > 0
        for item in items
    )
    if clean_id in receipts or already_owned:
        if clean_id not in receipts:
            receipts.append(clean_id)
        return False

    clean_tags = [str(tag).strip() for tag in (tags or ()) if str(tag).strip()]
    for base in ("纪念", "信物"):
        if base not in clean_tags:
            clean_tags.append(base)

    items.append({
        "name": clean_name,
        "quantity": 1,
        "category": "纪念信物",
        "description": _clean_text(description, 220),
        "keepsake_id": clean_id,
        "source_subsystem": str(subsystem or "").strip(),
        "npc_name": canonical_npc_name(npc_name) if npc_name else "",
        "tags": clean_tags,
        "acquired_at": datetime.now().isoformat(),
    })
    receipts.append(clean_id)
    ensure_inventory_state(character)
    return True
