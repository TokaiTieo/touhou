import copy
import unittest

from backend.services.npc_schedule_service import WALKING_TOGETHER, place_scheduled_npcs, scheduled_location
from backend.services.npc_simulation_service import simulate_offscreen_npcs
from backend.services.outings import rules
from backend.services.travel_atlas import travel_atlas
from backend.services.world_economy_service import _scene_present_npc_names, perform_travel
from tests.unit.test_travel_arrivals import promise, traveller

ACTOR = "博丽灵梦"
SHRINE = "博丽神社"
LAKE = "雾之湖"
VILLAGE = "人间之里"
ROSTER = [{"id": "npc_reimu", "name": ACTOR, "location_name": SHRINE}]
CATALOG = {"regions": [], "locations": [{"name": name, "id": name} for name in [SHRINE, LAKE, VILLAGE, "命莲寺"]]}


def together():
    character = traveller(10)
    character["life_state"]["outings"] = rules.advance(
        rules.initial(), key="coin", present={ACTOR}, command="invite", here=SHRINE, now=10)[0]
    return character


class CompanionScheduleTests(unittest.TestCase):
    def test_follows_player_and_never_also_appears_at_home(self):
        character = together()
        other = traveller(10)
        perform_travel(character, LAKE)
        self.assertIn(ACTOR, _scene_present_npc_names(character, LAKE))
        self.assertNotIn(ACTOR, _scene_present_npc_names(character, SHRINE))
        self.assertIn(ACTOR, _scene_present_npc_names(other, SHRINE))
        self.assertNotIn(ACTOR, _scene_present_npc_names(other, LAKE))
        self.assertFalse(place_scheduled_npcs(ROSTER, SHRINE, 11, ROSTER, character))
        guests = place_scheduled_npcs(ROSTER, LAKE, 11, [], character)
        self.assertEqual([(p["name"], p["schedule_status"]) for p in guests], [(ACTOR, WALKING_TOGETHER)])
        perform_travel(character, VILLAGE)
        self.assertIn(ACTOR, _scene_present_npc_names(character, VILLAGE))
        self.assertNotIn(ACTOR, _scene_present_npc_names(character, LAKE))

    def test_appointment_and_agent_override_even_when_created_after_departure(self):
        character = together()
        perform_travel(character, LAKE)
        promise(character, hour=12)
        self.assertNotIn(ACTOR, _scene_present_npc_names(character, LAKE))
        self.assertIn(ACTOR, _scene_present_npc_names(character, VILLAGE))
        character["agent_state"] = {"events": [
            {"kind": "invite", "status": "accepted", "hour": 12, "scene": "命莲寺",
             "actor_id": "npc_reimu", "target_id": "player", "id": "prior"}]}
        self.assertNotIn(ACTOR, _scene_present_npc_names(character, VILLAGE))
        self.assertIn(ACTOR, _scene_present_npc_names(character, "命莲寺"))
        character["time"]["current_hour"] = 14.5
        self.assertIn(ACTOR, _scene_present_npc_names(character, LAKE))

    def test_atlas_distinguishes_current_company_from_fixed_future_destinations(self):
        character = together()
        perform_travel(character, LAKE)
        before = copy.deepcopy(character)
        sites = {p["name"]: p for p in travel_atlas(character, CATALOG)["locations"]}
        self.assertEqual(character, before)
        self.assertEqual([p["name"] for p in sites.values() if ACTOR in p["expected"]], [LAKE])
        self.assertEqual(sites[VILLAGE]["together"], ACTOR)
        character["time"]["current_hour"] = 15.75
        late = {p["name"]: p for p in travel_atlas(character, CATALOG)["locations"]}
        self.assertNotIn("together", late[VILLAGE])
        self.assertIn(ACTOR, late[SHRINE]["expected"])

    def test_no_offscreen_events_while_together_then_normal_schedule_returns(self):
        character = together()
        character["time"]["current_hour"] = 12
        self.assertEqual(simulate_offscreen_npcs(character, 2, npcs=ROSTER), [])
        character["time"]["current_hour"] = 18
        events = simulate_offscreen_npcs(character, 6, npcs=ROSTER)
        self.assertEqual([e["npc_name"] for e in events], [ACTOR])
        self.assertNotEqual(scheduled_location(ACTOR, 18, SHRINE, character)[1], WALKING_TOGETHER)
