import copy
import itertools
import unittest
from collections import defaultdict

from backend.services.npc_identity_service import npc_registry
from backend.services.soundwalk import game
from backend.services.soundwalk.score import FIELDS, RULES, VOICES
from backend.services.world_economy_service import REGION_GROUPS


class SoundwalkTests(unittest.TestCase):
    def test_twenty_sources_cover_the_same_places_and_ten_real_contacts(self):
        self.assertEqual(set(FIELDS), set(REGION_GROUPS))
        areas = defaultdict(set)
        for name, field in FIELDS.items():
            areas[field.district].add(REGION_GROUPS[name])
            self.assertTrue(set(field.notes) <= set("12345"))
        self.assertEqual(len(areas), 5)
        self.assertTrue(all(len(v) == 1 for v in areas.values()))
        self.assertEqual(len(VOICES), 10)
        self.assertEqual(len({v.name for v in VOICES.values()}), 10)
        self.assertEqual(len({v.destination for v in VOICES.values()}), 10)
        self.assertEqual(set(VOICES), set(game.DISTRICT))
        known = npc_registry()[1]
        for key, voice in VOICES.items():
            self.assertIn(voice.name, known)
            self.assertIn(voice.destination, FIELDS)
            self.assertNotEqual(FIELDS[voice.destination].district, game.DISTRICT[key])
            self.assertTrue(set(voice.cadence) <= set("12345"))

    def test_all_rules_have_exact_solutions(self):
        for source, correct in [
            ("博丽神社", "132"), ("雾之湖", "3521"), ("守矢神社", "2532"),
            ("太阳花田", "324"), ("月之都", "4153"),
        ]:
            self.assertEqual(game.answer(source), correct)
        for source, field in FIELDS.items():
            for voice in RULES[field.district].voices:
                state = game.initial()
                for wrong in ("", "6", game.answer(source) + "1"):
                    with self.assertRaises(ValueError):
                        game.advance(state, source, "listen", voice, wrong)
                self.assertEqual(state, game.initial())
                started, _ = game.advance(state, source, "listen", voice, game.answer(source))
                self.assertEqual(started["pending"]["voice"], voice)
                dropped, _ = game.advance(started, source, "release")
                self.assertEqual(dropped, state)
                with self.assertRaises(ValueError):
                    game.advance(started, source, "collect")

    def trip(self, s, source, variant):
        rule = RULES[FIELDS[source].district]
        key = rule.voices[variant]
        s, _ = game.advance(s, source, "listen", key, game.answer(source))
        next_stop = VOICES[key].destination
        s, event = game.advance(s, next_stop, "collect")
        self.assertEqual(s["takes"][key], source)
        self.assertEqual(event["partner"], "")
        self.assertEqual(event["detail"], VOICES[key].trace)
        return s, next_stop

    def test_every_origin_and_branch_sequence_is_a_complete_journey(self):
        kinds = set()
        for origin, choices in itertools.product(FIELDS, itertools.product((0, 1), repeat=5)):
            s, scene = game.initial(), origin
            for idx, alternate in enumerate(choices):
                s, scene = self.trip(s, scene, alternate)
                self.assertEqual(len(s["score"]), idx + 1)
                self.assertEqual(s["origin"], origin)
                if idx < 4:
                    self.assertFalse(game.premiere(s))
            kind = game.premiere(s)
            self.assertEqual(kind, "in" if sum(choices) >= 3 else "out")
            kinds.add(kind)
            s, event = game.advance(s, origin, "perform")
            self.assertIn(VOICES[s["score"][0]].refrain, event["detail"])
            self.assertEqual(s["shows"][kind], s["score"])
            with self.assertRaises(ValueError):
                game.advance(s, origin, "perform")
        self.assertEqual(kinds, {"out", "in"})

    def test_remix_preserves_old_performances_and_the_encore_is_unique(self):
        s, here = game.initial(), "博丽神社"
        for variant in (0, 1):
            for _ in range(5):
                s, here = self.trip(s, here, variant)
            s, _ = game.advance(s, s["origin"], "perform")
        self.assertEqual(len(s["takes"]), 10)
        self.assertTrue(set(s["shows"]["out"]) == game.BRISK)
        self.assertTrue(set(s["shows"]["in"]).isdisjoint(game.BRISK))
        self.assertEqual(game.premiere(s), "ten")
        s, _ = game.advance(s, here, "switch", "skate")
        self.assertEqual(s["score"][0], "skate")
        self.assertEqual(s["shows"]["in"][0], "clock")
        with self.assertRaises(ValueError):
            game.advance(s, "命莲寺", "perform")
        s, _ = game.advance(s, s["origin"], "perform")
        self.assertEqual(len(s["shows"]), 3)
        self.assertFalse(game.premiere(s))
        with self.assertRaises(ValueError):
            game.advance(s, s["origin"], "listen", "skate", "132")

    def test_only_an_actual_meeting_unlocks_a_reply(self):
        s, scene = self.trip(game.initial(), "博丽神社", 0)
        with self.assertRaises(ValueError):
            game.advance(s, scene, "meet", "skate", present={"大妖精"})
        s, event = game.advance(s, "人间之里", "meet", "skate", present={"琪露诺"})
        self.assertEqual(event["partner"], "琪露诺")
        self.assertEqual(s["met"], ["skate"])
        with self.assertRaises(ValueError):
            game.advance(s, scene, "meet", "skate", present={"琪露诺"})

    def test_reject_inconsistent_imports_without_repair_or_charge(self):
        s, _ = self.trip(game.initial(), "博丽神社", 0)
        for bad in [
            {"version": True}, {"pending": []}, {"origin": ["博丽神社"]},
            {"pending": {"source": "博丽神社", "voice": "skate"}},
            {"score": ["skate", "skate"]}, {"score": []}, {"score": ["clock"]},
            {"met": [["skate"]]}, {"takes": {"skate": "雾之湖"}}, {"shows": {"ten": []}},
            {"shows": {"out": ["skate"]}}, {"score": ["pestle"]},
        ]:
            value = {**s, **bad}
            original = copy.deepcopy(value)
            with self.assertRaises(ValueError):
                game.advance(value, "博丽神社", "listen", "clock", "132")
            self.assertEqual(value, original)
