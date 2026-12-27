"""The guest whose road did not open can give one direction a head start."""

from backend import world_manager as storage
from backend.services.waymarks.sketches import SKETCHES
from tests.integration.test_waymark_market import FairCase, FOREST, KEY
from tests.integration.traveller import ATLAS

STORE = "雾雨魔法店"
UNSIGNED = "矢田寺成美"


class RelayCase(FairCase):
    def begin(self):
        self.prepare()
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        self.assertNotIn("draft", self.row(self.read(), KEY))
        self.send(self.command(KEY, "relay", pick=0), 400)
        kept = self.act(KEY, "visit")
        self.assertEqual(kept["route"]["guest"], "橙")
        self.assertEqual(kept["draft"]["guest"], UNSIGNED)
        self.assertEqual(kept["draft"]["destination"], STORE)
        self.assertNotIn("arrival", kept["draft"])
        self.assertEqual(self.read()["summary"]["drafts"], [{"id": KEY, "guest": UNSIGNED}])
        self.find_guest(UNSIGNED)
        self.assertTrue(self.row(self.read(), KEY)["draft"]["present"])


class ReverseDraftTests(RelayCase):
    def test_in_person_arrow_is_permanent_and_emits_one_memory(self):
        self.begin()
        unanswered = self.read()
        question = SKETCHES[UNSIGNED].question
        self.assertIn(question, str(unanswered))
        ask = self.command(KEY, "relay", pick=0)
        self.send(self.command(KEY, "relay"), 400)
        self.send({**ask, "partner": KEY}, 400)
        first = self.send(ask)
        row = self.row(first["page"], KEY)
        arrow = row["draft"]["arrow"]
        self.assertEqual((arrow["start"], arrow["end"]), (FOREST, STORE))
        self.assertFalse(arrow["used"])
        self.assertFalse(first["page"]["summary"]["drafts"])
        self.assertIn(question, first["receipt"]["entry"]["content"])
        saved = self.load()
        self.assertEqual(first["receipt"], self.send(ask)["receipt"])
        self.send(self.command(KEY, "relay", pick=1), 400)
        self.assertTrue(saved == self.load())
        self.assertEqual([arrow], self.reopen()["waymarks"]["arrows"])
        memories = [m for m in saved["npc_memories"][UNSIGNED]
                    if m.get("source_event_id") == "offline:wayside:moss.0:relay"]
        self.assertEqual(len(memories), 1)
        self.assertIn(STORE, memories[0]["summary"])
        self.assertIn(FOREST, memories[0]["summary"])
        for story in SKETCHES[UNSIGNED][1:]:
            self.assertNotIn(story, str(first))
            self.assertNotIn(story, str(self.read(ATLAS)))

    def test_missing_or_unavailable_guest_never_speaks(self):
        self.begin()
        save = self.load()
        save["relationship_boundaries"] = {UNSIGNED: {"cooldown_until_hour": 500}}
        storage.save_character(self.cid, save)
        before = self.load()
        report = self.row(self.read(), KEY)["draft"]
        self.assertTrue(report["unavailable"])
        self.assertFalse(report["present"])
        self.assertNotIn("question", report)
        self.send(self.command(KEY, "relay", pick=1), 400)
        self.assertTrue(before == self.load())
        save.pop("relationship_boundaries")
        storage.save_character(self.cid, save)
        self.trip("月之都")
        report = self.row(self.read(), KEY)["draft"]
        self.assertFalse(report["present"])
        self.assertNotIn("question", report)
        self.send(self.command(KEY, "relay", pick=1), 400)

    def test_branch_from_the_same_meeting_changes_one_direction_only(self):
        from backend.services.world_economy_service import travel_hours
        from tests.integration.test_choice_points import ChoicePointTests

        self.begin()
        source = self.cid
        saves = ChoicePointTests()
        saves.client, saves.headers, saves.cid = self.client, self.headers, source
        anchor = saves.post("create", saves.point("另一张草图"))["snapshot"]["snapshot_id"]
        base = travel_hours(FOREST, STORE) * 60
        results = []
        for pick in (0, 1):
            if pick:
                self.cid = saves.post("restore", {"character_id": source, "snapshot_id": anchor, "branch": True,
                    "operation_id": "carry-stones-home", "branch_name": "回去的印子"})["character_id"]
                self.assertNotIn("arrow", self.row(self.read(), KEY)["draft"])
            self.act(KEY, "relay", pick=pick)
            if self.read()["current"] != FOREST:
                self.trip(FOREST)
            text = SKETCHES[UNSIGNED].inbound if pick else SKETCHES[UNSIGNED].outbound
            amounts = []
            for i, end in enumerate((STORE, FOREST, STORE, FOREST)):
                plan = self.read(ATLAS)
                forecast = next(p for p in plan["locations"] if p["name"] == end)
                intended = i % 2 == pick
                self.assertEqual(forecast["minutes"], base - 15 * intended)
                self.assertEqual(intended, "relay" in forecast)
                if intended:
                    self.assertEqual(forecast["relay"]["used"], i >= 2)
                if i <= pick:
                    self.assertNotIn(text, str(plan))
                    self.assertNotIn(text, str(self.read()))
                req = {"character_id": self.cid, "target_scene": end,
                       "plan": {k: plan[k] for k in ("revision", "epoch")},
                       "operation_id": f"run-paper-cart-{pick}-{i}"}
                trip = self.via(req)
                if intended:
                    self.assertEqual(trip["relay"], forecast["relay"])
                self.assertEqual(trip["time_cost"] * 60, forecast["minutes"])
                self.assertEqual((trip["fatigue_delta"], trip["pollution_delta"]),
                                 (forecast["fatigue"], forecast["pollution"]))
                self.assertEqual(text in trip["travel_note"], i == pick)
                self.assertEqual("顺风签" in trip["travel_note"], intended)
                if i == pick:
                    self.assertEqual(trip["relay_story"], text)
                    before = self.load()
                    self.assertEqual(self.via(req), trip)
                    self.assertTrue(before == self.load())
                arrived = self.read()
                self.assertEqual((arrived["day"], arrived["hour"]), (forecast["arrival_day"], forecast["arrival_hour"]))
                amounts.append(forecast["minutes"])
            self.assertTrue(self.reopen()["waymarks"]["arrows"][0]["used"])
            self.assertEqual(self.row(self.read(), KEY)["draft"]["arrival"], text)
            self.assertEqual(1, sum(text in e["content"] for e in self.load()["conversation_history"]))
            results.append(amounts)
            if pick == 0:
                original = self.load()
                changes = self.read("/api/ghost/waymarks/branches")["points"][0]["changes"]
                self.assertIn("顺风签", str(changes))
        self.assertEqual(results, [[base - 15, base] * 2, [base, base - 15] * 2])
        self.cid = source
        self.assertTrue(original == self.load())
