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
