"""An optional night's bed uses the same clock, interruption and transaction as a wait."""

from copy import deepcopy
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger, lodging
from tests.integration.test_waymark_tea import TeaCase
from tests.integration.test_waymark_visits import FOREST, KEY


class Inns(TeaCase):
    def purse(self, cash):
        c = self.load()
        c["inventory_state"]["currency"] = cash
        storage.save_character(self.cid, c)

    def late(self, hour, cash=3):
        self.trip(FOREST)
        self.fatigue()
        self.purse(cash)
        self.clock(1, hour)
        return self.read()

    def command_for_bed(self, page):
        plan = page["night"]
        return self.command(plan["id"], "inn", until=plan["until"])

    def test_actual_stay_traveller_can_reopen_at_dawn_without_using_tomorrows_tea(self):
        self.assertEqual({m.scene for m in ledger.KNOWN.values()}, set(lodging.NIGHTS))
        self.assertIsNone(self.late(15.75)["night"])
        self.clock(1, 16)
        plan = self.read()["night"]
        self.assertEqual((plan["day"], plan["hour"], plan["bed"]["fatigue"]), (2, 6, 24))
        self.clock(1, 23.75)
        page = self.read()
        bed = page["night"]["bed"]
        self.assertEqual((bed["start"], bed["end"], bed["fee"], bed["fatigue"]), (23.75, 30, 3, 18))
        before = self.load()
        req = self.command_for_bed(page)
        for bad in ({"until": None}, {"until": 31}, {"until": 24}, {"key": "step.1"}, {"pick": 1},
                    {"command": "sleep"}):
            self.send({**req, **bad}, 400)
        self.send({**req, "fee": 0}, 422)
        self.assertEqual(self.load(), before)
        out = self.send(req)
        self.assertIn("付了 3 铜钱", out["receipt"]["entry"]["content"])
        self.assertIn("疲劳 -18", out["receipt"]["entry"]["content"])
        self.assertEqual(self.send(req), out)
        self.send(self.command(KEY, "inn", until=30), 400)
        self.reopen()
        after = self.load()
        self.assertEqual(absolute_hour(after), 30)
        self.assertEqual(after["inventory_state"]["currency"], 0)
        self.assertEqual(after["player_state"]["疲劳"], 82)
        self.assertEqual(after["time"]["chapter_time_remaining"], before["time"]["chapter_time_remaining"] - 6.25)
        self.assertFalse(self.read()["tea"]["blocked"])
        self.assertNotIn("waybook", after["world_state"])

    def test_insufficient_funds_only_two_am_boundary_and_zero_fatigue(self):
        self.assertIsNone(self.late(2.25, cash=2)["night"])
        self.clock(2, 2)
        early = self.read()
        self.assertIn("铜钱", early["night"]["bed"]["blocked"])
        self.assertEqual(early["night"]["bed"]["fatigue"], 12)
        self.send(self.command_for_bed(early), 400)
        self.purse(3)
        self.fatigue(0)
        self.send(self.command_for_bed(self.read()), 400)
        self.fatigue(1.75)
        self.assertEqual(self.read()["night"]["bed"]["fatigue"], 1.75)
        self.send(self.command_for_bed(self.read()))
        self.assertEqual(absolute_hour(self.load()), 30)
        self.assertEqual(self.load()["player_state"]["疲劳"], 0)

    def test_an_early_incident_does_not_charge_or_restore_and_failure_cannot_partially_settle(self):
        self.late(22)
        c = self.load()
        c["time"]["chapter_time_remaining"] = 0.75
        storage.save_character(self.cid, c)
        body = self.command_for_bed(self.read())
        before = self.load()
        tasks = storage.load_tasks(self.cid)
        with patch.object(lodging, "checkout", side_effect=ValueError("停下")):
            self.send(body, 400)
        self.assertEqual(before, self.load())
        self.assertEqual(tasks, storage.load_tasks(self.cid))
        report = self.send(body)
        self.assertIn("没睡满", report["receipt"]["entry"]["content"])
        after = self.load()
        self.assertEqual((absolute_hour(after), after["inventory_state"]["currency"]), (22.5, 3))
        self.assertEqual(after["player_state"]["疲劳"], 100)
        self.assertEqual(after["incident_state"]["escalation_level"], 1)

    def test_keep_time_for_a_prior_engagement_and_resume_later_if_needed(self):
        self.late(21)
        original = self.load()
        for hour in (26, 28.25):
            c = deepcopy(original)
            c["life_state"]["appointments"] = [
                {"id": "prior", "status": "scheduled", "npc_name": "橙", "scene": "红魔馆", "hour": hour}]
            storage.save_character(self.cid, c)
            page = self.read()
            if hour == 26:
                self.assertIsNone(page["night"])
                self.send(self.command(KEY, "inn", until=30), 400)
                continue
            self.assertIn("预留", page["night"]["stop"])
            self.assertEqual(page["night"]["until"], 27.25)
            self.send(self.command_for_bed(page))
            saved = self.load()
            self.assertEqual(absolute_hour(saved), 27.25)
            self.assertEqual(saved["player_state"]["疲劳"], 85)
            self.assertEqual(saved["life_state"]["appointments"][0]["status"], "scheduled")

    def test_two_ways_of_waiting_free_bed_only_where_the_box_was_delivered(self):
        self.prepare()
        self.cross(KEY, FOREST)
        self.fatigue(73)
        self.purse(3)
        plan = self.row(self.read(), KEY)["wait"]
        self.assertEqual(plan["bed"]["fee"], 3)
        row = self.act(KEY, "sleep", until=plan["until"])
        self.assertTrue(row["present"])
        self.assertEqual(self.load()["inventory_state"]["currency"], 0)
        self.assertEqual(self.load()["player_state"]["疲劳"], 49)
        self.act(KEY, "visit")
        self.act(KEY, "share", pick=1)
        self.clock(self.read()["day"], 17)
        self.assertIn("铜钱", self.read()["night"]["bed"]["blocked"])
        self.cross(KEY, "白玉楼")
        page = self.read()
        self.assertNotIn("白玉楼", [x["scene"] for x in page["rows"]])
        self.assertEqual(page["night"]["bed"]["guest"], "橙")
        self.assertEqual(page["night"]["bed"]["fee"], 0)
        before = self.load()
        out = self.send(self.command_for_bed(page))
        self.assertIn("橙的茶席", out["receipt"]["entry"]["content"])
        self.assertEqual(self.load()["player_state"]["疲劳"], before["player_state"]["疲劳"] - 24)
        self.assertEqual(self.load()["inventory_state"]["currency"], 0)
        self.assertTrue(self.row(out["page"], KEY)["table"]["opened"])
