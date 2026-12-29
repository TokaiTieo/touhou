"""Bidirectional causality between main incidents and offline Waymarks / travel.

Direction A (Active Incident -> Offline World):
- Evaluates active unresolved/escalated incidents affecting travel origin or
  destination so ``IncidentTravelModifier`` applies deterministic route pressure
  and advisories with 100% quote/execution parity.
- Surfaces concise regional atmosphere notes during an active incident, and a
  warm relief echo once that region's incident is resolved, in Waymarks tea,
  lodging, and journal views.

Direction B (Offline Waymarks -> Main Incident Clues):
- Completing meaningful Waymarks milestones (patrol reunion ``visit``, dual
  signpost erection, two-town fair ``stamp``, shared tea ``share``/``tea``, or
  folding a new shortcut ``join``) in a region tied to the active incident
  organically and idempotently unlocks a structured regional clue without
  requiring an AI API key.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from backend.services.incident_service import (
    discover_incident_clue,
    load_incident_definitions,
    sync_investigation_stage,
)
from backend.utils.numbers import safe_float

ELEVATED_THREAT_THRESHOLD = 40.0
SEVERE_THREAT_THRESHOLD = 75.0
MAX_LEAD_RECEIPTS = 80


def _incident_definition(incident_id: str) -> Dict[str, Any]:
    target = str(incident_id or "").strip()
    if not target:
        return {}
    definitions = load_incident_definitions()
    for item in definitions:
        if isinstance(item, dict) and item.get("id") == target:
            return item
    return {}


def _related_locations(incident: Dict[str, Any], definition: Dict[str, Any]) -> List[str]:
    raw = incident.get("related_locations") or definition.get("related_locations") or []
    result: List[str] = []
    for loc in raw:
        name = str(loc or "").strip()
        if name and name not in result:
            result.append(name)
    for clue in (definition.get("clues") or []):
        if isinstance(clue, dict):
            sc = str(clue.get("scene") or "").strip()
            if sc and sc not in result:
                result.append(sc)
    return result


def active_incident_for_scenes(
    character: Optional[Dict[str, Any]],
    *scenes: str,
) -> Optional[Dict[str, Any]]:
    """Return active incident route pressure if an unresolved incident touches ``scenes``."""
    if not isinstance(character, dict):
        return None
    incident = character.get("incident_state")
    if not isinstance(incident, dict):
        return None
    if incident.get("status") != "active" or incident.get("peace_mode"):
        return None
    incident_id = str(incident.get("id") or "").strip()
    if not incident_id:
        return None

    definition = _incident_definition(incident_id)
    related = _related_locations(incident, definition)
    queried = [str(s or "").strip() for s in scenes if str(s or "").strip()]
    touched = [s for s in queried if s in related]
    if not touched:
        return None

    title = str(incident.get("title") or definition.get("title") or "当前异变")
    threat = safe_float(incident.get("threat_progress"), 0.0)
    escalation_level = int(safe_float(incident.get("escalation_level"), 0.0))
    beat_fired = bool(incident.get("escalation_beat_fired"))

    if beat_fired or escalation_level >= 2 or threat >= SEVERE_THREAT_THRESHOLD:
        severity = "severe"
        pollution = 0.0 if character.get("gm_mode") else 2.0
        place_label = "与".join(dict.fromkeys(touched))
        note = (
            f"「{title}」已逼近危急阶段，{place_label}一带异象翻涌"
            + (f"（预计异变污染 +{pollution:g}，荫下路、赶集车或结伴同行可缓解）。" if pollution else "。")
        )
    elif escalation_level >= 1 or threat >= ELEVATED_THREAT_THRESHOLD:
        severity = "elevated"
        pollution = 0.0 if character.get("gm_mode") else 1.0
        place_label = "与".join(dict.fromkeys(touched))
        note = (
            f"「{title}」正在扩散，途经{place_label}受异变余波牵动"
            + (f"（预计异变污染 +{pollution:g}，荫下路、赶集车或结伴同行可缓解）。" if pollution else "。")
        )
    else:
        severity = "advisory"
        pollution = 0.0
        place_label = "与".join(dict.fromkeys(touched))
        note = f"「{title}」正波及{place_label}一带，沿途风物与茶客皆留意着异象风声。"

    return {
        "incident_id": incident_id,
        "title": title,
        "severity": severity,
        "threat_progress": round(threat, 1),
        "escalation_level": escalation_level,
        "touched_scenes": list(dict.fromkeys(touched)),
        "pollution_added": pollution,
        "buffered_by": "",
        "note": note,
    }


def regional_incident_atmosphere(
    character: Optional[Dict[str, Any]],
    scene: str,
) -> Optional[Dict[str, Any]]:
    """Return active regional atmosphere or post-resolution relief echo for ``scene``."""
    if not isinstance(character, dict) or not scene:
        return None
    active = active_incident_for_scenes(character, scene)
    if active:
        if active["severity"] == "severe":
            note = f"「{active['title']}」逼近临界，{scene}檐下灯火微颤，茶客低声互报前路异象。"
        elif active["severity"] == "elevated":
            note = f"「{active['title']}」余波未歇，{scene}一带茶烟略显急促，正好借一杯热茶稳住心神。"
        else:
            note = f"「{active['title']}」正波及{scene}一带，往来旅人在席边谈起近来的异象风声。"
        return {
            "status": "active",
            "incident_id": active["incident_id"],
            "title": active["title"],
            "severity": active["severity"],
            "scene": scene,
            "note": note,
        }

    # Check recently resolved incident for this scene (current resolved state or latest history match)
    candidates: List[Dict[str, Any]] = []
    current = character.get("incident_state")
    if isinstance(current, dict) and current.get("status") == "resolved" and current.get("id"):
        candidates.append(current)
    for item in reversed(character.get("incident_history") or []):
        if isinstance(item, dict) and item.get("id"):
            candidates.append(item)

    for entry in candidates:
        inc_id = str(entry.get("id") or "").strip()
        if not inc_id:
            continue
        definition = _incident_definition(inc_id)
        if scene in _related_locations(entry, definition):
            title = str(entry.get("title") or definition.get("title") or "异变")
            return {
                "status": "resolved",
                "incident_id": inc_id,
                "title": title,
                "severity": "relief",
                "scene": scene,
                "note": f"「{title}」平息后，{scene}一带重归安稳，炉边茶烟与夜色都舒展了许多。",
            }
    return None


def try_surface_waymark_incident_lead(
    character: Dict[str, Any],
    *,
    scene: str,
    command: str,
    milestone_label: str,
    ref: str = "",
    extra_scenes: Sequence[str] = (),
) -> Optional[Dict[str, Any]]:
    """Idempotently unlock one organic regional incident clue from a Waymarks milestone.

    Works seamlessly with zero AI API key. Never duplicates a clue on retry or
    replay, and never auto-completes the incident finale.
    """
    if not isinstance(character, dict):
        return None
    incident = character.get("incident_state")
    if not isinstance(incident, dict):
        return None
    if incident.get("status") != "active" or incident.get("peace_mode"):
        return None
    incident_id = str(incident.get("id") or "").strip()
    if not incident_id:
        return None

    definition = _incident_definition(incident_id)
    related = set(_related_locations(incident, definition))
    candidate_scenes = [str(s).strip() for s in (scene, *extra_scenes) if str(s or "").strip()]
    if not any(s in related for s in candidate_scenes):
        return None

    receipt_key = f"{incident_id}:{ref or scene}:{command}"
    receipts = incident.setdefault("waymark_lead_receipts", [])
    if not isinstance(receipts, list):
        receipts = []
        incident["waymark_lead_receipts"] = receipts
    if receipt_key in receipts:
        return None

    discovered = {str(cid) for cid in (incident.get("discovered_clues") or []) if cid}
    clues = [
        c for c in (definition.get("clues") or [])
        if isinstance(c, dict) and c.get("id") and str(c["id"]) not in discovered
    ]
    if not clues:
        return None

    # Prefer an undiscovered clue anchored at the current scene, then connected scenes, else earliest regional clue.
    chosen = next(
        (c for c in clues if str(c.get("scene") or "").strip() == scene),
        None,
    )
    if chosen is None:
        chosen = next(
            (c for c in clues if str(c.get("scene") or "").strip() in candidate_scenes),
            clues[0],
        )

    unlocked = discover_incident_clue(
        character,
        incident,
        str(chosen["id"]),
        source=f"waymarks:{command}",
    )
    if not unlocked:
        return None

    receipts.append(receipt_key)
    if len(receipts) > MAX_LEAD_RECEIPTS:
        incident["waymark_lead_receipts"] = receipts[-MAX_LEAD_RECEIPTS:]

    # Record concise offline-surfaced lead metadata for dynamic AI memory recall
    leads_log = incident.setdefault("waymark_leads", [])
    if not isinstance(leads_log, list):
        leads_log = []
        incident["waymark_leads"] = leads_log
    lead_record = {
        "clue_id": unlocked["id"],
        "clue_title": unlocked["title"],
        "clue_scene": unlocked["scene"],
        "clue_npc": unlocked["npc"],
        "incident_id": incident_id,
        "incident_title": str(incident.get("title") or definition.get("title") or "当前异变"),
        "surfaced_scene": scene,
        "milestone": milestone_label,
        "command": command,
        "receipt_key": receipt_key,
    }
    leads_log.append(lead_record)
    if len(leads_log) > 20:
        incident["waymark_leads"] = leads_log[-20:]

    # Modest, non-spoiler investigation lift (never auto-resolves the chapter)
    current_prog = safe_float(incident.get("investigation_progress"), 0.0)
    if current_prog < 92.0:
        incident["investigation_progress"] = round(min(92.0, current_prog + 8.0), 1)
    sync_investigation_stage(incident)

    notice = (
        f"在{scene}的{milestone_label}闲谈间，你留意到与「{lead_record['incident_title']}」相呼应的线索："
        f"「{unlocked['title']}」（已收入异变线索，可在《明日勘误》或自由探索中继续追查）。"
    )
    return {**lead_record, "notice": notice}
