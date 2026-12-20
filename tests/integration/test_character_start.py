"""If the first response is dropped, the opening scene must be written once."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from tests.integration.traveller import TravellerAPICase

URL = "/api/ghost/create_character"


class CreateCharacterTests(TravellerAPICase):
    def setUp(self):
        super().setUp()
        self.profile = {"name": "风见", "origin_preset": "outsider_shrine",
                        "identity": "异乡旅人", "age": 25}
        self.body = {"operation_id": str(uuid.uuid4()), "profile": self.profile}

    def send(self, **changes):
        return self.client.post(URL, json=dict(self.body, **changes), headers=self.headers)

    def test_first_open_is_not_a_legacy_migration(self):
        before = storage.load_character(self.cid)
        self.assertEqual(self.reopen()["state_revision"], 1)
        self.assertNotIn("_migration_pending", before["incident_state"])
        self.assertEqual(storage.load_character(self.cid), before)

    def test_task_change_still_settles_once_and_respects_legacy_rewards(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.cid = self.create()
                before = storage.load_character(self.cid)
                if legacy:
                    before["incident_state"]["_migration_pending"] = True
                    storage.save_character(self.cid, before)
                tasks = storage.load_tasks(self.cid)
                goal = before["incident_state"]["completion_task_id"]
                main = next(task for task in tasks["active_tasks"] if task["id"] == goal)
                tasks["active_tasks"].remove(main)
                tasks["completed_tasks"].append(main)
                storage.save_tasks(self.cid, tasks)
                self.assertEqual(self.reopen()["state_revision"], before["state_revision"] + 1)
                saved = storage.load_character(self.cid)
                self.assertEqual(saved["incident_state"]["status"], "resolved")
                self.assertTrue(saved["incident_state"]["rewards_claimed"])
                initial = before.get("reputation", {}).get("博丽神社", 0)
                self.assertEqual(saved.get("reputation", {}).get("博丽神社", 0), initial if legacy else initial + 5)
                self.reopen()
                self.assertEqual(storage.load_character(self.cid), saved)

    def test_retry_same_form_and_an_explicit_fresh_start(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            copies = list(pool.map(lambda _: self.send(), range(4)))
        self.assertEqual([r.status_code for r in copies], [200] * 4)
        result = copies[0].json()
        self.assertEqual(len({r.json()["character_id"] for r in copies}), 1)
        self.assertTrue(all(r.json() == result for r in copies))
        cid = result["character_id"]
        character, tasks = storage.load_character(cid), storage.load_tasks(cid)
        self.assertEqual(character["state_revision"], 1)
        self.assertEqual(tasks["state_revision"], 1)
        character["status"]["current_scene"] = "人间之里"
        character["profile"]["name"] = "风见的后来"
        storage.save_character(cid, character)
        self.assertEqual(self.send().json(), result)
        self.assertEqual(storage.load_character(cid), character)
        self.assertEqual(storage.load_tasks(cid), tasks)
        self.assertEqual(self.send(profile=dict(self.profile, name="另一位")).status_code, 409)
        self.assertEqual(self.send(chapter_index=2).status_code, 409)
        self.assertEqual(storage.load_character(cid), character)
        another = self.send(operation_id=str(uuid.uuid4())).json()["character_id"]
        legacy = self.send(operation_id=None).json()["character_id"]
        self.assertEqual(len({another, legacy, cid, self.cid}), 4)

    def test_invalid_keys_and_conflicting_existing_files_are_never_accepted(self):
        for bad in ["", "../foo", True, "x" * 129]:
            self.assertEqual(self.send(operation_id=bad).status_code, 422)
        # A collision with a pre-existing character must be harmless.
        with patch("backend.routes.character.uuid.uuid5", return_value=uuid.UUID(self.cid)):
            before = storage.load_character(self.cid)
            self.assertEqual(self.send().status_code, 409)
            self.assertEqual(before, storage.load_character(self.cid))

    def test_resume_interrupted_first_task_write_before_replaying(self):
        original = storage._atomic_json_write
        staged = []

        def interrupted(path, data):
            if "active_tasks" in data and "profile" not in data and not staged:
                staged.append(path)
                raise OSError("interrupted before writing initial tasks")
            return original(path, data)

        with patch.object(storage, "_atomic_json_write", side_effect=interrupted):
            try:
                response = self.send()
            except OSError:
                pass
            else:
                self.assertEqual(response.status_code, 500)
        self.assertEqual(len(staged), 1)
        response = self.send()
        self.assertEqual(response.status_code, 200, response.text)
        cid = response.json()["character_id"]
        self.assertEqual(storage.get_tasks_path(cid), staged[0])
        self.assertEqual(storage.load_character(cid)["state_revision"], 1)
        tasks = storage.load_tasks(cid)
        self.assertTrue(tasks["active_tasks"])
        self.assertEqual(tasks["state_revision"], 1)
