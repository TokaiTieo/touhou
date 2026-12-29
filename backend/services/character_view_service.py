"""Bounded, versioned state responses independent from persistent save data."""

import copy
from backend.services.conversation_archive_service import history_count

STATE_FIELDS = (
    "character_id", "save_version", "state_revision", "content_schema_version", "profile", "status", "time",
    "player_state", "resources", "reputation", "relationships_map", "relationship_progress", "relationship_boundaries",
    "incident_state", "campaign_state", "onboarding", "gm_mode", "unlocked_locations", "current_goals",
    "inventory_state", "skill_experience", "spellcard_mastery", "spellcard_loadout", "active_duel", "aya_news",
    "usage_stats", "model_runtime", "travel_companion",
)


def story_summaries(character):
    from backend.services.kites.album import summary as kite_summary
    from backend.services.lantern.presentation import summary as lantern_summary
    from backend.services.outings.presentation import summary as walk_summary
    from backend.services.press.presentation import photo_calls, summary as press_summary
    from backend.services.soundwalk.presentation import summary as sound_summary
    from backend.services.waymarks.presentation import summary as way_summary

    return {
        "lantern": lantern_summary(character),
        "outings": walk_summary(character),
        "press": press_summary(character),
        "photo_calls": photo_calls(character),
        "kites": kite_summary(character),
        "waymarks": way_summary(character),
        "soundwalk": sound_summary(character) if "soundwalk" in (character.get("life_state") or {}) else None,
    }


def _derived_hud_fields(character):
    from backend.services.companion_service import companion_summary
    from backend.services.life_simulation_service import active_festival_for_day, suggested_activity
    from backend.services.world_economy_service import get_season_and_weather

    day = max(1, int((character.get("time") or {}).get("current_day", 1) or 1))
    return {
        "season_weather": get_season_and_weather(character),
        "active_festival": active_festival_for_day(day),
        "local_activity": suggested_activity(character),
        "active_companion": companion_summary(character),
        **story_summaries(character),
    }


def character_state(character):
    from backend.services.relationship_service import ensure_relationship_progress

    result = {key: copy.deepcopy(character[key]) for key in STATE_FIELDS if key in character}
    if "relationship_progress" in result or "relationships_map" in result:
        normalized_view = {
            "relationship_progress": result.get("relationship_progress") or {},
            "relationships_map": result.get("relationships_map") or {},
            "relationship_dimensions": character.get("relationship_dimensions") or {},
            "relationship_boundaries": character.get("relationship_boundaries") or {},
        }
        result["relationship_progress"] = ensure_relationship_progress(normalized_view)
        if "relationships_map" in result:
            result["relationships_map"] = normalized_view["relationships_map"]
    result.update(response_version=1, history_total=history_count(character))
    result.update(_derived_hud_fields(character))
    return result


def _receipt_character(value):
    # A retry already holds the bounded response. Deriving the HUD again
    # from that response would drop the journal and reset the chat index.
    if value.get("response_version") == 1 and "conversation_history" not in value:
        public = STATE_FIELDS + ("history_total", "response_version", "season_weather", "active_festival",
                                 "local_activity", "active_companion", "lantern", "outings", "soundwalk",
                                 "press", "photo_calls", "kites", "waymarks")
        return {key: copy.deepcopy(value[key]) for key in public if key in value}
    return character_state(value)


def command_result(result):
    return {key: _receipt_character(value) if key == "character" and isinstance(value, dict) else copy.deepcopy(value)
            for key, value in result.items()}
