import copy
import unittest
from unittest.mock import patch

from backend.services import npc_schedule_service as schedules
from backend.services.character_fields_service import ensure_character_fields
from backend.services.life_simulation_service import create_appointment
from backend.services.world_economy_service import (
    _scene_present_npc_names, perform_travel, preview_travel, recover_from_defeat,
)


def traveller(hour=10.5):
    return ensure_character_fields({
        "character_id": "on_foot", "profile": {"name": "旅人", "age": 26},
        "status": {"current_scene": "博丽神社", "is_dead": False, "health": 100},
        "time": {"current_day": 1, "current_hour": hour, "chapter_time_remaining": 48},
        "player_state": {"疲劳": 18, "异变污染": 0, "结界共鸣": 35},
        "inventory_state": {"currency": 70, "items": [], "equipped": []},
    })


def promise(character, who="博丽灵梦", scene="人间之里", hour=11):
    item = create_appointment(character, who, 1, hour, scene)
    item["status"] = "scheduled"
    return item


class ArrivalTests(unittest.TestCase):
    def test_walking_through_the_door_counts_once_and_the_guest_does_not_vanish(self):
        char = traveller()
        slot = promise(char)
        self.assertIn("博丽灵梦", _scene_present_npc_names(char, "人间之里"))
        arrival = perform_travel(char, "人间之里")
        self.assertEqual(char["time"]["current_hour"], 11)
        self.assertEqual(slot["status"], "completed")
        self.assertEqual(arrival["met"], ["博丽灵梦"])
        self.assertIn("博丽灵梦", _scene_present_npc_names(char, "人间之里"))
        self.assertNotIn("博丽灵梦", _scene_present_npc_names(char, "博丽神社"))
        perform_travel(char, "博丽神社")
        self.assertFalse(perform_travel(char, "人间之里")["met"])
        notes = char["life_state"]["shared_experiences"]
        self.assertEqual(sum(n["id"] == slot["id"] for n in notes), 1)
        char["time"]["current_hour"] = 14
        self.assertNotEqual(schedules.scheduled_location("博丽灵梦", 14, "博丽神社", char)[0], "人间之里")

    def test_early_wrong_site_expired_and_unagreed_do_not_meet(self):
        early = traveller(9)
        slot = promise(early)
        self.assertFalse(perform_travel(early, "人间之里").get("met"))
        self.assertEqual(slot["status"], "scheduled")
        self.assertFalse(perform_travel(early, "命莲寺").get("met"))
        self.assertEqual(slot["status"], "scheduled")
        early["time"]["current_hour"] = 14
        perform_travel(early, "人间之里")
        self.assertEqual(slot["status"], "missed")
        unaffiliated = traveller()
        request = create_appointment(unaffiliated, "十六夜咲夜", 1, 11, "人间之里")
        perform_travel(unaffiliated, "人间之里")
        self.assertEqual(request["status"], "proposed")
        self.assertFalse(unaffiliated["life_state"]["shared_experiences"])

    def test_custom_invitee_uses_the_same_location_in_services_and_sidebar(self):
        char = traveller()
        guest = {"id": "npc_custom_lamp", "name": "河岸试灯人", "location_name": "雾之湖"}
        char["custom_npcs"] = [guest]
        char["relationships_map"] = {guest["name"]: {}}
        item = promise(char, guest["name"])
        self.assertFalse(schedules.place_scheduled_npcs([guest], "雾之湖", 10.5, [guest], char))
        self.assertNotIn(guest["name"], _scene_present_npc_names(char, "雾之湖"))
        self.assertIn(guest["name"], _scene_present_npc_names(char, "人间之里"))
        self.assertEqual(perform_travel(char, "人间之里")["met"], [guest["name"]])
        self.assertEqual(item["status"], "completed")
        guest["active"] = False
        self.assertNotIn(guest["name"], _scene_present_npc_names(char, "人间之里"))
        self.assertFalse(schedules.place_scheduled_npcs([guest], "人间之里", 11, [], char))

    def test_a_conflicting_agent_invitation_does_not_create_a_second_body(self):
        char = traveller()
        slot = promise(char)
        char["agent_state"] = {"events": [
            {"kind": "invite", "status": "accepted", "hour": 11, "scene": "命莲寺",
             "actor_id": "npc_reimu", "target_id": "player", "id": "other_commitment"}
        ]}
        perform_travel(char, "人间之里")
        self.assertEqual(slot["status"], "scheduled")
        self.assertFalse(char["life_state"]["shared_experiences"])

    def test_recovery_respects_the_arrival_window_and_completed_meeting(self):
        char = traveller(6)
        slot = promise(char, scene="永远亭", hour=12)
        char["status"]["is_dead"] = True
        recover_from_defeat(char)
        self.assertEqual(slot["status"], "completed")
        self.assertEqual(char["life_state"]["shared_experiences"][-1]["id"], slot["id"])

    def test_only_one_schedule_lookup_per_shop_and_no_travel_scan_when_not_due(self):
        char = traveller()
        original = copy.deepcopy(char)
        with patch.object(schedules, "schedule_snapshot", wraps=schedules.schedule_snapshot) as lookup:
            self.assertIn("博丽灵梦", _scene_present_npc_names(char, "博丽神社"))
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(char, original)
        with patch("backend.services.world_economy_service._scene_present_npc_names") as scan:
            perform_travel(char, "人间之里")
        scan.assert_not_called()

    def test_previews_do_not_mutate_state_and_equal_actual_charges(self):
        for origin_hour, day, destination in (
            (8, 1, "博丽神社"), (10.5, 1, "人间之里"), (19, 1, "魔法之森"),
            (23.5, 14, "妖怪之山"), (23.5, 28, "人间之里"), (4.5, 9, "红魔馆"),
        ):
            for mode in ("base", "boots", "protected", "cap", "gm"):
                char = traveller(origin_hour)
                char["time"]["current_day"] = day
                if mode == "boots":
                    char["inventory_state"].update(items=[{"name": "轻便木屐", "quantity": 1}], equipped=["轻便木屐"])
                if mode == "protected":
                    char["player_state"].update({"结界共鸣": 80, "生存熟练度": 90})
                if mode == "cap":
                    char["player_state"].update({"疲劳": 99.5, "异变污染": 99})
                char["gm_mode"] = mode == "gm"
                baseline = copy.deepcopy(char)
                estimate = preview_travel(char, destination)
                self.assertEqual(baseline, char)
                actual = perform_travel(char, destination)
                with self.subTest(mode=mode, target=destination):
                    self.assertEqual(estimate["minutes"], actual["time_cost"] * 60)
                    self.assertEqual(estimate["fatigue"], actual["fatigue_delta"])
                    self.assertEqual(estimate["pollution"], actual.get("pollution_delta", 0))
                    if actual["moved"]:
                        self.assertEqual(estimate["arrival_day"], char["time"]["current_day"])
                        self.assertEqual(estimate["arrival_hour"], char["time"]["current_hour"])
                    if destination == "魔法之森":
                        self.assertEqual(estimate["pollution"], {"cap": 1, "protected": 0, "gm": 0}.get(mode, 2))

    def test_preview_performs_no_hidden_world_or_diary_update(self):
        char = traveller(23.5)
        with patch("backend.services.world_economy_service._advance_arrival_calendar") as spy:
            for _ in range(3):
                preview = preview_travel(char, "魔法之森")
                self.assertEqual(preview["minutes"], 60)
                self.assertEqual(preview["arrival_day"], 2)
                self.assertEqual(preview["arrival_hour"], .5)
                self.assertEqual(preview["pollution"], 2)
        spy.assert_not_called()
