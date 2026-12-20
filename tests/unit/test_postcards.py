"""All twenty-four scenes, exchange arithmetic and bounded save records."""

import copy
import unittest

from backend.services.outings import puzzle, rules
from backend.services.outings.postcards import CARDS
from backend.services.outings.stories import WALKS
from backend.services.soundwalk.score import FIELDS


def solve(tiles):
    indices = []
    order = list(tiles)
    for i in reversed(range(9)):
        if order[i] != i + 1:
            j = order.index(i + 1)
            order[i], order[j] = order[j], order[i]
            indices.extend((i, j))
    return indices


def after(key, answer):
    route = WALKS[key]
    return {"origin": "博丽神社", "start": 9, "detour": None, "answer": answer, "end": 10,
            "met": {"at": 10.5, "scene": route.scene}}


def restore(old, key, scene, swaps, now=12):
    return rules.advance(old, key=key, command="restore", here=scene, now=now, present=set(), swaps=swaps)


class PostcardTests(unittest.TestCase):
    def test_all_scenes_have_a_story_and_each_response_has_a_unique_puzzle(self):
        self.assertEqual(CARDS.keys(), WALKS.keys())
        self.assertEqual(CARDS.keys(), puzzle.LAYOUTS.keys())
        scenes, orders, titles = set(), set(), set()
        for key, pair in CARDS.items():
            self.assertEqual(len(set(c.scene for c in pair)), 2)
            for i, card in enumerate(pair):
                with self.subTest(key=key, response=i):
                    self.assertNotEqual(WALKS[key].scene, card.scene)
                    self.assertNotIn(card.scene, card.clue)
                    scenes.add(card.scene)
                    titles.add(card.title)
                    order = puzzle.deal(key, i)
                    orders.add(tuple(order))
                    self.assertEqual(sorted(order), list(range(1, 10)))
                    swaps = solve(order)
                    self.assertEqual(puzzle.shortest(order), len(swaps) // 2)
                    self.assertIn(len(swaps) // 2, range(4, 8))
                    state = rules.initial()
                    page = after(key, i)
                    state["pages"][key] = page
                    self.assertIsNone(puzzle.reveal({**page, "met": None}, key, card.scene))
                    self.assertNotIn("tiles", puzzle.reveal(page, key, WALKS[key].scene))
                    shown = puzzle.reveal(page, key, card.scene)
                    self.assertNotIn("ending", shown)
                    self.assertEqual(shown["tiles"], order)
                    before = copy.deepcopy(state)
                    changed, event = restore(state, key, card.scene, swaps)
                    self.assertFalse(event["partner"])
                    self.assertEqual(state, before)
                    self.assertIn(card.ending, event["detail"])
                    record = changed["pages"][key]
                    self.assertEqual(record["postcard"]["moves"], len(swaps) // 2)
                    self.assertEqual(puzzle.reveal(record, key, "别处")["ending"], card.ending)
                    self.assertEqual(rules.rest_stop({"life_state": {"outings": changed}}, card.scene), card.title)
                    with self.assertRaises(ValueError):
                        restore(changed, key, card.scene, swaps)
                    with self.assertRaises(ValueError):
                        restore(state, key, pair[1 - i].scene, swaps)
        self.assertEqual(scenes, set(FIELDS))
        self.assertEqual((len(orders), len(titles)), (24, 24))

    def test_only_complete_valid_exchanges_after_meeting_are_accepted(self):
        key, target = "coin", CARDS["coin"][0].scene
        page = after(key, 0)
        old = {**rules.initial(), "pages": {key: page}}
        swaps = solve(puzzle.deal(key, 0))
        for bad in [[], [1], [0, 0], [True, 2], [-1, 0], [0, 9], [2, 1.0], "abc", swaps[:-2],
                    [1, 2] * 68, swaps + [0, 1, 0, 1], ["1", "2"], None]:
            with self.assertRaises(ValueError):
                restore(old, key, target, bad)
        with self.assertRaises(ValueError):
            restore(old, key, target, swaps, now=10)
        with self.assertRaises(ValueError):
            restore(rules.initial(), key, target, swaps)
        with self.assertRaises(ValueError):
            restore({**old, "pages": {key: {**page, "met": None}}}, key, target, swaps)
        with self.assertRaises(ValueError):
            rules.advance(old, key="rain", command="invite", present={"博丽灵梦"}, now=10, here="博丽神社", swaps=[1, 2])
        result, _ = restore(old, key, target, [0, 1, 0, 1] + swaps)
        self.assertEqual(result["pages"][key]["postcard"]["moves"], 6)
        rules.validate(result)

    def test_invalid_relics_cannot_move_the_bonus_or_grant_it_before_the_meeting(self):
        key = "coin"
        card = CARDS[key][0]
        state = {**rules.initial(), "pages": {key: after(key, 0)}}
        state, _ = restore(state, key, card.scene, solve(puzzle.deal(key, 0)))
        record = state["pages"][key]["postcard"]
        for bad in [{"met": None}, {"postcard": None}, {"answer": 1},
                    *({"postcard": {**record, **fields}} for fields in [
                        {"at": 10}, {"at": True}, {"at": float("nan")}, {"scene": "雾之湖"},
                        {"moves": 1}, {"moves": 5}, {"moves": 128}, {"moves": False},
                    ])]:
            broken = copy.deepcopy(state)
            broken["pages"][key].update(bad)
            with self.assertRaises(ValueError):
                rules.validate(broken)
            self.assertEqual(rules.rest_stop({"life_state": {"outings": broken}}, card.scene), "")
