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
