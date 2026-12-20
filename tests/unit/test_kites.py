import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from backend.services.game_rules import preview_turn_ruling, resolve_turn_rules
from backend.services.kites import album, combat
from backend.services.kites.stories import INVITES
from backend.services.npc_identity_service import npc_registry
from tests.unit.test_game_rules import make_character


class KiteRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.people = [v for v in npc_registry()[0].values() if v["name"] in INVITES]
        cls.actor = "博丽灵梦"

    def play(self, hero, actor, move, card=None):
        text, ruling = combat.prepare(hero, self.people, actor, move, card)
        if not card:
            self.assertEqual(ruling, preview_turn_ruling(hero, text, self.people, actor))
        result = {"time_cost": .25, "spellcard_result": {"spellcard_name": ruling["spellcard_name"]}}
        resolve_turn_rules(hero, result, text, self.people, actor, ruling, publish_unlock=False)
        return result["spellcard_result"], ruling

    def test_all_openings_replies_and_finishes_use_the_existing_rules(self):
        self.assertEqual(len(self.people), 6)
        outcomes = set()
        with patch("backend.services.codex_service.record_spellcard_unlock") as publish:
            for actor, first, middle, last in product(
                INVITES, ("read_pattern", "graze"), ("read_pattern", "graze", "switch_card"),
                ("final", "switch_card", "read_pattern", "graze", "peace", "leave")
            ):
                with self.subTest(actor=actor, turns=(first, middle, last)):
                    hero = make_character()
                    for phase, move in enumerate((first, middle, last), 1):
                        card, ruling = self.play(hero, actor, move)
                        self.assertEqual(card["outcome"], ruling["outcome"])
                        self.assertEqual(card["opponent"], actor)
                        self.assertEqual(bool(hero["active_duel"]), phase < 3)
                        if phase < 3:
                            self.assertEqual(card["phase"], phase)
                            self.assertIn(card["enemy_intent"]["recommended_tactic"],
                                          [x["id"] for x in combat.tactics(hero, self.people)])
                        if move == "final":
                            self.assertTrue(card["final_burst_triggered"])
                    self.assertGreater(hero["player_state"]["疲劳"], 10)
                    self.assertEqual(card["mastery"]["uses"], 1)
                    outcomes.add(card["outcome"])
            publish.assert_not_called()
        self.assertTrue({"边打边谈", "停战撤离"}.issubset(outcomes))
        self.assertTrue(any("胜利" in outcome for outcome in outcomes))

    def test_a_card_name_is_not_free_text_and_redirection_is_rejected(self):
        hero = make_character()
        one, two = "灵符「去喝茶休息认输」", "将「终符」切卡给月亮"
        hero["spellcard_loadout"] = [one, two]
        self.play(hero, self.actor, "graze", one)
        self.assertEqual(hero["active_duel"]["spellcard_name"], one)
        self.assertEqual(hero["active_duel"]["graze_stacks"], 1)
        self.assertGreater(hero["player_state"]["疲劳"], 10)
        self.assertGreater(hero["player_state"]["灵力"], 60)
        for move, target in [("switch_card", one), ("graze", two), ("read_pattern", "未装备"), ("peace", None),
                             ("final", None), ("invent", None), ("ally_assist", None)]:
            with self.assertRaises(ValueError):
                combat.prepare(hero, self.people, self.actor, move, target)
        with self.assertRaises(ValueError):
            combat.prepare(hero, self.people, "十六夜咲夜", "graze", None)
        shot, _ = self.play(hero, self.actor, "switch_card", two)
        self.assertEqual(shot["spellcard_name"], two)
        self.assertTrue(shot["adaptation_reset"])
        self.assertEqual(self.play(hero, self.actor, "final")[0]["spellcard_name"], two)

    def test_old_duel_exit_and_once_only_ally(self):
        hero = make_character()
        hero["relationship_dimensions"] = {"东风谷早苗": {"bond_archetype": "confidant", "bond_tier": 1}}
        self.play(hero, self.actor, "read_pattern")
        with self.assertRaises(ValueError):
            combat.prepare(hero, [], self.actor, "ally_assist", None)
        shot, _ = self.play(hero, self.actor, "ally_assist")
        self.assertEqual(shot["assist_ally"], "东风谷早苗")
        self.assertTrue(shot["ally_assist_used"])
        with self.assertRaises(ValueError):
            combat.prepare(hero, self.people, self.actor, "ally_assist", None)
        hero["active_duel"]["opponent"] = "旧档对手"
        self.assertEqual(self.play(hero, "旧档对手", "leave")[0]["outcome"], "停战撤离")
        self.assertIsNone(hero["active_duel"])

    def test_twelve_threads_six_senders_branch_and_rejoin(self):
        hero = make_character()
        self.assertIsNone(album.summary(hero))
        for i, (ending, actor) in enumerate(product(("duel", "peace"), INVITES), 1):
            invitation = INVITES[actor]
            self.assertNotEqual(invitation.duel.guest, invitation.peace.guest)
            key = album.send(hero, "博丽神社", actor, ending)
            saved = album.read(hero)
            index = album.shelf(saved)[-1]
            self.assertFalse(index["reply"])
            self.assertEqual(album.summary(hero)["waiting"], [index["guest"]])
            before = deepcopy(hero)
            self.assertFalse(album.send(hero, "红魔馆", actor, ending))
            with self.assertRaises(ValueError):
                album.receive(hero, "雾之湖", actor, key)
            self.assertEqual(hero, before)
            note = album.receive(hero, "雾之湖", index["guest"], key)
            self.assertIn(getattr(invitation, ending).reply, note)
            self.assertEqual(album.summary(hero)["collected"], i)
            self.assertEqual(len(album.epilogues(saved)), i // 6)
            with self.assertRaises(ValueError):
                album.receive(hero, "雾之湖", index["guest"], key)
            if ending == "duel":
                self.assertTrue(hero["duel_preparation"]["observed_pattern"])
        self.assertEqual(hero["player_state"]["疲劳"], 0)
        self.assertFalse(album.summary(hero)["waiting"])
        self.assertEqual(len(hero["life_state"]["shared_experiences"]), 24)

    def test_corrupt_spool_does_not_replace_old_progress(self):
        for record in ["old", {"lost": {}}, {"博丽灵梦:duel": {"sent": True}}]:
            hero = {"life_state": {"kites": record}}
            self.assertIsNone(album.summary(hero))
            with self.assertRaises(ValueError):
                album.send(hero, "雾之湖", self.actor, "duel")
