"""Shared deterministic state-changing portion of environment and NPC turns."""

from typing import Dict, List, Optional

from backend.services.game_rules import resolve_turn_rules
from backend.services.incident_service import advance_incident_state
from backend.services.progression_service import apply_progression_updates
from backend.services.turn_service import apply_time_progression
from backend.services.npc_simulation_service import simulate_offscreen_npcs
from backend.services.story_summary_service import update_story_director
from backend.services.campaign_service import advance_campaign_state
from backend.services.memory_maintenance_service import maintain_memories
from backend.services.npc_agency_service import record_player_interaction
from backend.services.onboarding_service import advance_onboarding
from backend.services.life_simulation_service import apply_activity, advance_calendar, complete_linked_events
from backend.services.action_resolution_service import performed_text


def apply_turn_resolution(
    character: Dict,
    result: Dict,
    action_text: str,
    scene: str,
    tasks_data: Dict,
    scene_npcs: Optional[List[Dict]] = None,
    npc_name: str = None,
    rule_preview: Dict = None,
    turn_id: str = None,
    *, publish_unlock: bool = True,
) -> Dict:
    applied_turns = character.get("resolved_turn_ids", [])
    if turn_id and turn_id in applied_turns:
        return {
            "tasks_dirty": False,
            "state_delta": result.get("player_state_delta", {}),
            "progression_delta": result.get("progression_delta", {}),
            "incident_state": result.get("incident_state"),
            "offscreen_updates": result.get("offscreen_updates", []),
            "duplicate": True,
        }
    activity = apply_activity(character, result, action_text, scene, scene_npcs or [], turn_id)
    if activity and not activity["available"]:
        # Rejected crafts cannot advance the clock, events or skill tracks.
        return {"tasks_dirty": False, "state_delta": {}, "progression_delta": {},
                "incident_state": None, "offscreen_updates": []}
    resolve_turn_rules(
        character, result, action_text, scene_npcs or [], npc_name=npc_name, preview=rule_preview,
        publish_unlock=publish_unlock,
    )
    apply_progression_updates(character, result, scene, performed_text(action_text))
    advance_incident_state(character, result, action_text, tasks_data, rule_preview, scene_npcs=scene_npcs or [])
    advance_campaign_state(character, result, action_text, tasks_data)
    update_story_director(
        character,
        result,
        action_text,
        scene,
        tasks_data,
        npc_name=npc_name,
        turn_id=turn_id,
    )
    apply_time_progression(character, result)
    offscreen_updates = simulate_offscreen_npcs(character, result.get("time_cost", 0))
    result["offscreen_updates"] = offscreen_updates
    present = [item.get("name") for item in scene_npcs or [] if item.get("name")]
    advance_calendar(character, scene, present)
    if activity and activity["available"]:
        linked_participants = list(
            dict.fromkeys(
                [name for name in ([activity.get("npc"), npc_name, *present]) if name]
            )
        )
        complete_linked_events(character, activity, linked_participants, scene)
    from backend.services.world_economy_service import ensure_aya_news_edition
    new_edition = ensure_aya_news_edition(character)
    if new_edition:
        result["new_aya_news"] = new_edition
    if character.get("agent_state", {}).get("mode") == "collaborative":
        from backend.services.agent_context_service import catalogue, storage_name
        records = catalogue(character)
        for part in result.get("agent_inputs", []):
            if part["npc_id"] in records:
                record_player_interaction(character, npc_name=storage_name(records, part["npc_id"]),
                    scene=scene, action_text=part["content"], outcome="", turn_id=turn_id)
    else:
        record_player_interaction(character, npc_name=npc_name or "", scene_npcs=scene_npcs or [],
            scene=scene, action_text=action_text, outcome=result.get("description", ""), turn_id=turn_id)
    result["memory_maintenance"] = maintain_memories(character)
    result["onboarding"] = advance_onboarding(
        character, "dialogue" if npc_name else "turn"
    )
    if turn_id:
        character["resolved_turn_ids"] = (applied_turns + [turn_id])[-100:]
    return {
        "tasks_dirty": bool(result.pop("tasks_dirty", False)),
        "state_delta": result.get("player_state_delta", {}),
        "progression_delta": result.get("progression_delta", {}),
        "incident_state": result.get("incident_state"),
        "offscreen_updates": offscreen_updates,
    }
