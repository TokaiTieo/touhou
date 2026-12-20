import copy
import json
import unittest
from pathlib import Path

from backend.services.lantern import correspondence, story
from backend.services.lantern.letters import LETTERS
from tests.unit.test_lantern_crossing import solutions
from tests.unit.test_lantern_story import play


def finish(guide="paper", clues=("ledger", "bell"), state=None, vow="voice", ending="name"):
    state = state or story.initial()
    return list(play(state, guide, clues, clues[0], vow, "letter", ending))[-1][2]


def all_letters():
    state, _ = story.advance(finish(), "again")
    return finish("spark", ("ticket", "doll"), state, "lamp", "relay")


class LetterTests(unittest.TestCase):
    def test_mail_contains_the_lead_and_the_unfollowed_trace(self):
        for clues in [("ledger", "bell"), ("bell", "ledger"), ("ticket", "ledger")]:
            state = finish(clues=clues)
            self.assertEqual(list(state["post"]), ["paper", *clues])
            self.assertEqual([entry["role"] for entry in state["post"].values()], ["guide", "lead", "other"])
            self.assertNotIn(clues[1], state["witnesses"])
        first = finish()
        next_run, _ = story.advance(first, "again")
        changed = finish(clues=("ticket", "ledger"), state=next_run, ending="home", vow="lamp")
        self.assertEqual(changed["post"]["ledger"], first["post"]["ledger"])
        self.assertEqual(changed["post"]["ticket"]["ending"], "home")
        self.assertEqual(changed["post"]["ticket"]["run"], 2)

    def test_actual_locations_cast_and_branching_consequences(self):
        root = Path(__file__).parents[2] / "worlds" / "world_touhou"
        npcs = json.loads((root / "npcs/npc_index.json").read_text(encoding="utf-8-sig"))["npcs"]
        scenes = json.loads((root / "locations/location_base.json").read_text(encoding="utf-8-sig"))["locations"]
        names = {npc["name"] for npc in npcs}
        locations = {item["name"] for item in scenes}
        state = all_letters()
        self.assertEqual(set(state["post"]), set(LETTERS))
        memories = set()
        for key, letter in LETTERS.items():
            self.assertIn(letter.sender, names)
            self.assertIn(letter.scene, locations)
            self.assertNotEqual(letter.left.name, letter.right.name)
            self.assertNotEqual(letter.left.scene, letter.right.scene)
            for side in correspondence.SIDES:
                outcome = getattr(letter, side)
                self.assertIn(outcome.name, names)
                self.assertIn(outcome.scene, locations)
                received, _ = story.advance(state, "letter." + key)
                self.assertEqual(story.stage(received), "letter")
                self.assertEqual(story.destination(received), letter.scene)
                done, grant = story.advance(received, side)
                self.assertEqual(story.stage(done), "reply")
                self.assertEqual(story.destination(done), outcome.scene)
                self.assertEqual(grant["bond"], outcome.name)
                self.assertEqual(grant["amount"], 2)
                self.assertEqual(grant["currency"], 0)
                memories.add(grant["detail"])
                state, fold = story.advance(done, "fold")
                self.assertTrue(fold["stationary"])
                self.assertEqual(story.stage(state), "afterword")
                received, _ = story.advance(state, "letter." + key)
                done, repeat = story.advance(received, side)
                self.assertFalse(repeat["bond"])
                self.assertEqual(state["post"], done["post"])
        self.assertEqual(len(memories), 12)

    def test_every_postmark_can_be_earned_without_beating_an_impossible_time(self):
        state = all_letters()
        for key, letter in LETTERS.items():
            received, _ = story.advance(state, "letter." + key)
            meeting, _ = story.advance(received, "left")
            mail = meeting["post"][key]
            with self.subTest(letter=key):
                for guide in ("paper", "spark"):
                    for vow in ("voice", "lamp"):
                        chart = correspondence.board(key, {**mail, "guide": guide, "vow": vow})
                        routes = list(solutions(chart))
                        self.assertEqual(min(len(path) for path, _ in routes) - 1, letter.express)
                        self.assertTrue(any(r.letter for _, r in routes))
                routes = list(solutions(correspondence.board(key, mail)))
                fastest = min((p for p, _ in routes), key=len)
                letter_path = min((p for p, r in routes if r.letter), key=len)
                best = min((p for p, r in routes if not r.letter), key=len)
                self.assertEqual(len(best), len(fastest))
                scored, effect = story.advance(meeting, "night." + key, best)
                self.assertTrue(effect["stationary"])
                self.assertEqual(correspondence.grade(key, scored["post"][key])["stars"], 2)
                scored, _ = story.advance(scored, "night." + key, letter_path)
                self.assertEqual(correspondence.grade(key, scored["post"][key])["stars"], 3)
                self.assertEqual(scored["post"][key]["best"], best)
                with self.assertRaises(ValueError):
                    story.advance(scored, "night." + key, letter_path)
                self.assertEqual(story.stage(scored), "reply")

    def test_missing_tampered_and_unseen_mail_never_gives_progress(self):
        state = finish()
        before = copy.deepcopy(state)
        for choice in ("letter.doll", "left", "fold", "night.ledger", "night.unknown"):
            with self.assertRaises(ValueError):
                story.advance(state, choice)
        self.assertEqual(state, before)
        for malformed in [{"post": []}, {"letter": "doll"}, {"reply": "left"}, {"post": {"paper": None}},
                          {"post": {"unknown": {}}}, {"letter": []}, {"reply": []}]:
            with self.assertRaises(ValueError):
                story.validate({**state, **malformed})
        for changes in ({"role": "guide"}, {"guide": "spark"}, {"seen": ["right", "right"]}, {"vow": []},
                        {"seen": [False]}, {"run": -1}, {"best": [1]}, {"pickup": [1]}, {"best": "path"}):
            changed = copy.deepcopy(state)
            changed["post"]["ledger"].update(changes)
            with self.assertRaises(ValueError):
                story.validate(changed)

    def test_detour_is_reversible_at_every_chapter(self):
        start, _ = story.advance(finish(), "again")
        route = list(play(start, "spark", ("ticket", "doll"), "doll", "lamp", "letter", "relay"))
        for node, state, _, _ in route:
            with self.subTest(node=node):
                original = copy.deepcopy(state)
                visit, _ = story.advance(state, "letter.ledger")
                self.assertEqual(story.stage(visit), "letter")
                self.assertEqual(story.destination(visit), "人间之里")
                back, _ = story.advance(visit, "fold")
                self.assertEqual(story.choices(back), story.choices(state))
                self.assertEqual(story.destination(back), story.destination(state))
                self.assertEqual(state, original)
