import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend import world_manager as storage
from backend.services.life_simulation_service import register_event
from backend.services.relationship_dynamics_service import propose_relationship, record_shared_experience


class LifeAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {TOKEN_HEADER: SESSION_TOKEN}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory_patch = patch("backend.world_manager.get_characters_dir", return_value=Path(self.temp.name))
        self.directory_patch.start()
        self.addCleanup(self.directory_patch.stop)
        result = self.client.post("/api/ghost/create_character", headers=self.headers,
            json={"profile": {"name": "日常接口测试", "identity": "幻想乡原住民", "age": 25,
                               "background": "居住在博丽神社", "starting_location": "博丽神社"}})
        self.assertEqual(result.status_code, 200, result.text)
        self.identity = result.json()["character_id"]
        value = storage.load_character(self.identity)
        value["status"]["current_scene"] = "博丽神社"
        storage.save_character(self.identity, value)

    def command(self, **payload):
        return self.client.post("/api/ghost/life_command", headers=self.headers,
            json={"character_id": self.identity, **payload})

    def test_environment_and_dialogue_use_same_battle_boundary(self):
        import json
        from unittest.mock import AsyncMock

        value = storage.load_character(self.identity)
        value["player_state"]["灵力"] = 50
        storage.save_character(self.identity, value)
        common = {"character_id": self.identity, "scene": "博丽神社", "player_name": "日常接口测试",
                  "history": [], "scene_npcs": [{"id": "npc_reimu", "name": "博丽灵梦"}]}
        for i, (endpoint, text) in enumerate((
            ("environment_interact", "识破商人的谎言，继续询问价格"),
            ("npc_dialogue", "向灵梦请教如何发起符卡对决"),
            ("environment_interact", "在商店门口向博丽灵梦展开符卡对决"),
            ("npc_dialogue", "【语言】我认输"),
        )):
            payload = {**common, "turn_id": f"{self.identity}-edge-{i}"}
            response = dict(description="巫女朝你点点头。", time_cost=0.25, task_updates=[], memory_updates=[])
            if endpoint == "npc_dialogue":
                payload.update(npc_id="npc_reimu", npc_name="博丽灵梦", user_input=text)
                response.update(exit_dialogue=False)
            else:
                payload.update(user_input={"action": text, "speech": ""})
            with patch("backend.services.turn_workflow.call_ai_async", new=AsyncMock(return_value=json.dumps(response))):
                r = self.client.post("/api/ghost/" + endpoint, headers=self.headers, json=payload)
            self.assertEqual(r.status_code, 200, r.text)
            saved = storage.load_character(self.identity)
            self.assertFalse(saved.get("duel_preparation"))
            self.assertEqual(bool(saved.get("active_duel")), i == 2)
            if i < 2:
                self.assertEqual(saved["player_state"]["灵力"], 50)
            if i == 3:
                self.assertEqual(r.json()["spellcard_result"]["outcome"], "体面认输")

    def test_activity_duplicate_command_preserves_exact_rewards(self):
        payload = {"command": "activity", "target": "shrine_work", "operation_id": "same-activity"}
        first = self.command(**payload)
        self.assertEqual(first.status_code, 200, first.text)
        before = copy.deepcopy(storage.load_character(self.identity))
        second = self.command(**payload)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(storage.load_character(self.identity), before)
        self.assertEqual(first.json()["life"]["experiences"], second.json()["life"]["experiences"])
        wrong = self.command(**{**payload, "target": "fishing"})
        self.assertEqual(wrong.status_code, 409)

    def test_local_suggestion_is_bounded_and_follows_available_activities(self):
        loaded = self.client.post("/api/ghost/load_character", headers=self.headers,
            json={"character_id": self.identity}).json()
        self.assertEqual(loaded["local_activity"], {"id": "shrine_work", "title": "神社帮工", "scene": "博丽神社"})
        value = storage.load_character(self.identity)
        value["status"]["current_scene"] = "人间之里"
        value.update(inventory_state={"items": [], "capacity": 1, "currency": 300}, resources={}, inventory=[])
        storage.save_character(self.identity, value)
        view = self.client.get(f"/api/ghost/character/{self.identity}?view=state", headers=self.headers).json()
        self.assertIsNone(view["local_activity"])
        self.assertNotIn("life_state", view)
        buy = self.client.post("/api/ghost/world_service_action", headers=self.headers,
            json={"character_id": self.identity, "action": "buy_item", "item_id": "village_ingredient",
                  "operation_id": "buy-one"})
        self.assertEqual(buy.json()["character"]["local_activity"]["id"], "cooking")
        lunch = self.command(command="activity", target="cooking", operation_id="cook-one")
        self.assertIsNone(lunch.json()["character"]["local_activity"])

    def test_buy_31st_ingredient_then_cook_and_retry(self):
        value = storage.load_character(self.identity)
        value["status"]["current_scene"] = "人间之里"
        value["time"].update(current_day=1, current_hour=10, chapter_time_remaining=40, anomaly_state="active")
        value["player_state"]["疲劳"] = 0
        value.update(inventory_state={"items": [{"name": "食材", "quantity": 30}], "capacity": 30,
                                       "currency": 300}, resources={}, inventory=[])
        storage.save_character(self.identity, value)
        purchase = self.client.post("/api/ghost/world_service_action", headers=self.headers,
            json={"character_id": self.identity, "action": "buy_item", "item_id": "village_ingredient",
                  "operation_id": "buy-31"})
        self.assertEqual(purchase.status_code, 200, purchase.text)
        before = storage.load_character(self.identity)
        self.assertEqual(before["inventory_state"]["items"][0]["quantity"], 31)
        payload = dict(command="activity", target="cooking", operation_id="prepare-lunch")
        cook = self.command(**payload)
        self.assertEqual(cook.status_code, 200, cook.text)
        after = storage.load_character(self.identity)
        self.assertEqual({i["name"]: i["quantity"] for i in after["inventory_state"]["items"]},
                         {"食材": 30, "便当": 1})
        self.assertEqual(after["inventory_state"]["currency"], before["inventory_state"]["currency"])
        self.assertEqual(after["time"]["current_hour"], 10.5)
        self.assertEqual(after["time"]["chapter_time_remaining"], 39.5)
        self.assertEqual(after["player_state"]["疲劳"], 3)
        self.assertEqual(self.command(**payload).status_code, 200)
        self.assertEqual(storage.load_character(self.identity), after)

    def test_no_room_for_output_rejects_before_consuming_anything(self):
        value = storage.load_character(self.identity)
        value["status"]["current_scene"] = "人间之里"
        value["inventory_state"].update(capacity=1, items=[{"name": "食材", "quantity": 2}])
        storage.save_character(self.identity, value)
        before = storage.load_character(self.identity)
        response = self.command(command="activity", target="cooking", operation_id="packed")
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("行囊已满", response.text)
        self.assertEqual(storage.load_character(self.identity), before)

    def test_wrong_location_and_missing_materials_leave_state_unchanged(self):
        before = storage.load_character(self.identity)
        blocked = self.command(command="activity", target="cooking", operation_id="wrong-place")
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(storage.load_character(self.identity), before)

    def test_event_abandon_and_resume_moves_only_its_own_task(self):
        value = storage.load_character(self.identity)
        register_event(value, {"id": "event-api", "title": "神社来访", "scene": "博丽神社"})
        storage.save_character(self.identity, value)
        joined = self.command(command="event", target="event-api", choice="participate", operation_id="join")
        self.assertEqual(joined.status_code, 200, joined.text)
        tasks = storage.load_tasks(self.identity)
        task_id = joined.json()["life"]["events"][0]["task_id"]
        self.assertIn(task_id, {item["id"] for item in tasks["active_tasks"]})
        self.command(command="event", target="event-api", choice="abandon", operation_id="pause")
        tasks = storage.load_tasks(self.identity)
        self.assertNotIn(task_id, {item["id"] for item in tasks["active_tasks"]})
        self.assertIn(task_id, {item["id"] for item in tasks["suspended_tasks"]})
        self.command(command="event", target="event-api", choice="participate", operation_id="resume")
        tasks = storage.load_tasks(self.identity)
        self.assertEqual(sum(item["id"] == task_id for item in tasks["active_tasks"]), 1)

    def test_relationship_acceptance_is_durable_and_idempotent(self):
        value = storage.load_character(self.identity)
        value["relationship_progress"]["雾雨魔理沙"] = {"score": 95, "stage": "亲密"}
        for identity in ("a", "b", "c"):
            record_shared_experience(value, "雾雨魔理沙", identity)
        proposal = propose_relationship(value, ["雾雨魔理沙"])
        storage.save_character(self.identity, value)
        accepted = self.command(command="relationship", target=proposal["id"], choice="accept", operation_id="accept")
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["character"]["relationships_map"]["雾雨魔理沙"], "恋人")
        repeated = self.command(command="relationship", target=proposal["id"], choice="accept", operation_id="accept")
        self.assertEqual(repeated.status_code, 200)
        saved = storage.load_character(self.identity)
        self.assertNotEqual(saved["relationship_boundaries"]["雾雨魔理沙"].get("mature"), "open")

    def test_branch_restore_does_not_copy_future_activity_rewards(self):
        value = storage.load_character(self.identity)
        snapshot = storage.create_character_snapshot(self.identity, value, label="日常前", force=True)
        self.command(command="activity", target="shrine_work", operation_id="after-snapshot")
        original = storage.load_character(self.identity)
        restored = self.client.post("/api/ghost/snapshots/restore", headers=self.headers, json={
            "character_id": self.identity, "snapshot_id": snapshot["snapshot_id"], "branch": True})
        self.assertEqual(restored.status_code, 200, restored.text)
        branch_id = restored.json()["character_id"]
        branch = storage.load_character(branch_id)
        self.assertEqual(branch["life_state"]["activities"], [])
        self.assertNotEqual(branch["inventory_state"]["currency"], original["inventory_state"]["currency"])
        self.assertEqual(storage.load_character(self.identity)["life_state"], original["life_state"])

    def test_life_endpoints_require_session_and_validate_numbers(self):
        self.assertEqual(self.client.get(f"/api/ghost/life?character_id={self.identity}").status_code, 403)
        result = self.command(command="appointment", target="博丽灵梦", scene="博丽神社", day=0, hour=24)
        self.assertEqual(result.status_code, 422)


if __name__ == "__main__":
    unittest.main()
