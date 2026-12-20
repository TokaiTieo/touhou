"""Each issue is grounded in a live chapter, a real place and two distinct people."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import permutations

from backend.services.incident_service import load_incident_definitions
from backend.services.npc_schedule_service import schedule_snapshot, scheduled_location
from backend.services.press import rules
from backend.services.press.editions import ISSUES, LETTER
from backend.services.soundwalk.score import FIELDS


class PressContentTests(unittest.TestCase):
    def test_all_twelve_incidents_and_their_existing_resolutions(self):
        definitions = load_incident_definitions()
        self.assertEqual([d["id"] for d in definitions], list(ISSUES))
        self.assertEqual(len(ISSUES), len(LETTER))
        self.assertEqual(len(ISSUES), 12)
        for definition in definitions:
            issue = ISSUES[definition["id"]]
            with self.subTest(headline=issue.headline):
                self.assertEqual(len({lead.place for lead in issue.leads}), 2)
                self.assertEqual(len({d.path for d in issue.decisions}), 2)
                for ending in issue.decisions:
                    self.assertIn(ending.path, definition["resolution_paths"])
                    self.assertTrue(ending.ending and ending.echo)
                for lead in issue.leads:
                    self.assertIn(lead.witness, definition["related_npcs"])
                    self.assertIn(lead.place, definition["related_locations"])
                    self.assertIn(lead.place, FIELDS)

    def test_distinct_interviews_reachable_in_all_four_periods(self):
        tables = schedule_snapshot()
        leads = [lead for case in ISSUES.values() for lead in case.leads]
        self.assertEqual(len({lead.witness for lead in leads}), 24)
        for lead in leads:
            with self.subTest(name=lead.witness):
                self.assertIn(lead.witness, tables.registry[1])
                self.assertIn(lead.witness, tables.schedules)
                for hour in (8, 11, 18, 23):
                    scene, _ = scheduled_location(lead.witness, hour, "", tables=tables)
                    self.assertIn(scene, FIELDS)

    def test_four_formats_and_answer_keys(self):
        self.assertEqual(Counter(i.kind for i in ISSUES.values()), {"cut": 3, "pair": 3, "time": 3, "find": 3})
        for issue in ISSUES.values():
            for lead in issue.leads:
                with self.subTest(name=lead.title):
                    self.assertEqual(len(set(lead.pieces)), 3)
                    self.assertTrue(lead.hint and lead.finding and lead.quote and lead.trace)
                    if issue.kind in ("time", "pair"):
                        self.assertEqual(sorted(lead.answer), [0, 1, 2])
                        self.assertNotEqual(lead.answer, (0, 1, 2))
                    else:
                        self.assertIn(lead.answer, [(0,), (1,), (2,)])


def step(state, key, command, *, route=0, cycle=1, **kwargs):
    lead = ISSUES[key].leads[route]
    kwargs.setdefault("here", lead.place)
    kwargs.setdefault("present", {lead.witness})
    return rules.advance(state, key=key, cycle=cycle, command=command, **kwargs)[0]


def investigate(key, route, *, state=None, cycle=1, interview_first=False):
    state = step(state or rules.initial(), key, "follow", pick=route, cycle=cycle)
    for task in (("interview", "inspect") if interview_first else ("inspect", "interview")):
        state = step(state, key, task, route=route, cycle=cycle)
    return state


class ProofTests(unittest.TestCase):
    def test_both_orders_all_puzzles_and_all_dispositions(self):
        for key, issue in ISSUES.items():
            for route, lead in enumerate(issue.leads):
                for first in (True, False):
                    with self.subTest(key=key, route=route, interview_first=first):
                        state = investigate(key, route, interview_first=first)
                        self.assertEqual(rules.stage(state["active"]), "prove")
                        before = deepcopy(state)
                        for order in permutations(range(3), len(lead.answer)):
                            if order != lead.answer:
                                with self.assertRaisesRegex(ValueError, "对不上"):
                                    step(state, key, "prove", order=list(order))
                        proved = step(state, key, "prove", order=list(lead.answer))
                        self.assertEqual(state, before)
                        self.assertEqual(rules.stage(proved["active"]), "decide")
                        for decision in (0, 1):
                            printed = step(proved, key, "issue", pick=decision)
                            self.assertIsNone(printed["active"])
                            page, = printed["archive"]
                            self.assertEqual((page["route"], page["decision"]), (route, decision))
                            with self.assertRaises(ValueError):
                                step(printed, key, "follow", pick=route)

    def test_three_readings_and_bounded_plates_across_cycles(self):
        casebook = rules.initial()
        for cycle, closing in enumerate((rules.PAPER, rules.PRIVATE, rules.SHARED, rules.SHARED, rules.PAPER), start=1):
            for pos, (key, issue) in enumerate(ISSUES.items()):
                route = int(cycle in (3, 4))
                decision = (cycle + 1) % 2 if not route else (cycle + pos) % 2
                state = investigate(key, route, state=casebook, cycle=cycle)
                state = step(state, key, "prove", order=list(issue.leads[route].answer), cycle=cycle)
                casebook = step(state, key, "issue", cycle=cycle, pick=decision)
                if cycle == 1 and pos < 11:
                    self.assertFalse(rules.colophon(casebook["archive"])["closing"])
            info = rules.colophon(casebook["archive"])
            self.assertEqual((info["line"], info["closing"]), (LETTER, closing))
            self.assertEqual(len(casebook["archive"]), min(cycle * 12, 48))

    def test_attempts_without_evidence_cannot_skip_or_mix_cases(self):
        key = "touhou_rift"
        start = step(rules.initial(), key, "follow", pick=1)
        selected = step(start, key, "follow", pick=0)
        self.assertIsNone(rules.active(selected, key, 2))
        for command, args in (
            ("follow", {"pick": True}), ("follow", {"pick": 0}), ("inspect", {"here": "魔法之森"}),
            ("interview", {"present": set()}), ("issue", {"pick": 1}), ("inspect", {"cycle": 2}),
            ("prove", {"order": [1]}), ("inspect", {"order": []}), ("interview", {"pick": 0}),
        ):
            with self.subTest(command=command, args=args), self.assertRaises(ValueError):
                step(selected, key, command, **args)
        trace = step(selected, key, "inspect")
        with self.assertRaises(ValueError):
            step(trace, key, "follow", pick=1)
        proof = step(trace, key, "interview")
        for bad in (None, [], [True], [1.0], ["1"], [1, 1], [0], [2], [3]):
            with self.assertRaises(ValueError):
                step(proof, key, "prove", order=bad)
        for command in ("inspect", "interview"):
            with self.assertRaises(ValueError):
                step(proof, key, command)
        with self.assertRaises(ValueError):
            step(proof, "scarlet_mist_echo", "prove", order=[1])

    def test_damaged_plates_are_never_silently_restarted(self):
        state = step(rules.initial(), "touhou_rift", "follow", pick=0)
        for update in ({"version": True}, {"version": 2}, {"active": []}, {"archive": [{}]},
                       {"active": dict(state["active"], proved=True)},
                       {"active": dict(state["active"], inspected=0)},
                       {"active": dict(state["active"], route=-1)}):
            with self.assertRaisesRegex(ValueError, "缺页"):
                rules.read({"life_state": {"press": {**state, **update}}})
        self.assertEqual(rules.read({"life_state": {}}), rules.initial())
