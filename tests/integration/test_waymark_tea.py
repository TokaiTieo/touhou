"""The daily pot, place and visible costs all belong to the same saved trip."""

from copy import deepcopy

from backend import world_manager as storage
from backend.services.character_fields_service import energy_from_fatigue
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger, tea
from tests.integration.test_waymark_visits import FOREST, KEY, VisitingCase


class TeaCase(VisitingCase):
    def fatigue(self, value=100, pollution=0):
        character = self.load()
        character["player_state"].update(疲劳=value, 异变污染=pollution)
        storage.save_character(self.cid, character)


class DailyTeaTests(TeaCase):
    def test_twenty_scenes_can_offer_their_own_brew_without_minting_a_road(self):
        sites = {m.scene for m in ledger.KNOWN.values()}
        self.assertEqual(sites, set(tea.KETTLES))
        self.assertEqual(len({v[0] for v in tea.KETTLES.values()}), 20)
        self.assertFalse(self.read()["tea"])
        self.trip(FOREST)
        self.fatigue()
        before = self.load()
        page = self.read()
        self.assertEqual(page["tea"]["cups"], [{"id": KEY, "name": "松子焙茶", "fatigue": 12, "pollution": 0}])
        self.assertEqual(before, self.load())
        body = self.command(KEY, "tea")
        out = self.send(body)
        self.assertIn("松鳞", out["receipt"]["entry"]["content"])
        self.assertIn("疲劳 -12", out["receipt"]["note"])
        self.assertIn(FOREST, out["page"]["tea"]["blocked"])
        self.assertEqual(self.row(out["page"], KEY)["step"], "choose")
        after = self.load()
        self.assertNotIn("waybook", after["world_state"])
        self.assertEqual(after["player_state"]["疲劳"], 88)
        self.assertEqual(after["time"]["energy_state"], energy_from_fatigue(88))
        self.assertEqual(absolute_hour(after), absolute_hour(before) + 0.5)
        self.assertEqual(len(after["conversation_history"]), len(before["conversation_history"]) + 1)
        self.assertEqual(self.send(body)["receipt"], out["receipt"])
        self.send(self.command(KEY, "tea"), 400)
        self.assertEqual(after, self.load())
        self.trip("博丽神社")
        self.assertIn(FOREST, self.read()["tea"]["blocked"])
        self.send(self.command("step.1", "tea"), 400)
        self.reopen()
        self.assertIn(FOREST, self.read()["tea"]["blocked"])

    def test_midnight_uses_start_day_partial_amount_and_zero_is_free_to_decline(self):
        self.trip(FOREST)
        self.clock(1, 23.75)
        self.fatigue(2.5, pollution=4)
        menu = self.read()["tea"]
        self.assertEqual((menu["day"], menu["hour"]), (2, 0.25))
        self.assertEqual(menu["cups"][0]["fatigue"], 2.5)
        out = self.send(self.command(KEY, "tea"))
        self.assertIn("疲劳 -2.5", out["receipt"]["note"])
        self.assertEqual(out["page"]["hour"], 0.25)
        self.assertFalse(out["page"]["tea"]["blocked"])
        self.assertEqual(self.load()["player_state"]["异变污染"], 4)
        before = self.load()
        self.send(self.command(KEY, "tea"), 400)
        self.assertEqual(before, self.load())
        self.fatigue(11)
        self.act(KEY, "tea")
        self.assertEqual(self.load()["player_state"]["疲劳"], 0)
        self.assertTrue(self.read()["tea"]["blocked"])

    def test_no_remote_or_malformed_pours_duels_and_prior_engagements(self):
        self.trip(FOREST)
        self.fatigue(12)
        late = self.command(KEY, "tea")
        self.trip("博丽神社")
        self.send(late, 409)
        self.send(self.command(KEY, "tea"), 400)
        self.trip(FOREST)
        original = self.load()
        self.send(self.command(KEY, "tea", pick=0), 400)
        self.send(self.command(KEY, "tea", fatigue=100), 422)
        for bad in [None, [], {"at": False, "scene": FOREST}, {"at": 96, "scene": FOREST}]:
            broken = deepcopy(original)
            broken["world_state"]["way_tea"] = bad
            storage.save_character(self.cid, broken)
            self.assertIn("茶账", self.read()["tea"]["blocked"])
            before = self.load()
            self.send(self.command(KEY, "tea"), 400)
            self.assertEqual(before, self.load())
        duel = deepcopy(original)
        duel["active_duel"] = {"status": "active"}
        storage.save_character(self.cid, duel)
        self.send(self.command(KEY, "tea"), 400)
        original["life_state"]["appointments"] = [
            {"id": "today", "status": "scheduled", "npc_name": "橙", "scene": FOREST,
             "hour": absolute_hour(original) + 0.5}]
        storage.save_character(self.cid, original)
        out = self.send(self.command(KEY, "tea"))
        self.assertIn("如约见到橙", out["receipt"]["note"])
