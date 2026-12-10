"""Comprehensive Round 4 P1 regression tests covering all 12 Medium bugs (#13-#24)."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _auth_headers(origin: str = "http://127.0.0.1:8000") -> dict:
    from backend.security import SESSION_TOKEN, TOKEN_HEADER

    return {TOKEN_HEADER: SESSION_TOKEN, "Origin": origin}


def _make_character(character_id: str, **overrides) -> dict:
    from backend.services.character_fields_service import ensure_character_fields

    base = {
        "character_id": character_id,
        "profile": {"name": "博丽旅人", "age": 20, "identity": "旅人"},
        "status": {"current_scene": "博丽神社", "health": 100, "is_dead": False},
        "time": {"current_day": 1, "current_hour": 12, "chapter_time_remaining": 72},
        "player_state": {
            "灵力": 70,
            "弹幕熟练度": 35,
            "结界共鸣": 50,
            "异变污染": 10,
            "疲劳": 40,
            "受伤": 0,
            "调查熟练度": 0,
        },
        "inventory_state": {
            "items": [{"name": "恢复药", "quantity": 2}],
            "equipped": [],
            "currency": 200,
        },
        "spellcard_loadout": ["灵符「梦想封印」"],
        "spellcard_mastery": {},
        "conversation_history": [],
    }
    base.update(overrides)
    return ensure_character_fields(base)


class TestR4P1Bug13And16LifePanel(unittest.TestCase):
    """P1 #13 & #16: LifePanel resets stale target/scene on travel and force-refreshes after actions."""

    def test_life_panel_syncs_target_scene_and_forces_refresh_after_actions(self):
        src = (REPO_ROOT / "js" / "vue" / "life-panel.js").read_text(encoding="utf-8")
        # #13: no longer uses sticky `||=` for target/scene
        self.assertNotIn("target.value ||= npcs.value[0]?.name || '';", src)
        self.assertNotIn("scene.value ||= result.scene;", src)
        self.assertIn("function syncTargetAndScene(", src)
        self.assertIn("!npcs.value.some(n => n?.name === target.value)", src)
        self.assertIn("watch(() => [state.currentSession.currentScene, npcs.value]", src)

        # #16: respondAgent, worldAction, and retry all pass force=true
        self.assertGreaterEqual(src.count("await refresh(true);"), 2)
        self.assertIn('@click="refresh(true)"', src)


class TestR4P1Bug14Avatar404AndConvertScope(unittest.TestCase):
    """P1 #14: Custom & converted NPCs never trigger avatar 404s; title-screen convertToNPC defaults to save scope."""

    def test_resolve_npc_avatar_url_in_node_and_ui_guards(self):
        script = r"""
import assert from 'node:assert/strict';
import { resolveNpcAvatarUrl } from './js/ghost/core/session.js';

assert.equal(resolveNpcAvatarUrl({ id: 'npc_reimu', name: '博丽灵梦' }), '/avatars/npc_reimu.png');
assert.equal(resolveNpcAvatarUrl({ id: 'npc_reimu', avatar_url: '/avatars/npc_reimu.webp' }), '/avatars/npc_reimu.webp');
assert.equal(resolveNpcAvatarUrl({ id: 'npc_custom_1710000_test', name: '自定义' }), null);
assert.equal(resolveNpcAvatarUrl({ id: 'npc_deadbeef', name: '转换角色' }), null);
assert.equal(resolveNpcAvatarUrl({ id: 'npc_reimu', avatar_url: '' }), null);
assert.equal(resolveNpcAvatarUrl({ id: 'npc_any', custom_scope: 'save' }), null);
assert.equal(resolveNpcAvatarUrl(null), null);
console.log('AVATAR_RESOLVE_OK');
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("AVATAR_RESOLVE_OK", proc.stdout)

        screen_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn('v-if="resolveNpcAvatarUrl(npc)"', screen_src)

        dialogs_src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("avatar_url: ''", dialogs_src)

        sel_src = (REPO_ROOT / "js" / "vue" / "character-selection.js").read_text(encoding="utf-8")
        self.assertIn("confirmConvertToNPC", sel_src)
        self.assertIn("apiConvertToNPC(character.character_id, targetId)", sel_src)

    def test_global_convert_and_add_npc_preserve_avatar_url_and_reject_unsafe_schemes(self):
        from backend import config, world_manager
        from backend.api import app
        from backend.services import npc_identity_service

        real_world = REPO_ROOT / "worlds" / "world_touhou"
        with tempfile.TemporaryDirectory() as tmp:
            worlds_dir = Path(tmp)
            world_dir = worlds_dir / "world_touhou"
            npcs_dir = world_dir / "npcs"
            chars_dir = world_dir / "sessions" / "characters"
            npcs_dir.mkdir(parents=True)
            chars_dir.mkdir(parents=True)

            # Copy canonical npc_index.json and append a legacy converted entry missing avatar_url
            base_npc_doc = json.loads((real_world / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))
            base_npc_doc["npcs"].append({
                "id": "npc_a1b2c3d4",
                "name": "旧版转换角色",
                "gender": "女",
                "profile": {"identity": "旧旅人"},
                "location_id": "loc_hakurei",
                "active": True,
                "dead": False,
                "custom_scope": "global",
            })
            (npcs_dir / "npc_index.json").write_text(json.dumps(base_npc_doc, ensure_ascii=False), encoding="utf-8")

            src_id = "1234abcd_global_src"
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            npc_identity_service._registry.cache_clear()
            with mock.patch.object(config, "WORLDS_DIR", worlds_dir), \
                 mock.patch.object(world_manager, "WORLDS_DIR", worlds_dir), \
                 mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.character.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.world_manager.get_npcs_dir", return_value=npcs_dir), \
                 mock.patch("backend.routes.location.get_npcs_dir", return_value=npcs_dir):
                world_manager.save_character(
                    src_id,
                    _make_character(src_id, status={"current_scene": "博丽神社", "health": 100, "is_dead": False}),
                )

                # 1) Global convert_to_npc
                conv = client.post(
                    "/api/ghost/convert_to_npc",
                    json={"character_id": src_id, "npc_name": "全局转换旅人"},
                    headers=_auth_headers(),
                )
                self.assertEqual(conv.status_code, 200, conv.text)
                conv_id = conv.json()["npc_id"]

                # 2) Global add_npc with empty/omitted avatar_url
                add_empty = client.post(
                    "/api/ghost/add_npc",
                    json={
                        "scope": "global",
                        "npc": {
                            "id": "npc_custom_global_empty",
                            "name": "全局无头像人物",
                            "location_id": "博丽神社",
                            "profile": {"identity": "旅人"},
                        },
                    },
                    headers=_auth_headers(),
                )
                self.assertEqual(add_empty.status_code, 200, add_empty.text)
                self.assertEqual(add_empty.json()["npc"]["avatar_url"], "")

                # 3) Global add_npc with valid custom avatar_url
                add_valid = client.post(
                    "/api/ghost/add_npc",
                    json={
                        "scope": "global",
                        "npc": {
                            "id": "npc_custom_global_valid",
                            "name": "全局自定义头像人物",
                            "location_id": "博丽神社",
                            "avatar_url": "/avatars/npc_reimu.png",
                            "profile": {"identity": "旅人"},
                        },
                    },
                    headers=_auth_headers(),
                )
                self.assertEqual(add_valid.status_code, 200, add_valid.text)
                self.assertEqual(add_valid.json()["npc"]["avatar_url"], "/avatars/npc_reimu.png")

                # 4) Unsafe avatar_url schemes MUST be rejected with HTTP 400
                for bad_url in (
                    "javascript:alert(1)",
                    "data:image/svg+xml,<svg/>",
                    "//evil.example/a.png",
                    "/avatars/../secret.png",
                ):
                    bad = client.post(
                        "/api/ghost/add_npc",
                        json={
                            "scope": "global",
                            "npc": {
                                "id": "npc_custom_bad_url",
                                "name": "恶意头像测试",
                                "location_id": "博丽神社",
                                "avatar_url": bad_url,
                                "profile": {"identity": "旅人"},
                            },
                        },
                        headers=_auth_headers(),
                    )
                    self.assertEqual(bad.status_code, 400, f"expected 400 for {bad_url}: {bad.text}")

                # 5) Query BOTH /api/ghost/npcs/all AND /api/ghost/npcs/by_scene/博丽神社
                all_resp = client.get("/api/ghost/npcs/all", headers=_auth_headers())
                self.assertEqual(all_resp.status_code, 200, all_resp.text)
                by_id_all = {n["id"]: n for n in all_resp.json()["npcs"]}
                self.assertEqual(by_id_all["npc_reimu"]["avatar_url"], "/avatars/npc_reimu.png")
                self.assertEqual(by_id_all["npc_a1b2c3d4"]["avatar_url"], "")
                self.assertEqual(by_id_all[conv_id]["avatar_url"], "")
                self.assertEqual(by_id_all["npc_custom_global_empty"]["avatar_url"], "")
                self.assertEqual(by_id_all["npc_custom_global_valid"]["avatar_url"], "/avatars/npc_reimu.png")

                scene_resp = client.get("/api/ghost/npcs/by_scene/博丽神社", headers=_auth_headers())
                self.assertEqual(scene_resp.status_code, 200, scene_resp.text)
                by_id_scene = {n["id"]: n for n in scene_resp.json()["npcs"]}
                self.assertEqual(by_id_scene[conv_id]["avatar_url"], "")
                self.assertEqual(by_id_scene["npc_custom_global_empty"]["avatar_url"], "")
                self.assertEqual(by_id_scene["npc_custom_global_valid"]["avatar_url"], "/avatars/npc_reimu.png")
                self.assertEqual(by_id_scene["npc_a1b2c3d4"]["avatar_url"], "")
            npc_identity_service._registry.cache_clear()


class TestR4P1Bug15SettingsDialogTestBeforePersist(unittest.TestCase):
    """P1 #15: SettingsDialog validates via test_ai_with_key BEFORE overwriting stored key or provider."""

    def test_settings_dialog_validates_before_saving(self):
        src = (REPO_ROOT / "js" / "vue" / "settings-dialog.js").read_text(encoding="utf-8")
        idx_test = src.index("/api/ghost/test_ai_with_key")
        idx_key = src.index("/api/ghost/update_api_key")
        idx_provider = src.index("/api/ghost/provider", idx_test)
        self.assertLess(idx_test, idx_key)
        self.assertLess(idx_test, idx_provider)
        self.assertIn("use_stored_key: !trimmedKey", src)

    def test_backend_test_ai_with_key_handles_use_stored_key_when_missing(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        with mock.patch("backend.routes.settings.load_secret", return_value=""), \
             mock.patch("backend.routes.settings.DEEPSEEK_API_KEY", ""):
            resp = client.post(
                "/api/ghost/test_ai_with_key",
                json={"api_key": "", "use_stored_key": True, "model": "deepseek-v4-flash"},
                headers=_auth_headers(),
            )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["success"])


class TestR4P1Bug17ExportFeedbackCjk(unittest.TestCase):
    """P1 #17: CJK & special character IDs in /api/ghost/export_feedback never crash with UnicodeEncodeError."""

    def test_export_feedback_with_cjk_character_id_returns_valid_zip_and_rfc5987_header(self):
        from backend.api import app

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = "角色_测试_01"
            (chars_dir / f"{cid}.json").write_text(
                json.dumps(_make_character(cid), ensure_ascii=False),
                encoding="utf-8",
            )
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                resp = client.get(
                    f"/api/ghost/export_feedback?character_id={cid}",
                    headers=_auth_headers(),
                )
            self.assertEqual(resp.status_code, 200)
            cd = resp.headers.get("content-disposition", "")
            cd.encode("latin-1")  # Must be strictly latin-1 encodable
            self.assertIn("filename=", cd)
            self.assertIn("filename*=UTF-8''", cd)
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                self.assertIn("feedback.json", zf.namelist())
                self.assertIn("tasks.json", zf.namelist())


class TestR4P1Bug18EditableContentAndBackups(unittest.TestCase):
    """P1 #18: Normalized paths never raise KeyError; backup glob rejects wildcards; backslash restore works."""

    def test_read_list_and_restore_editable_content_with_normalization_and_wildcard_guard(self):
        from backend.api import app
        from backend.services.content_validation_service import (
            list_content_backups,
            read_editable_content,
            restore_content_backup,
            save_editable_content,
        )

        world_root = REPO_ROOT / "worlds" / "world_touhou"
        doc1 = read_editable_content(world_root, "/world.json")
        self.assertEqual(doc1["path"], "world.json")
        doc2 = read_editable_content(world_root, "locations\\location_base.json")
        self.assertEqual(doc2["path"], "locations/location_base.json")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            fake_world = tmp_root / "world"
            backup_dir = tmp_root / "backups"
            (fake_world / "locations").mkdir(parents=True)
            (fake_world / "world.json").write_text('{"id":"world_touhou","name":"幻想乡"}', encoding="utf-8")
            (fake_world / "locations" / "location_base.json").write_text(
                (world_root / "locations" / "location_base.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            for rel in (
                "npcs/npc_index.json",
                "npc_schedules.json",
                "events.json",
                "incidents.json",
                "world_info.json",
                "life_content.json",
            ):
                dst = fake_world / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((world_root / rel).read_text(encoding="utf-8"), encoding="utf-8")

            saved = save_editable_content(
                fake_world,
                backup_dir,
                "locations\\location_base.json",
                doc2["content"],
                schemas_root=REPO_ROOT / "content_schemas",
            )
            self.assertTrue(saved["saved"])
            self.assertEqual(saved["path"], "locations/location_base.json")

            # Wildcard MUST be rejected with ValueError
            with self.assertRaises(ValueError):
                list_content_backups(backup_dir, "*")

            backups = list_content_backups(backup_dir, "locations\\location_base.json")
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0]["path"], "locations/location_base.json")

            # Backslash restore MUST succeed
            restored = restore_content_backup(
                fake_world,
                backup_dir,
                "locations\\location_base.json",
                backups[0]["backup_id"],
                schemas_root=REPO_ROOT / "content_schemas",
            )
            self.assertTrue(restored["restored"])
            self.assertEqual(restored["path"], "locations/location_base.json")

            # HTTP endpoint returns 400 (not 500) on wildcard path
            chars_dir = tmp_root / "chars"
            chars_dir.mkdir()
            gm_char = _make_character("r4_p1_gm", gm_mode=True)
            (chars_dir / "r4_p1_gm.json").write_text(json.dumps(gm_char, ensure_ascii=False), encoding="utf-8")
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                resp = client.get(
                    "/api/ghost/producer_console/content/backups?character_id=r4_p1_gm&path=*",
                    headers=_auth_headers(),
                )
            self.assertEqual(resp.status_code, 400)


class TestR4P1Bug19CorruptTasksDetectionAndRepair(unittest.TestCase):
    """P1 #19: Corrupt _tasks.json is flagged by /save_health and safely recovered by repair & load_tasks."""

    def test_corrupt_tasks_detected_by_save_health_and_repaired_cleanly(self):
        from backend import world_manager
        from backend.api import app

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = "r4_corrupt_tasks"
            char = _make_character(cid)
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.records.get_characters_dir", return_value=chars_dir):
                world_manager.save_character(cid, char)
                world_manager.save_tasks(
                    cid,
                    {"active_tasks": [{"id": "t_snap", "name": "快照任务"}], "completed_tasks": []},
                )
                # Corrupt _tasks.json on disk
                tasks_path = chars_dir / f"{cid}_tasks.json"
                tasks_path.write_text("{CORRUPT_JSON", encoding="utf-8")

                client = TestClient(app, base_url="http://127.0.0.1:8000")
                health = client.get(f"/api/ghost/save_health?character_id={cid}", headers=_auth_headers())
                self.assertEqual(health.status_code, 200, health.text)
                hbody = health.json()
                self.assertEqual(hbody["status"], "warning")
                self.assertEqual(hbody["tasks_status"], "corrupt")
                self.assertTrue(hbody["repairable"])

                repaired = client.post(
                    "/api/ghost/save_health/repair",
                    json={"character_id": cid},
                    headers=_auth_headers(),
                )
                self.assertEqual(repaired.status_code, 200, repaired.text)
                rbody = repaired.json()
                self.assertEqual(rbody["status"], "repaired")
                self.assertIn("tasks", rbody["repaired_fields"])
                self.assertEqual(rbody["health"]["status"], "healthy")

                recovered_tasks = world_manager.load_tasks(cid)
                self.assertEqual(recovered_tasks["active_tasks"][0]["id"], "t_snap")
                self.assertTrue(any((chars_dir / "_corrupt").glob(f"{cid}_tasks_*.json")))

                # Direct load_tasks also recovers cleanly if corrupted again without calling repair endpoint
                tasks_path.write_text("[]", encoding="utf-8")
                direct = world_manager.load_tasks(cid)
                self.assertIsInstance(direct, dict)
                self.assertIsInstance(direct["active_tasks"], list)


class TestR4P1Bug20NonDictSaveJsonRecovery(unittest.TestCase):
    """P1 #20: Non-dict save JSON ([], primitives) triggers snapshot recovery & never crashes with AttributeError."""

    def test_non_dict_save_recovers_from_snapshot_and_handles_missing_snapshot_cleanly(self):
        from backend import world_manager
        from backend.api import app

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = "r4_array_with_snap"
            char = _make_character(cid)
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.records.get_characters_dir", return_value=chars_dir):
                world_manager.save_character(cid, char)
                # Overwrite main save with non-dict JSON array
                (chars_dir / f"{cid}.json").write_text("[]", encoding="utf-8")

                recovered = world_manager.load_character(cid)
                self.assertIsInstance(recovered, dict)
                self.assertEqual(recovered["character_id"], cid)

                # Non-dict JSON without snapshots -> raises ValueError (not AttributeError) and /save_health returns 200 critical
                cid_no_snap = "r4_array_no_snap"
                (chars_dir / f"{cid_no_snap}.json").write_text("[]", encoding="utf-8")
                with self.assertRaises(ValueError):
                    world_manager.load_character(cid_no_snap)

                client = TestClient(app, base_url="http://127.0.0.1:8000")
                health = client.get(f"/api/ghost/save_health?character_id={cid_no_snap}", headers=_auth_headers())
                self.assertEqual(health.status_code, 200, health.text)
                self.assertEqual(health.json()["status"], "critical")

                # Corrupted core dict container (status="bad") is repaired cleanly during load_character
                cid_bad_fields = "r4_bad_containers"
                bad_payload = _make_character(cid_bad_fields)
                bad_payload["status"] = "corrupt_string"
                (chars_dir / f"{cid_bad_fields}.json").write_text(
                    json.dumps(bad_payload, ensure_ascii=False),
                    encoding="utf-8",
                )
                loaded = world_manager.load_character(cid_bad_fields)
                self.assertIsInstance(loaded["status"], dict)
                self.assertEqual(loaded["recovered_invalid_fields"]["status"], "corrupt_string")


class TestR4P1Bug21ConvertToNpcSelfDeleteAndLock(unittest.TestCase):
    """P1 #21: convert_to_npc rejects target_character_id == character_id and locks both IDs."""

    def test_convert_to_npc_rejects_self_target_and_locks_both_saves(self):
        from backend import world_manager
        from backend.api import app

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            src_id = "r4_conv_src"
            dst_id = "r4_conv_dst"
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.character.get_characters_dir", return_value=chars_dir):
                world_manager.save_character(src_id, _make_character(src_id))
                world_manager.save_character(dst_id, _make_character(dst_id))

                client = TestClient(app, base_url="http://127.0.0.1:8000")
                # 1) Self-target MUST return 400 and NOT delete source save
                self_resp = client.post(
                    "/api/ghost/convert_to_npc",
                    json={"character_id": src_id, "target_character_id": src_id},
                    headers=_auth_headers(),
                )
                self.assertEqual(self_resp.status_code, 400)
                self.assertTrue((chars_dir / f"{src_id}.json").exists())

                # 2) Valid cross-save conversion locks both IDs, writes custom_npc with avatar_url="", archives source
                lock_calls = []
                real_lock = world_manager.character_write_lock

                def _tracking_lock(cid, world_id=None):
                    lock_calls.append(cid)
                    return real_lock(cid, world_id)

                with mock.patch("backend.world_manager.character_write_lock", side_effect=_tracking_lock):
                    ok_resp = client.post(
                        "/api/ghost/convert_to_npc",
                        json={"character_id": src_id, "target_character_id": dst_id},
                        headers=_auth_headers(),
                    )
                self.assertEqual(ok_resp.status_code, 200, ok_resp.text)
                self.assertEqual(ok_resp.json()["custom_scope"], "save")
                self.assertIn(dst_id, lock_calls)
                self.assertIn(src_id, lock_calls)
                self.assertFalse((chars_dir / f"{src_id}.json").exists())

                dst_saved = json.loads((chars_dir / f"{dst_id}.json").read_text(encoding="utf-8"))
                self.assertEqual(len(dst_saved["custom_npcs"]), 1)
                self.assertEqual(dst_saved["custom_npcs"][0]["avatar_url"], "")
                self.assertEqual(dst_saved["custom_npcs"][0]["custom_scope"], "save")


class TestR4P1Bug22WorldEconomyFourFixes(unittest.TestCase):
    """P1 #22: No remote barter at empty scenes, no NPC bilocation, full-bag eientei_brew, health/energy sync."""

    def test_remote_barter_blocked_and_no_npc_bilocation(self):
        from backend.services.world_economy_service import (
            _scene_present_npc_names,
            get_world_services_view,
            perform_world_service_action,
        )

        # 1) Empty custom scene has no barters and rejects remote barter
        char_empty = _make_character(
            "r4_empty_barter",
            status={"current_scene": "无人秘境", "health": 100, "is_dead": False},
            life_state={"npc_resources": {"博丽灵梦": {"茶": 3}}},
        )
        view = get_world_services_view(char_empty)
        self.assertEqual(view["present_npcs"], [])
        self.assertEqual(view["npc_barters"], [])
        with self.assertRaises(ValueError):
            perform_world_service_action(char_empty, "npc_barter", npc_name="博丽灵梦", item_id="茶")

        # 2) NPC bilocation: at 19:00 Reimu is scheduled at 人间之里, NOT 博丽神社
        char_evening = _make_character(
            "r4_bilocation",
            status={"current_scene": "博丽神社", "health": 100, "is_dead": False},
            time={"current_day": 1, "current_hour": 19, "chapter_time_remaining": 72},
        )
        shrine_npcs = _scene_present_npc_names(char_evening, "博丽神社")
        village_npcs = _scene_present_npc_names(char_evening, "人间之里")
        self.assertNotIn("博丽灵梦", shrine_npcs)
        self.assertIn("博丽灵梦", village_npcs)

    def test_full_bag_eientei_brew_and_vital_status_sync(self):
        from backend.services.world_economy_service import perform_world_service_action

        # 3) 30/30 full bag with exact 药材×2 succeeds cleanly
        full_items = [{"name": f"杂物_{i}", "quantity": 1} for i in range(29)] + [{"name": "药材", "quantity": 2}]
        char_brew = _make_character(
            "r4_brew_full",
            status={"current_scene": "永远亭", "health": 100, "is_dead": False},
            inventory_state={"items": full_items, "equipped": [], "currency": 100},
        )
        res = perform_world_service_action(char_brew, "eientei_brew")
        self.assertEqual(res["item"], "恢复药")
        names = [it["name"] for it in char_brew["inventory_state"]["items"]]
        self.assertNotIn("药材", names)
        self.assertIn("恢复药", names)
        self.assertEqual(len(names), 30)

        # 30/30 full bag with 药材×5 fails cleanly WITHOUT losing herbs
        full_items_5 = [{"name": f"杂物_{i}", "quantity": 1} for i in range(29)] + [{"name": "药材", "quantity": 5}]
        char_brew_fail = _make_character(
            "r4_brew_full_5",
            status={"current_scene": "永远亭", "health": 100, "is_dead": False},
            inventory_state={"items": full_items_5, "equipped": [], "currency": 100},
        )
        with self.assertRaises(ValueError):
            perform_world_service_action(char_brew_fail, "eientei_brew")
        herb_after = next(it for it in char_brew_fail["inventory_state"]["items"] if it["name"] == "药材")
        self.assertEqual(herb_after["quantity"], 5)

        # 4) eientei_purify syncs status.health and time.energy_state
        char_purify = _make_character(
            "r4_purify_sync",
            status={"current_scene": "永远亭", "health": "濒危", "is_dead": False},
            time={"current_day": 1, "current_hour": 12, "energy_state": "极度疲惫", "chapter_time_remaining": 72},
            player_state={"受伤": 90, "疲劳": 90, "异变污染": 40, "灵力": 50, "结界共鸣": 50},
            inventory_state={"items": [], "equipped": [], "currency": 100},
        )
        perform_world_service_action(char_purify, "eientei_purify")
        self.assertEqual(char_purify["player_state"]["受伤"], 65)
        self.assertEqual(char_purify["status"]["health"], 35)
        self.assertEqual(char_purify["player_state"]["疲劳"], 80)
        self.assertEqual(char_purify["time"]["energy_state"], "疲惫不堪")


class TestR4P1Bug23PersonalEventsCompletion(unittest.TestCase):
    """P1 #23: Personal events complete via complete_linked_events even when discovered at a secondary scene."""

    def test_personal_events_with_secondary_discovery_scene_complete_deterministically(self):
        from backend.services.life_simulation_service import (
            complete_linked_events,
            ensure_life_state,
            register_event,
        )

        events_doc = json.loads((REPO_ROOT / "worlds" / "world_touhou" / "events.json").read_text(encoding="utf-8"))
        life_doc = json.loads((REPO_ROOT / "worlds" / "world_touhou" / "life_content.json").read_text(encoding="utf-8"))
        activities = {act["id"]: act for act in life_doc["activities"]}

        for event_id in ("pe_marisa_2", "pe_mokou_1", "pe_mokou_2", "pe_reimu_2"):
            ev = next(e for e in events_doc["personal_events"] if e["id"] == event_id)
            activity = activities[ev["activity_id"]]
            discovery_scene = ev["scenes"][0]
            char = _make_character(f"r4_ev_{event_id}")
            register_event(char, {**ev, "scene": discovery_scene})
            ensure_life_state(char)["events"][event_id]["status"] = "participating"
            char.setdefault("open_events", []).append({"id": event_id, "status": "participating"})

            complete_linked_events(char, activity, [ev["npc"]], activity["scene"])
            self.assertEqual(
                ensure_life_state(char)["events"][event_id]["status"],
                "completed",
                msg=f"{event_id} failed to complete via {activity['id']} at {activity['scene']}",
            )
            self.assertEqual(char["open_events"][-1]["status"], "completed")


class TestR4P1Bug24GhostLocationsAndValidator(unittest.TestCase):
    """P1 #24: Canonical locations replace ghost aliases in rules/factions/events/incidents and validator enforces them."""

    def test_canonical_tables_legacy_compat_and_validator_enforcement(self):
        from backend.services.content_validation_service import validate_world_content
        from backend.services.game_rules import HIGH_DANGER_SCENES, resolve_turn_rules
        from backend.services.progression_service import SCENE_FACTIONS, apply_progression_updates

        world_root = REPO_ROOT / "worlds" / "world_touhou"
        loc_doc = json.loads((world_root / "locations" / "location_base.json").read_text(encoding="utf-8"))
        canonical_locs = {item["name"] for item in loc_doc["locations"]}

        # 1) game_rules.HIGH_DANGER_SCENES
        for ghost in ("迷途竹林", "旧地狱"):
            self.assertNotIn(ghost, HIGH_DANGER_SCENES)
            self.assertNotIn(ghost, SCENE_FACTIONS)
        for required in ("永远亭", "地狱", "畜生界", "后户之国"):
            self.assertIn(required, HIGH_DANGER_SCENES)
        self.assertEqual(set(SCENE_FACTIONS), canonical_locs)

        # 2) Legacy save standing at "迷途竹林" still gets nighttime pollution & faction reputation
        legacy_char = _make_character(
            "r4_legacy_alias",
            status={"current_scene": "迷途竹林", "health": 100, "is_dead": False},
            time={"current_day": 1, "current_hour": 23, "chapter_time_remaining": 72},
            player_state={"异变污染": 10, "结界共鸣": 30, "疲劳": 10, "灵力": 50, "受伤": 0},
        )
        resolve_turn_rules(legacy_char, {}, "在夜色中四处巡视", [])
        self.assertGreaterEqual(legacy_char["player_state"]["异变污染"], 12)
        apply_progression_updates(legacy_char, {}, "迷途竹林", "主动帮助迷路居民")
        self.assertGreater(legacy_char["reputation"].get("永远亭", 0), 0)

        # New canonical locations earn faction reputation
        backdoor_char = _make_character("r4_backdoor_rep")
        apply_progression_updates(backdoor_char, {}, "后户之国", "帮助修补秘门")
        self.assertGreater(backdoor_char["reputation"].get("后户之国", 0), 0)

        # 3) Validator passes cleanly on real world and rejects ghost location in overrides
        clean_report = validate_world_content(world_root)
        self.assertTrue(clean_report["valid"], clean_report["errors"])
        self.assertEqual(clean_report["counts"]["scene_faction_locations"], len(canonical_locs))

        events_doc = json.loads((world_root / "events.json").read_text(encoding="utf-8"))
        events_doc["personal_events"][0]["scenes"] = ["迷途竹林"]
        bad_report = validate_world_content(world_root, overrides={"events.json": events_doc}, check_code_tables=False)
        self.assertFalse(bad_report["valid"])
        self.assertTrue(any("canonical location" in err for err in bad_report["errors"]))


if __name__ == "__main__":
    unittest.main()
