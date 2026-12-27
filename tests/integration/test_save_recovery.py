"""Keep a pending trip intact until *both* halves of its save are readable."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

from backend import world_manager as storage
from tests.integration.traveller import TravellerAPICase


class PendingTripTests(TravellerAPICase):
    def setUp(self):
        super().setUp()
        self.root = storage.get_characters_dir().resolve()
        self.main = self.root / (self.cid + ".json")
        self.tasks = storage.get_tasks_path(self.cid)
        self.journal = self.root / "_transactions" / self.main.name
        self.request = {"character_id": self.cid, "target_scene": "雾之湖", "operation_id": uuid.uuid4().hex}
        self.before = storage.load_character(self.cid)
        self.before_tasks = storage.load_tasks(self.cid)

    def travel(self):
        return self.client.post("/api/ghost/travel", json=self.request, headers=self.headers)

    @contextmanager
    def busy(self, file):
        write = storage._atomic_json_write

        def blocked(path, data):
            if path.resolve() == file:
                raise PermissionError(f"test sharing violation at {path}")
            return write(path, data)

        with patch.object(storage, "_atomic_json_write", side_effect=blocked):
            yield

    def interrupt(self, file):
        with self.busy(file), self.assertRaises(PermissionError):
            self.travel()
        return self.journal.read_bytes()

    def assert_recovered(self):
        saved = storage.load_character(self.cid)
        self.assertEqual(saved["status"]["current_scene"], self.request["target_scene"])
        self.assertEqual(saved["state_revision"], self.before["state_revision"] + 1)
        tasks = storage.load_tasks(self.cid)
        self.assertEqual(tasks["state_revision"], self.before_tasks["state_revision"] + 1)
        self.assertFalse(self.journal.exists())
        response = self.travel()
        self.assertEqual(response.status_code, 200, response.text[:160])
        self.assertEqual(response.json(), saved["command_receipts"][-1]["result"])
        self.assertEqual(storage.load_character(self.cid), saved)
        self.assertEqual(storage.load_tasks(self.cid), tasks)

    def test_repeated_failure_keeps_exact_journal_and_returns_retryable_error(self):
        pending = self.interrupt(self.main)
        with self.busy(self.main):
            retry = self.travel()
            self.assertEqual(retry.status_code, 503, retry.text[:160])
            self.assertIn("重试", retry.json()["detail"])
            self.assertNotIn(str(self.root), retry.text)
            with self.assertRaises(OSError):
                storage.load_character(self.cid)
        self.assertEqual(self.journal.read_bytes(), pending)
        self.assertEqual(json.loads(self.main.read_bytes()), self.before)
        self.assert_recovered()

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_open_file_prevents_replacement_until_the_handle_closes(self):
        with self.main.open("rb") as held:
            with self.assertRaises(PermissionError):
                self.travel()
            pending = self.journal.read_bytes()
            with self.assertRaises(OSError):
                storage.load_character(self.cid)
            self.assertEqual(self.journal.read_bytes(), pending)
            self.assertEqual(json.load(held), self.before)
        self.assert_recovered()

    def test_reading_tasks_first_cannot_expose_a_half_written_trip(self):
        pending = self.interrupt(self.tasks)
        with self.busy(self.tasks), self.assertRaises(OSError):
            storage.load_tasks(self.cid)
        self.assertEqual(self.journal.read_bytes(), pending)
        self.assertEqual(storage.load_tasks(self.cid), json.loads(pending)["tasks"])
        self.assertFalse(self.journal.exists())
        self.assert_recovered()

    def check_writer(self, write):
        pending = self.interrupt(self.main)
        with self.busy(self.main), self.assertRaises(OSError):
            write()
        self.assertEqual(self.journal.read_bytes(), pending)
        with self.assertRaises(storage.StaleTurnError):
            write()
        self.assert_recovered()

    def test_direct_character_save_cannot_bypass_recovery(self):
        self.check_writer(lambda: storage.save_character(self.cid, self.before))

    def test_direct_task_save_cannot_bypass_recovery(self):
        self.check_writer(lambda: storage.save_tasks(self.cid, self.before_tasks))

    def test_a_second_bundle_cannot_replace_an_incomplete_one(self):
        self.check_writer(lambda: storage.save_turn_bundle(self.cid, self.before, self.before_tasks))

    def test_unreadable_main_does_not_roll_back_to_a_snapshot(self):
        before = self.main.read_bytes()
        read = Path.read_text
        failed = False

        def blocked(path, *args, **kwargs):
            nonlocal failed
            if path.resolve() == self.main and not failed:
                failed = True
                raise PermissionError("file in use")
            return read(path, *args, **kwargs)

        with patch.object(Path, "read_text", blocked), self.assertRaises(OSError):
            storage.load_character(self.cid)
        self.assertEqual(self.main.read_bytes(), before)
        self.assertFalse((self.root / "_recovery").exists())

    def test_unreadable_tasks_are_not_quarantined(self):
        before = self.tasks.read_bytes()
        read = open

        def blocked(path, *args, **kwargs):
            if Path(path).resolve() == self.tasks:
                raise PermissionError("file in use")
            return read(path, *args, **kwargs)

        with patch("builtins.open", side_effect=blocked), self.assertRaises(OSError):
            storage.load_tasks(self.cid)
        self.assertEqual(self.tasks.read_bytes(), before)
        self.assertFalse((self.root / "_corrupt").exists())

    def test_foreign_or_incomplete_journal_cannot_change_existing_character(self):
        source = json.loads(self.interrupt(self.main))
        for field, value in (("character_id", "another"), ("character", {}), ("tasks", None)):
            with self.subTest(field=field):
                raw = json.dumps({**source, field: value}).encode()
                self.journal.write_bytes(raw)
                self.assertEqual(storage.load_character(self.cid), self.before)
                self.assertFalse(self.journal.exists())
                files = (self.root / "_corrupt").glob(self.cid + "_tx_*.json")
                self.assertIn(raw, [f.read_bytes() for f in files])
                self.assertEqual(storage.load_tasks(self.cid), self.before_tasks)

    def test_unrecognized_version_or_failed_quarantine_keeps_the_only_copy(self):
        content = json.loads(self.interrupt(self.main))
        for use in ("newer_transaction", "newer_character", "cannot_move"):
            with self.subTest(use=use):
                if use == "cannot_move":
                    raw = b"{truncated"
                    (self.root / "_corrupt").write_bytes(b"blocked")
                    error = OSError
                else:
                    data = dict(content, transaction_version=99) if use == "newer_transaction" else dict(
                        content, character=dict(content["character"], save_version=999))
                    raw = json.dumps(data).encode()
                    error = storage.FutureSaveVersion
                self.journal.write_bytes(raw)
                with self.assertRaises(error):
                    storage.load_character(self.cid)
                self.assertEqual(self.journal.read_bytes(), raw)
                self.assertEqual(json.loads(self.main.read_bytes()), self.before)

    def test_brief_read_of_journal_retries_only_final_unlink(self):
        unlink = Path.unlink
        attempts = []

        def preview(path, *args, **kwargs):
            if path == self.journal:
                attempts.append(path.read_bytes())
                if len(attempts) == 1:
                    if os.name == "nt":
                        # Hold the actual Windows handle for exactly the first attempt.
                        with path.open("rb"):
                            return unlink(path, *args, **kwargs)
                    error = PermissionError("sharing violation")
                    error.winerror = 32
                    raise error
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", preview), patch.object(
                storage, "_apply_world_changes", wraps=storage._apply_world_changes) as world:
            response = self.travel()
            self.assertEqual(response.status_code, 200, response.text[:160])
            world.assert_called_once()
        self.assertEqual(len(attempts), 2)
        self.assertTrue(attempts[0] == attempts[1])
        self.assert_recovered()

    def test_brief_read_of_main_retries_only_the_atomic_replace(self):
        replace = os.replace
        attempts = []

        def preview(source, dest):
            if Path(dest) == self.main:
                attempts.append(source)
                if len(attempts) == 1:
                    if os.name == "nt":
                        with self.main.open("rb"):
                            return replace(source, dest)
                    error = PermissionError("sharing violation")
                    error.winerror = 32
                    raise error
            return replace(source, dest)

        with patch.object(os, "replace", preview):
            response = self.travel()
            self.assertEqual(response.status_code, 200, response.text[:160])
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assert_recovered()

    def test_prolonged_sharing_error_still_leaves_a_recoverable_journal(self):
        unlink = Path.unlink
        attempts = []

        def blocked(path, *args, **kwargs):
            if path == self.journal:
                attempts.append(path.read_bytes())
                error = PermissionError("still in use")
                error.winerror = 32
                raise error
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", blocked), self.assertRaises(PermissionError):
            self.travel()
        self.assertEqual(len(attempts), 5)
        self.assertEqual(set(attempts), {self.journal.read_bytes()})
        self.assert_recovered()

    def test_interrupted_journal_cleanup_replays_the_original_choice_just_once(self):
        unlink = Path.unlink

        def blocked(path, *args, **kwargs):
            if path.resolve() == self.journal:
                raise PermissionError("cleanup blocked")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", blocked):
            with self.assertRaises(PermissionError):
                self.travel()
            content = self.journal.read_bytes()
            self.assertEqual(json.loads(self.tasks.read_bytes()), json.loads(content)["tasks"])
            with self.assertRaises(OSError):
                storage.load_character(self.cid)
            self.assertEqual(self.journal.read_bytes(), content)
        self.assert_recovered()

    def cards(self):
        response = self.client.get("/api/ghost/list_characters", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return {row["character_id"]: row for row in response.json()["characters"]}

    def test_start_page_offers_a_first_save_after_losing_the_creation_form(self):
        original = storage._atomic_json_write
        interrupted = []

        def no_main(path, value):
            if path.parent == self.root and "profile" in value:
                interrupted.append(value["character_id"])
                raise PermissionError("interrupted initial save")
            return original(path, value)

        with patch.object(storage, "_atomic_json_write", side_effect=no_main), self.assertRaises(PermissionError):
            self.create()
        cid, = interrupted
        path = self.root / f"{cid}.json"
        pending = self.root / "_transactions" / path.name
        data = pending.read_bytes()
        cards = self.cards()
        self.assertIn(cid, cards)
        self.assertTrue(cards[cid]["pending_save"])
        self.assertEqual(cards[cid]["profile"]["name"], self.player_name)
        self.assertNotIn("command_receipts", cards[cid])
        self.assertFalse(path.exists())
        self.assertEqual(pending.read_bytes(), data)
        self.assertEqual(self.client.get("/api/ghost/character/" + cid, headers=self.headers).status_code, 200)
        self.assertFalse(self.cards()[cid].get("pending_save"))
        self.assertTrue(path.exists())
        self.assertFalse(pending.exists())
        self.assertEqual(storage.load_tasks(cid)["state_revision"], 1)

    def test_card_previews_pending_location_without_writing_any_files(self):
        data = self.interrupt(self.main)
        files = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        cards = self.cards()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[self.cid]["current_scene"], "雾之湖")
        self.assertTrue(cards[self.cid]["pending_save"])
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*.json")}, files)
        self.assertEqual(data, self.journal.read_bytes())
        self.assert_recovered()
        self.assertFalse(self.cards()[self.cid].get("pending_save"))

    def test_damaged_or_unrelated_journal_does_not_replace_a_character_card(self):
        content = json.loads(self.interrupt(self.main))
        for payload in (b"{", json.dumps({**content, "character_id": "stranger"}).encode(),
                        json.dumps({**content, "transaction_version": 1000}).encode()):
            self.journal.write_bytes(payload)
            rows = self.cards()
            self.assertEqual(set(rows), {self.cid})
            self.assertFalse(rows[self.cid].get("pending_save"))
            self.assertEqual(rows[self.cid]["current_scene"], "博丽神社")
            self.assertEqual(self.journal.read_bytes(), payload)
