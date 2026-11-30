"""Regression tests for Phase 1 engineering, security, reliability, and CI fixes."""

import asyncio
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import app, _allowed_cors_origins
from backend.security import (
    DEFAULT_GM_TRIGGER_KEYWORD,
    SESSION_TOKEN,
    TOKEN_HEADER,
    consume_gm_grant,
    gm_env_enabled,
    issue_gm_grant,
)
import backend.security as security_mod
from backend.routes.ghost import GM_EXIT_KEYWORD, check_and_enable_gm_mode
from backend.services.ai_provider_service import provider_descriptor, structured_request_options
from backend.services import agent_scheduler
from backend.services.turn_coordinator import TurnCoordinator
from backend.desktop_launcher import _is_valid_local_url, _write_json_atomic
from backend.utils.json_utils import load_json_file, safe_json_loads, save_json_file
import backend.world_manager as wm


class Phase1SecurityAndConfigTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {TOKEN_HEADER: SESSION_TOKEN}

    def test_cors_origins_restricted_by_default_and_supports_env_override(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOUHOU_CORS_ORIGINS", None)
            origins = _allowed_cors_origins()
            self.assertNotIn("*", origins)
            self.assertTrue(any(o.startswith("http://127.0.0.1:") for o in origins))
            self.assertTrue(any(o.startswith("http://localhost:") for o in origins))

        with patch.dict(os.environ, {"TOUHOU_CORS_ORIGINS": "http://127.0.0.1:5173, http://localhost:3000"}):
            origins = _allowed_cors_origins()
            self.assertIn("http://127.0.0.1:5173", origins)
            self.assertIn("http://localhost:3000", origins)

    def test_security_headers_present_on_index_and_api(self):
        res_api = self.client.get("/api/ghost/origin_presets", headers=self.headers)
        self.assertEqual(res_api.status_code, 200)
        self.assertEqual(res_api.headers.get("x-frame-options"), "DENY")
        self.assertEqual(res_api.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("frame-ancestors 'none'", res_api.headers.get("content-security-policy", ""))
        self.assertIn("no-store", res_api.headers.get("cache-control", ""))

        res_index = self.client.get("/")
        self.assertEqual(res_index.status_code, 200)
        self.assertEqual(res_index.headers.get("x-frame-options"), "DENY")
        self.assertIn("no-store", res_index.headers.get("cache-control", ""))

    def test_gm_grant_is_one_time_and_forged_gm_mode_is_rejected(self):
        grant = issue_gm_grant()
        self.assertTrue(consume_gm_grant(grant))
        # Second consumption must fail
        self.assertFalse(consume_gm_grant(grant))
        self.assertFalse(consume_gm_grant("forged-token"))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TOUHOU_ENABLE_GM", None)
                os.environ.pop("TOUHOU_E2E_MOCK_AI", None)
                self.assertFalse(gm_env_enabled())
                resp = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={
                        "profile": {
                            "name": "伪造制作人",
                            "age": 22,
                            "identity": "旅人",
                            "gm_mode": True,
                        }
                    },
                )
                self.assertEqual(resp.status_code, 200)
                char_id = resp.json()["character_id"]
                loaded = wm.load_character(char_id)
                self.assertFalse(loaded.get("gm_mode"))

                # Valid server-issued grant succeeds
                valid_grant = issue_gm_grant()
                resp_ok = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={
                        "profile": {
                            "name": "正牌制作人",
                            "age": 25,
                            "identity": "制作人",
                            "gm_mode": True,
                            "gm_grant": valid_grant,
                        }
                    },
                )
                self.assertEqual(resp_ok.status_code, 200)
                loaded_gm = wm.load_character(resp_ok.json()["character_id"])
                self.assertTrue(loaded_gm.get("gm_mode"))

    def test_gm_grant_has_no_ttl_and_unified_endpoint_covers_manual_and_ingame_toggle(self):
        # Default grant has no 10-minute expiration (valid even after +86400s monotonic jump)
        with patch.object(security_mod.time, "monotonic", return_value=1000.0):
            long_lived = issue_gm_grant()
        with patch.object(security_mod.time, "monotonic", return_value=1000.0 + 86400.0):
            self.assertTrue(consume_gm_grant(long_lived))
            self.assertFalse(consume_gm_grant(long_lived))

        # Explicit ttl_seconds remains supported for callers/tests
        with patch.object(security_mod.time, "monotonic", return_value=2000.0):
            short_lived = issue_gm_grant(ttl_seconds=5.0)
        with patch.object(security_mod.time, "monotonic", return_value=2006.0):
            self.assertFalse(consume_gm_grant(short_lived))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TOUHOU_ENABLE_GM", None)
                os.environ.pop("TOUHOU_E2E_MOCK_AI", None)
                os.environ.pop("TOUHOU_GM_KEYWORD", None)

                # Invalid keyword rejected with 403
                bad_grant = self.client.post(
                    "/api/ghost/gm_grant",
                    headers=self.headers,
                    json={"text": "普通角色描述"},
                )
                self.assertEqual(bad_grant.status_code, 403)

                # Valid keyword issues a single-use grant usable for manual create_character
                ok_grant = self.client.post(
                    "/api/ghost/gm_grant",
                    headers=self.headers,
                    json={"text": f"{DEFAULT_GM_TRIGGER_KEYWORD} 手动建卡测试"},
                )
                self.assertEqual(ok_grant.status_code, 200)
                body = ok_grant.json()
                self.assertTrue(body.get("granted"))
                manual_token = body.get("gm_grant")
                self.assertTrue(manual_token)

                # Manual create_character succeeds with grant and rejects replay
                created = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={
                        "profile": {
                            "name": "手动制作人",
                            "age": 25,
                            "identity": "制作人",
                            "gm_grant": manual_token,
                        }
                    },
                )
                self.assertEqual(created.status_code, 200)
                gm_cid = created.json()["character_id"]
                self.assertTrue(wm.load_character(gm_cid).get("gm_mode"))

                replayed = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={
                        "profile": {
                            "name": "重放制作人",
                            "age": 25,
                            "identity": "制作人",
                            "gm_mode": True,
                            "gm_grant": manual_token,
                        }
                    },
                )
                self.assertEqual(replayed.status_code, 200)
                self.assertFalse(wm.load_character(replayed.json()["character_id"]).get("gm_mode"))

                # Existing GM save loads and continues working without any token
                loaded_resp = self.client.post(
                    "/api/ghost/load_character",
                    headers=self.headers,
                    json={"character_id": gm_cid},
                )
                self.assertEqual(loaded_resp.status_code, 200)
                self.assertTrue(loaded_resp.json().get("gm_mode"))
                existing_gm_char = wm.load_character(gm_cid)
                self.assertTrue(bool(check_and_enable_gm_mode(existing_gm_char, "随便走走", gm_cid, persist=False)))

                # In-game toggle: keyword without grant does NOT escalate
                normal_char = {"gm_mode": False}
                prefix_denied = check_and_enable_gm_mode(
                    normal_char, DEFAULT_GM_TRIGGER_KEYWORD, "cid-normal", persist=False
                )
                self.assertEqual(prefix_denied, "")
                self.assertFalse(normal_char["gm_mode"])

                # In-game toggle: keyword with fresh grant enables GM once; replay fails; exit works without grant
                ingame_grant = self.client.post(
                    "/api/ghost/gm_grant",
                    headers=self.headers,
                    json={"keyword": DEFAULT_GM_TRIGGER_KEYWORD},
                ).json()["gm_grant"]
                prefix_ok = check_and_enable_gm_mode(
                    normal_char,
                    DEFAULT_GM_TRIGGER_KEYWORD,
                    "cid-normal",
                    persist=False,
                    gm_grant=ingame_grant,
                )
                self.assertTrue(bool(prefix_ok))
                self.assertTrue(normal_char["gm_mode"])

                # Disabling GM via exit keyword requires no new grant
                prefix_exit = check_and_enable_gm_mode(
                    normal_char, GM_EXIT_KEYWORD, "cid-normal", persist=False
                )
                self.assertEqual(prefix_exit, "")
                self.assertFalse(normal_char["gm_mode"])

                # Replaying already-consumed grant cannot re-enable GM
                prefix_replay = check_and_enable_gm_mode(
                    normal_char,
                    DEFAULT_GM_TRIGGER_KEYWORD,
                    "cid-normal",
                    persist=False,
                    gm_grant=ingame_grant,
                )
                self.assertEqual(prefix_replay, "")
                self.assertFalse(normal_char["gm_mode"])

            # Optional TOUHOU_GM_KEYWORD env override works on /api/ghost/gm_grant
            with patch.dict(os.environ, {"TOUHOU_GM_KEYWORD": "【自定义制作人口令】"}, clear=False):
                custom_ok = self.client.post(
                    "/api/ghost/gm_grant",
                    headers=self.headers,
                    json={"text": "测试【自定义制作人口令】"},
                )
                self.assertEqual(custom_ok.status_code, 200)
                self.assertTrue(consume_gm_grant(custom_ok.json()["gm_grant"]))

    def test_deepseek_hostname_check_rejects_spoofed_domains(self):
        models = ["deepseek-v4-flash"]
        self.assertEqual(provider_descriptor("https://api.deepseek.com/v1", models, models[0])["name"], "DeepSeek")
        self.assertEqual(provider_descriptor("https://deepseek.com", models, models[0])["name"], "DeepSeek")
        self.assertNotEqual(provider_descriptor("https://evil-deepseek.com/v1", models, models[0])["name"], "DeepSeek")
        self.assertNotEqual(provider_descriptor("https://deepseek.com.attacker.tld/v1", models, models[0])["name"], "DeepSeek")
        self.assertNotEqual(provider_descriptor("http://127.0.0.1:8080/deepseek.com", models, models[0])["name"], "DeepSeek")
        self.assertIn("response_format", structured_request_options("https://api.deepseek.com/v1", "deepseek-v4-flash"))
        self.assertEqual(structured_request_options("https://evil-deepseek.com/v1", "deepseek-v4-flash"), {})

    def test_desktop_launcher_url_validation_and_atomic_write(self):
        self.assertTrue(_is_valid_local_url("http://127.0.0.1:8000"))
        self.assertTrue(_is_valid_local_url("http://127.0.0.1:8000/"))
        self.assertFalse(_is_valid_local_url("https://evil.example/"))
        self.assertFalse(_is_valid_local_url("http://127.0.0.1:8000/../../etc"))
        self.assertFalse(_is_valid_local_url("javascript:alert(1)"))

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "launcher.json"
            _write_json_atomic(target, {"ok": True, "port": 8000})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True, "port": 8000})


class Phase1ReliabilityAndRoutesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {TOKEN_HEADER: SESSION_TOKEN}

    def test_npcs_all_and_add_npc_routes_work_and_validate_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds):
                res_all = self.client.get("/api/ghost/npcs/all", headers=self.headers)
                self.assertEqual(res_all.status_code, 200)
                npcs = res_all.json()["npcs"]
                self.assertGreaterEqual(len(npcs), 90)

                # Reject path-traversal NPC ID
                bad = self.client.post(
                    "/api/ghost/add_npc",
                    headers=self.headers,
                    json={"npc": {"id": "../evil", "name": "恶意人物"}},
                )
                self.assertEqual(bad.status_code, 400)

                # Add valid custom NPC
                ok = self.client.post(
                    "/api/ghost/add_npc",
                    headers=self.headers,
                    json={
                        "npc": {
                            "id": "npc_custom_test_01",
                            "name": "测试旅人小雾",
                            "gender": "女",
                            "location_id": "博丽神社",
                            "profile": {"identity": "自定义访客", "personality": "温和"},
                        }
                    },
                )
                self.assertEqual(ok.status_code, 200)
                res_after = self.client.get("/api/ghost/npcs/all", headers=self.headers)
                names = {item["name"] for item in res_after.json()["npcs"]}
                self.assertIn("测试旅人小雾", names)

    def test_turn_coordinator_cancel_event_is_decoupled(self):
        async def run():
            coord = TurnCoordinator()
            started = asyncio.Event()
            release = asyncio.Event()
            cancel_event_ref = {}

            async def op():
                cancel_event_ref["ev"] = coord.get_cancel_event("char-1", "turn-1")
                started.set()
                await release.wait()
                return {"ok": True}

            task = asyncio.create_task(
                coord.execute(character_id="char-1", turn_id="turn-1", kind="test", operation=op)
            )
            await started.wait()
            self.assertIsNotNone(cancel_event_ref["ev"])
            self.assertFalse(cancel_event_ref["ev"].is_set())
            # Explicit cancel sets cancel_event and aborts task
            cancelled = await coord.cancel(character_id="char-1", turn_id="turn-1")
            self.assertTrue(cancelled)
            self.assertTrue(cancel_event_ref["ev"].is_set())
            with self.assertRaises(asyncio.CancelledError):
                await task

        asyncio.run(run())

    def test_services_package_lazy_import_works_without_openai(self):
        code = (
            "import sys; sys.modules['openai'] = None; "
            "import backend.services; "
            "from backend.services.content_validation_service import validate_world_content; "
            "print('LAZY_OK')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("LAZY_OK", proc.stdout)

    def test_agent_scheduler_breaks_circular_dependencies(self):
        import inspect
        src = inspect.getsource(agent_scheduler.run_agent_turn)
        self.assertIn("if not batch and waiting:", src)
        self.assertIn("chosen = min(waiting)", src)

    def test_json_utils_preserves_empty_list_default(self):
        self.assertEqual(safe_json_loads("not-json", default=[]), [])
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            self.assertEqual(load_json_file(missing, default=[]), [])
            target = Path(tmp) / "saved.json"
            self.assertTrue(save_json_file(target, [1, 2, 3]))
            self.assertEqual(load_json_file(target, default=[]), [1, 2, 3])

    def test_delete_and_archive_clean_up_companion_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds):
                resp = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={"profile": {"name": "清理测试", "age": 20, "identity": "旅人"}},
                )
                self.assertEqual(resp.status_code, 200)
                cid = resp.json()["character_id"]
                chars_dir = wm.get_characters_dir()
                snap_dir = chars_dir / "_snapshots" / cid
                snap_dir.mkdir(parents=True, exist_ok=True)
                (snap_dir / "snap1.json").write_text("{}", encoding="utf-8")

                del_resp = self.client.delete(f"/api/ghost/delete_character/{cid}", headers=self.headers)
                self.assertEqual(del_resp.status_code, 200)
                self.assertFalse((chars_dir / f"{cid}.json").exists())
                self.assertFalse((chars_dir / f"{cid}_tasks.json").exists())
                self.assertFalse(snap_dir.exists())

    def test_content_preview_excludes_runtime_dirs(self):
        import inspect
        from backend.services import content_validation_service as cvs
        src = inspect.getsource(cvs.validate_editable_content)
        self.assertIn("sessions", src)
        self.assertIn("_content_backups", src)

    def test_build_identity_hashes_runtime_and_dev_requirements(self):
        bi = importlib.import_module("build_identity")
        info = bi.build_identity(Path(__file__).resolve().parents[2], source_worlds=True)
        self.assertIn("requirements-runtime.txt", info["files"])
        self.assertIn("requirements-dev.txt", info["files"])
        self.assertTrue(len(info["build_id"]) >= 8)


if __name__ == "__main__":
    unittest.main()
