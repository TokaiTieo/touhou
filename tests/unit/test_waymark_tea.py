"""Run every landscape, route, road speed and direction through the tea register."""

import unittest
from copy import deepcopy

from backend.services.waymarks import ledger, tables, travel
from backend.services.waymarks.afterwords import LETTERS
from backend.services.waymarks.context import local_facts
from backend.services.waymarks.folding import MODES
from backend.services.waymarks.tea import KETTLES


def ready(ref, pick, mode, side):
    mark = ledger.KNOWN[ref]
    road = ledger.route(mark, pick)
    at = 24 + MODES[mode]["start"]
    rec = {"at": 1, "pick": pick, "met": {"at": 2, "scene": road.destination}, "link": {"at": 2, "mode": mode},
           "first": {"at": 3, "scene": road.destination}, "visit": at,
           "table": {"at": at, "scene": mark.scene, "side": side}}
    return {"world_state": {"waybook": {ref: rec}}, "status": {"current_scene": mark.scene},
            "time": {"current_day": 2, "current_hour": at % 24 + 0.5}}


class EveryOffer(unittest.TestCase):
    def test_all_344_paths_and_126_afterwords(self):
        lines = set()
        cases = 0
        for ref, mark in ledger.KNOWN.items():
            for pick in (0, 1):
                road = ledger.route(mark, pick)
                note = LETTERS[road.guest]
                self.assertIn(road.destination, KETTLES)
                for mode in MODES:
                    for side in (0, 1):
                        character = ready(ref, pick, mode, side)
                        rec = ledger.read(character)[ref]
                        shown = tables.page(ref, rec)
                        seat = shown["scene"]
                        self.assertEqual(seat, road.destination if side else mark.scene)
                        self.assertNotIn("outcome", shown)
                        self.assertNotIn(note.home, str(shown))
                        self.assertNotIn(note.away, str(shown))
                        card = travel.find(character, ref, shown["from"], seat)
                        self.assertFalse(card["table"]["opened"])
                        self.assertIsNone(tables.deliver(character, ref, shown["from"]))
                        character["time"]["current_hour"] += MODES[mode]["minutes"] / 60
                        character["status"]["current_scene"] = seat
                        opened = tables.deliver(character, ref, seat)
                        self.assertTrue(opened["opened"])
                        self.assertIsNone(tables.deliver(character, ref, seat))
                        self.assertEqual(opened["outcome"], note.away if side else note.home)
                        self.assertNotIn(note.home if side else note.away, str(opened))
                        self.assertIn(road.guest, local_facts(character))
                        self.assertIn("茶席已经开张", local_facts(character))
                        lines.add(opened["outcome"])
                        cases += 1
        self.assertEqual(cases, 344)
        self.assertEqual(len(lines), 126)
        self.assertEqual(len({v.offer for v in LETTERS.values()}), len(LETTERS))
        self.assertEqual(set(LETTERS), {ledger.route(m, p).guest for m in ledger.KNOWN.values() for p in (0, 1)})

    def test_invalid_fields_timelines_duplicate_days_and_impossible_venues_are_preserved(self):
        key = "moss.0"
        for change in ({"at": True}, {"at": 31}, {"at": 33}, {"side": 2}, {"side": True}, {"scene": "白玉楼"},
                       {"opened": 32.5}, {"opened": 33}, {"opened": []}, {"price": 3}, "duplicate", "missing"):
            character = ready(key, 0, "wind", 0)
            book = character["world_state"]["waybook"]
            if change == "missing":
                del book[key]["visit"]
            elif change == "duplicate":
                book.update(ready("step.0", 1, "wind", 1)["world_state"]["waybook"])
            else:
                book[key]["table"].update(change)
            before = deepcopy(character)
            with self.assertRaises(ValueError, msg=change):
                ledger.read(character)
            self.assertEqual(travel.routes(character), [])
            self.assertEqual(character, before)
