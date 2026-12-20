"""Long travel preserves durable command results while snapshots start fresh timelines."""

import json
import uuid
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.snapshot_service import load_snapshot, snapshot_signature
from tests.integration.traveller import TravellerAPICase


class TravelReceiptTests(TravellerAPICase):
    def move(self, request):
        response = self.client.post("/api/ghost/travel", json=request, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def request(self, target):
        return dict(character_id=self.cid, target_scene=target, operation_id=uuid.uuid4().hex)

    def test_active_window_keeps_original_receipts_but_forked_timeline_starts_clean(self):
        first = self.request("人间之里")
        response = self.move(first)
        for scene in ("雾之湖", "红魔馆", "博丽神社"):
            self.move(self.request(scene))
        original = storage.load_character(self.cid)
        self.assertEqual(len(original["command_receipts"]), 4)
        meta = storage.create_character_snapshot(self.cid, original, label="停在门前", force=True)
        path = storage.get_character_snapshots_dir(self.cid)
        snap = load_snapshot(path, meta["snapshot_id"])
        self.assertEqual(snap["character"], {**original, "command_receipts": []})
        self.assertEqual(meta["signature"], snapshot_signature(snap["character"], snap["tasks"]))
        self.assertEqual(len(original["command_receipts"]), 4)
        fork = storage.restore_character_snapshot(self.cid, meta["snapshot_id"], branch=True)
        duplicate = storage.load_character(fork["character_id"])
        self.assertEqual(duplicate["command_receipts"], [])
        self.assertNotEqual(original.get("timeline_epoch"), duplicate["timeline_epoch"])
        self.assertEqual(duplicate["status"]["current_scene"], "博丽神社")
        self.assertEqual(self.move(first), response)
        self.assertEqual(original, storage.load_character(self.cid))

    def test_interrupted_write_replays_complete_receipts_before_any_retry(self):
        self.check_interrupted_commit()

    def test_interruption_hits_the_same_file_through_a_directory_alias(self):
        # Exercise an alternate spelling even when 8.3 names are disabled.
        root = storage.get_characters_dir()
        via = root / "临时别名"
        via.mkdir()
        alias = via / ".."
        self.assertNotEqual(alias, root.resolve())
        self.assertTrue(alias.samefile(root))
        with patch.object(storage, "get_characters_dir", return_value=alias):
            self.check_interrupted_commit()

    def check_interrupted_commit(self):
        first = self.request("雾之湖")
        first_receipt = self.move(first)
        before = storage.load_character(self.cid)
        write = storage._atomic_json_write
        target = (storage.get_characters_dir() / (self.cid + ".json")).resolve()
        journal = target.parent / "_transactions" / target.name
        self.assertFalse(journal.exists())

        def crash(path, data):
            if path.resolve() == target:
                raise OSError("interrupted between journal and main save")
            write(path, data)

        trip = self.request("红魔馆")
        with patch.object(storage, "_atomic_json_write", side_effect=crash):
            with self.assertRaisesRegex(OSError, "interrupted between journal and main save"):
                self.client.post("/api/ghost/travel", json=trip, headers=self.headers)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), before)
        pending = json.loads(journal.read_text(encoding="utf-8"))
        self.assertEqual(pending["character"]["status"]["current_scene"], "红魔馆")
        after = storage.load_character(self.cid)
        self.assertFalse(journal.exists())
        self.assertEqual(pending["character"]["command_receipts"], after["command_receipts"])
        self.assertEqual(after["state_revision"], before["state_revision"] + 1)
        self.assertEqual(after["status"]["current_scene"], "红魔馆")
        self.assertEqual(self.move(trip), after["command_receipts"][-1]["result"])
        self.assertEqual(self.move(first), first_receipt)
        self.assertEqual(after, storage.load_character(self.cid))

    def test_large_receipts_use_compact_but_standard_json(self):
        value = storage.load_character(self.cid)
        value["command_receipts"] = [
            {"id": str(i), "fingerprint": "test", "result": {"character": {"stats": list(range(65))}}}
            for i in range(60)
        ]
        storage.save_turn_bundle(self.cid, value, storage.load_tasks(self.cid))
        raw = (storage.get_characters_dir() / (self.cid + ".json")).read_text(encoding="utf-8")
        self.assertEqual(json.loads(raw), value)
        self.assertEqual(storage.load_character(self.cid), value)
        self.assertLessEqual(len(raw), len(json.dumps(value, ensure_ascii=False)))
