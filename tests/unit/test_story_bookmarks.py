"""Character cards are read-only and independent of damaged optional books."""

import json
import tempfile
import unittest
from pathlib import Path

from backend.services.lantern import story
from backend.services.soundwalk import game
from backend.world_manager import _load_characters_from_dir


class BookmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lamp = story.advance(story.initial(), "paper")[0]
        cls.sound = game.advance(game.initial(), "博丽神社", "listen", "skate", "132")[0]

    def entries(self, *sections):
        with tempfile.TemporaryDirectory() as tmp:
            for index, life in enumerate(sections):
                data = {"character_id": str(index), "world_id": "world_touhou", "profile": {"name": "旅者"},
                        "status": {"current_scene": "雾之湖"}}
                if life is not None:
                    data["life_state"] = life
                (Path(tmp) / f"{index}.json").write_text(json.dumps(data), encoding="utf-8")
            before = {p.name: p.read_bytes() for p in Path(tmp).iterdir()}
            summaries = _load_characters_from_dir(Path(tmp))
            self.assertEqual({p.name: p.read_bytes() for p in Path(tmp).iterdir()}, before)
        self.assertEqual(len(summaries), len(sections))
        return [c["bookmarks"] for c in sorted(summaries, key=lambda c: c["character_id"])]

    def test_index_carries_only_progress_and_next_stop(self):
        a, b, c = self.entries(None, {"soundwalk": game.initial()},
                               {"lantern_trail": self.lamp, "soundwalk": self.sound})
        self.assertEqual((a, b), ({}, {}))
        self.assertEqual(c["soundwalk"], {"count": 0, "destination": "雾之湖", "returning": False})
        self.assertEqual(set(c["lantern"]), {"chapter", "scene", "endings", "letters"})
        self.assertEqual(c["lantern"]["scene"], story.destination(self.lamp))
        self.assertNotIn("skate", str(c))

    def test_bad_book_does_not_hide_characters_or_other_progress(self):
        a, b, c, d = self.entries({"soundwalk": ["unreadable"], "lantern_trail": self.lamp},
                                  {"lantern_trail": None, "soundwalk": self.sound},
                                  ["old"], {"soundwalk": {"version": 27}, "lantern_trail": {}})
        self.assertEqual(set(a), {"lantern"})
        self.assertEqual(set(b), {"soundwalk"})
        self.assertEqual((c, d), ({}, {}))

    def test_no_pending_destination_after_collection(self):
        collected, _ = game.advance(self.sound, "雾之湖", "collect")
        entry, = self.entries({"soundwalk": collected})
        self.assertEqual(entry["soundwalk"], {"count": 1, "destination": "", "returning": False})
