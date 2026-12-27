"""Compare ordinary travel, both signposted routes and the actual rolled-over arrival."""

from uuid import uuid4

from backend import world_manager as storage
from tests.integration.test_waymarks_api import WaymarkCase
from tests.integration.traveller import ATLAS
from tests.unit.test_waymark_folds import solution


class Crossroads(WaymarkCase):
    def lay(self, key, mode, pick=0):
        self.seek(key, pick)
        row = self.act(key, "meet")
        result = self.act(key, "join", folds=solution(row["diagram"], mode))
        self.assertEqual(result["link"]["mode"], mode)
        return result

    def preview(self, key, destination):
        atlas = self.read(ATLAS)
        place = next(p for p in atlas["locations"] if p["name"] == destination)
        self.assertEqual(place["shortcut"]["link"]["id"], key)
        payload = {"character_id": self.cid, "waymark": key, "target_scene": destination,
                   "plan": {k: atlas[k] for k in ("revision", "epoch")}, "operation_id": uuid4().hex,
                   "retreat_duel": False}
        return place, payload

    def via(self, payload, status=200):
        res = self.client.post("/api/ghost/travel", headers=self.headers, json=payload)
        self.assertEqual(res.status_code, status, res.text[:240])
        return res.json().get("travel")

    def cross(self, key, destination):
        place, payload = self.preview(key, destination)
        estimate = place["shortcut"]
        receipt = self.via(payload)
        saved = self.load()
        self.assertEqual(receipt["via"], estimate["link"])
        self.assertIn(receipt["via"]["title"], receipt["travel_note"])
        self.assertEqual(receipt["time_cost"] * 60, estimate["minutes"])
        self.assertEqual(receipt["fatigue_delta"], estimate["fatigue"])
        self.assertEqual(receipt["pollution_delta"], estimate["pollution"])
        self.assertEqual(saved["time"]["current_hour"], estimate["arrival_hour"])
        self.assertEqual(saved["time"]["current_day"], estimate["arrival_day"])
        self.assertEqual(saved["status"]["current_scene"], destination)
        self.assertEqual(self.via(payload), receipt)
        self.assertEqual(saved, self.load())
        return receipt


class RoadTravel(Crossroads):
    def test_both_modes_both_directions_and_optional_ordinary_travel(self):
        for i, mode in enumerate(("wind", "shade")):
            with self.subTest(mode=mode):
                if i:
                    self.cid = self.create()
                self.trip("魔法之森")
                key = "moss.0"
                row = self.lay(key, mode)
                destination = row["route"]["destination"]
                if self.read()["current"] != row["scene"]:
                    self.trip(row["scene"])
                self.assertNotIn("first_crossing", self.trip(destination)["travel"])
                self.assertNotIn("first", self.row(self.read(), key))
                night = self.load()
                night["player_state"].update(疲劳=0, 异变污染=0, 结界共鸣=20)
                night["time"].update(current_hour=23.75)
                storage.save_character(self.cid, night)
                page, _ = self.preview(key, row["scene"])
                self.assertEqual(page["pollution"], 2)
                alt = page["shortcut"]
                self.assertEqual(alt["pollution"], (2, 0)[i])
                self.assertEqual(alt["minutes"], (15, 30)[i])
                self.assertEqual(alt["arrival_hour"], (0, 0.25)[i])
                self.assertEqual(alt["arrival_day"], night["time"]["current_day"] + 1)
                self.assertEqual(alt["fatigue"] > 0, mode == "wind")
                self.assertFalse(alt["link"]["used"])
                crossed = self.cross(key, row["scene"])
                self.reopen()
                after = self.row(self.read(), key)
                self.assertEqual(after["first"]["scene"], row["scene"])
                self.assertEqual(after["news"], crossed["first_crossing"])
                self.assertIn(after["news"], crossed["travel_note"])
                self.assertNotIn("first_crossing", self.cross(key, destination))
                self.assertEqual(self.row(self.read(), key)["first"], after["first"])
                self.assertTrue(self.read(ATLAS)["roads"][0]["used"])

    def test_route_requires_a_real_plan_and_link_and_may_not_escape_a_duel(self):
        key = self.edition()
        row = self.lay(key, "wind")
        self.trip(row["scene"])
        dest = row["route"]["destination"]
        before = self.load()
        _, req = self.preview(key, dest)
        for changes, code in (({"operation_id": ""}, 422), ({"plan": None}, 422),
                              ({"plan": {**req["plan"], "epoch": "other"}}, 409),
                              ({"waymark": "moss.0"}, 400), ({"waymark": "touhou_rift.1"}, 400),
                              ({"target_scene": row["scene"]}, 400), ({"target_scene": "红魔馆"}, 400)):
            self.via({**req, **changes}, code)
        self.assertEqual(before, self.load())
        self.trip("红魔馆")
        self.via(req, 409)
        self.assertFalse(any("shortcut" in p for p in self.read(ATLAS)["locations"]))
        self.trip(row["scene"])
        for field, value in (("active_duel", {"status": "active"}), ("status", {"is_dead": True})):
            record = self.load()
            record["active_duel"] = None
            record[field] = {**(record.get(field) or {}), **value}
            storage.save_character(self.cid, record)
            saved = self.load()
            _, cmd = self.preview(key, dest)
            self.via({**cmd, "retreat_duel": True}, 400)
            self.assertEqual(saved, self.load())
        storage.save_character(self.cid, before)
        _, data = self.preview(key, dest)
        self.via(data)
        self.via({**data, "waymark": None}, 409)
        self.assertEqual(self.read()["current"], dest)
