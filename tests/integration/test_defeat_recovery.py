"""A second window must not choose another hospital or charge the player twice."""

from uuid import uuid4

from backend import world_manager as storage
from tests.integration.traveller import RouteAPICase


class RecoveryTests(RouteAPICase):
    def test_fainting_revision_and_timeline_must_match_even_on_retry(self):
        fallen = self.load()
        fallen["status"].update(current_scene="雾之湖", is_dead=True)
        fallen["inventory_state"]["currency"] = 100
        fallen["player_state"]["受伤"] = 100
        storage.save_character(self.cid, fallen)
        before = self.load()
        cursor = {"revision": before["state_revision"], "epoch": before.get("timeline_epoch", "")}
        request = {"character_id": self.cid, "operation_id": uuid4().hex, "destination": "永远亭", "plan": cursor}

        def send(data):
            return self.client.post("/api/ghost/recover_defeat", json=data, headers=self.headers)

        for wrong in (dict(cursor, epoch="another"), dict(cursor, revision=cursor["revision"] - 1)):
            self.assertEqual(send(dict(request, plan=wrong, operation_id=uuid4().hex)).status_code, 409)
        self.assertEqual(self.load()["state_revision"], before["state_revision"])
        saved = send(request)
        self.assertEqual(saved.status_code, 200, saved.text[:120])
        body = saved.json()
        self.assertEqual(body["recovery"]["hours_elapsed"], 6)
        self.assertIn("六小时", body["recovery"]["narration"])
        self.assertEqual(send(request).json(), body)
        self.assertEqual(send(dict(request, plan=dict(cursor, epoch="changed"))).status_code, 409)
        self.assertEqual(send(dict(request, operation_id=uuid4().hex, destination="博丽神社")).status_code, 409)
        after = self.load()
        self.assertFalse(after["status"]["is_dead"])
        self.assertEqual(after["state_revision"], before["state_revision"] + 1)
        self.assertEqual(after["status"]["current_scene"], "永远亭")
        self.assertEqual(after["inventory_state"]["currency"], 85)
        self.assertEqual(len(after["conversation_history"]), len(before["conversation_history"]) + 1)
        self.assertEqual(after["conversation_history"][-1]["content"], body["recovery"]["narration"])
