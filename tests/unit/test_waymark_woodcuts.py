"""Every pictured landscape must have its own locally resolvable woodcut and guide entry."""

import json
from pathlib import Path
from unittest import TestCase
import xml.etree.ElementTree as ET

from backend.services.waymarks import ledger, marks, woodcuts
from backend.services.waymarks.places import SITES
from tests.unit.test_waymarks import edition, traveller


class PrintCollection(TestCase):
    def test_match_every_caption_and_resolve_every_local_fragment(self):
        root = Path(__file__).resolve().parents[2]
        doc = ET.parse(root / "static/ui/waymark-prints.svg")
        ids = [node.get("id") for node in doc.iter() if node.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        sheets = {p.get("id"): p.find("{*}title").text for p in doc.iter()
                  if p.get("id") and p.find("{*}title") is not None}
        self.assertEqual(sheets, {ref: mark.view.title for ref, mark in ledger.KNOWN.items()})
        for node in doc.iter():
            if "href" in node.attrib:
                self.assertIn(node.get("href"), {"#" + identity for identity in ids})

    def test_empty_late_and_reprinted_shelves_never_show_future_landmarks(self):
        def index(views):
            groups = woodcuts.pages(views)
            self.assertEqual([len(g["items"]) for g in groups], [4, 4, 12])
            return {r["scene"]: r for g in groups for r in g["items"]}

        blank = index({})
        self.assertEqual(set(blank), {item.scene for item in SITES.values()})
        for mark in ledger.KNOWN.values():
            self.assertNotIn(mark.view.title, json.dumps(blank, ensure_ascii=False))
        for row in blank.values():
            self.assertNotIn("id", row)
            self.assertTrue(row.get("from") or row.get("hint"))
        changed = index(marks.places(traveller(edition("touhou_rift", 1, 2), edition("touhou_rift", 0, 1))))
        self.assertEqual(changed["人间之里"], {"scene": "人间之里", "id": "touhou_rift.1"})
        full = index({m.scene: m for m in ledger.KNOWN.values()})
        self.assertEqual(sum("id" in entry for entry in full.values()), len(SITES))

    def test_an_older_impression_returns_once_without_reopening_a_refused_job(self):
        from copy import deepcopy

        from backend.services.waymarks import presentation

        for key, site in woodcuts.EDITION.items():
            before, now = f"{key}.0", f"{key}.1"
            character = traveller(edition(key, 1, 4), edition(key, 0, 2, 1),
                                  edition(key, 1, 3, 1), edition(key, 0, 1))
            original = deepcopy(character)
            page = presentation.view(character)
            cards = {r["scene"]: r for g in page["album"] for r in g["items"]}
            card = cards[site.scene]
            self.assertEqual(character, original)
            self.assertEqual([r["id"] for r in page["rows"]], [now])
            self.assertEqual(card["id"], now)
            self.assertEqual([h["id"] for h in card["past"]], [before])
            self.assertIn("第 2 周目", card["past"][0]["source"])
            self.assertNotIn("route", card["past"][0])
            self.assertNotIn("offers", card["past"][0])
            self.assertFalse(any(v.get("past") for s, v in cards.items() if s != site.scene))
            character["world_state"] = {"waybook": {before: {"pick": 1, "at": 7}}}
            again = presentation.view(character)
            self.assertEqual([r["id"] for r in again["rows"]], [now, before])
            self.assertEqual(again["album"], page["album"])
            self.assertEqual(again["rows"][1]["step"], "seek")
            self.assertEqual(again["rows"][0]["offers"][0]["pick"], 0)
            self.assertEqual(len(again["rows"][0]["offers"]), 1)

    def test_one_valid_impression_never_reveals_a_second_one(self):
        from backend.services.waymarks import presentation

        key = "touhou_rift"
        character = traveller(edition(key, 1, 3), edition(key, 1, 2, 1))
        character["life_state"].update(lantern_trail={}, kites=[], outings=2, soundwalk={"shows": {"ten": 2}})
        page = presentation.view(character)
        self.assertFalse(any(r.get("past") for g in page["album"] for r in g["items"]))
        self.assertNotIn(ledger.KNOWN[key + ".0"].view.title, json.dumps(page, ensure_ascii=False))

    def test_two_real_endings_create_a_pair_and_a_restart_does_not_remove_it(self):
        from backend.services.lantern import story
        from backend.services.waymarks import presentation
        from tests.unit.test_lantern_story import play

        state = story.initial()
        for outcome in ("home", "name"):
            state = list(play(state, "paper", ("ledger", "bell"), "ledger", "lamp", "guided", outcome))[-1][2]
            state = story.advance(state, "again")[0]
        page = presentation.view({"life_state": {"lantern_trail": state}})
        lake = next(r for group in page["album"] for r in group["items"] if r["scene"] == "雾之湖")
        self.assertEqual(lake["id"], "lamp.1")
        self.assertEqual([r["id"] for r in lake["past"]], ["lamp.0"])
        self.assertNotIn(ledger.KNOWN["lamp.2"].view.title, json.dumps(page, ensure_ascii=False))

    def test_encore_keeps_only_the_founding_performance_and_unknown_order_is_not_guessed(self):
        from backend.services.kites.album import TAILS
        from backend.services.soundwalk import game
        from backend.services.waymarks import presentation
        from tests.unit.test_soundwalk import SoundwalkTests

        music, here = game.initial(), "博丽神社"
        for kind in (1, 0):
            for _ in range(5):
                music, here = SoundwalkTests().trip(music, here, kind)
            music, _ = game.advance(music, music["origin"], "perform")
        music, _ = game.advance(music, music["origin"], "perform")
        kites = {}
        for ending in ("duel", "peace"):
            key = next(k for k, (_, outcome, _) in TAILS.items() if outcome == ending)
            kites[key] = {"sent": "博丽神社", "received": "雾之湖"}
        character = {"life_state": {"soundwalk": music, "kites": kites}}

        def history():
            page = presentation.view(character)
            return [s["id"] for group in page["album"] for r in group["items"] for s in r.get("past", [])]

        self.assertEqual(history(), ["song.1"])
        character["world_state"] = {"waybook": {"thread.0": {"pick": 1, "at": 3}}}
        self.assertCountEqual(history(), ["song.1", "thread.0"])
