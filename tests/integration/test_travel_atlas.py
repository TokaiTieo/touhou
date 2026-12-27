import uuid
from unittest.mock import patch

from backend import world_manager as storage
from backend.services import travel_atlas
from tests.integration.traveller import TravellerAPICase

URL = "/api/ghost/locations/atlas"


class TravelAtlasTests(TravellerAPICase):
    def setUp(self):
        super().setUp()
        value = storage.load_character(self.cid)
        value["status"]["current_scene"] = "人间之里"
        value["time"].update(current_day=2, current_hour=16.5, chapter_time_remaining=48)
        value["incident_state"] = {}
        value["unlocked_locations"] = {"红魔馆": {"status": "entered"}, "地狱": {"status": "open"}}
        storage.save_character(self.cid, value)

    def read(self, cid=None):
        response = self.client.get(URL, params={"character_id": cid or self.cid}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        page = response.json()
        return page, {place["name"]: place for place in page["locations"]}

    def trip(self, page, scene, operation_id=None):
        return self.client.post("/api/ghost/travel", headers=self.headers, json={
            "character_id": self.cid, "target_scene": scene, "retreat_duel": False,
            "operation_id": operation_id or uuid.uuid4().hex,
            "plan": {k: page[k] for k in ("revision", "epoch")},
        })

    def test_read_is_private_side_effect_free_and_batched(self):
        before = storage.load_character(self.cid)
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        self.assertEqual(self.client.get(URL, params={"character_id": "unknown"}, headers=self.headers).status_code, 404)
        with patch.object(travel_atlas, "schedule_snapshot", wraps=travel_atlas.schedule_snapshot) as tables, \
                patch.object(travel_atlas, "scheduled_location", wraps=travel_atlas.scheduled_location) as locate:
            page, sites = self.read()
        self.assertEqual(tables.call_count, 1)
        self.assertGreater(locate.call_count, 94)
        self.assertLessEqual(locate.call_count, 94 * 3)
        self.assertEqual((len(page["regions"]), len(sites)), (5, 20))
        self.assertEqual(page["current"], "人间之里")
        self.assertEqual({name for name, p in sites.items() if p["visited"]}, {"人间之里", "红魔馆"})
        self.assertEqual(sites["人间之里"]["minutes"], 0)
        self.assertEqual(sites["地狱"]["minutes"], 60)
        self.assertEqual(storage.load_character(self.cid), before)
        self.assertNotIn("conversation_history", page)
        self.assertNotIn("life_state", page)

    def test_empty_midday_scene_does_not_display_people_working_elsewhere(self):
        from backend.services.world_economy_service import _scene_present_npc_names

        save = storage.load_character(self.cid)
        scene = "后户之国"
        save["status"]["current_scene"] = scene
        save["time"].update(current_day=47, current_hour=10)
        storage.save_character(self.cid, save)
        _, places = self.read()

        def people(where):
            reply = self.client.get("/api/ghost/npcs/by_scene/" + where,
                                    params={"character_id": self.cid}, headers=self.headers)
            self.assertEqual(reply.status_code, 200)
            return {row["name"] for row in reply.json()["npcs"]}

        self.assertEqual(places[scene]["expected"], [])
        self.assertEqual(people(scene), _scene_present_npc_names(save, scene))
        self.assertEqual(people(scene), set())
        self.assertIn("摩多罗隐岐奈", people("博丽神社"))
        self.assertIn("尔子田里乃", people("人间之里"))
        self.assertTrue({"尔子田里乃", "摩多罗隐岐奈"} <= people("博丽与人里"))
        self.assertNotIn("摩多罗隐岐奈", people("地底与异界"))

    def test_forecast_catches_person_leaving_at_dusk(self):
        _, sites = self.read()
        shrine = sites["博丽神社"]
        self.assertEqual((shrine["minutes"], shrine["arrival_hour"]), (30, 17))
        self.assertIn("博丽灵梦", shrine["leaving"])
        self.assertNotIn("博丽灵梦", shrine["expected"])
        self.assertIn("雾雨魔理沙", shrine["expected"])
        self.assertIn("神社帮工", shrine["activities"])

    def test_private_schedules_confirmed_meetings_and_midnight(self):
        value = storage.load_character(self.cid)
        value["time"]["current_hour"] = 23.5
        value["custom_locations"] = [{"id": "port", "name": "私家渡口"}]
        value["custom_npcs"] = [{"id": "owner", "name": "阿渡", "location_name": "私家渡口",
                                 "profile": {"background": "未公开的身世"}},
                                {"id": "ghost", "name": "离船人", "location_name": "私家渡口", "active": False}]
        value["life_state"]["appointments"] = [
            {"status": "scheduled", "npc_name": "博丽灵梦", "scene": "私家渡口", "hour": 48},
            {"status": "scheduled", "npc_name": "雾雨魔理沙", "scene": "雾之湖", "hour": 46},
            {"status": "proposed", "npc_name": "东风谷早苗", "scene": "私家渡口", "hour": 48},
        ]
        storage.save_character(self.cid, value)
        page, sites = self.read()
        port = sites["私家渡口"]
        self.assertEqual((port["arrival_day"], port["arrival_hour"]), (3, 0.5))
        self.assertIn("阿渡", port["expected"])
        self.assertNotIn("离船人", port["expected"])
        self.assertIn("博丽灵梦", port["expected"])
        self.assertNotIn("未公开的身世", str(page))
        self.assertEqual(port["meetings"], [
            {"name": "博丽灵梦", "day": 3, "hour": 0, "remaining": 2.5, "late": False}
        ])
        self.assertTrue(sites["雾之湖"]["meetings"][0]["late"])
        fresh, locations = self.read(self.create())
        self.assertNotIn("私家渡口", locations)
        self.assertNotIn("阿渡", str(fresh))

    def test_retry_keeps_existing_lantern_milestone(self):
        from backend.services.lantern import story
        value = storage.load_character(self.cid)
        value["life_state"]["lantern_trail"] = story.initial()
        storage.save_character(self.cid, value)
        page, _ = self.read()
        self.assertEqual(page["lantern"]["stage"], "invitation")
        operation = uuid.uuid4().hex
        first = self.trip(page, "命莲寺", operation).json()
        again = self.trip(page, "命莲寺", operation).json()
        self.assertEqual(again["character"]["lantern"], first["character"]["lantern"])
        self.assertEqual(again["character"]["lantern"]["stage"], "invitation")

    def test_plan_equals_receipt_and_retries_only_charge_once(self):
        page, sites = self.read()
        scene = "守矢神社"
        plan = sites[scene]
        operation = uuid.uuid4().hex
        response = self.trip(page, scene, operation)
        self.assertEqual(response.status_code, 200, response.text)
        receipt = response.json()["travel"]
        self.assertEqual(receipt["time_cost"] * 60, plan["minutes"])
        self.assertEqual(receipt["fatigue_delta"], plan["fatigue"])
        self.assertEqual(receipt["pollution_delta"], plan["pollution"])
        with patch("backend.world_manager.write_upgrade_artifacts") as upgrade:
            after = storage.load_character(self.cid)
            self.assertEqual(upgrade.call_count, 0)
        self.assertEqual(after["state_revision"], page["revision"] + 1)
        self.assertEqual(after["state_revision"], response.json()["character"]["state_revision"])
        self.assertEqual(after["conversation_history"][-1]["message_id"], receipt["message_id"])
        retry = self.trip(page, scene, operation)
        self.assertEqual(retry.json()["travel"], receipt)
        self.assertEqual(retry.json()["character"]["history_total"], response.json()["character"]["history_total"])
        self.assertEqual(retry.json(), response.json())
        self.assertEqual(storage.load_character(self.cid), after)
        updated, sites = self.read()
        self.assertEqual((updated["day"], updated["hour"]), (plan["arrival_day"], plan["arrival_hour"]))
        self.assertTrue(sites[scene]["visited"])
        self.assertEqual(self.trip(page, "红魔馆").status_code, 409)
        self.assertEqual(self.trip({**updated, "epoch": "old-history"}, "红魔馆").status_code, 409)
        self.assertEqual(storage.load_character(self.cid), after)
