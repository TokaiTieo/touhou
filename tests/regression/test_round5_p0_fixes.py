import asyncio
import concurrent.futures
import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import world_manager
from backend.api import app
from backend.routes import records as records_routes
from backend.routes import settings as settings_routes
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services import turn_workflow
from backend.services.ai_provider_service import normalize_base_url, url_origin_key
from backend.services.campaign_service import _start_repeat_cycle
from backend.services.codex_service import resolve_final_ending_id
from backend.services.conversation_archive_service import gc_orphan_history_chunks
from backend.services.dynamic_event_service import select_npc_initiative
from backend.services.npc_agent_runtime import (
    clear_persisted_agent_turn,
    persisted_agent_status,
)
from backend.services.npc_attribution_service import interaction_targets
from backend.services.npc_schedule_service import scheduled_location
from backend.services.relationship_policy_service import relationship_update_policy
from backend.services.save_migrations import migrate_save_schema
from backend.services.save_upgrade_service import write_upgrade_artifacts
from backend.services.snapshot_service import create_snapshot
from backend.services.storage_paths import CorruptSaveError
from backend.services.turn_workflow import get_persisted_turn_status

REPO_ROOT = Path(__file__).resolve().parents[2]


def _auth_headers(origin: str = "http://127.0.0.1:8000") -> dict:
    return {TOKEN_HEADER: SESSION_TOKEN, "Origin": origin}


@contextlib.contextmanager
def _patch_chars_dir(chars_dir: Path):
    with (
        patch("backend.world_manager.get_characters_dir", return_value=chars_dir),
        patch("backend.routes.records.get_characters_dir", return_value=chars_dir),
        patch("backend.routes.character.get_characters_dir", return_value=chars_dir),
    ):
        yield


class TestRound5P0GameplayFixes(unittest.TestCase):
    def test_c1_environment_interact_action_prefix_extracts_explicit_targets(self):
        scene_npcs = [{"name": "魔理沙"}, {"name": "灵梦"}]
        targets = interaction_targets(
            '（动作：帮助魔理沙搬魔法书）"这摞书好重"',
            npc_name=None,
            scene_npcs=scene_npcs,
        )
        self.assertIn("魔理沙", targets)
        self.assertNotIn("灵梦", targets)

        action_only = interaction_targets(
            "（动作：给灵梦投赛钱）",
            npc_name=None,
            scene_npcs=scene_npcs,
        )
        self.assertEqual(action_only, ["灵梦"])

    def test_h13_refusal_cooldown_does_not_penalize_ordinary_friendly_turn(self):
        character = {
            "time": {"current_day": 1, "current_hour": 10},
            "relationship_boundaries": {
                "灵梦": {"last_signal": "refusal", "cooldown_until_hour": 24},
            },
        }
        gentle = relationship_update_policy(
            character,
            "灵梦",
            old_score=48,
            requested_score=53,
            interaction_text="给你倒杯热茶，今天天气不错",
        )
        self.assertEqual(gentle["score"], 53)
        self.assertEqual(gentle["reason"], "accepted")

        capped = relationship_update_policy(
            character,
            "灵梦",
            old_score=55,
            requested_score=62,
            interaction_text="一起收拾神社的灯笼",
        )
        self.assertEqual(capped["score"], 59)
        self.assertNotEqual(capped["reason"], "explicit_refusal")

        penalized = relationship_update_policy(
            character,
            "灵梦",
            old_score=48,
            requested_score=70,
            interaction_text="和我交往吧，我们亲吻吧",
        )
        self.assertEqual(penalized["score"], 33)
        self.assertEqual(penalized["reason"], "explicit_refusal")

    def test_h15_repeat_cycle_clears_ending_id_and_investigator_ending_reachable(self):
        char = {
            "campaign_state": {"cycle": 1},
            "incident_state": {
                "id": "inc_final",
                "status": "resolved",
                "final_chapter": True,
                "ending_id": "ending_true_harmony",
            },
            "incident_history": [
                {"cycle": 1, "id": "inc_1", "path": "diplomacy"},
                {"cycle": 1, "id": "inc_2", "path": "diplomacy"},
            ],
        }
        _start_repeat_cycle(char, {"tasks": []})
        self.assertEqual(char["campaign_state"]["cycle"], 2)
        self.assertIsNone(char["incident_state"]["ending_id"])

        char["incident_history"].extend(
            [
                {"cycle": 2, "id": "inc_a", "path": "investigation"},
                {"cycle": 2, "id": "inc_b", "path": "investigation"},
                {"cycle": 2, "id": "inc_c", "path": "diplomacy"},
            ]
        )
        char["relationship_dimensions"] = {
            "灵梦": {"bond_archetype": "soulmate"},
            "魔理沙": {"bond_archetype": "confidant"},
            "咲夜": {"bond_archetype": "trust"},
        }
        self.assertEqual(resolve_final_ending_id(char), "ending_sage_investigator")

    def test_h16_completed_and_abandoned_dynamic_events_do_not_pin_npc_location(self):
        char = {
            "time": {"current_day": 1, "current_hour": 10},
            "open_events": [
                {
                    "id": "dyn_1",
                    "kind": "dynamic_event_v1",
                    "status": "completed",
                    "location": "雾之湖",
                    "participants": ["灵梦"],
                },
                {
                    "id": "dyn_2",
                    "kind": "dynamic_event_v1",
                    "status": "abandoned",
                    "location": "魔法森林",
                    "participants": ["灵梦"],
                },
            ],
        }
        loc, _ = scheduled_location("灵梦", 10.0, "博丽神社", character=char)
        self.assertNotIn(loc, {"雾之湖", "魔法森林"})

    def test_h17_select_npc_initiative_preserves_chain_stage_and_activity_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            events_path = Path(tmp) / "events.json"
            events_path.write_text(
                json.dumps(
                    {
                        "personal_events": [
                            {
                                "id": "dyn_chain_1",
                                "title": "异常灵脉追踪",
                                "location": "魔法森林",
                                "npc": "魔理沙",
                                "summary": "魔理沙寄来信件，提到后山灵脉异动。",
                                "chain": "spirit_vein",
                                "stage": 1,
                                "activity_id": "act_vein_01",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            chosen = None
            for day in range(2, 20):
                char = {
                    "character_id": f"init_seed_{day}",
                    "current_scene": "博丽神社",
                    "time": {"current_day": day, "current_hour": 14},
                    "open_events": [],
                    "relationship_progress": {"魔理沙": {"score": 55}},
                }
                chosen = select_npc_initiative(
                    char,
                    events_path,
                    "博丽神社",
                    scene_npcs=[{"name": "灵梦", "location": "博丽神社"}],
                )
                if chosen is not None:
                    break
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["chain"], "spirit_vein")
        self.assertEqual(chosen["stage"], 1)
        self.assertEqual(chosen["activity_id"], "act_vein_01")


class TestRound5P0SecurityAndStorageFixes(unittest.TestCase):
    def test_c2_gc_preserves_bom_saves_and_tasks_suffix_character_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history_dir = root / "_history"
            history_dir.mkdir(parents=True)
            for name in ("keep_bom.json", "keep_tasks_cid.json", "orphan.json"):
                (history_dir / name).write_text(json.dumps([{"role": "user", "content": "hi"}]), encoding="utf-8")

            bom_save = {
                "character_id": "hero_bom",
                "profile": {"name": "BOM"},
                "conversation_archive": {"chunks": [{"id": "keep_bom"}]},
            }
            (root / "hero_bom.json").write_text(json.dumps(bom_save), encoding="utf-8-sig")

            tasks_cid_save = {
                "character_id": "hero_tasks",
                "profile": {"name": "TasksCID"},
                "conversation_archive": {"chunks": [{"id": "keep_tasks_cid"}]},
            }
            (root / "hero_tasks.json").write_text(json.dumps(tasks_cid_save), encoding="utf-8")

            removed = gc_orphan_history_chunks(root, min_age_seconds=0.0)
            self.assertEqual(removed, 1)
            self.assertTrue((history_dir / "keep_bom.json").exists())
            self.assertTrue((history_dir / "keep_tasks_cid.json").exists())
            self.assertFalse((history_dir / "orphan.json").exists())

            (root / "hero_bom_tasks.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")
            with _patch_chars_dir(root):
                info = asyncio.run(records_routes.storage_info())
            self.assertEqual(info["character_count"], 2)

    def test_c3_ssrf_nonstandard_ipv4_dns_and_stored_key_origin_pinning(self):
        for bad_url in (
            "http://2130706433/v1",
            "http://0x7f000001/v1",
            "http://0177.0.0.1/v1",
            "http://127.1/v1",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_url}"):
                normalize_base_url(bad_url)

        fake_metadata_dns = [(2, 1, 6, "", ("169.254.169.254", 443))]
        with patch("backend.services.ai_provider_service.socket.getaddrinfo", return_value=fake_metadata_dns):
            with self.assertRaises(ValueError):
                normalize_base_url("https://rebind.evil.example/v1")

        fake_public_dns = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with patch("backend.services.ai_provider_service.socket.getaddrinfo", return_value=fake_public_dns):
            self.assertEqual(
                normalize_base_url("https://api.example.com/v1/"),
                "https://api.example.com/v1",
            )
            self.assertEqual(
                url_origin_key("https://api.example.com/v1"),
                ("https", "api.example.com", 443),
            )

        self.assertEqual(
            normalize_base_url("http://127.0.0.1:11434/v1"),
            "http://127.0.0.1:11434/v1",
        )

        with (
            patch("backend.services.ai_provider_service.socket.getaddrinfo", return_value=fake_public_dns),
            patch.object(settings_routes, "load_secret", return_value="sk-stored-secret"),
            patch.object(settings_routes.ai_service, "_base_url", "https://api.deepseek.com/v1"),
            TestClient(app, base_url="http://127.0.0.1:8000") as client,
        ):
            res = client.post(
                "/api/ghost/test_ai_with_key",
                headers=_auth_headers(),
                json={
                    "use_stored_key": True,
                    "base_url": "https://attacker.example.com/v1",
                    "model": "deepseek-chat",
                },
            )
        self.assertEqual(res.status_code, 400)

    def test_h7_save_upgrade_atomic_unique_tmp_and_non_list_migration_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = {
                "character_id": "char_h7",
                "profile": {"name": "Tester"},
                "save_version": 8,
                "migration_history": "corrupt-not-a-list",
            }
            after = {
                "character_id": "char_h7",
                "profile": {"name": "Tester"},
                "save_version": 14,
                "migration_history": [{"from": 8, "to": 14}],
            }

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(write_upgrade_artifacts, root, "char_h7", before, after) for _ in range(4)]
                for fut in futures:
                    report = fut.result()
                    self.assertEqual(report["target_save_version"], 14)

            artifact_dir = root / "_migrations" / "char_h7"
            self.assertEqual(list(artifact_dir.glob("*.tmp")), [])
            self.assertEqual(len(list(artifact_dir.glob("*.backup.json"))), 1)
            self.assertEqual(len(list(artifact_dir.glob("*.report.json"))), 1)

    def test_h8_corrupt_transaction_quarantined_and_snapshot_hardening(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cid = "char_h8"
            char_data = {
                "character_id": cid,
                "profile": {"name": "Reimu"},
                "current_scene": "博丽神社",
                "save_schema": 14,
            }
            with _patch_chars_dir(root):
                world_manager.save_character(cid, char_data)

                tx_dir = root / "_transactions"
                tx_dir.mkdir(parents=True, exist_ok=True)
                (tx_dir / f"{cid}.json").write_text("[]", encoding="utf-8")

                loaded = world_manager.load_character(cid)
                self.assertIsNotNone(loaded)
                self.assertEqual(loaded["character_id"], cid)
                self.assertFalse((tx_dir / f"{cid}.json").exists())
                corrupt_dir = root / "_corrupt"
                self.assertTrue(any(corrupt_dir.glob(f"{cid}_tx_*.json")))

                snap_dir = root / "_snapshots" / cid
                snap_dir.mkdir(parents=True, exist_ok=True)
                (snap_dir / "9999999999999_bad.json").write_text("[]", encoding="utf-8")
                created = create_snapshot(
                    cid,
                    char_data,
                    snap_dir,
                    {},
                    lambda p, d: p.write_text(json.dumps(d), encoding="utf-8"),
                    save_version=14,
                    label="fresh",
                )
                self.assertIsNotNone(created)

                (snap_dir / "corrupt_snap.json").write_text("{truncated", encoding="utf-8")
                with TestClient(app, base_url="http://127.0.0.1:8000") as client:
                    res = client.post(
                        "/api/ghost/snapshots/restore",
                        headers=_auth_headers(),
                        json={"character_id": cid, "snapshot_id": "corrupt_snap"},
                    )
            self.assertEqual(res.status_code, 422)

    def test_h9_corrupt_main_save_returns_422_and_schema_migration_hardened(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cid = "char_corrupt"
            (root / f"{cid}.json").write_text("{not valid json", encoding="utf-8")
            with _patch_chars_dir(root):
                with self.assertRaises(CorruptSaveError):
                    world_manager.load_character(cid)

                with TestClient(app, base_url="http://127.0.0.1:8000") as client:
                    res = client.post(
                        "/api/ghost/load_character",
                        headers=_auth_headers(),
                        json={"character_id": cid},
                    )
            self.assertEqual(res.status_code, 422)

        dirty = {
            "character_id": "dirty_1",
            "save_version": "1.0",
            "skill_experience": ["not-a-dict"],
            "migration_history": "corrupt",
            "npcs": "corrupt",
            "relationships": 42,
            "open_events": "corrupt",
        }
        changed = migrate_save_schema(dirty)
        self.assertTrue(changed)
        self.assertEqual(dirty["save_version"], 14)
        self.assertIsInstance(dirty["skill_experience"], dict)
        self.assertIsInstance(dirty["migration_history"], list)

    def test_h11_env_redaction_strips_export_and_spaced_key_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            secret_path = Path(tmp) / "secret.enc"
            env_path.write_text(
                "OTHER_VAR=1\n"
                "export DEEPSEEK_API_KEY=sk-secret-export\n"
                "  DEEPSEEK_API_KEY = sk-secret-spaced\n"
                "KEEP_ME=ok\n",
                encoding="utf-8",
            )
            with (
                patch.object(settings_routes, "ENV_PATH", env_path),
                patch.object(settings_routes, "SECRET_PATH", secret_path),
                patch.object(settings_routes, "save_secret"),
                patch.object(settings_routes.ai_service, "set_api_key"),
                TestClient(app, base_url="http://127.0.0.1:8000") as client,
            ):
                res = client.post(
                    "/api/ghost/update_api_key",
                    headers=_auth_headers(),
                    json={"api_key": "sk-new-encrypted-key"},
                )
            self.assertEqual(res.status_code, 200)
            remaining = env_path.read_text(encoding="utf-8")
            self.assertNotIn("sk-secret-export", remaining)
            self.assertNotIn("sk-secret-spaced", remaining)
            self.assertNotIn("sk-new-encrypted-key", remaining)
            self.assertIn("DEEPSEEK_API_KEY=", remaining)
            self.assertIn("OTHER_VAR=1", remaining)
            self.assertIn("KEEP_ME=ok", remaining)

    def test_h12_sqlite_uri_special_chars_and_corrupt_db_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            from backend.services.npc_agent_runtime import _sqlite_ro_uri
            # '?' is forbidden in Windows file names. Check its URI handling
            # separately, then exercise real SQLite on every supported OS.
            special = Path(tmp) / "save#1?mode=odd"
            self.assertIn("save%231%3Fmode%3Dodd", _sqlite_ro_uri(special))
            special_dir = Path(tmp) / "存档 #1% 只读" if os.name == "nt" else special
            special_dir.mkdir(parents=True)
            db_path = special_dir / "_npc_agent_turns.sqlite"
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                conn.execute(
                    "CREATE TABLE agent_turns (owner TEXT, turn_id TEXT, epoch TEXT, status TEXT, updated REAL)"
                )
                conn.execute(
                    "INSERT INTO agent_turns (owner, turn_id, epoch, status, updated) VALUES (?, ?, ?, ?, ?)",
                    ("cid_1", "turn_1", "ep1", "running", 1234.5),
                )
                conn.commit()

            status = persisted_agent_status(db_path, "cid_1", "turn_1", "ep1")
            self.assertIsNotNone(status)
            self.assertEqual(status["state"], "interrupted")
            self.assertTrue(status["persisted"])

            corrupt_dir = Path(tmp) / "corrupt_dir"
            corrupt_dir.mkdir(parents=True)
            corrupt_db = corrupt_dir / "turn_checkpoints.sqlite"
            corrupt_db.write_bytes(b"not a sqlite database")
            self.assertIsNone(persisted_agent_status(corrupt_db, "cid_1", "turn_1", "ep1"))
            with patch.object(turn_workflow, "CHECKPOINT_PATH", corrupt_db):
                persisted = asyncio.run(get_persisted_turn_status("cid_1", "turn_1", "ep1"))
            self.assertEqual(persisted["state"], "unknown")
            self.assertEqual(corrupt_db.read_bytes(), b"not a sqlite database")
            self.assertEqual(list(corrupt_dir.iterdir()), [corrupt_db])
            corrupt_db.unlink()

    def test_h12_poll_recovered_turn_without_initializing_a_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "结算 #1%.sqlite"
            with contextlib.closing(sqlite3.connect(str(db))) as conn:
                conn.execute("CREATE TABLE touhou_turn_threads (thread_id TEXT, kind TEXT, status TEXT, updated_at REAL, recovered INTEGER)")
                for epoch, updated in (("a", 1.25), ("b", 2.0)):
                    thread = turn_workflow._runtime_thread_id(f"c:npc_dialogue:t:{epoch}")
                    conn.execute("INSERT INTO touhou_turn_threads VALUES (?, 'npc_dialogue', 'committed', ?, 1)", (thread, updated))
                conn.commit()
            with patch.object(turn_workflow, "CHECKPOINT_PATH", db), patch.object(
                turn_workflow, "_get_runtime", side_effect=AssertionError("poll opened a writer")
            ):
                result = asyncio.run(get_persisted_turn_status("c", "t", "a"))
                self.assertEqual(result, {"state": "committed", "kind": "npc_dialogue", "updated_at": 1.25,
                                            "recovered": True, "persisted": True})
                self.assertEqual(asyncio.run(get_persisted_turn_status("c", "t", "c")), {"state": "unknown"})
            db.unlink()


class TestRound5P0RouteFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._client_ctx = TestClient(app, base_url="http://127.0.0.1:8000")
        self.client = self._client_ctx.__enter__()

    def tearDown(self):
        self._client_ctx.__exit__(None, None, None)
        self._tmp.cleanup()

    def _create_char(
        self,
        cid: str,
        *,
        is_dead: bool = False,
        scene: str = "博丽神社",
        gm_mode: bool = False,
        timeline_epoch: str = "",
    ):
        data = {
            "character_id": cid,
            "profile": {"name": "灵梦访客", "identity": "旅人"},
            "status": {"current_scene": scene, "health": 0 if is_dead else 80, "is_dead": is_dead},
            "current_scene": scene,
            "health": 0 if is_dead else 80,
            "is_dead": is_dead,
            "gm_mode": gm_mode,
            "timeline_epoch": timeline_epoch,
            "player_state": {"体力": 0 if is_dead else 80, "受伤": is_dead},
            "conversation_history": [{"role": "user", "content": "你好"}],
            "save_schema": 14,
        }
        with _patch_chars_dir(self.data_dir):
            world_manager.save_character(cid, data)
        return data

    def test_h3_turn_cancel_clears_orphaned_sqlite_checkpoint_without_in_memory_task(self):
        cid = "char_h3_orphan"
        turn_id = "turn-orphan-1"
        epoch = "ep-orphan"
        self._create_char(cid, timeline_epoch=epoch)
        db_path = self.data_dir / "turn_checkpoints.sqlite"
        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "CREATE TABLE agent_turns (owner TEXT, turn_id TEXT, epoch TEXT, status TEXT, updated REAL)"
            )
            conn.execute(
                "INSERT INTO agent_turns (owner, turn_id, epoch, status, updated) VALUES (?, ?, ?, ?, ?)",
                (cid, turn_id, epoch, "running", 1234.5),
            )
            conn.commit()

        with (
            _patch_chars_dir(self.data_dir),
            patch.object(turn_workflow, "CHECKPOINT_PATH", db_path),
            patch("backend.routes.ghost.clear_turn_checkpoint", new=AsyncMock(return_value=True)),
        ):
            before = asyncio.run(get_persisted_turn_status(cid, turn_id, epoch))
            self.assertEqual(before["state"], "interrupted")

            res = self.client.post(
                "/api/ghost/turn_cancel",
                headers=_auth_headers(),
                json={"character_id": cid, "turn_id": turn_id},
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body["cancelled"])
            self.assertEqual(body["state"], "cancelled")
            self.assertIsNone(persisted_agent_status(db_path, cid, turn_id, epoch))

        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute(
                "INSERT INTO agent_turns (owner, turn_id, epoch, status, updated) VALUES (?, ?, ?, ?, ?)",
                (cid, "turn-2", epoch, "running", 2222.0),
            )
            conn.commit()
        self.assertTrue(clear_persisted_agent_turn(db_path, cid, "turn-2", epoch))
        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            row = conn.execute(
                "SELECT status FROM agent_turns WHERE owner = ? AND turn_id = ?",
                (cid, "turn-2"),
            ).fetchone()
        self.assertIsNone(row)

    def test_h6_concurrent_duplicate_import_character_never_500s(self):
        self._create_char("dup_char")
        payload = {
            "character_data": {
                "character_id": "dup_char",
                "profile": {"name": "导入角色"},
                "current_scene": "博丽神社",
                "save_schema": 14,
            }
        }

        def do_import():
            return self.client.post(
                "/api/ghost/import_character",
                headers=_auth_headers(),
                json=payload,
            )

        with _patch_chars_dir(self.data_dir):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                r1, r2 = [f.result() for f in (pool.submit(do_import), pool.submit(do_import))]

        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        id1 = r1.json()["character_id"]
        id2 = r2.json()["character_id"]
        self.assertNotEqual(id1, id2)
        self.assertNotEqual(id1, "dup_char")
        self.assertNotEqual(id2, "dup_char")

    def test_h10_dead_character_guards_and_health_clamping(self):
        dead_cid = "char_dead"
        alive_cid = "char_alive"
        self._create_char(dead_cid, is_dead=True, scene="永远亭")
        self._create_char(alive_cid, is_dead=False, scene="博丽神社")

        with _patch_chars_dir(self.data_dir):
            res_dead_status = self.client.post(
                "/api/ghost/update_status",
                headers=_auth_headers(),
                json={"character_id": dead_cid, "health": 100},
            )
            self.assertEqual(res_dead_status.status_code, 409)

            res_clamp = self.client.post(
                "/api/ghost/update_status",
                headers=_auth_headers(),
                json={"character_id": alive_cid, "health": 999999},
            )
            self.assertEqual(res_clamp.status_code, 200)
            self.assertEqual(world_manager.load_character(alive_cid)["status"]["health"], 100)

            res_low = self.client.post(
                "/api/ghost/update_status",
                headers=_auth_headers(),
                json={"character_id": alive_cid, "health": 20},
            )
            self.assertEqual(res_low.status_code, 200)
            self.assertEqual(world_manager.load_character(alive_cid)["player_state"]["受伤"], 80.0)

            res_load = self.client.post(
                "/api/ghost/load_character",
                headers=_auth_headers(),
                json={"character_id": dead_cid, "scene": "红魔馆"},
            )
            self.assertEqual(res_load.status_code, 200)
            self.assertEqual(res_load.json()["current_scene"], "永远亭")
            self.assertEqual(world_manager.load_character(dead_cid)["status"]["current_scene"], "永远亭")

            # Deleting with from_index == len(history) (deleted_count == 0) cannot revive a dead character
            res_del_zero = self.client.post(
                "/api/ghost/delete_history",
                headers=_auth_headers(),
                json={"character_id": dead_cid, "from_index": 1},
            )
            self.assertEqual(res_del_zero.status_code, 200)
            self.assertEqual(res_del_zero.json()["deleted_count"], 0)
            self.assertTrue(res_del_zero.json()["is_dead"])
            self.assertTrue(world_manager.load_character(dead_cid)["status"]["is_dead"])

    def test_h14_system_helper_reads_task_and_guards_non_dict_json(self):
        cid = "char_h14"
        self._create_char(cid)
        with (
            _patch_chars_dir(self.data_dir),
            patch(
                "backend.routes.ghost.call_ai_async",
                new=AsyncMock(
                    return_value=json.dumps(
                        {
                            "description": "已为你生成任务",
                            "task_generated": True,
                            "task": {"name": "采集药草", "description": "去魔法森林采药"},
                        },
                        ensure_ascii=False,
                    )
                ),
            ),
        ):
            res_task = self.client.post(
                "/api/ghost/system_helper",
                headers=_auth_headers(),
                json={
                    "character_id": cid,
                    "query": "给我一个任务",
                    "player_name": "灵梦访客",
                    "player_identity": "旅人",
                    "current_scene": "博丽神社",
                },
            )
        self.assertEqual(res_task.status_code, 200)
        self.assertTrue(res_task.json()["task_generated"])
        self.assertEqual(res_task.json()["task"]["name"], "采集药草")

        with (
            _patch_chars_dir(self.data_dir),
            patch(
                "backend.routes.ghost.call_ai_async",
                new=AsyncMock(return_value=json.dumps(["unexpected", "list"])),
            ),
            patch(
                "backend.routes.ghost_helpers.call_ai_async",
                new=AsyncMock(return_value=json.dumps(["unexpected", "list"])),
            ),
        ):
            res_list = self.client.post(
                "/api/ghost/system_helper",
                headers=_auth_headers(),
                json={
                    "character_id": cid,
                    "query": "随便帮个忙",
                    "player_name": "灵梦访客",
                    "player_identity": "旅人",
                    "current_scene": "博丽神社",
                },
            )
            res_obs = self.client.post(
                "/api/ghost/observe_npc",
                headers=_auth_headers(),
                json={"character_id": cid, "npc_name": "灵梦"},
            )
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(res_obs.status_code, 200)


class TestRound5P0FrontendContracts(unittest.TestCase):
    def test_c4_reload_uses_disk_scene_and_scene_mutations_sync_session_storage(self):
        main_js = (REPO_ROOT / "js" / "main.js").read_text(encoding="utf-8")
        self.assertIn("loadAndEnterGhostMode(characterId, null)", main_js)

        for rel_path in (
            "js/ghost/modules/location.js",
            "js/ghost/core/session.js",
            "js/vue/producer-console.js",
        ):
            text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
            self.assertIn("sessionStorage.setItem('ghost_current_scene'", text, msg=rel_path)

    def test_h1_toolbar_dropdown_outside_click_handler_present(self):
        gs = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("menuWrapRef", gs)
        self.assertIn("document.addEventListener('pointerdown', onOutsideClick)", gs)
        self.assertIn("document.removeEventListener('pointerdown', onOutsideClick)", gs)

    def test_h2_chat_delete_does_not_revive_on_unpersisted_delete(self):
        chat_js = (REPO_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")
        self.assertNotIn("else if (wasDead)", chat_js)

    def test_h4_custom_npc_id_is_ascii_not_raw_name(self):
        dialogs_js = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertNotIn("npc_custom_${Date.now()}_${profile.value.name}", dialogs_js)
        self.assertIn("npc_custom_${Date.now()}_${Math.random().toString(36).slice(2, 8)}", dialogs_js)

    def test_h5_dark_theme_tokens_used_across_all_six_surfaces(self):
        toolbar_css = (REPO_ROOT / "css" / "components" / "toolbar.css").read_text(encoding="utf-8")
        self.assertIn("background: var(--panel", toolbar_css)
        self.assertIn("color: var(--ink)", toolbar_css)

        vue_css = (REPO_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        for selector in (
            ".th-snapshot-row",
            ".th-codex-item",
            '.th-archive-tabs button[role="tab"]',
            ".th-palette-list li",
            ".th-shortcut-cheatsheet kbd",
        ):
            idx = vue_css.find(selector)
            self.assertNotEqual(idx, -1, msg=f"Missing selector {selector}")
            block = vue_css[idx : vue_css.find("}", idx) + 1]
            self.assertIn("var(--surface", block, msg=f"Selector {selector} missing --surface token")
            self.assertIn("color: var(--ink)", block, msg=f"Selector {selector} missing --ink color")


if __name__ == "__main__":
    unittest.main()
