"""Sign, meet and ride across three different game days using only public actions."""

from copy import deepcopy

from backend import world_manager as storage
from backend.services.npc_schedule_service import AT_STALL
from tests.integration.test_waymark_visits import FOREST, KEY, VisitingCase
from tests.integration.traveller import ATLAS

SHRINE = "博丽神社"
SECOND = "step.1"


class FairCase(VisitingCase):
    def wait_for(self, key, market=False):
        for _ in range(4):
            page = self.read()
            record = page["markets"][0] if market else self.row(page, key)
            if record["ready" if market else "present"]:
                return record
            plan = record["wait"]
            self.assertIn("until", plan, record)
            self.act(key, "wait", until=plan["until"])
        self.fail("No opening after the two possible threat escalations")

    def arrange(self):
        self.prepare("wind")
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        first = self.act(KEY, "visit")
        self.assertEqual(first["token"], "梅花爪印")
        self.assertFalse(self.read()["summary"]["pairable"])
        self.trip(SHRINE)
        self.assertEqual(self.row(self.read(), SECOND)["step"], "choose")
        info = self.lay(SECOND, "shade")
        if self.read()["current"] != SHRINE:
            self.trip(SHRINE)
        self.cross(SECOND, info["route"]["destination"])
        self.cross(SECOND, SHRINE)
        self.wait_for(SECOND)
        second = self.act(SECOND, "visit")
        self.assertEqual(second["token"], "门边茶盏")
        self.assertTrue(self.reopen()["waymarks"]["pairable"])
        return second["route"]["guest"], first["route"]["guest"]


class JointMarkets(FairCase):
    def test_actual_calendar_opens_two_stalls_one_day_apart_and_two_diaries(self):
        names = self.arrange()
        before = self.load()
        req = self.command(SECOND, "pair", partner=KEY)
        for bad in ({"partner": SECOND}, {"partner": "moss.1"}, {"key": KEY, "partner": SECOND},
                    {"partner": None}, {"command": "stamp"}, {"pick": 1}):
            self.send({**req, **bad}, 400)
        self.assertEqual(before, self.load())
        invite = self.send(req)
        self.assertEqual(self.send(req), invite)
        page = invite["page"]
        self.assertFalse(page["summary"]["pairable"])
        plan = page["markets"][0]
        self.assertNotIn("lines", plan)
        self.assertEqual(plan["shift"]["day"], page["day"] + 1)
        self.assertEqual((plan["shift"]["scene"], plan["shift"]["start"]), (SHRINE, 16))
        self.assertEqual((plan["next"]["scene"], plan["next"]["start"]), (FOREST, 8))
        self.send(self.command(SECOND, "pair", partner=KEY), 400)
        self.send(self.command(SECOND, "stamp"), 400)
        self.wait_for(SECOND, market=True)
        self.assertEqual({p["name"] for p in self.people(SHRINE) if p.get("schedule_status") == AT_STALL},
                         set(names))
        self.assertFalse(set(names) & {p["name"] for p in self.people(FOREST)})
        stamp = self.command(SECOND, "stamp")
        reply = self.send(stamp)
        self.assertEqual(self.send(stamp), reply)
        self.send(self.command(SECOND, "stamp"), 400)
        printed = reply["page"]["markets"][0]
        self.assertTrue(printed["stamped"])
        self.assertEqual(printed["venue"], SHRINE)
        self.assertIn("爪子", printed["lines"][0])
        self.assertEqual(printed["speakers"], list(names))
        for text in printed["tokens"] + printed["lines"] + [printed["impression"]]:
            self.assertIn(text, reply["receipt"]["entry"]["content"])
        saved = self.load()
        for name in names:
            self.assertEqual(sum(m.get("source_event_id") == f"offline:wayside:{SECOND}:stamp"
                                 for m in saved["npc_memories"][name]), 1)
        self.assertEqual(sum(e["id"] == f"wayside:{SECOND}:stamp"
                             for e in saved["life_state"]["shared_experiences"]), 1)
        diary_pages = [p for pages in saved["life_state"]["diaries"].values() for p in pages
                       if p.get("id") == f"wayside:{SECOND}:stamp"]
        self.assertEqual(len(diary_pages), 2)
        self.assertEqual({p["owner"]["npc_name"] for p in diary_pages}, set(names))
        self.assertTrue(self.reopen()["waymarks"]["markets"][0]["stamped"])

        def offer(dest):
            return next(p for p in self.read(ATLAS)["locations"] if p["name"] == dest)

        self.trip("人间之里")
        market = offer(SHRINE)
        self.assertTrue(set(names) <= set(market["expected"]))
        self.assertEqual(market["fatigue"], 0)
        actual = self.trip(SHRINE)["travel"]
        self.assertEqual(market["market_lift"], actual["market_lift"])
        self.assertIn("赶集车", actual["travel_note"])
        self.assertEqual(actual["fatigue_delta"], 0)
        self.assertNotIn("market_lift", offer(FOREST))
        # Wait out the night with the original half-hour action, with no edited clocks.
        for _ in range(40):
            atlas = self.read(ATLAS)
            if atlas["day"] == plan["next"]["day"] and atlas["hour"] >= 7.5:
                break
            response = self.client.post("/api/ghost/locations/wait", headers=self.headers, json={
                "character_id": self.cid, "operation_id": "night-market-" + str(atlas["revision"]),
                "epoch": atlas["epoch"], "revision": atlas["revision"]})
            self.assertEqual(response.status_code, 200)
            self.assertGreater(response.json()["page"]["revision"], atlas["revision"])
        else:
            self.fail("The original clock did not reach the next market")
        morning = offer(FOREST)
        self.assertTrue(set(names) <= set(morning["expected"]))
        self.assertEqual(morning["market_lift"], actual["market_lift"])
        self.assertEqual(self.trip(FOREST)["travel"]["fatigue_delta"], 0)
        visitors = {p["name"] for p in self.people() if p.get("schedule_status") == AT_STALL}
        self.assertEqual(visitors, set(names))
        self.assertEqual(self.read()["markets"][0]["venue"], SHRINE)
        self.assertEqual(self.read()["markets"][0]["shift"]["scene"], FOREST)

    def test_no_stamp_or_fare_when_someone_cannot_attend(self):
        names = self.arrange()
        self.act(SECOND, "pair", partner=KEY)
        self.wait_for(SECOND, market=True)
        ready = self.load()
        for name in names:
            record = deepcopy(ready)
            record["relationship_boundaries"] = {name: {"cooldown_until_hour": 500}}
            storage.save_character(self.cid, record)
            original = self.load()
            self.assertFalse(self.read()["markets"][0]["ready"])
            self.send(self.command(SECOND, "stamp"), 400)
            self.assertEqual(original, self.load())
        storage.save_character(self.cid, ready)
        self.act(SECOND, "stamp")
        self.trip("雾之湖")
        saved = self.load()
        saved["relationship_boundaries"] = {names[0]: {"cooldown_until_hour": 500}}
        storage.save_character(self.cid, saved)
        self.assertNotIn("market_lift", self.trip(SHRINE)["travel"])
