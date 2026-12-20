"""Bounded, versioned state responses independent from persistent save data."""

import copy
from backend.services.conversation_archive_service import history_count

STATE_FIELDS = (
    "character_id", "save_version", "state_revision", "content_schema_version", "profile", "status", "time",
    "player_state", "resources", "reputation", "relationships_map", "relationship_progress", "relationship_boundaries",
    "incident_state", "campaign_state", "onboarding", "gm_mode", "unlocked_locations", "current_goals",
    "inventory_state", "skill_experience", "spellcard_mastery", "spellcard_loadout", "active_duel", "aya_news",
    "usage_stats", "model_runtime",
)


def _derived_hud_fields(character):
    from backend.services.lantern.presentation import summary as lantern_summary
    from backend.services.life_simulation_service import active_festival_for_day, suggested_activity
    from backend.services.world_economy_service import get_season_and_weather

    day = max(1, int((character.get("time") or {}).get("current_day", 1) or 1))
    return {
        "season_weather": get_season_and_weather(character),
        "active_festival": active_festival_for_day(day),
        "local_activity": suggested_activity(character),
        "lantern": lantern_summary(character),
    }


def character_state(character):
    result = {key: copy.deepcopy(character[key]) for key in STATE_FIELDS if key in character}
    result.update(response_version=1, history_total=history_count(character))
    result.update(_derived_hud_fields(character))
    return result


def command_result(result):
    return {key: character_state(value) if key == "character" and isinstance(value, dict) else copy.deepcopy(value)
            for key, value in result.items()}
