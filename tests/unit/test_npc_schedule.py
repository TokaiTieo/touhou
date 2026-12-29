import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config
from backend.services import npc_schedule_service as schedules
from backend.services.npc_identity_service import npc_registry

from backend.services.npc_schedule_service import period_for_hour, place_scheduled_npcs, scheduled_location


class NPCScheduleTests(unittest.TestCase):
    def test_sanae_uses_moriya_schedule(self):
        location, note = scheduled_location("东风谷早苗", 8, "博丽神社")
        self.assertEqual(location, "守矢神社")
        self.assertIn("清晨", note)

    def test_period_boundaries(self):
        self.assertEqual(period_for_hour(9.99), "morning")
        self.assertEqual(period_for_hour(10), "day")
        self.assertEqual(period_for_hour(18), "evening")
        self.assertEqual(period_for_hour(23), "night")

    def test_schedule_never_erases_a_populated_scene(self):
        sanae = {"id": "sanae", "name": "东风谷早苗", "location_name": "博丽神社"}
        placed = place_scheduled_npcs([sanae], "博丽神社", 8, [sanae])
        self.assertEqual([item["id"] for item in placed], ["sanae"])

    def test_live_scene_uses_runtime_for_even_the_last_resident(self):
        guest = {"id": "visitor", "name": "小灯", "location_name": "博丽神社"}
        char = {"character_id": "test_day", "time": {"current_day": 1, "current_hour": 11},
                "npc_runtime": {"小灯": {"temporary_location": "人间之里", "until_hour": 12}}}
        self.assertFalse(place_scheduled_npcs([guest], "博丽神社", 11, [guest], char))
        placed, = place_scheduled_npcs([guest], "人间之里", 11, [], char)
        self.assertEqual(placed["schedule_status"], "临时外出")
        char["time"]["current_hour"] = 13
        returned, = place_scheduled_npcs([guest], "博丽神社", 13, [guest], char)
        self.assertEqual(returned["id"], "visitor")

    def test_all_schedules_are_read_once_without_modifying_caller_or_cache(self):
        roster = list(npc_registry()[0].values())
        self.assertEqual(len(roster), 94)
        character = {"character_id": "test_day", "time": {"current_day": 1, "current_hour": 11},
                     "status": {"current_scene": "人间之里"}}
        before = copy.deepcopy(character)
        with patch.object(schedules, "npc_registry", wraps=npc_registry) as identities, patch.object(
            schedules, "load_schedules", wraps=schedules.load_schedules
        ) as schedule, patch.object(schedules, "_load_location_id_map", wraps=schedules._load_location_id_map) as locations:
            batch = place_scheduled_npcs(roster, "人间之里", 11, character=character)
        self.assertEqual([identities.call_count, schedule.call_count, locations.call_count], [1, 1, 1])
        self.assertEqual(character, before)
        self.assertEqual(len(batch), 25)
        original = copy.deepcopy(batch)
        batch[0]["profile"]["species"] = "不应回写"
        roster[0]["name"] = "外部修改"
        tables = schedules.schedule_snapshot()
        tables.schedules["博丽灵梦"]["morning"] = "外部改写"
        fresh = list(npc_registry()[0].values())
        self.assertNotEqual(fresh[0]["name"], "外部修改")
        self.assertEqual(place_scheduled_npcs(fresh, "人间之里", 11, character=character), original)
        self.assertEqual(scheduled_location("博丽灵梦", 8, "空地")[0], "博丽神社")

    def test_between_batches_registry_location_and_schedule_hot_reload_independently(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "WORLDS_DIR", Path(tmp)):
            root = Path(tmp) / config.DEFAULT_WORLD_ID

            def write(name, data):
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                old = path.stat().st_mtime_ns if path.exists() else 0
                path.write_text(json.dumps(data), encoding="utf-8")
                stamp = max(path.stat().st_mtime_ns, old + 10_000_000)
                os.utime(path, ns=(stamp, stamp))

            actor = {"id": "npc_a", "name": "小灯"}
            write("npcs/npc_index.json", {"npcs": [actor]})
            write("npc_schedules.json", {"schedules": {"别称": {"day": "loc_a"}}})
            write("locations/location_base.json", {"locations": [{"id": "loc_a", "name": "栈桥"}]})
            self.assertEqual(place_scheduled_npcs([actor], "栈桥", 11), [])
            write("npcs/npc_index.json", {"npcs": [actor], "aliases": {"别称": "小灯"}})
            self.assertEqual(place_scheduled_npcs([actor], "栈桥", 11)[0]["name"], "小灯")
            write("locations/location_base.json", {"locations": [{"id": "loc_a", "name": "水边"}]})
            self.assertEqual(place_scheduled_npcs([actor], "水边", 11)[0]["name"], "小灯")
            write("npc_schedules.json", {"schedules": {"小灯": {"day": "林间"}, "别称": {"day": "旧地"}}})
            self.assertEqual(place_scheduled_npcs([actor], "林间", 11)[0]["name"], "小灯")

    def test_private_npc_invite_wins_without_overwriting_another_save(self):
        guest = {"id": "npc_custom_light", "name": "守灯人", "location_id": "loc_human_village"}
        first = {"custom_npcs": [guest], "time": {"current_day": 1, "current_hour": 11},
                 "agent_state": {"events": [{"kind": "invite", "status": "accepted", "actor_id": guest["id"],
                                            "hour": 11, "scene": "博丽神社"}]}}
        placed = place_scheduled_npcs([guest], "博丽神社", 11, character=first)
        self.assertEqual(placed[0]["schedule_status"], "正在赴约")
        self.assertFalse(place_scheduled_npcs([guest], "博丽神社", 11, character={"custom_npcs": [guest]}))

    def test_temporary_and_personal_event_locations_override_schedule(self):
        character = {
            "time": {"current_day": 1, "current_hour": 8},
            "npc_runtime": {"东风谷早苗": {
                "temporary_location": "人间之里", "until_hour": 12, "reason": "赴约"
            }},
        }
        location, note = scheduled_location("东风谷早苗", 8, "守矢神社", character)
        self.assertEqual(location, "人间之里")
        self.assertEqual(note, "赴约")

        character["time"]["current_hour"] = 13
        character["open_events"] = [{
            "npc_name": "东风谷早苗", "scene": "博丽神社",
            "source": "dynamic_event_v1", "title": "约定",
        }]
        location, note = scheduled_location("东风谷早苗", 13, "守矢神社", character)
        self.assertEqual(location, "博丽神社")
        self.assertIn("约定", note)

    def test_custom_npcs_stay_visible_while_traveling_canonical_npcs_do_not_ghost(self):
        canonical_away = {"id": "npc_sanae", "name": "东风谷早苗", "location_id": "loc_hakurei", "location_name": "博丽神社"}
        custom_canonical_id = {"id": "npc_custom_shrine", "name": "神社扫帚精", "location_id": "loc_hakurei"}
        custom_parent_region = {"id": "npc_custom_region", "name": "参道茶客", "location_id": "reg_hakurei_village"}
        custom_sub_loc = {"id": "npc_custom_sub", "name": "后院猫灵", "location_id": "custom_shrine_cellar"}
        character = {
            "character_id": "live_custom_test",
            "time": {"current_day": 1, "current_hour": 8},
            "status": {"current_scene": "博丽神社"},
            "custom_npcs": [custom_canonical_id, custom_parent_region, custom_sub_loc],
        }
        roster = [canonical_away, custom_canonical_id, custom_parent_region, custom_sub_loc]
        placed = place_scheduled_npcs(
            roster,
            "博丽神社",
            8,
            static_matches=roster,
            character=character,
            scene_ids={"博丽神社", "loc_hakurei"},
        )
        names = [item["name"] for item in placed]
        self.assertNotIn("东风谷早苗", names)
        self.assertIn("神社扫帚精", names)
        self.assertIn("参道茶客", names)
        self.assertIn("后院猫灵", names)

    def test_location_route_preserves_custom_npcs_by_id_parent_and_sublocation(self):
        from backend.routes import location as location_routes

        custom_canonical_id = {"id": "npc_c1", "name": "神社杂役", "location_id": "loc_hakurei"}
        custom_parent_region = {"id": "npc_c2", "name": "山脚茶客", "location_id": "reg_hakurei_village"}
        custom_sub_loc = {"id": "npc_c3", "name": "后院灯灵", "location_id": "custom_shrine_cellar"}
        character = {
            "character_id": "route_custom_test",
            "time": {"current_day": 1, "current_hour": 11},
            "status": {"current_scene": "博丽神社"},
            "npc_runtime": {
                "博丽灵梦": {"temporary_location": "人间之里", "until_hour": 14, "reason": "外出巡视"}
            },
            "custom_npcs": [custom_canonical_id, custom_parent_region, custom_sub_loc],
        }
        with patch("backend.world_manager.load_character", return_value=character):
            shrine_names = {
                item["name"] for item in location_routes.get_npcs_by_scene("博丽神社", character_id="route_custom_test")["npcs"]
            }
            sub_names = {
                item["name"]
                for item in location_routes.get_npcs_by_scene("custom_shrine_cellar", character_id="route_custom_test")["npcs"]
            }
        self.assertNotIn("博丽灵梦", shrine_names)
        self.assertIn("神社杂役", shrine_names)
        self.assertIn("山脚茶客", shrine_names)
        self.assertIn("后院灯灵", sub_names)


if __name__ == "__main__":
    unittest.main()
