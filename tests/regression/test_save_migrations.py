import copy
import json
import tempfile
import unittest
from pathlib import Path

from backend.services.save_migrations import migrate_save_schema
from backend.services.save_upgrade_service import write_upgrade_artifacts
from backend.version import SAVE_SCHEMA_VERSION
from backend.world_manager import ensure_character_fields


class SaveMigrationTests(unittest.TestCase):
    def test_v7_through_v13_keep_private_profile_and_agent_state_roundtrip(self):
        for version in range(7, 14):
            with self.subTest(version=version):
                old = {"save_version": version, "character_id": "upgrade-agent", "profile": {"name": "旧角色", "body_data": {"keep": True}},
                       "romance_settings": {"enabled": True}, "custom_mod": [1, 2, 3]}
                ensure_character_fields(old).pop("_migrated", None)
                self.assertEqual(old["agent_state"]["mode"], "legacy")
                self.assertEqual(old["profile"]["body_data"], {"keep": True})
                self.assertTrue(old["romance_settings"]["enabled"])
                old["agent_state"]["mode"] = "collaborative"
                old["agent_state"]["events"].append({"id": "event", "status": "pending", "target_id": "npc_reimu"})
                restored = json.loads(json.dumps(old))
                ensure_character_fields(restored).pop("_migrated", None)
                self.assertEqual(restored["agent_state"], old["agent_state"])
                self.assertEqual(restored["custom_mod"], [1, 2, 3])

    def test_v1_through_v6_fixtures_upgrade_additively_and_idempotently(self):
        fixture_dir = Path(__file__).resolve().parents[2] / "test_fixtures" / "saves"
        for version in range(1, 7):
            with self.subTest(version=version):
                character = json.loads((fixture_dir / f"v{version}.json").read_text(encoding="utf-8"))
                custom = copy.deepcopy(character["legacy_custom"])
                upgraded = ensure_character_fields(character)
                upgraded.pop("_migrated", None)
                self.assertEqual(upgraded["save_version"], SAVE_SCHEMA_VERSION)
                self.assertEqual(upgraded["legacy_custom"], custom)
                self.assertEqual(upgraded["world_id"], "world_touhou")
                self.assertIn("story_summary", upgraded)
                self.assertEqual(upgraded["story_director"]["exploration_policy"], "open")
                self.assertIn("npc_runtime", upgraded)
                self.assertIn("model_runtime", upgraded)
                self.assertIn("spellcard_loadout", upgraded)
                self.assertIn("progression_milestones", upgraded)
                stable = copy.deepcopy(upgraded)
                ensure_character_fields(upgraded).pop("_migrated", None)
                self.assertEqual(upgraded, stable)

    def test_upgrade_artifacts_preserve_source_and_report_added_fields(self):
        before = {
            "save_version": 3,
            "character_id": "artifact-test",
            "profile": {"name": "旧档"},
            "custom_mod": {"untouched": True},
        }
        after = copy.deepcopy(before)
        ensure_character_fields(after).pop("_migrated", None)
        with tempfile.TemporaryDirectory() as temp_dir:
            report = write_upgrade_artifacts(Path(temp_dir), "artifact-test", before, after)
            artifact_dir = Path(temp_dir) / "_migrations" / "artifact-test"
            backups = list(artifact_dir.glob("*.backup.json"))
            reports = list(artifact_dir.glob("*.report.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(len(reports), 1)
            self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8")), before)
            self.assertEqual(report["removed_fields"], [])
            self.assertIn("story_summary", report["added_fields"])
            write_upgrade_artifacts(Path(temp_dir), "artifact-test", before, after)
            self.assertEqual(len(list(artifact_dir.glob("*.backup.json"))), 1)

    def test_concurrent_upgrade_reports_are_immutable_and_repair_partial_pairs(self):
        import concurrent.futures
        import threading

        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(4) as pool:
            root = Path(tmp)
            folder = root / "_migrations" / "灯"
            before = {"character_id": "灯", "save_version": 8, "custom": [True, 2, "符"]}
            after = {**before, "save_version": 14, "new_field": []}
            for batch in range(12):
                prior = {**before, "round": batch}
                gate = threading.Barrier(4, timeout=10)

                def produce(barrier=gate, snapshot=prior):
                    barrier.wait()
                    return write_upgrade_artifacts(root, "灯", snapshot, after)

                jobs = [pool.submit(produce) for _ in range(4)]
                reports = [job.result() for job in jobs]
                self.assertTrue(all(report == reports[0] for report in reports))
                backup = folder / reports[0]["backup_file"]
                audit = backup.with_name(backup.name.replace("backup.json", "report.json"))
                self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), prior)
                self.assertEqual(json.loads(audit.read_text(encoding="utf-8")), reports[0])
                backup.unlink()
                recovered = write_upgrade_artifacts(root, "灯", prior, after)
                self.assertEqual(recovered, reports[0])
                self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), prior)
                audit.unlink()
                write_upgrade_artifacts(root, "灯", prior, after)
                self.assertTrue(audit.is_file())
            self.assertEqual(len(list(folder.glob("*.report.json"))), 12)
            self.assertEqual(len(list(folder.glob("*.backup.json"))), 12)
            self.assertEqual(list(folder.glob("*.tmp")), [])

    def test_damaged_artifact_or_write_error_is_never_reported_as_success(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "_migrations" / "blank"
            before = {"character_id": "blank", "save_version": 3}
            after = {**before, "save_version": 14}
            with patch("backend.services.save_upgrade_service.os.fsync", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    write_upgrade_artifacts(root, "blank", before, after)
            self.assertEqual(list(folder.iterdir()), [])
            report = write_upgrade_artifacts(root, "blank", before, after)
            backup = folder / report["backup_file"]
            audit = next(folder.glob("*.report.json"))
            for path, invalid in [(audit, "{"), (audit, "{}"), (backup, '{"save_version":true}')]:
                with self.subTest(damaged=path, value=invalid):
                    prior = path.read_bytes()
                    path.write_text(invalid, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        write_upgrade_artifacts(root, "blank", before, after)
                    self.assertEqual(path.read_text(encoding="utf-8"), invalid)
                    path.write_bytes(prior)
            self.assertEqual(list(folder.glob("*.tmp")), [])

    def test_v4_save_upgrades_additively_and_only_once(self):
        character = {
            "save_version": 4,
            "profile": {"name": "旧角色", "custom_field": "保留"},
            "incident_state": {"id": "touhou_rift", "status": "active"},
            "unknown_mod_data": {"enabled": True}
        }
        original_mod_data = copy.deepcopy(character["unknown_mod_data"])
        self.assertTrue(migrate_save_schema(character))
        self.assertEqual(character["save_version"], SAVE_SCHEMA_VERSION)
        self.assertEqual(character["unknown_mod_data"], original_mod_data)
        self.assertIn("skill_experience", character)
        self.assertIn("story_summary", character)
        self.assertIn("inventory_state", character)
        self.assertIn("usage_stats", character)
        self.assertEqual([item["version"] for item in character["migration_history"]], list(range(5, SAVE_SCHEMA_VERSION + 1)))
        self.assertFalse(migrate_save_schema(character))
        self.assertEqual(len(character["migration_history"]), SAVE_SCHEMA_VERSION - 4)

    def test_legacy_conversation_messages_gain_rewrite_fields_additively(self):
        character = {
            "save_version": SAVE_SCHEMA_VERSION,
            "profile": {"name": "旧角色"},
            "conversation_history": [{
                "speaker": "旁白",
                "content": "原有剧情文本",
                "custom_message_data": {"keep": True},
            }],
        }
        upgraded = ensure_character_fields(character)
        message = upgraded["conversation_history"][0]
        self.assertTrue(message["message_id"].startswith("msg_"))
        self.assertEqual(message["rewrite_candidates"], [])
        self.assertEqual(message["custom_message_data"], {"keep": True})

    def test_partial_v6_save_is_repaired_without_overwriting_values(self):
        character = {"save_version": 6, "usage_stats": {"requests": 9}, "custom": "keep"}
        self.assertTrue(migrate_save_schema(character))
        self.assertEqual(character["usage_stats"], {"requests": 9})
        self.assertEqual(character["custom"], "keep")
        self.assertIn("event_flags", character)
        self.assertFalse(migrate_save_schema(character))


if __name__ == "__main__":
    unittest.main()
