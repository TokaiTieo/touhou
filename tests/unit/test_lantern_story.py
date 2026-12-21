import copy
import json
import unittest
from functools import lru_cache
from itertools import permutations, product
from pathlib import Path

from backend.services.lantern import story, tale
from tests.unit.test_lantern_crossing import solutions


@lru_cache
def sample_path(guide, witness, run, letter):
    board = story.chart({"guide": guide, "witness": witness, "run": run})
    return next(path for path, result in solutions(board) if result.letter == letter)


def play(state, guide, clues, witness, vow, passage, ending):
    steps = [guide, *clues, witness, vow, "guided" if passage == "guided" else "cross", ending, "visit"]
    for choice in steps:
        path = sample_path(guide, witness, state["run"], passage == "letter") if choice == "cross" else []
        old = json.loads(json.dumps(state))
        node = story.stage(state)
        state, effect = story.advance(state, choice, path)
        yield node, old, state, effect


class TaleTests(unittest.TestCase):
    def test_all_routes_include_both_leads_and_have_distinct_futures(self):
        routes = set()
        for guide, traces in tale.TRACES.items():
            for clues in permutations(traces, 2):
                for witness, vow, passage in product(clues, tale.VOWS, ("guided", "lit", "letter")):
                    for ending in tale.ENDINGS:
                        if ending == "relay" and passage != "letter":
                            continue
                        original = story.initial()
                        scenes = []
                        for node, old, state, effect in play(original, guide, clues, witness, vow, passage, ending):
                            self.assertTrue(effect["title"])
                            self.assertTrue(effect["detail"])
                            self.assertEqual(state["revision"], old["revision"] + 1)
                            self.assertEqual(story.stage(old), node)
                            scenes.append(story.destination(state))
                            if node == "lead":
                                self.assertEqual(story.destination(state), tale.WITNESSES[witness].scene)
                                self.assertEqual(effect["bond"], tale.WITNESSES[witness].name)
                            if node == "crossing":
                                self.assertEqual(state["passage"], passage)
                                self.assertEqual("relay" in {c["id"] for c in story.choices(state)}, passage == "letter")
                            if node == "choice":
                                self.assertEqual(effect["currency"], 30)
                                self.assertEqual(effect["bond"], tale.GUIDES[guide].name)
                        self.assertEqual(story.stage(state), "afterword")
                        self.assertEqual(scenes[-1], tale.ENDINGS[ending].scene)
                        self.assertEqual(state["keepsakes"], [ending])
                        self.assertEqual(original, story.initial())
                        routes.add((guide, clues, witness, vow, passage, ending))
        self.assertEqual(len(routes), 336)

    def test_mementos_survive_replays_without_farming(self):
        state = story.initial()
        grants = []
        for i, ending in enumerate(("home", "home", "name", "relay", "relay")):
            if i:
                state, _ = story.advance(state, "again")
            clues = ("ledger", "ticket")
            for _, _, next_state, effect in play(state, "paper", clues, "ledger", "lamp", "letter", ending):
                state = next_state
                grants.append(effect)
        self.assertEqual(state["run"], 5)
        self.assertEqual(state["discoveries"], ["paper.ledger", "paper.ticket"])
        self.assertEqual(state["keepsakes"], ["home", "name", "relay"])
        self.assertEqual(sum(grant["currency"] for grant in grants), 90)
        self.assertEqual(sum(grant["amount"] for grant in grants), 6)
        self.assertEqual(sum(bool(grant["keepsake"]) for grant in grants), 3)

    def test_tampered_or_out_of_order_choices_do_not_mutate(self):
        state, _ = story.advance(story.initial(), "paper")
        state, _ = story.advance(state, "ticket")
        for invalid in ("ticket", "doll", "voice", "visit", "relay", "again", "cross"):
            before = copy.deepcopy(state)
            with self.assertRaises(ValueError):
                story.advance(state, invalid)
            self.assertEqual(state, before)
        with self.assertRaises(ValueError):
            story.advance(state, "ledger", [0, 1])
        for tamper in ({"guide": []}, {"revision": -1}, {"version": 999}, {"witness": "ticket"},
                       {"clues": ["ticket", "ticket"]}, {"passage": "letter"}, {"ending": "home"}, {"endings": ["xx"]}):
            with self.subTest(tamper=tamper), self.assertRaises(ValueError):
                story.validate({**state, **tamper})

    def test_content_points_to_real_people_and_places(self):
        root = Path(__file__).parents[2] / "worlds" / "world_touhou"
        people = json.loads((root / "npcs/npc_index.json").read_text(encoding="utf-8-sig"))["npcs"]
        scenes = json.loads((root / "locations/location_base.json").read_text(encoding="utf-8-sig"))["locations"]
        names = {p["name"] for p in people}
        locations = {item["name"] for item in scenes}
        for person in (*tale.GUIDES.values(), *tale.WITNESSES.values()):
            self.assertIn(person.name, names)
            self.assertIn(person.scene, locations)
        for ending in tale.ENDINGS.values():
            self.assertIn(ending.scene, locations)
        for keys in tale.TRACES.values():
            self.assertEqual(len(keys), 3)
            for key, clue in keys.items():
                self.assertIn(key, tale.ECHOES)
                self.assertIn(key, tale.WITNESSES)
                self.assertTrue(10 <= clue.x <= 90 and 10 <= clue.y <= 90)
        self.assertEqual(set(tale.RESPONSES), set(product(tale.GUIDES, tale.ENDINGS)))
