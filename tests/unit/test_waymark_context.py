"""Only earned, public facts may reach the shared narrative context."""

from copy import deepcopy
import unittest

from backend.services.offline_context_bridge import format_offline_context_for_ai as context
from backend.services.waymarks.forks import FORKS
from tests.unit.test_waymark_markets import combined


class WaymarkContextTests(unittest.TestCase):
    def test_current_landscape_and_earned_changes_only(self):
        character = {"status": {"current_scene": "魔法之森"}, "world_state": {"first_paths": {"moss": 0}}}
        self.assertIn("纸签林", context(character))
        self.assertNotIn("矢田寺成美", context(character))
        road = FORKS["moss"].paths[0]
        record = {"pick": 0, "at": 1, "met": {"at": 2, "scene": "魔法之森"}}
        character["world_state"]["waybook"] = {"moss.0": record}
        self.assertNotIn(road.title, context(character))
        record.update(link={"at": 3, "mode": "wind"})
        text = context(character)
        self.assertIn(road.title, text)
        self.assertIn("15分钟", text)
        self.assertNotIn(road.news, text)
        record.update(first={"at": 6, "scene": "雾雨魔法店"}, visit=32)
        snapshot = deepcopy(character)
        text = context(character)
        self.assertIn(road.news, text)
        self.assertEqual(text, context(character))
        self.assertEqual(character, snapshot)
        for secret in (road.answer, road.reunion, "露米娅", "合摊", "橙"):
            self.assertNotIn(secret, text)
        for cap in (0, 1, 2, 15, 60, 120, 480):
            self.assertLessEqual(len(context(character, max_chars=cap)), cap)
        character["status"]["current_scene"] = "地灵殿"
        self.assertEqual(context(character), "")

    def test_earned_stamp_no_future_replies_and_no_leak_from_invalid_records(self):
        a, b = "moss.0", "step.0"
        data = combined(a, b)
        data["status"] = {"current_scene": "魔法之森"}
        record = data["world_state"]["waybook"][a]["stall"]
        self.assertIn("合摊", context(data))
        self.assertNotIn("合印", context(data))
        record["stamp"] = 56
        line = context(data)
        self.assertIn("合印", line)
        self.assertIn("博丽灵梦", line)
        self.assertNotIn("正在", line)
        record["partner"] = "spoiler"
        self.assertEqual(context(data), "")
