"""The daily pot, place and visible costs all belong to the same saved trip."""

from copy import deepcopy

from backend import world_manager as storage
from backend.services.character_fields_service import energy_from_fatigue
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger, tea
from backend.services.waymarks.afterwords import LETTERS
from tests.integration.test_waymark_market import FairCase, SECOND, SHRINE
from tests.integration.test_waymark_visits import FOREST, KEY


class TeaCase(FairCase):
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


class TableTests(TeaCase):
    def back(self):
        self.prepare()
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        self.send(self.command(KEY, "share", pick=1), 400)
        self.act(KEY, "visit")
        self.fatigue(45)
        return self.read()

    def test_each_side_only_after_the_correct_directed_delivery_with_real_travel(self):
        for side in (0, 1):
            with self.subTest(side=side):
                if side:
                    self.cid = self.create()
                start = self.back()
                friend = start["tea"]["friends"][0]
                self.assertEqual(friend["guest"], "橙")
                self.assertEqual(start["tea"]["together"], 6)
                seat = friend["options"][side]
                self.assertNotIn(LETTERS["橙"].offer, str(start))
                body = self.command(KEY, "share", pick=side)
                before = self.load()
                result = self.send(body)
                self.assertEqual(self.send(body), result)
                self.send({**body, "pick": 1 - side}, 409)
                order = self.row(result["page"], KEY)["table"]
                self.assertEqual(order["offer"], LETTERS["橙"].offer)
                self.assertEqual(order["at"], absolute_hour(before))
                self.assertNotIn("outcome", order)
                self.assertNotIn(LETTERS["橙"].away, str(result))
                self.assertNotIn(LETTERS["橙"].home, str(result))
                self.assertFalse(order["opened"])
                self.assertEqual(self.load()["player_state"]["疲劳"], 39)
                self.assertEqual(absolute_hour(self.load()), absolute_hour(before) + 0.5)
                memory = self.load()["npc_memories"]["橙"]
                self.assertEqual(sum(n.get("source_event_id") == f"offline:wayside:{KEY}:share" for n in memory), 1)
                self.assertTrue(self.read()["tea"]["blocked"])
                self.send(self.command(KEY, "tea"), 400)
                self.send(self.command(KEY, "share", pick=1 - side), 400)
                if side:
                    self.assertEqual(seat["scene"], "白玉楼")
                    self.assertNotIn("tea_opened", self.trip("白玉楼")["travel"])
                    self.assertFalse(self.read()["tea"])
                self.assertNotIn("tea_opened", self.cross(KEY, seat["from"]))
                self.assertFalse(self.reopen()["waymarks"]["tables"][0]["opened"])
                place, _ = self.preview(KEY, seat["scene"])
                self.assertEqual(place["shortcut"]["link"]["table"], {**seat, "opened": False})
                crossed = self.cross(KEY, seat["scene"])
                table = crossed["tea_opened"]
                self.assertEqual(table["outcome"], LETTERS["橙"].away if side else LETTERS["橙"].home)
                self.assertIn(table["outcome"], crossed["travel_note"])
                self.assertEqual(self.row(self.read(), KEY)["table"], table)
                self.assertTrue(self.reopen()["waymarks"]["tables"][0]["opened"])
                self.assertTrue(self.read()["tea"]["blocked"])
                self.clock(self.read()["day"] + 1, 8)
                self.fatigue(53, pollution=2)
                cup = self.read()["tea"]["cups"][0]
                self.assertEqual((cup["fatigue"], cup["pollution"]), (12, 2) if side else (20, 0))
                self.send(self.command(KEY, "share", pick=1 - side), 400)
                self.act(KEY, "tea")
                stats = self.load()["player_state"]
                self.assertEqual(stats["疲劳"], 41 if side else 33)
                self.assertEqual(stats["异变污染"], 0 if side else 2)
                self.cross(KEY, seat["from"])
                self.assertNotIn("tea_opened", self.cross(KEY, seat["scene"]))
                self.assertEqual(self.row(self.read(), KEY)["table"]["served"], table["served"])

    def test_reunion_holds_a_future_seat_appointments_boundaries_and_shifts_win(self):
        start = self.back()
        original = self.load()
        now = absolute_hour(original)
        self.send(self.command(KEY, "share"), 400)
        for dest in (FOREST, "红魔馆", ""):
            other = deepcopy(original)
            if dest:
                other["life_state"]["appointments"] = [
                    {"id": "old", "status": "scheduled", "npc_name": "橙", "scene": dest, "hour": now}]
            else:
                other["relationship_boundaries"] = {"橙": {"cooldown_until_hour": now}}
            storage.save_character(self.cid, other)
            self.assertFalse(self.read()["tea"]["friends"])
            self.send(self.command(KEY, "share", pick=1), 400)
        storage.save_character(self.cid, original)
        self.act(KEY, "tea")
        self.send(self.command(KEY, "share", pick=1), 400)
        later = self.row(self.read(), KEY)
        self.assertEqual(later["tea_shift"]["day"], start["day"] + 1)
        self.assertIn("until", later["wait"])
        self.clock(start["day"], 12)
        self.assertFalse(self.read()["tea"]["friends"])
        for _ in range(4):
            later = self.row(self.read(), KEY)
            if not later["wait"]:
                break
            self.act(KEY, "wait", until=later["wait"]["until"])
        self.fatigue(0)
        self.assertEqual(self.read()["tea"]["together"], 0)
        self.act(KEY, "share", pick=1)
        self.assertEqual(self.load()["player_state"]["疲劳"], 0)

    def test_alternating_market_requires_the_stamp_and_both_guests_even_for_one_box(self):
        self.arrange()
        self.act(SECOND, "pair", partner=KEY)
        self.wait_for(SECOND, market=True)
        self.assertFalse(self.read()["tea"]["friends"])
        self.send(self.command(KEY, "share", pick=0), 400)
        self.act(SECOND, "stamp")
        page = self.read()
        self.assertEqual({f["id"] for f in page["tea"]["friends"]}, {KEY, SECOND})
        original = self.load()
        other = deepcopy(original)
        other["relationship_boundaries"] = {"高丽野阿吽": {"cooldown_until_hour": absolute_hour(other)}}
        storage.save_character(self.cid, other)
        self.send(self.command(KEY, "share", pick=0), 400)
        storage.save_character(self.cid, original)
        record = self.act(KEY, "share", pick=1)
        self.assertEqual(record["table"]["met"], SHRINE)
        self.assertEqual((record["table"]["from"], record["table"]["scene"]), (FOREST, "白玉楼"))
        self.send(self.command(SECOND, "share", pick=1), 400)
        self.trip(FOREST)
        tomorrow = self.row(self.read(), SECOND)
        self.assertEqual(tomorrow["tea_shift"]["scene"], FOREST)
        self.act(SECOND, "wait", until=tomorrow["wait"]["until"])
        self.assertEqual(self.read()["tea"]["friends"][0]["id"], SECOND)
        self.act(SECOND, "share", pick=0)
        self.cross(KEY, "白玉楼")
        self.assertTrue(self.row(self.read(), KEY)["table"]["opened"])
        self.assertFalse(self.row(self.read(), SECOND)["table"]["opened"])

    def test_an_existing_table_stays_open_after_the_host_starts_a_market(self):
        self.arrange()
        self.act(SECOND, "share", pick=1)
        self.cross(SECOND, "红魔馆")
        self.cross(SECOND, SHRINE)
        self.act(SECOND, "pair", partner=KEY)
        self.wait_for(SECOND, market=True)
        self.act(SECOND, "stamp")
        self.assertEqual([f["id"] for f in self.read()["tea"]["friends"]], [KEY])
        self.cross(SECOND, "红魔馆")
        self.assertEqual(self.read()["tea"]["cups"][0]["guest"], "高丽野阿吽")
