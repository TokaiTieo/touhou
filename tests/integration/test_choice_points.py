"""Named routes survive the automatic history window and are safe to fork twice."""

from unittest.mock import patch
from uuid import uuid4

from backend import world_manager as storage
from tests.integration.traveller import RouteAPICase


class ChoicePointTests(RouteAPICase):
    def point(self, label="手札", **extra):
        current = self.load()
        plan = {"revision": current["state_revision"], "epoch": current.get("timeline_epoch", "")}
        return {"character_id": self.cid, "label": label, "plan": plan, "operation_id": uuid4().hex, **extra}

    def post(self, path, body, status=200):
        response = self.client.post("/api/ghost/snapshots/" + path, headers=self.headers, json=body)
        self.assertEqual(response.status_code, status, response.text[:180])
        return response.json()

    def rows(self):
        return self.read("/api/ghost/snapshots")["snapshots"]

    def test_chosen_slot_survives_forty_automatic_saves(self):
        body = self.point("一钱的休息日")
        node = self.post("create", body)["snapshot"]
        for index in range(42):
            storage.create_character_snapshot(self.cid, self.load(), label=f"自动节点 {index}", force=True)
        rows = self.rows()
        self.assertIn(node, rows)
        self.assertEqual(len(rows), 41)
        self.assertEqual(rows[0]["label"], "自动节点 41")
        self.assertEqual(rows[-2]["label"], "自动节点 2")
        self.assertTrue(node["manual"])
        self.assertEqual(self.load()["state_revision"], body["plan"]["revision"])

    def test_manual_rollover_and_retry_are_separate_from_auto_history(self):
        with patch.object(storage, "MAX_CHARACTER_SNAPSHOTS", 2):
            storage.create_character_snapshot(self.cid, self.load(), label="出门前", force=True)
            body = self.point("弹幕前")
            first = self.post("create", body)["snapshot"]
            self.assertEqual(first, self.post("create", body)["snapshot"])
            self.assertEqual(first, self.post("create", self.point("弹幕前"))["snapshot"])
            self.post("create", self.point("取景前"))
            self.post("create", self.point("开盒前"))
            rows = self.rows()
            self.assertEqual([r["label"] for r in rows if r.get("manual")], ["开盒前", "取景前"])
            self.assertIn("出门前", [r["label"] for r in rows if not r.get("manual")])
            self.assertNotIn(first, rows)

    def test_damaged_tasks_or_marker_must_not_be_treated_as_saved(self):
        body = self.point("天亮以前")
        path = storage.get_tasks_path(self.cid)
        original = path.read_bytes() if path.exists() else b'{}'
        before = self.rows()
        for corrupt in (b'{', b'[]', b'{"active_tasks":123}', b'\xff\x00'):
            path.write_bytes(corrupt)
            self.post("create", body, 422)
            self.assertEqual(path.read_bytes(), corrupt)
            self.assertEqual(before, self.rows())
        path.write_bytes(original)
        marker = self.post("create", body)["snapshot"]
        path = storage.get_character_snapshots_dir(self.cid) / (marker["snapshot_id"] + ".json")
        bad = b'{"metadata": [1], "character":{}}'
        path.write_bytes(bad)
        self.post("create", body, 422)
        self.assertEqual(path.read_bytes(), bad)

    def test_stale_window_cannot_label_a_different_timeline(self):
        body = self.point()
        self.trip("雾之湖")
        before = self.rows()
        self.post("create", body, 409)
        self.post("create", self.point(plan=dict(body["plan"], epoch="stale", revision=self.load()["state_revision"])), 409)
        self.assertEqual(before, self.rows())
        self.assertEqual(self.load()["status"]["current_scene"], "雾之湖")

    def test_retried_branch_returns_same_advanced_save_without_rewinding_or_duplicating(self):
        original = self.cid
        point = self.post("create", self.point("火花绽放前"))["snapshot"]
        self.trip("雾之湖")
        request = {"character_id": original, "snapshot_id": point["snapshot_id"], "branch": True,
                   "branch_name": "另一盏灯", "operation_id": uuid4().hex}
        child = self.post("restore", request)
        self.cid = child["character_id"]
        self.assertNotEqual(self.cid, original)
        self.assertEqual(self.load()["status"]["current_scene"], "博丽神社")
        self.trip("人间之里")
        evolved = self.load()
        self.assertEqual(self.post("restore", request)["character_id"], self.cid)
        self.assertEqual(self.load()["state_revision"], evolved["state_revision"])
        self.assertEqual(self.load()["status"]["current_scene"], "人间之里")
        self.assertEqual(storage.load_character(original)["status"]["current_scene"], "雾之湖")
        self.post("restore", dict(request, branch_name="另一个名字"), 409)
        other = self.post("restore", dict(request, operation_id=uuid4().hex))
        self.assertNotIn(other["character_id"], [self.cid, original])
        self.assertNotEqual(storage.load_character(other["character_id"])["timeline_epoch"], evolved["timeline_epoch"])
