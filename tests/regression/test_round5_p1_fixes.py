"""Round 5 Stage 3 (P1) regression tests: M1-M24 plus 2 Stage 2 polish notes.

Designed to be strictly Windows Python 3.13 compatible:
- Explicit contextlib.closing() around all sqlite3 connections before TemporaryDirectory cleanup.
- No POSIX-only chmod assumptions without os.name guards.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiosqlite
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.api import app
from backend.routes import producer as producer_routes
from backend.routes.records import _sanitize_imported_tasks
from backend.services import (
    agent_contracts,
    codex_service,
    content_validation_service,
    game_rules,
    item_effects,
    life_simulation_service,
    npc_attribution_service,
    npc_schedule_service,
    npc_simulation_service,
    progression_service,
    relationship_dynamics_service,
    storage_paths,
    turn_orchestrator,
    turn_workflow,
    world_economy_service,
)
from backend.world_manager import _merge_bundled_content
import build_identity

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_ROOT = REPO_ROOT / "worlds" / "world_touhou"


class Round5Stage3PolishTests(unittest.TestCase):
    """Verify the 2 non-blocking Stage 2 polish notes folded into Stage 3."""

    def test_polish_1_world_manager_has_no_unreachable_raise_after_corrupt_save_error(self):
        src = (REPO_ROOT / "backend" / "world_manager.py").read_text(encoding="utf-8")
        self.assertIn('raise CorruptSaveError("快照恢复后的存档顶层不是 JSON 对象") from exc', src)
        self.assertNotIn(
            'raise CorruptSaveError("快照恢复后的存档顶层不是 JSON 对象") from exc\n                    raise ValueError',
            src,
        )

    def test_polish_2_interaction_targets_preserves_nested_parens_before_npc_name(self):
        scene_npcs = [
            {"id": "npc_reimu", "name": "博丽灵梦"},
            {"id": "npc_marisa", "name": "雾雨魔理沙"},
        ]
        t1 = npc_attribution_service.interaction_targets(
            '（动作：悄悄(用灵力)向博丽灵梦递茶）"你好"',
            scene_npcs=scene_npcs,
        )
        self.assertEqual(t1, ["博丽灵梦"])
        t2 = npc_attribution_service.interaction_targets(
            '（动作：帮助（刚醒的）雾雨魔理沙整理魔导书）"早安"',
            scene_npcs=scene_npcs,
        )
        self.assertEqual(t2, ["雾雨魔理沙"])


class Round5FrontendP1StaticTests(unittest.TestCase):
    """M1-M7: Verify frontend P1 fixes and invariants."""

    def test_m1_audio_read_volume_pref_does_not_zero_missing_localstorage(self):
        src = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        self.assertIn("function readVolumePref(key, fallback)", src)
        self.assertIn("stored === null || stored.trim() === ''", src)
        self.assertIn("readVolumePref(BGM_VOL_KEY, 0.25)", src)
        self.assertIn("readVolumePref(SFX_VOL_KEY, 0.7)", src)

    def test_m2_dialogue_assigns_message_id_and_index_after_append(self):
        src = (REPO_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count("appendToConversationHistory("), 3)
        self.assertGreaterEqual(src.count("saved.message_id"), 3)
        self.assertGreaterEqual(src.count("saved.message_index"), 3)

    def test_m3_api_key_prompt_timer_cleared_and_guarded_against_active_modal(self):
        src = (REPO_ROOT / "js" / "ghost" / "modules" / "world.js").read_text(encoding="utf-8")
        self.assertIn("let apiKeyPromptTimer = null;", src)
        self.assertIn("if (appUi.modal || appUi.view === 'game') return;", src)

    def test_m4_settings_dialog_clears_auto_close_timer_on_unmount(self):
        src = (REPO_ROOT / "js" / "vue" / "settings-dialog.js").read_text(encoding="utf-8")
        self.assertIn("onBeforeUnmount", src)
        self.assertIn("let autoCloseTimer = null;", src)
        self.assertIn("clearTimeout(autoCloseTimer)", src)

    def test_m5_bonds_tab_uses_dedicated_error_messages(self):
        src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("const promiseMessage = ref('')", src)
        self.assertIn("const customNpcMessage = ref('')", src)
        self.assertIn("promiseMessage.value =", src)
        self.assertIn("customNpcMessage.value =", src)

    def test_m6_producer_console_nan_guard_restore_reset_and_ui_sync(self):
        src = (REPO_ROOT / "js" / "vue" / "producer-console.js").read_text(encoding="utf-8")
        self.assertIn("!Number.isFinite(parsed)", src)
        self.assertIn("请输入有效数字", src)
        self.assertIn("state.currentSession.isDead = false;", src)
        self.assertIn("gameUi.inputDisabled = false;", src)
        self.assertIn("state.currentSession.relationshipsMap = result.relationships;", src)
        self.assertIn("state.currentSession.resources = result.resources;", src)

    def test_m7_game_screen_incident_action_and_defeat_recovery_sync_scene(self):
        src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        # Both actions reload the committed save. Check the shared path, not
        # the number of independent local guesses about the destination.
        vue = REPO_ROOT / "js" / "vue"
        chapter = (vue / "press-journal.js").read_text(encoding="utf-8")
        shared = (vue / "lantern-session.js").read_text(encoding="utf-8")
        session = (REPO_ROOT / "js/ghost/core/session.js").read_text(encoding="utf-8")
        self.assertIn("await changeChapter(action, options)", src)
        self.assertIn("await applySavedCommand((owner, plan) => recoverFromDefeat", src)
        self.assertIn("await applySavedCommand((owner, plan) => performIncidentCommand", chapter)
        command = shared.split("async function applySavedCommand", 1)[1].split("\n}", 1)[0]
        self.assertIn("await enterTraveller(owner);", command.split("throw error;", 1)[1])
        self.assertIn("await loadAndEnterGhostMode(id)", shared)
        load = session.split("async function loadAndEnterGhostMode", 1)[1].split("\n}", 1)[0]
        self.assertIn("result.current_scene || sceneId", load)
        self.assertLess(load.index("state.updateSession("), load.index("saveGhostSessionToStorage();"))
        self.assertLess(load.index("saveGhostSessionToStorage();"), load.index("await showGameInterface();"))
        self.assertIn("sessionStorage.setItem('ghost_current_scene', state.currentSession.currentScene)", session)


class Round5BackendStorageP1Tests(unittest.TestCase):
    """M8-M16: Backend robustness, Producer Console, Concurrency & Packaging."""

    def test_m8_safe_identifier_rejects_oversized_names_with_invalid_storage_path(self):
        self.assertTrue(storage_paths.safe_identifier("char_ok_123"))
        self.assertEqual(storage_paths.require_identifier("char_ok_123"), "char_ok_123")
        self.assertFalse(storage_paths.safe_identifier("a" * (storage_paths.MAX_IDENTIFIER_BYTES + 1)))
        with self.assertRaises(storage_paths.InvalidStoragePath):
            storage_paths.require_identifier("a" * (storage_paths.MAX_IDENTIFIER_BYTES + 1))
        # Multi-byte UTF-8 > 128 bytes
        with self.assertRaises(storage_paths.InvalidStoragePath):
            storage_paths.require_identifier("灵" * 45)

    def test_m9_import_character_sanitizes_malformed_tasks_and_none_priority(self):
        with self.assertRaises(HTTPException) as ctx:
            _sanitize_imported_tasks(["not-a-dict"])
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx2:
            _sanitize_imported_tasks({"active_tasks": "not-a-list"})
        self.assertEqual(ctx2.exception.status_code, 422)

        with self.assertRaises(HTTPException) as ctx3:
            _sanitize_imported_tasks({"active_tasks": ["not-a-dict"]})
        self.assertEqual(ctx3.exception.status_code, 422)

        cleaned = _sanitize_imported_tasks({
            "active_tasks": [{"id": "t1", "name": "测试任务", "priority": None}],
            "completed_tasks": [{"id": "t2", "name": "完成", "priority": 99999}],
            "abandoned_tasks": [],
        })
        self.assertEqual(cleaned["active_tasks"][0]["priority"], 100)
        self.assertEqual(cleaned["completed_tasks"][0]["priority"], 1000)

    def test_m10_validate_world_content_handles_non_dict_items_and_producer_override_persists(self):
        bad_locations = {"regions": ["bad_region"], "locations": ["bad_loc"], "aliases": {}}
        report = content_validation_service.validate_world_content(
            WORLD_ROOT,
            overrides={"locations/location_base.json": bad_locations},
            check_code_tables=False,
        )
        self.assertFalse(report["valid"])
        self.assertTrue(any("expected object" in err for err in report["errors"]))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundled = tmp_path / "bundled" / "world_test"
            runtime = tmp_path / "data" / "worlds" / "world_test"
            backup = tmp_path / "data" / "content_backups" / "world_test"
            bundled.mkdir(parents=True)
            runtime.mkdir(parents=True)
            doc_v1 = {
                "version": 1,
                "entries": [
                    {"id": "wi_a", "title": "A", "content": "alpha", "triggers": ["a"], "scenes": [], "npcs": []},
                    {"id": "wi_b", "title": "B", "content": "beta", "triggers": ["b"], "scenes": [], "npcs": []},
                ],
            }
            doc_v2 = {**doc_v1, "version": 2}
            (bundled / "world_info.json").write_text(json.dumps(doc_v2, ensure_ascii=False), encoding="utf-8")
            (runtime / "world_info.json").write_text(json.dumps(doc_v1, ensure_ascii=False), encoding="utf-8")

            for rel in (
                "locations/location_base.json",
                "npcs/npc_index.json",
                "npc_schedules.json",
                "events.json",
                "incidents.json",
            ):
                dst = runtime / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((WORLD_ROOT / rel).read_text(encoding="utf-8-sig"), encoding="utf-8")

            edited = copy.deepcopy(doc_v1)
            edited["entries"] = [edited["entries"][0]]
            saved = content_validation_service.save_editable_content(
                runtime, backup, "world_info.json", edited
            )
            self.assertTrue(saved["saved"])
            self.assertTrue((backup / "producer_overrides.json").is_file())

            with mock.patch("backend.world_manager.DATA_DIR", tmp_path / "data"):
                _merge_bundled_content(bundled, runtime)

            after = json.loads((runtime / "world_info.json").read_text(encoding="utf-8-sig"))
            self.assertEqual([e["id"] for e in after["entries"]], ["wi_a"])

    def test_m10_upsert_npc_memory_rejects_non_string_or_list_tags(self):
        fake_char = {"character_id": "c_tags", "gm_mode": True, "npc_memories": {}, "profile": {"name": "tester"}}

        async def _fake_exec(cid, op_id, payload, change_fn):
            return await change_fn(fake_char, {})

        with mock.patch.object(producer_routes, "execute_character_command", side_effect=_fake_exec):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(
                    producer_routes.upsert_memory({
                        "character_id": "c_tags",
                        "npc_name": "博丽灵梦",
                        "summary": "测试",
                        "tags": 12345,
                    })
                )
            self.assertEqual(ctx.exception.status_code, 400)

    def test_m11_turn_workflow_gc_never_evicts_running_rows(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "turns.sqlite3"
                conn = await aiosqlite.connect(db_path)
                try:
                    await conn.execute(
                        """
                        CREATE TABLE touhou_turn_threads (
                            thread_id TEXT PRIMARY KEY,
                            character_id TEXT NOT NULL,
                            kind TEXT NOT NULL,
                            status TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                    import time as _time

                    now = _time.time()
                    await conn.execute(
                        "INSERT INTO touhou_turn_threads VALUES (?, ?, ?, ?, ?, ?)",
                        ("t_running", "c1", "env", "running", now - 500, now - 500),
                    )
                    for idx in range(5):
                        await conn.execute(
                            "INSERT INTO touhou_turn_threads VALUES (?, ?, ?, ?, ?, ?)",
                            (f"t_done_{idx}", "c1", "env", "completed", now - idx, now - idx),
                        )
                    await conn.commit()

                    deleted = []

                    class _FakeSaver:
                        async def adelete_thread(self, tid):
                            deleted.append(tid)

                    runtime = {"connection": conn, "saver": _FakeSaver(), "last_gc": 0.0}
                    with mock.patch.object(turn_workflow, "MAX_CHECKPOINT_THREADS", 2):
                        await turn_workflow._garbage_collect(runtime, force=True)

                    async with conn.execute("SELECT thread_id FROM touhou_turn_threads") as cur:
                        remaining = {row[0] for row in await cur.fetchall()}
                    return remaining, deleted
                finally:
                    await conn.close()

        remaining, deleted = asyncio.run(_run())
        self.assertIn("t_running", remaining)
        self.assertNotIn("t_running", deleted)
        self.assertEqual(len(deleted), 3)

    def test_m12_serialize_character_access_maps_timeout_to_409(self):
        from backend.services.character_commands import serialize_character_access

        @serialize_character_access
        async def dummy_handler(character_id: str):
            return {"ok": True}

        async def _raise_timeout(*args, **kwargs):
            raise TimeoutError("lock busy")

        with mock.patch("backend.services.character_commands.turn_coordinator.execute", side_effect=_raise_timeout):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(dummy_handler(character_id="c_timeout"))
            self.assertEqual(ctx.exception.status_code, 409)

    def test_m13_codex_load_sanitizes_corrupt_nested_collections(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            codex_path = data_dir / "profile_codex.json"
            corrupt = {
                "version": 1,
                "solved_incidents": {
                    "inc_bad": "not-a-dict",
                    "inc_ok": {"title": "红雾异变", "routes": "bad-routes", "clears": True},
                },
                "learned_spellcards": {
                    "bad_card": ["not-a-dict"],
                    "ok_card": {"name": "灵符「梦想封印·仿」", "source": "boss:博丽灵梦"},
                },
                "bond_milestones": {
                    "博丽灵梦": "not-a-list",
                    "雾雨魔理沙": ["confidant", 123, ""],
                },
                "met_npcs": ["博丽灵梦", 42, None],
                "endings": ["ending_true_harmony", {"bad": 1}],
                "updated_at": None,
            }
            codex_path.write_text(json.dumps(corrupt, ensure_ascii=False), encoding="utf-8")
            loaded = codex_service.load_codex(data_dir)
            self.assertNotIn("inc_bad", loaded["solved_incidents"])
            self.assertEqual(loaded["solved_incidents"]["inc_ok"]["routes"], [])
            self.assertEqual(loaded["solved_incidents"]["inc_ok"]["clears"], 0)
            self.assertEqual(list(loaded["learned_spellcards"].keys()), ["ok_card"])
            self.assertEqual(loaded["bond_milestones"], {"雾雨魔理沙": ["confidant"]})
            self.assertEqual(loaded["met_npcs"], ["博丽灵梦"])
            self.assertEqual(loaded["endings"], ["ending_true_harmony"])
            summary = codex_service.codex_summary(data_dir)
            self.assertEqual(summary["stats"]["solved_incidents_count"], 1)
            self.assertEqual(summary["stats"]["spellcards_collected"], 1)

    def test_m14_convert_to_npc_runtime_corrupt_index_cap_dedup_and_gc(self):
        from backend.services import npc_identity_service

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            worlds_dir = tmp_path / "worlds"
            world_dir = worlds_dir / "world_touhou"
            npcs_dir = world_dir / "npcs"
            chars_dir = world_dir / "characters"
            locs_dir = world_dir / "locations"
            npcs_dir.mkdir(parents=True)
            chars_dir.mkdir(parents=True)
            locs_dir.mkdir(parents=True)
            (locs_dir / "location_base.json").write_text(
                (WORLD_ROOT / "locations" / "location_base.json").read_text(encoding="utf-8-sig"),
                encoding="utf-8",
            )
            corrupt_index = npcs_dir / "npc_index.json"
            corrupt_index.write_text("{corrupt json", encoding="utf-8")

            def _make_char(cid: str, name: str, custom_npcs=None):
                payload = {
                    "character_id": cid,
                    "save_schema": 14,
                    "profile": {"name": name, "identity": "旅人", "personality": "平和", "appearance": "普通", "background": "测试"},
                    "status": {"current_scene": "博丽神社", "health": 100},
                    "time": {"current_day": 1, "current_hour": 8.0},
                    "custom_npcs": custom_npcs if custom_npcs is not None else [],
                }
                (chars_dir / f"{cid}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            _make_char("aaaaaaaa1111", "待转换旅人")
            _make_char("bbbbbbbb2222", "冲突旅人")
            _make_char(
                "target9999",
                "目标主角",
                custom_npcs=[
                    {"id": "npc_bbbbbbbb" if idx == 0 else f"npc_custom_{idx}", "name": f"角色{idx}"}
                    for idx in range(40)
                ],
            )
            # Auxiliary folders & orphan history chunk to verify GC on successful conversion
            for aux in ("_migrations", "_upgrades"):
                aux_dir = chars_dir / aux / "bbbbbbbb2222"
                aux_dir.mkdir(parents=True)
                (aux_dir / "marker.json").write_text("{}", encoding="utf-8")
            archive_dir = chars_dir / "_history"
            archive_dir.mkdir(parents=True)
            orphan_chunk = archive_dir / "orphan_chunk_deadbeef.json"
            orphan_chunk.write_text("[]", encoding="utf-8")
            import os as _os
            import time as _time
            old_ts = _time.time() - 300
            _os.utime(orphan_chunk, (old_ts, old_ts))

            npc_identity_service._registry.cache_clear()
            with (
                mock.patch("backend.config.WORLDS_DIR", worlds_dir),
                mock.patch("backend.world_manager.WORLDS_DIR", worlds_dir),
                mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir),
                mock.patch("backend.routes.character.get_characters_dir", return_value=chars_dir),
                mock.patch("backend.world_manager.get_npcs_dir", return_value=npcs_dir),
                mock.patch("backend.world_manager.get_locations_dir", return_value=locs_dir),
                mock.patch("backend.routes.character.get_locations_dir", return_value=locs_dir),
            ):
                # 1. npc_registry() falls back cleanly instead of raising JSONDecodeError
                records, _, _, _ = npc_identity_service.npc_registry()
                self.assertIn("npc_reimu", records)

                from backend.security import SESSION_TOKEN, TOKEN_HEADER
                auth_headers = {TOKEN_HEADER: SESSION_TOKEN, "Origin": "http://127.0.0.1:8000"}
                with TestClient(app, base_url="http://127.0.0.1:8000") as client:
                    # 2. Global conversion with corrupt JSON or non-dict npc_index.json returns HTTP 422 (not 500) and preserves save
                    res_corrupt = client.post(
                        "/api/ghost/convert_to_npc",
                        json={"character_id": "aaaaaaaa1111", "npc_name": "待转换旅人"},
                        headers=auth_headers,
                    )
                    self.assertEqual(res_corrupt.status_code, 422, res_corrupt.text)
                    self.assertTrue((chars_dir / "aaaaaaaa1111.json").is_file())

                    corrupt_index.write_text("[]", encoding="utf-8")
                    npc_identity_service._registry.cache_clear()
                    res_nondict = client.post(
                        "/api/ghost/convert_to_npc",
                        json={"character_id": "aaaaaaaa1111", "npc_name": "待转换旅人"},
                        headers=auth_headers,
                    )
                    self.assertEqual(res_nondict.status_code, 422, res_nondict.text)
                    self.assertTrue((chars_dir / "aaaaaaaa1111.json").is_file())

                    # 3. Non-colliding 41st custom NPC into target save at capacity 40 returns HTTP 400
                    res_cap = client.post(
                        "/api/ghost/convert_to_npc",
                        json={
                            "character_id": "aaaaaaaa1111",
                            "npc_name": "超上限旅人",
                            "target_character_id": "target9999",
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(res_cap.status_code, 400, res_cap.text)

                    # 4. Colliding npc_bbbbbbbb at capacity 40 deduplicates BEFORE cap check, succeeds, cleans _migrations/_upgrades & orphan chunks
                    res_dedup = client.post(
                        "/api/ghost/convert_to_npc",
                        json={
                            "character_id": "bbbbbbbb2222",
                            "npc_name": "更新冲突旅人",
                            "target_character_id": "target9999",
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(res_dedup.status_code, 200, res_dedup.text)
                    self.assertEqual(res_dedup.json()["npc_id"], "npc_bbbbbbbb")
                    self.assertFalse((chars_dir / "_migrations" / "bbbbbbbb2222").exists())
                    self.assertFalse((chars_dir / "_upgrades" / "bbbbbbbb2222").exists())
                    self.assertFalse(orphan_chunk.exists())

                    target_after = json.loads((chars_dir / "target9999.json").read_text(encoding="utf-8-sig"))
                    self.assertEqual(len(target_after["custom_npcs"]), 40)
            npc_identity_service._registry.cache_clear()

    def test_m15_config_skips_frozen_migration_when_data_dir_override_is_set(self):
        src = (REPO_ROOT / "backend" / "config.py").read_text(encoding="utf-8")
        self.assertIn("if IS_FROZEN and not PORTABLE_MODE and not DATA_DIR_OVERRIDE:", src)

    def test_m16_build_identity_and_release_scripts_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel_dir in ("backend", "js", "css", "content_schemas", "worlds/world_touhou", "release/build_worlds_clean/world_touhou"):
                (root / rel_dir).mkdir(parents=True, exist_ok=True)
            (root / "version.json").write_text('{"version": "0.18.0"}', encoding="utf-8")
            for fname in ("index.html", "api_release.spec", "build_identity.py", "requirements.txt"):
                (root / fname).write_text("{}", encoding="utf-8")
            (root / "backend" / "version.py").write_text("APP_VERSION = '0.18.0'\n", encoding="utf-8")
            for wdir in (root / "worlds" / "world_touhou", root / "release" / "build_worlds_clean" / "world_touhou"):
                (wdir / "world.json").write_text('{"name":"test"}', encoding="utf-8")
                (wdir / "profile_codex.json").write_text('{"version":1}', encoding="utf-8")
                (wdir / ".DS_Store").write_text("junk", encoding="utf-8")
                with contextlib.closing(sqlite3.connect(wdir / "temp.sqlite3")) as conn:
                    conn.execute("CREATE TABLE t (x INT)")

            src_ident = build_identity.build_identity(root, source_worlds=True)
            self.assertEqual(len(src_ident["build_id"]), 64)

            with self.assertRaises(ValueError):
                build_identity.build_identity(root, source_worlds=False)

        ps1 = (REPO_ROOT / "scripts" / "sync-release-worlds.ps1").read_text(encoding="utf-8")
        self.assertIn("profile_codex.json", ps1)
        self.assertIn(".sqlite3", ps1)
        self.assertIn("__pycache__", ps1)

        build_py = (REPO_ROOT / "scripts" / "build-release.py").read_text(encoding="utf-8")
        self.assertIn('default="onefile"', build_py)
        self.assertIn("write_build_identity(ROOT)", build_py)


class Round5GameplayContentP1Tests(unittest.TestCase):
    """M17-M24: Gameplay mechanics, content canonicalization, orchestration & validation."""

    def test_m17_boss_derived_spellcards_canonical_and_alias_lookup(self):
        for name in ("蕾米莉亚", "芙兰朵露", "帕秋莉"):
            self.assertIn(name, progression_service.BOSS_DERIVED_SPELLCARDS)
        for non_canonical in ("蕾米莉亚·斯卡蕾特", "芙兰朵露·斯卡蕾特", "帕秋莉·诺蕾姬"):
            self.assertNotIn(non_canonical, progression_service.BOSS_DERIVED_SPELLCARDS)

        char = {
            "relationship_progress": {"蕾米莉亚": {"score": 60}, "帕秋莉": {"score": 55}},
            "relationship_dimensions": {},
            "learned_spellcards": [],
        }
        card1 = progression_service.maybe_learn_boss_spellcard(char, "蕾米莉亚", "平局")
        self.assertIsNotNone(card1)
        self.assertEqual(card1["source"], "boss:蕾米莉亚")

        card2 = progression_service.maybe_learn_boss_spellcard(char, "帕秋莉·诺蕾姬", "切磋结束")
        self.assertIsNotNone(card2)
        self.assertEqual(card2["source"], "boss:帕秋莉")

    def test_m18_respond_relationship_accept_sets_bond_tier_for_perks(self):
        char = {
            "time": {"current_day": 3, "current_hour": 14.0},
            "relationship_progress": {"博丽灵梦": {"score": 80}, "雾雨魔理沙": {"score": 55}},
            "relationship_dimensions": {},
            "relationship_proposals": [
                {
                    "id": "prop_invite_1",
                    "npc_name": "雾雨魔理沙",
                    "npc_storage_key": "雾雨魔理沙",
                    "kind": "bond_invite",
                    "bond_archetype": "danmaku_rival",
                    "title": "弹幕切磋之约",
                    "status": "pending",
                },
                {
                    "id": "prop_confess_1",
                    "npc_name": "博丽灵梦",
                    "npc_storage_key": "博丽灵梦",
                    "kind": "confession",
                    "title": "神社夕阳下的告白",
                    "status": "pending",
                },
            ],
        }
        relationship_dynamics_service.respond_relationship(char, "prop_invite_1", "accept")
        self.assertGreaterEqual(char["relationship_dimensions"]["雾雨魔理沙"]["bond_tier"], 1)

        relationship_dynamics_service.respond_relationship(char, "prop_confess_1", "accept")
        self.assertEqual(char["relationship_dimensions"]["博丽灵梦"]["bond_tier"], 2)

        tracks = game_rules._present_bond_tracks(char, [{"name": "雾雨魔理沙"}, {"name": "博丽灵梦"}])
        self.assertIn("danmaku_rival", tracks)
        self.assertIn("romance", tracks)
        self.assertIn("雾雨魔理沙", tracks["danmaku_rival"])
        self.assertIn("博丽灵梦", tracks["romance"])

    def test_m19_location_id_resolves_to_name_and_all_94_npcs_scheduled(self):
        self.assertEqual(npc_schedule_service.resolve_location_name("loc_human_village"), "人间之里")
        self.assertEqual(npc_schedule_service.resolve_location_name("loc_hell"), "地狱")

        loc, _ = npc_schedule_service.scheduled_location("不存在的路人", 10.0, "loc_human_village")
        self.assertEqual(loc, "人间之里")

        char = {"character_id": "c_sim", "time": {"current_day": 1, "current_hour": 12.0}}
        fake_npcs = [{"id": "npc_tmp", "name": "临时测试NPC", "location_id": "loc_hell"}]
        events = npc_simulation_service.simulate_offscreen_npcs(char, 6.0, npcs=fake_npcs)
        self.assertTrue(events)
        self.assertEqual(events[0]["location"], "地狱")
        self.assertFalse(events[0]["location"].startswith("loc_"))

        npcs_doc = json.loads((WORLD_ROOT / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))
        sched_doc = json.loads((WORLD_ROOT / "npc_schedules.json").read_text(encoding="utf-8-sig"))
        missing = [n["name"] for n in npcs_doc["npcs"] if n["name"] not in sched_doc["schedules"]]
        self.assertEqual(missing, [])

    def test_m20_life_npc_traits_tags_reachable_in_item_effects(self):
        life_doc = json.loads((WORLD_ROOT / "life_content.json").read_text(encoding="utf-8-sig"))
        reachable = {tag for entry in item_effects.ITEMS.values() for tag in entry.get("tags", [])} | {"粗劣"}
        for npc_name, traits in life_doc["npc_traits"].items():
            if traits.get("need"):
                self.assertIn(traits["need"], reachable, f"{npc_name} need unreachable")
            for field in ("likes", "dislikes"):
                for tag in traits.get(field, []):
                    self.assertIn(tag, reachable, f"{npc_name} {field} unreachable: {tag}")

        char = {"time": {"current_day": 1, "current_hour": 10.0}, "status": {"current_scene": "是非曲直厅"}}
        # 四季映姬·亚玛萨那度 needs 研究笔记 and dislikes 粗劣
        amt_need, reason_need = item_effects.gift_response(
            char, "四季映姬·亚玛萨那度", {"name": "研究笔记", "quality": "普通"}
        )
        self.assertGreater(amt_need, 4)
        self.assertIn("正好用得上", reason_need)

        amt_bad, reason_bad = item_effects.gift_response(
            char, "四季映姬·亚玛萨那度", {"name": "点心", "quality": "粗劣"}
        )
        self.assertLess(amt_bad, 0)
        self.assertIn("不合对方喜好", reason_bad)

    def test_m21_apply_activity_wrong_scene_capacity_and_int_quantity(self):
        char = {
            "time": {"current_day": 1, "current_hour": 10.0},
            "inventory_state": {"capacity": 30, "items": [{"name": "食材", "quantity": 2}], "currency": 10},
            "player_state": {"疲劳": 0},
        }
        result = {"description": "你在红魔馆品着红茶，顺口提到上次在人间之里制作便当的趣事。", "time_cost": 1.0}
        ret = life_simulation_service.apply_activity(
            char, result, "在红魔馆提到制作便当的趣事", "红魔馆", [], "turn_wrong_scene"
        )
        self.assertIsNone(ret)
        self.assertEqual(result["time_cost"], 1.0)
        self.assertIn("品着红茶", result["description"])

        char_full = {
            "time": {"current_day": 1, "current_hour": 10.0},
            "inventory_state": {"capacity": 2, "items": [{"name": "物品A", "quantity": 1}, {"name": "物品B", "quantity": 1}], "currency": 0},
            "player_state": {"疲劳": 0},
        }
        res_full = {"description": "", "time_cost": 1.0}
        life_simulation_service.apply_activity(
            char_full, res_full, "神社帮工", "博丽神社", [], "turn_cap_full"
        )
        total_qty = sum(i["quantity"] for i in char_full["inventory_state"]["items"])
        self.assertEqual(total_qty, 2)
        self.assertFalse(res_full["activity_resolution"]["available"])
        self.assertIn("行囊已满", res_full["activity_resolution"]["reason"])
        self.assertEqual(res_full["time_cost"], 0)
        self.assertEqual(char_full["inventory_state"]["currency"], 0)
        self.assertNotIn("life_state", char_full)

        # 两件同名物品只占一格，另一个格子可以收下御札。
        char_full["inventory_state"]["items"] = [{"name": "物品A", "quantity": 2}]
        earned = life_simulation_service.apply_activity(
            char_full, {}, "神社帮工", "博丽神社", [], "turn_stacked"
        )
        self.assertTrue(earned["available"])
        self.assertEqual(char_full["inventory_state"]["items"][-1]["name"], "御札")

        char_ok = {
            "time": {"current_day": 1, "current_hour": 10.0},
            "inventory_state": {"capacity": 30, "items": [], "currency": 0},
            "player_state": {"疲劳": 0},
        }
        res_ok = {"description": "", "time_cost": 1.0}
        life_simulation_service.apply_activity(
            char_ok, res_ok, "神社帮工", "博丽神社", [], "turn_int_qty"
        )
        self.assertEqual(len(char_ok["inventory_state"]["items"]), 1)
        qty = char_ok["inventory_state"]["items"][0]["quantity"]
        self.assertIs(type(qty), int)
        self.assertEqual(qty, 1)

    def test_m22_retrieval_dialogue_schema_contract_and_public_result_fields(self):
        env_schema = agent_contracts.compact_retrieval_schema("environment")
        dlg_schema = agent_contracts.compact_retrieval_schema("npc_dialogue")
        self.assertNotIn("exit_dialogue", env_schema)
        self.assertIn("exit_dialogue", dlg_schema)

        src_runtime = (REPO_ROOT / "backend" / "services" / "npc_agent_runtime.py").read_text(encoding="utf-8")
        self.assertIn('elif payload["kind"] == "retrieval_dialogue":', src_runtime)
        self.assertIn("contract = DialogueTurnResult", src_runtime)

        orch = turn_orchestrator.TurnOrchestrator()
        public = orch._public_result(
            "npc_dialogue",
            {
                "description": "对话回复",
                "exit_dialogue": True,
                "time_cost": 0.5,
                "rule_resolution": {"outcome": "成功"},
                "progression_notifications": ["获得新符卡"],
                "bond_perk_notes": ["羁绊加成生效"],
                "spellcard_mastery_delta": {"灵符": 2},
            },
        )
        self.assertEqual(public["time_cost"], 0.5)
        self.assertEqual(public["rule_resolution"], {"outcome": "成功"})
        self.assertEqual(public["progression_notifications"], ["获得新符卡"])
        self.assertEqual(public["bond_perk_notes"], ["羁绊加成生效"])
        self.assertEqual(public["spellcard_mastery_delta"], {"灵符": 2})

    def test_m23_inventory_qty_energy_sync_reputation_clamp_and_canonical_preset(self):
        # 1. _apply_inventory_updates with quantity=2 applies tea fatigue reduction twice (-24) and syncs energy_state
        char = {
            "inventory_state": {"capacity": 30, "items": [{"name": "红茶", "quantity": 3}], "equipped": []},
            "player_state": {"疲劳": 85.0, "受伤": 0.0, "体力": 100.0},
            "time": {"current_day": 1, "current_hour": 10.0, "energy_state": "精疲力竭"},
            "status": {"health": 100.0, "current_scene": "博丽神社"},
        }
        res = {"player_state_delta": {}}
        progression_service._apply_inventory_updates(
            char, [{"action": "use", "name": "红茶", "quantity": 2}], res
        )
        self.assertAlmostEqual(char["player_state"]["疲劳"], 61.0)
        self.assertEqual(char["time"]["energy_state"], "感到疲倦")

        # 2. perform_inventory_action("use") syncs time.energy_state immediately
        char2 = {
            "inventory_state": {"capacity": 30, "items": [{"name": "红茶", "quantity": 2}], "equipped": []},
            "player_state": {"疲劳": 80.0, "受伤": 0.0, "体力": 100.0},
            "time": {"current_day": 1, "current_hour": 10.0, "energy_state": "精疲力竭"},
            "status": {"health": 100.0, "current_scene": "博丽神社"},
        }
        progression_service.perform_inventory_action(char2, action="use", item_name="红茶")
        self.assertAlmostEqual(char2["player_state"]["疲劳"], 68.0)
        self.assertEqual(char2["time"]["energy_state"], "感到疲倦")

        # 3. shrine_donate clamps reputation to <= 100.0
        char3 = {
            "character_id": "c_donate",
            "time": {"current_day": 1, "current_hour": 10.0},
            "status": {"current_scene": "博丽神社"},
            "inventory_state": {"currency": 100, "items": []},
            "player_state": {"灵力": 50.0, "结界共鸣": 50.0, "异变污染": 10.0},
            "reputation": {"博丽神社": 99.5},
            "conversation_history": [],
        }
        world_economy_service.perform_world_service_action(char3, "shrine_donate", amount=10)
        self.assertLessEqual(char3["reputation"]["博丽神社"], 100.0)

        # 4. tainted_hanyou preset uses canonical faction 红魔馆周边
        preset = next(p for p in world_economy_service.ORIGIN_PRESETS if p["id"] == "tainted_hanyou")
        self.assertIn("红魔馆周边", preset["reputation"])
        self.assertNotIn("雾之湖", preset["reputation"])

    def test_m24_prompt_budget_world_setting_event_activity_ids_and_cross_table_validator(self):
        ghost_src = (REPO_ROOT / "backend" / "routes" / "ghost.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(ghost_src.count('"world_setting": context_sections["world_setting"]'), 2)
        # Ensure render_prompt_parts blocks no longer pass raw worldview
        self.assertNotIn('render_prompt_parts(prompt_template, {\n            "world_setting": worldview,', ghost_src)
        self.assertNotIn('render_prompt_parts(prompt_template, {\n        "world_setting": worldview,', ghost_src)

        events_doc = json.loads((WORLD_ROOT / "events.json").read_text(encoding="utf-8-sig"))
        for kind in ("personal_events", "ambient_events"):
            for ev in events_doc[kind]:
                self.assertTrue(str(ev.get("activity_id") or "").strip(), f"Missing activity_id on {ev.get('id')}")

        report = content_validation_service.validate_world_content(WORLD_ROOT, check_code_tables=True)
        self.assertTrue(report["valid"], report["errors"])
        self.assertEqual(report["counts"].get("scheduled_canonical_npcs"), 94)
        self.assertEqual(report["counts"].get("boss_derived_spellcards"), 18)


if __name__ == "__main__":
    unittest.main()
