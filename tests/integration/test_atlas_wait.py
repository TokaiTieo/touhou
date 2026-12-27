"""A missed travel horizon is a wait, not an invented NPC or frozen clock."""

from copy import deepcopy
import unittest
import uuid

from backend import world_manager as storage
from backend.services.incident_service import load_incident_definitions
from backend.services.soundwalk.score import FIELDS
from backend.services.travel_atlas import travel_atlas
from backend.services.world_economy_service import _scene_present_npc_names, perform_travel
from tests.integration.traveller import TravellerAPICase
from tests.unit.test_travel_arrivals import traveller

ATLAS = "/api/ghost/locations/atlas"
WAIT = "/api/ghost/locations/wait"


def bloom(char):
    char["time"].update(current_day=1, current_hour=17.5, chapter_time_remaining=10)
    char["status"]["current_scene"] = "太阳花田"
    char["incident_state"] = {
        **load_incident_definitions()[-1], "stage": "investigation",
        "investigation_progress": 25, "status": "active", "sequence_index": 11,
    }
    char["npc_runtime"] = {"风见幽香": {"simulated_location": "人间之里", "simulated_until_hour": 18}}


class TravelHorizonTests(unittest.TestCase):
    def test_crossing_six_hour_tick_projects_same_moves_as_arrival_without_writing_events(self):
        char = traveller()
        bloom(char)
        char["character_id"] = "horizon"
        char["status"]["current_scene"] = "人间之里"
        catalog = {"regions": [], "locations": [{"id": k, "name": k} for k in FIELDS]}
        before = deepcopy(char)
        atlas = travel_atlas(char, catalog)
        self.assertEqual(char, before)
        mismatches = {}
        for place in atlas["locations"]:
            copy = deepcopy(char)
            target = place["name"]
            if target != atlas["current"]:
                perform_travel(copy, target)
            expected = set(place["expected"])
            actual = _scene_present_npc_names(copy, target)
            if expected != actual:
                mismatches[target] = sorted(expected ^ actual)
        self.assertEqual(mismatches, {})


class AtlasWaitTests(TravellerAPICase):
    def read(self):
        reply = self.client.get(ATLAS, headers=self.headers, params={"character_id": self.cid})
        self.assertEqual(reply.status_code, 200, reply.text[:180])
        return reply.json()

    def request(self, page):
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex,
                    revision=page["revision"], epoch=page["epoch"])

    def wait(self, req):
        return self.client.post(WAIT, headers=self.headers, json=req)

    def test_missed_horizon_wait_then_meet_real_witness(self):
        char = storage.load_character(self.cid)
        bloom(char)
        # Isolate a shift change from the separate six-hour simulation test.
        char["time"]["current_hour"] = 15.5
        char["npc_runtime"]["风见幽香"] = {"temporary_location": "人间之里", "until_hour": 16}
        storage.save_character(self.cid, char)
        before = self.read()
        self.assertTrue(any("风见幽香" in p["leaving"] for p in before["locations"]))
        self.assertFalse(any("风见幽香" in p["expected"] for p in before["locations"]))
        req = self.request(before)
        reply = self.wait(req)
        self.assertEqual(reply.status_code, 200, reply.text[:200])
        after = reply.json()["page"]
        self.assertEqual(after["current"], "太阳花田")
        self.assertEqual(after["hour"], 16)
        self.assertEqual(self.wait(req).json()["receipt"], reply.json()["receipt"])
        self.assertEqual(self.wait(self.request(before)).status_code, 409)
        fresh = storage.load_character(self.cid)
        self.assertEqual(fresh["time"]["chapter_time_remaining"], 9.5)
        self.assertEqual(fresh["player_state"]["疲劳"], char["player_state"]["疲劳"])
        self.assertEqual(fresh["state_revision"], before["revision"] + 1)
        self.assertEqual(fresh["conversation_history"][-1]["message_id"], reply.json()["receipt"]["entry"]["message_id"])
        stops = [p["name"] for p in after["locations"] if "风见幽香" in p["expected"]]
        self.assertTrue(stops)
        reply = self.client.post("/api/ghost/travel", headers=self.headers, json={
            "character_id": self.cid, "target_scene": stops[0],
        })
        self.assertEqual(reply.status_code, 200, reply.text[:140])
        self.assertIn("风见幽香", _scene_present_npc_names(storage.load_character(self.cid), stops[0]))

    def test_witness_closes_her_stall_before_we_can_reach_it_then_returns_here(self):
        from tests.unit.test_waymark_markets import combined

        name = "十六夜咲夜"
        char = storage.load_character(self.cid)
        char["time"].update(current_day=34, current_hour=19, chapter_time_remaining=10)
        char["status"]["current_scene"] = "雾之湖"
        char["incident_state"] = {
            **load_incident_definitions()[1], "stage": "investigation",
            "investigation_progress": 25, "status": "active", "sequence_index": 1,
        }
        char["world_state"].update(combined("scarlet_mist_echo.0", "eternal_night_fragment.1")["world_state"])
        storage.save_character(self.cid, char)
        page = self.read()
        before = storage.load_character(self.cid)
        self.assertEqual(page, self.read())
        self.assertEqual(before, storage.load_character(self.cid))
        for minutes in (60, 30):
            stop = next(p for p in page["locations"] if p["name"] == "永远亭")
            self.assertEqual(stop["minutes"], 60)
            self.assertIn(name, stop["leaving"])
            self.assertFalse(any(name in p["expected"] for p in page["locations"]))
            self.assertEqual(page["back_soon"][name], {"day": 34, "hour": 20, "minutes": minutes})
            result = self.wait(self.request(page))
            self.assertEqual(result.status_code, 200, result.text[:180])
            page = result.json()["page"]
        self.assertNotIn(name, page["back_soon"])
        self.assertEqual((page["current"], page["hour"]), ("雾之湖", 20))
        self.assertIn(name, _scene_present_npc_names(storage.load_character(self.cid), "雾之湖"))
        self.assertEqual(storage.load_character(self.cid)["state_revision"], before["state_revision"] + 2)

    def test_midnight_meeting_recovery_and_active_duel_guards(self):
        char = storage.load_character(self.cid)
        char["time"].update(current_day=1, current_hour=23.5, chapter_time_remaining=0.25)
        char["life_state"]["appointments"].append({
            "hour": 24, "id": "midnight", "status": "scheduled", "scene": "博丽神社", "npc_name": "雾雨魔理沙",
        })
        storage.save_character(self.cid, char)
        req = self.request(self.read())
        self.assertEqual(self.client.post(WAIT, json=req).status_code, 403)
        self.assertEqual(self.wait(dict(req, hours=4)).status_code, 422)
        self.assertEqual(self.wait(dict(req, epoch="old")).status_code, 409)
        reply = self.wait(req)
        self.assertEqual(reply.status_code, 200, reply.text[:150])
        page = reply.json()["page"]
        self.assertEqual((page["day"], page["hour"]), (2, 0))
        char = storage.load_character(self.cid)
        self.assertEqual(char["time"]["chapter_time_remaining"], 0)
        self.assertEqual(char["life_state"]["appointments"][0]["status"], "completed")
        self.assertIn("雾雨魔理沙", reply.json()["receipt"]["entry"]["content"])
        for dead in (True, False):
            char["status"]["is_dead"] = dead
            char["active_duel"] = None if dead else {"status": "active"}
            storage.save_character(self.cid, char)
            old = self.read()
            self.assertEqual(self.wait(self.request(old)).status_code, 400)
            self.assertEqual(old, self.read())
