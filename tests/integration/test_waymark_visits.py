"""A shift is a real schedule, never a second copy of a person."""

from copy import deepcopy

from backend import world_manager as storage
from backend.services.npc_schedule_service import WAYMARK_VISIT, scheduled_location
from tests.integration.test_waymark_travel import Crossroads
from tests.integration.traveller import ATLAS

KEY = "moss.0"
FOREST = "魔法之森"


class VisitingCase(Crossroads):
    def prepare(self, mode="wind"):
        if self.read()["current"] != "博丽神社":
            self.trip("博丽神社")
        self.trip(FOREST)
        row = self.lay(KEY, mode, pick=1)
        if self.read()["current"] != FOREST:
            self.trip(FOREST)
        self.cross(KEY, row["route"]["destination"])
        return self.row(self.read(), KEY)

    def clock(self, day, hour):
        character = self.load()
        character["time"].update(current_day=day, current_hour=hour)
        storage.save_character(self.cid, character)

    def people(self, scene=FOREST):
        return self.read("/api/ghost/npcs/by_scene/" + scene)["npcs"]


class ShiftTests(VisitingCase):
    def test_reunion_at_real_shift_start_forecast_both_clocks_and_late_retries(self):
        for i, mode in enumerate(("wind", "shade")):
            with self.subTest(mode=mode):
                if i:
                    self.cid = self.create()
                row = self.prepare(mode)
                guest = row["route"]["guest"]
                self.assertEqual(guest, "橙")
                self.assertFalse(row["shift"]["active"])
                self.assertNotIn("reunion", row)
                self.assertEqual(self.read()["day"] + 1, row["shift"]["day"])
                self.send(self.command(KEY, "visit"), 400)
                day = row["shift"]["day"]
                start, end = (8 + i * 8, 12 + i * 8)
                self.clock(day, start - row["link"]["minutes"] / 60)
                travel, _ = self.preview(KEY, FOREST)
                self.assertIn(guest, travel["shortcut"]["expected"])
                self.assertFalse(self.row(self.read(), KEY)["present"])
                self.cross(KEY, FOREST)
                record = self.row(self.read(), KEY)
                self.assertTrue(record["present"])
                self.assertEqual(record["shift"]["end"], end)
                npc = next(p for p in self.people() if p["name"] == guest)
                self.assertEqual(npc["schedule_status"], WAYMARK_VISIT)
                places = self.read(ATLAS)["locations"]
                self.assertIn(guest, next(p for p in places if p["name"] == FOREST)["expected"])
                self.assertFalse(any(p["name"] != FOREST and guest in p["expected"] for p in places))
                body = self.command(KEY, "visit")
                result = self.send(body)
                entry = self.row(result["page"], KEY)
                self.assertIn(entry["reunion"], result["receipt"]["entry"]["content"])
                self.assertTrue(entry["reunion"])
                self.assertEqual(entry["step"], "kept")
                self.assertEqual(self.reopen()["waymarks"]["visited"], 1)
                self.assertEqual(self.reopen()["waymarks"]["returning"], [])
                self.assertEqual(result, self.send(body))
                self.send(self.command(KEY, "visit"), 400)
                memory = self.load()["npc_memories"][guest]
                self.assertEqual(sum(n.get("source_event_id") == f"offline:wayside:{KEY}:visit" for n in memory), 1)
                self.clock(day, end)
                self.assertFalse(self.row(self.read(), KEY)["shift"]["active"])
                self.clock(day + 4, start)
                self.assertIn(guest, [n["name"] for n in self.people() if n.get("schedule_status") == WAYMARK_VISIT])
                self.send(self.command(KEY, "visit"), 400)

    def test_appointments_and_privacy_win_even_at_same_site(self):
        page = self.prepare()
        self.trip(FOREST)
        day = page["shift"]["day"]
        self.clock(day, 10)
        now = (day - 1) * 24 + 10
        record = self.load()
        guest = page["route"]["guest"]
        for destination in (FOREST, "红魔馆", None):
            fixture = deepcopy(record)
            if destination:
                fixture["life_state"]["appointments"] = [
                    {"id": "old", "status": "scheduled", "npc_name": guest, "scene": destination, "hour": now}]
            else:
                fixture["relationship_boundaries"] = {guest: {"cooldown_until_hour": now}}
            storage.save_character(self.cid, fixture)
            before = self.load()
            actual, note = scheduled_location(guest, 10, FOREST, before)
            if destination:
                self.assertEqual(actual, destination)
            self.assertNotEqual(note, WAYMARK_VISIT)
            view = self.row(self.read(), KEY)
            self.assertTrue(view["unavailable"])
            self.assertFalse(view["present"])
            self.send(self.command(KEY, "visit"), 400)
            self.assertEqual(before, self.load())
        self.clock(day, 10.25)
        self.assertTrue(self.row(self.read(), KEY)["present"])
