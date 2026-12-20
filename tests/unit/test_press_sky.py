"""Content and playability gates for every mirrored and rotated exposure."""

from collections import defaultdict
from itertools import product
from unittest import TestCase

from backend.services.press import sky
from backend.services.press.editions import ISSUES


def variants():
    for key in ISSUES:
        for route, decision in product(range(2), repeat=2):
            yield dict(key=key, route=route, decision=decision)


def routes(rows):
    # Keep one representative for every reachable (beat, lane, capture
    # sequence), independent from the game's replay implementation.
    states = {(3, ""): ""}
    for row in rows:
        reach = defaultdict(list)
        for (lane, light), path in states.items():
            for end in (lane - 1, lane, lane + 1):
                if 0 <= end < 7 and row[end] != "x":
                    mark = row[end] if row[end] != "." else ""
                    reach[lane, light].append(((end, light + mark), path + str(end)))
        if states.keys() != reach.keys():
            raise AssertionError("a reachable lane has no safe next move")
        states = {k: path for options in reach.values() for k, path in options}
    return {light: path for (_, light), path in states.items()}


class SkyTests(TestCase):
    def test_all_three_exposures_are_a_choice_in_every_variant(self):
        self.assertEqual(sky.SCORES.keys(), ISSUES.keys())
        names = set()
        scores = set()
        for plate in variants():
            with self.subTest(**plate):
                title, rows = sky.chart(**plate)
                names.add(title)
                scores.add(rows)
                self.assertIn(len(rows), (12, 15, 18))
                for pos, row in enumerate(rows, 1):
                    self.assertEqual(len(row), 7)
                    self.assertLessEqual(set(row), set(".xsm"))
                    catches = int(pos % (len(rows) // 3) == 0)
                    self.assertEqual(row.count("s"), catches)
                    self.assertEqual(row.count("m"), catches)
                options = routes(rows)
                for signs in product("sm", repeat=3):
                    wanted = "".join(signs)
                    style = "sun" if wanted.count("s") >= 2 else "moon"
                    self.assertEqual(sky.develop(plate, options[wanted]), (style, wanted))
                for caught, path in options.items():
                    if any(caught.count(t) >= 2 for t in "sm"):
                        self.assertEqual(sky.develop(plate, path)[1], caught)
                    else:
                        with self.assertRaises(ValueError):
                            sky.develop(plate, path)
        self.assertEqual(len(names), 12)
        self.assertEqual(len(scores), 48)

    def test_no_client_claims_teleports_or_malformed_replays(self):
        plate = next(variants())
        _, rows = sky.chart(**plate)
        paths = routes(rows)
        self.assertEqual(sky.walk(rows, ""), "")
        for bad in [None, False, 1, {}, [], "3", "0", "7", "3 " * 8, "３" * 12, "32", "23x", paths["sss"] + "4"]:
            with self.subTest(path=bad), self.assertRaises(ValueError):
                sky.develop(plate, bad)
        with self.assertRaisesRegex(ValueError, "红色"):
            sky.walk(rows, "21")
        sample = {"scene": "雾之湖", "path": paths["mms"]}
        self.assertTrue(sky.valid_photos({**plate, "photos": {"moon": sample}}))
        for photos in [None, [], {"m": sample}, {"sun": sample}, {"sun": {}}, {"sun": []},
                       {"moon": {**sample, "scene": ""}}, {"moon": {**sample, "path": "21"}}]:
            self.assertFalse(sky.valid_photos({**plate, "photos": photos}))


class AfterglowTests(TestCase):
    def test_two_sources_and_two_distinct_memories_for_every_actor(self):
        from backend.services.press import afterglow

        self.assertEqual(set(afterglow.LETTERS), {lead.witness for issue in ISSUES.values() for lead in issue.leads})
        self.assertEqual(len(afterglow.LETTERS), 24)
        lines = [line for letter in afterglow.LETTERS.values() for line in letter]
        self.assertEqual(len(set(lines)), 24 * 5)
        for plate in variants():
            issue = ISSUES[plate["key"]]
            person = afterglow.responder(plate)
            self.assertEqual(person == issue.leads[plate["route"]].witness, bool(plate["decision"]))
            self.assertEqual(afterglow.invitation(plate)["count"], 0)
            self.assertEqual(afterglow.invitation(plate)["actor"], person)

    def test_reprint_keeps_the_photograph_and_does_not_leak_it_in_the_hud(self):
        from backend.services.press import presentation, rules

        for plate in variants():
            key, route, pick = plate.values()
            _, rows = sky.chart(**plate)
            path = routes(rows)["ssm"]
            journal = rules.initial()
            journal["archive"].append({
                **plate, "cycle": 1, "interview": "雾之湖",
                "photos": {"sun": {"scene": "永远亭", "path": path}},
            })
            journal["active"] = {"key": key, "cycle": 2, "route": route, "interview": "博丽神社",
                                 "inspected": True, "proved": True}
            state, _ = rules.advance(journal, key=key, cycle=2, command="issue", here="红魔馆", present=set(), pick=pick)
            self.assertEqual(len(state["archive"]), 1)
            kept = state["archive"][0]
            self.assertEqual((kept["interview"], kept["cycle"]), ("博丽神社", 2))
            self.assertEqual(kept["photos"], journal["archive"][0]["photos"])
            char = {"life_state": {"press": state}}
            self.assertEqual(presentation.photo_calls(char), [])
            self.assertNotIn(path, str(presentation.view(char)))
            kept["photos"]["sun"]["path"] = "3"
            self.assertEqual(journal["archive"][0]["photos"]["sun"]["path"], path)
            with self.assertRaisesRegex(ValueError, "缺页"):
                rules.read(char)
            self.assertEqual(presentation.photo_calls(char), [])
