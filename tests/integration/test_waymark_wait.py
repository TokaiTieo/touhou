"""Preview a long wait, then use the same verified clock as the half-hour atlas button."""

from copy import deepcopy
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.outings import rules
from backend.services.turn_service import absolute_hour
from backend.services.world_economy_service import wait_in_place, wait_step
from tests.integration.test_waymark_visits import FOREST, KEY, VisitingCase


class RoadWait(VisitingCase):
    def back(self, mode="wind"):
        self.prepare(mode)
        self.assertIsNone(self.row(self.read(), KEY)["wait"])
        self.cross(KEY, FOREST)
        return self.row(self.read(), KEY)["wait"]

    def test_quarter_hour_through_midnight_once_only(self):
        plan = self.back()
        self.clock(plan["day"] - 1, 23.75)
        plan = self.row(self.read(), KEY)["wait"]
        self.assertEqual(plan["minutes"], 495)
        before = self.load()
        body = self.command(KEY, "wait", until=plan["until"])
        for diff, code in (({"until": False}, 422), ({"until": "32"}, 422), ({"until": None}, 400),
                           ({"command": "visit"}, 400), ({"epoch": "past"}, 409),
                           ({"until": plan["until"] + 0.25}, 400), ({"pick": 0}, 400)):
            self.send({**body, **diff}, code)
        self.assertEqual(before, self.load())
        accepted = self.send(body)
        view = self.row(accepted["page"], KEY)
        self.assertTrue(view["present"])
        self.assertNotIn("reunion", view)
        self.assertIsNone(view["wait"])
        self.assertIn("8小时15分钟", accepted["receipt"]["entry"]["content"])
        actual = self.load()
        self.assertEqual(actual["time"]["current_hour"], 8)
        self.assertEqual(actual["time"]["current_day"], plan["day"])
        self.assertEqual(actual["state_revision"], before["state_revision"] + 1)
        self.assertEqual(absolute_hour(actual) - absolute_hour(before), 8.25)
        self.assertEqual(actual["player_state"]["疲劳"], before["player_state"]["疲劳"])
        self.assertEqual(actual["time"]["chapter_time_remaining"], before["time"]["chapter_time_remaining"] - 8.25)
        self.assertEqual(self.send(body), accepted)
        self.send(self.command(KEY, "wait", until=plan["until"]), 400)
        self.assertEqual(actual, self.load())
        self.assertTrue(self.act(KEY, "visit")["reunion"])

    def test_full_day_matches_repeated_existing_button_and_offscreen_ticks(self):
        plan = self.back("shade")
        self.clock(plan["day"] - 1, 16)
        forecast = self.row(self.read(), KEY)["wait"]
        before = self.load()
        clone = deepcopy(before)
        tasks = storage.load_tasks(self.cid)
        for _ in range(48):
            wait_in_place(clone, tasks)
        row = self.act(KEY, "wait", until=forecast["until"])
        saved = self.load()
        self.assertTrue(row["present"])
        self.assertEqual(saved["time"], clone["time"])
        self.assertEqual(saved["player_state"], clone["player_state"])
        self.assertEqual(saved["incident_state"]["threat_progress"], clone["incident_state"]["threat_progress"])
        self.assertEqual({e["id"] for e in saved["npc_simulation"]["events"]},
                         {e["id"] for e in clone["npc_simulation"]["events"]})
        self.assertEqual(absolute_hour(saved), absolute_hour(before) + 24)
        self.assertEqual(saved["incident_state"]["escalation_level"], 0)

    def test_distant_and_local_appointments_are_not_skipped(self):
        self.back()
        before = self.load()
        now = absolute_hour(before)
        slot = {"id": "chat", "npc_name": "博丽灵梦", "scene": "博丽神社",
                "status": "scheduled", "hour": now + 3.5}
        before["life_state"]["appointments"] = [slot]
        storage.save_character(self.cid, before)
        forecast = self.row(self.read(), KEY)["wait"]
        self.assertIn("博丽神社", forecast["stop"])
        self.assertEqual(forecast["until"], now + 2.5)
        result = self.act(KEY, "wait", until=forecast["until"])
        self.assertIn("blocked", result["wait"])
        self.assertEqual(self.load()["life_state"]["appointments"][0]["status"], "scheduled")
        actual = self.load()
        actual["life_state"]["appointments"][0]["scene"] = FOREST
        storage.save_character(self.cid, actual)
        local = self.row(self.read(), KEY)["wait"]
        self.assertEqual(local["until"], now + 3.5)
        self.act(KEY, "wait", until=local["until"])
        self.assertEqual(self.load()["life_state"]["appointments"][0]["status"], "completed")
        self.assertIn("如约见到博丽灵梦", self.load()["conversation_history"][-1]["content"])

    def test_no_skip_past_outing_or_escalation_no_partial_save(self):
        plan = self.back()
        before = self.load()
        active, _ = rules.advance(rules.initial(), key="coin", present={"博丽灵梦"}, command="invite",
                                  here="博丽神社", now=absolute_hour(before))
        together = deepcopy(before)
        together["life_state"]["outings"] = active
        storage.save_character(self.cid, together)
        self.assertIn("同行", self.row(self.read(), KEY)["wait"]["blocked"])
        self.send(self.command(KEY, "wait", until=plan["until"]), 400)
        before["time"]["chapter_time_remaining"] = 0.75
        storage.save_character(self.cid, before)
        prior = self.load()
        payload = self.command(KEY, "wait", until=plan["until"])
        prior_tasks = storage.load_tasks(self.cid)

        def interruption(*args):
            wait_step(*args)
            raise ValueError("暂停")

        with patch("backend.services.waymarks.waiting.wait_step", side_effect=interruption):
            self.send(payload, 400)
        self.assertEqual(prior_tasks, storage.load_tasks(self.cid))
        self.assertEqual(prior, self.load())
        first = self.send(payload)
        middle = self.load()
        self.assertEqual(absolute_hour(middle), absolute_hour(prior) + 0.5)
        self.assertIn("行程暂歇", first["receipt"]["entry"]["content"])
        self.assertEqual(middle["incident_state"]["escalation_level"], 1)
        self.assertEqual(middle["player_state"]["异变污染"], prior["player_state"]["异变污染"] + 3)
        self.act(KEY, "wait", until=plan["until"])
        self.assertEqual(self.load()["incident_state"]["escalation_level"], 2)
        self.assertEqual(self.load()["time"]["chapter_time_remaining"], 0)
        self.assertEqual(self.load()["player_state"]["异变污染"], prior["player_state"]["异变污染"] + 8)
