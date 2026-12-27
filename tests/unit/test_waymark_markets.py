"""All eligible pairs use the two original timetables, even on a long-running save."""

from copy import deepcopy
from itertools import combinations
import unittest

from backend.services.waymarks import ledger, visits, market
from backend.services.waymarks.streets import DUETS, IMPRESSIONS
from backend.services.waymarks.wares import GOODS


def ready(mark, choice, mode):
    return {"pick": choice, "at": 1, "met": {"at": 2, "scene": "博丽神社"},
            "link": {"at": 3, "mode": mode}, "first": {"at": 4, "scene": mark.scene},
            "visit": 32 if mode == "wind" else 40}


def combined(a, b):
    book = {a: ready(ledger.KNOWN[a], 0, "wind"), b: ready(ledger.KNOWN[b], 0, "shade")}
    book[a]["stall"] = {"partner": b, "at": 41}
    return {"world_state": {"waybook": book}}


class MarketRules(unittest.TestCase):
    def test_two_books_alternate_for_every_possible_pair_of_guests(self):
        cast = {}
        for mark in ledger.KNOWN.values():
            for pick in (0, 1):
                cast.setdefault(ledger.route(mark, pick).guest, (mark, pick))
        self.assertEqual(set(cast), set(GOODS))
        self.assertEqual(len({w.token for w in GOODS.values()}), 63)
        self.assertEqual(len({w.line for w in GOODS.values()}), 63)
        self.assertEqual(set(IMPRESSIONS), {m.scene for m in ledger.KNOWN.values()})
        self.assertEqual(len({frozenset(k) for k in DUETS}), len(DUETS))
        for (a, b), lines in DUETS.items():
            self.assertNotEqual(cast[a][0].scene, cast[b][0].scene)
            self.assertEqual(market.dialogue([b, a]), ([a, b], list(lines)))
        count = 0
        for x, y in combinations(cast, 2):
            a, i = cast[x]
            b, j = cast[y]
            if a.scene == b.scene:
                continue
            character = combined(a.id, b.id)
            book = character["world_state"]["waybook"]
            book[a.id]["pick"] = i
            book[b.id]["pick"] = j
            shifts = visits.duties(character)

            def posts(now, current=character, duties=shifts, names=(x, y)):
                return [visits.post(current, name, now, duties) for name in names]

            self.assertEqual(posts(41), [("", False), (b.scene, False)])
            self.assertEqual(posts(56), [(a.scene, True)] * 2)
            self.assertEqual(posts(60), [("", False)] * 2)
            self.assertEqual(posts(80), [("", False)] * 2)
            self.assertEqual(posts(88), [(b.scene, True)] * 2)
            self.assertEqual(posts(92), [("", False)] * 2)
            self.assertEqual(posts(56 + 24 * 366), [(a.scene, True)] * 2)
            speakers, lines = market.dialogue([x, y])
            self.assertEqual(set(speakers), {x, y})
            self.assertEqual(len(set(lines)), 2)
            count += 1
        self.assertEqual(count, 1884)

    def test_torn_books_do_not_relocate_people(self):
        a, b = "moss.0", "step.0"
        initial = combined(a, b)
        for changes in (False, {}, {"partner": None}, {"partner": a}, {"partner": "moss.1"},
                        {"at": 30}, {"stamp": True}, {"stamp": 41}, {"stamp": 60},
                        {"stamp": 80}, {"stamp": 92}, {"extra": 89}):
            c = deepcopy(initial)
            book = c["world_state"]["waybook"]
            stall = book[a]["stall"]
            book[a]["stall"] = {**stall, **changes} if changes else changes
            self.assertFalse(visits.duties(c))
        book = initial["world_state"]["waybook"]
        book[a]["stall"]["stamp"] = 88.5
        self.assertEqual(len(visits.duties(initial)), 2)
        book[b]["stall"] = {"partner": a, "at": 42}
        self.assertFalse(visits.duties(initial))
