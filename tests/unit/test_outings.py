"""Enumerate outcome, souvenir and reunion combinations without elapsed wall time."""

import copy
import unittest

from backend.services.npc_identity_service import npc_registry
from backend.services.outings import rules
from backend.services.outings.stories import COMPANIONS, WALKS
from backend.services.soundwalk.score import FIELDS


class OutingTests(unittest.TestCase):
    def action(self, saved, key, command, here="博丽神社", now=8, **kw):
        return rules.advance(saved, now=now, here=here, key=key, command=command,
                             present=kw.pop("present", {rules.person(key).name}), **kw)

    def test_all_routes_have_real_places_distinct_people_and_no_traps(self):
        names = npc_registry()[1]
        self.assertEqual(len(COMPANIONS), 6)
        self.assertEqual(len({w.scene for w in WALKS.values()}), 12)
        self.assertEqual(len({c.guest for w in WALKS.values() for c in w.options}), 24)
        for person, actor in COMPANIONS.items():
            self.assertIn(actor.name, names)
            self.assertEqual(sum(w.person == person for w in WALKS.values()), 2)
        count = 0
        for key, route in WALKS.items():
            complete = rules.initial()
            self.assertIn(route.scene, FIELDS)
            self.assertEqual(len(route.options), 2)
            invited, first = self.action(complete, key, "invite")
            self.assertFalse(first["partner"])
            self.assertNotIn(key, complete["pages"])
            saved = copy.deepcopy(invited)
            for ink in ("", *rules.PRINTS):
                walking = invited
                if ink:
                    walking, aside = self.action(invited, key, "draw", "梦境世界", 9, inks=rules.PRINTS, ink=ink)
                    self.assertIn(rules.person(key).aside[rules.PRINTS.index(ink)], aside["detail"])
                for index, ending in enumerate(route.options):
                    self.assertIn(ending.guest, names)
                    page, arrived = self.action(walking, key, "answer", route.scene, 10, answer=index)
                    self.assertFalse(page["active"])
                    self.assertEqual(arrived["partner"], rules.person(key).name)
                    self.assertIn(ending.moment, arrived["detail"])
                    other = route.options[1 - index].guest
                    with self.assertRaises(ValueError):
                        self.action(page, key, "meet", "地狱", 13, present={other})
                    people = {ending.guest}
                    complete, reunion = self.action(page, key, "meet", "地狱", 72, present=people)
                    self.assertIn(ending.reply, reunion["detail"])
                    self.assertEqual(reunion["partner"], ending.guest)
                    if ink:
                        self.assertEqual(complete["pages"][key]["detour"]["ink"], ink)
                    self.assertEqual(complete["pages"][key]["met"], {"at": 72, "scene": "地狱"})
                    for cmd in ("meet", "invite"):
                        with self.assertRaises(ValueError):
                            self.action(complete, key, cmd, "地狱", 72, present=people)
                    count += 1
            self.assertEqual(invited, saved)
        self.assertEqual(count, 96)
        complete = rules.initial()
        for day, (key, route) in enumerate(WALKS.items()):
            complete, _ = self.action(complete, key, "invite", now=day * 24 + 8)
            complete, _ = self.action(complete, key, "answer", route.scene, day * 24 + 9, answer=0)
        self.assertEqual(len(complete["pages"]), 12)

    def test_at_midnight_late_arrival_same_origin_and_reinvitation(self):
        here = WALKS["coin"].scene
        state, _ = self.action(rules.initial(), "coin", "invite", here, 22)
        self.assertTrue(rules.follows({"life_state": {"outings": state}}, "博丽灵梦", 28))
        self.assertFalse(rules.follows({"life_state": {"outings": state}}, "博丽灵梦", 28.01))
        self.assertFalse(rules.follows({"life_state": {"outings": state}}, "博丽灵梦", 21.9))
        with self.assertRaises(ValueError):
            self.action(state, "coin", "answer", here, 22, answer=0)
        stop, _ = self.action(state, "coin", "draw", "博丽神社", 23, ink="pencil")
        self.action(stop, "coin", "answer", here, 28, answer=0)
        with self.assertRaises(ValueError):
            self.action(stop, "coin", "answer", here, 28.5, answer=1)
        later, _ = self.action(stop, "rain", "invite", now=28.5)
        self.assertIsNone(later["active"]["detour"])
        self.assertNotIn("coin", later["pages"])
        left, _ = self.action(later, "rain", "leave", now=29, present=set())
        self.assertEqual(left, rules.initial())

    def test_reject_unowned_tokens_unearned_events_and_broken_books(self):
        empty = rules.initial()
        with self.assertRaises(ValueError):
            self.action(empty, "coin", "invite", present=set())
        with self.assertRaises(ValueError):
            self.action(empty, "coin", "invite", unavailable="正在赴约")
        start, _ = self.action(empty, "coin", "invite")
        for key, cmd, scene, kw in [
            ("coin", "invite", "博丽神社", {}), ("nap", "invite", "雾之湖", {}),
            ("coin", "draw", "博丽神社", {"ink": "pencil"}), ("coin", "draw", "雾之湖", {"ink": "lamp"}),
            ("coin", "draw", "人间之里", {"ink": "pencil"}), ("coin", "answer", "雾之湖", {"answer": 0}),
            ("coin", "answer", "人间之里", {"answer": True}), ("coin", "answer", "人间之里", {"answer": 1, "present": set()}),
            ("coin", "leave", "人间之里", {"ink": "music"}), ("coin", "meet", "人间之里", {}),
        ]:
            with self.assertRaises(ValueError):
                self.action(start, key, cmd, scene, **kw)
        drawn, _ = self.action(start, "coin", "draw", "雾之湖", ink="pencil")
        with self.assertRaises(ValueError):
            self.action(drawn, "coin", "draw", "地狱", ink="pencil")
        for broken in [[], None, 1, {**start, "version": 2}, {**start, "pages": {"coin": {}}},
                       {**start, "active": {"key": []}}, {**start, "active": {**start["active"], "start": True}},
                       {**start, "active": {**start["active"], "start": float("inf")}}]:
            character = {"life_state": {"outings": broken}}
            self.assertFalse(rules.follows(character, "博丽灵梦", 8))
            with self.assertRaises(ValueError):
                rules.read(character)
