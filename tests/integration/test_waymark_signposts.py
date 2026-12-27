"""Two endings of the lamp lead to a sign at the lake, through real commands only."""

from tests.integration.test_waymark_market import FairCase
from tests.integration.traveller import ATLAS

LAKE = "雾之湖"
SHRINE = "博丽神社"


class TwoShores(FairCase):
    def lamp(self, end):
        from tests.integration.test_lantern_api import LanternAPITests

        lamp = LanternAPITests()
        lamp.client, lamp.headers, lamp.cid = self.client, self.headers, self.cid
        page = lamp.read()
        if page["away"]:
            page = lamp.move(page, "return")
        if end != "home":
            page = lamp.move(page, "again")
        for action in ("paper", "ledger", "bell", "ledger", "lamp", "guided", end, "visit"):
            page = lamp.move(page, action)

    def walk(self, key, mode):
        if self.read()["current"] != LAKE:
            self.trip(LAKE)
        entry = self.lay(key, mode)
        if self.read()["current"] != LAKE:
            self.trip(LAKE)
        self.cross(key, entry["route"]["destination"])
        self.cross(key, LAKE)
        self.wait_for(key)

    def check_trip(self, scene, helps):
        plan = next(p for p in self.read(ATLAS)["locations"] if p["name"] == scene)
        outcome = self.trip(scene)["travel"]
        self.assertEqual(plan.get("way_saved", 0), helps)
        self.assertEqual(outcome.get("way_saved", 0), helps)
        self.assertEqual(plan["fatigue"], outcome["fatigue_delta"])

    def test_same_start_different_keepers_return_once_and_cannot_change_the_fork(self):
        from tests.integration.test_choice_points import ChoicePointTests

        self.lamp("home")
        self.walk("lamp.0", "wind")
        old = self.act("lamp.0", "visit")
        self.assertNotIn("post", old)
        self.lamp("name")
        self.walk("lamp.1", "shade")
        stops = ChoicePointTests()
        stops.client, stops.headers, stops.cid = self.client, self.headers, self.cid
        point = stops.post("create", stops.point("路牌未翻面"))["snapshot"]
        self.assertEqual(self.row(self.read(), "lamp.1")["direction"], "leave")
        body = self.command("lamp.1", "visit")
        result = self.send(body)
        self.assertEqual(self.send(body)["receipt"], result["receipt"])
        self.assertIn("双面路牌", result["receipt"]["note"])
        for row in result["page"]["rows"]:
            if row["scene"] == LAKE:
                self.assertEqual(row["post"]["guests"], ["大妖精", "八云蓝"])
                self.assertIn(row["post"]["story"], result["receipt"]["entry"]["content"])
        self.assertEqual(self.reopen()["waymarks"]["local"]["direction"], "both")
        self.assertEqual(sum("〔双面路牌〕" in m["content"] for m in self.load()["conversation_history"]), 1)
        self.check_trip(SHRINE, 1)
        self.check_trip(LAKE, 1)
        original, before = self.cid, self.load()
        self.cid = stops.post("restore", {"character_id": original, "snapshot_id": point["snapshot_id"],
            "operation_id": "single-sign-at-lake", "branch": True, "branch_name": "只立一面"})["character_id"]
        self.assertEqual(self.reopen()["waymarks"]["local"]["direction"], "leave")
        self.assertFalse(any("post" in row for row in self.read()["rows"]))
        self.check_trip(SHRINE, 1)
        self.check_trip(LAKE, 0)
        self.cid = original
        self.assertEqual(self.load(), before)
