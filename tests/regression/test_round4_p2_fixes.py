"""Regression tests for Round 4 P2 (all 13 minor & polish items)."""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.api import app

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_build_release_module():
    spec = importlib.util.spec_from_file_location(
        "build_release_script_p2", REPO_ROOT / "scripts" / "build-release.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestP2FrontendAndAssets(unittest.TestCase):
    """Covers P2-1 through P2-6 (avatar aliases, scene-art aliases, weather CSS, favicon, PNG import, CSP note)."""

    def setUp(self):
        self.client = TestClient(app)

    def test_p2_1_legacy_npc_avatar_aliases_redirect_for_all_id_aliases(self):
        cases = (
            ("/avatars/npc_chiyoda.png", "/avatars/npc_takane.png"),
            ("/avatars/npc_chiyoda.webp", "/avatars/npc_takane.webp"),
            ("/avatars/npc_hisami_c.png", "/avatars/npc_hisami.png"),
            ("/avatars/npc_hisami_c.webp", "/avatars/npc_hisami.webp"),
            ("/avatars/npc_patchouli_n.png", "/avatars/npc_patchouli.png"),
            ("/avatars/npc_patchouli_n.webp", "/avatars/npc_patchouli.webp"),
            ("/avatars/hakurei_reimu.png", "/avatars/npc_reimu.png"),
        )
        for source_url, expected_target in cases:
            no_follow = self.client.get(source_url, follow_redirects=False)
            self.assertEqual(no_follow.status_code, 307, source_url)
            self.assertEqual(no_follow.headers.get("location"), expected_target, source_url)
            followed = self.client.get(source_url, follow_redirects=True)
            self.assertEqual(followed.status_code, 200, source_url)
            self.assertGreater(len(followed.content), 0, source_url)

    def test_p2_2_scene_art_maps_legacy_location_aliases(self):
        script = (
            "import { getSceneArtwork } from './js/ghost/ui/scene-art.js';"
            "console.log(JSON.stringify({"
            "bamboo: getSceneArtwork('迷途竹林'),"
            "eientei: getSceneArtwork('永远亭'),"
            "oldHell: getSceneArtwork('旧地狱'),"
            "chireiden: getSceneArtwork('地灵殿'),"
            "hell: getSceneArtwork('地狱')"
            "}));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        result = json.loads(proc.stdout.strip())
        self.assertEqual(result["bamboo"], "/static/scene-eientei-v1.png")
        self.assertEqual(result["bamboo"], result["eientei"])
        self.assertEqual(result["oldHell"], "/static/scene-chireiden-v1.png")
        self.assertEqual(result["oldHell"], result["chireiden"])
        self.assertEqual(result["hell"], "/static/scene-hell-v1.png")

    def test_p2_3_weather_css_tokens_cover_all_non_clear_weathers_without_wiping_scene_bg(self):
        from backend.services.world_economy_service import WEATHER_META

        css_text = (REPO_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        tokens = {
            meta["css"]
            for meta in WEATHER_META.values()
            if meta.get("css") and meta["css"] != "clear"
        }
        self.assertTrue({"full_moon", "crimson_heat", "mountain_wind"}.issubset(tokens))
        for token in sorted(tokens):
            pattern = re.compile(
                rf'\.th-game\[data-weather="{re.escape(token)}"\]\s+\.th-scene-heading\s*\{{([^}}]*)\}}',
                re.DOTALL,
            )
            matches = pattern.findall(css_text)
            self.assertTrue(matches, f"Missing CSS rule for data-weather={token}")
            combined = "\n".join(matches)
            self.assertIn("background-image:", combined, token)
            self.assertIn("var(--scene-background", combined, token)
            self.assertNotRegex(combined, r"(?<![-\w])background\s*:", token)

    def test_p2_4_favicon_ico_returns_200_ok(self):
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(len(resp.content), 0)
        self.assertIn("icon", resp.headers.get("content-type", "").lower())
        head = self.client.head("/favicon.ico")
        self.assertEqual(head.status_code, 200)
        index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("/favicon.ico", index_html)

    def test_p2_5_character_import_dialog_supports_png_extension_fallback(self):
        source = (REPO_ROOT / "js" / "vue" / "character-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("file.type === 'image/png'", source)
        self.assertIn(".toLowerCase().endsWith('.png')", source)
        self.assertIn("accept=\"image/png,.png,application/json,.json\"", source)
        npc_dialog_source = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("file.type === 'image/png' || String(file.name || '').toLowerCase().endsWith('.png')", npc_dialog_source)
        self.assertIn("accept=\"image/png,.png,application/json,.json,.txt\"", npc_dialog_source)

    def test_p2_6_csp_retains_vue3_unsafe_eval_with_clear_documentation(self):
        from backend import security

        self.assertIn("script-src 'self' 'unsafe-eval'", security.CONTENT_SECURITY_POLICY)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", security.CONTENT_SECURITY_POLICY)
        self.assertIn("object-src 'none'", security.CONTENT_SECURITY_POLICY)
        self.assertIn("frame-ancestors 'none'", security.CONTENT_SECURITY_POLICY)
        source = (REPO_ROOT / "backend" / "security.py").read_text(encoding="utf-8")
        self.assertIn("Vue 3", source)
        self.assertIn("unsafe-eval", source)
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-security-policy"), security.CONTENT_SECURITY_POLICY)


class TestP2BackendAndPackaging(unittest.TestCase):
    """Covers P2-7 through P2-13."""

    def test_p2_7_non_windows_keyring_is_scoped_by_secret_path_with_legacy_fallback(self):
        from backend.utils import secret_store

        backing: dict[tuple[str, str], str] = {}
        fake_keyring = types.ModuleType("keyring")

        def set_password(service, account, value):
            backing[(service, account)] = value

        def get_password(service, account):
            return backing.get((service, account))

        fake_keyring.set_password = set_password
        fake_keyring.get_password = get_password

        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "profile_a" / "api_key.dat"
            path_b = Path(tmp) / "profile_b" / "api_key.dat"
            path_legacy = Path(tmp) / "legacy" / "api_key.dat"
            fake_os = MagicMock(wraps=secret_store.os)
            fake_os.name = "posix"
            with patch.dict(sys.modules, {"keyring": fake_keyring}), patch.object(secret_store, "os", fake_os):
                secret_store.save_secret(path_a, "sk-profile-alpha")
                secret_store.save_secret(path_b, "sk-profile-beta")
                self.assertEqual(secret_store.load_secret(path_a), "sk-profile-alpha")
                self.assertEqual(secret_store.load_secret(path_b), "sk-profile-beta")
                self.assertEqual(len(backing), 2)
                accounts = {acct for _, acct in backing}
                self.assertNotIn(secret_store._KEYRING_ACCOUNT, accounts)

                # Legacy THKEYRING1 file still recovers from legacy global keyring entry
                backing[(secret_store._KEYRING_SERVICE, secret_store._KEYRING_ACCOUNT)] = "sk-legacy-user"
                path_legacy.parent.mkdir(parents=True, exist_ok=True)
                path_legacy.write_bytes(secret_store._KEYRING_MARKER)
                self.assertEqual(secret_store.load_secret(path_legacy), "sk-legacy-user")

    def test_p2_8_life_simulation_reads_events_from_worlds_dir_first_then_base_dir(self):
        from backend import config as cfg
        from backend.services.life_simulation_service import upgrade_legacy_discoveries

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            worlds_dir = tmp_root / "custom_worlds"
            base_dir = tmp_root / "bundled"
            (worlds_dir / cfg.DEFAULT_WORLD_ID).mkdir(parents=True)
            (base_dir / "worlds" / cfg.DEFAULT_WORLD_ID).mkdir(parents=True)
            (worlds_dir / cfg.DEFAULT_WORLD_ID / "events.json").write_text(
                json.dumps(
                    {
                        "personal_events": [
                            {
                                "id": "pe_override_test",
                                "title": "编辑器覆盖标题",
                                "description": "来自 WORLDS_DIR",
                                "scenes": ["博丽神社"],
                                "npc": "博丽灵梦",
                            }
                        ],
                        "ambient_events": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (base_dir / "worlds" / cfg.DEFAULT_WORLD_ID / "events.json").write_text(
                json.dumps(
                    {
                        "personal_events": [
                            {
                                "id": "pe_override_test",
                                "title": "内置默认标题",
                                "description": "来自 BASE_DIR",
                                "scenes": ["博丽神社"],
                                "npc": "博丽灵梦",
                            }
                        ],
                        "ambient_events": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with patch.object(cfg, "WORLDS_DIR", worlds_dir), patch.object(cfg, "BASE_DIR", base_dir):
                char1 = {"event_flags": {"dynamic_events": {"seen": {"pe_override_test": {"hour": 1}}}}}
                upgrade_legacy_discoveries(char1)
                self.assertEqual(char1["life_state"]["events"]["pe_override_test"]["title"], "编辑器覆盖标题")

                # Removing WORLDS_DIR copy falls back cleanly to BASE_DIR
                (worlds_dir / cfg.DEFAULT_WORLD_ID / "events.json").unlink()
                char2 = {"event_flags": {"dynamic_events": {"seen": {"pe_override_test": {"hour": 1}}}}}
                upgrade_legacy_discoveries(char2)
                self.assertEqual(char2["life_state"]["events"]["pe_override_test"]["title"], "内置默认标题")

    def test_p2_9_cross_platform_frozen_dir_localhost_url_and_win32_handle_signatures(self):
        from backend.config import _default_frozen_data_dir
        from backend.desktop_launcher import _configure_win32_mutex_api, _is_valid_local_url

        fake_home = Path("/home/tester")
        self.assertEqual(
            _default_frozen_data_dir(platform="linux", env={}, home=fake_home),
            fake_home / ".local" / "share" / "TouHou",
        )
        self.assertEqual(
            _default_frozen_data_dir(platform="linux", env={"XDG_DATA_HOME": "/srv/xdg"}, home=fake_home),
            Path("/srv/xdg/TouHou"),
        )
        self.assertEqual(
            _default_frozen_data_dir(platform="darwin", env={}, home=fake_home),
            fake_home / "Library" / "Application Support" / "TouHou",
        )
        self.assertEqual(
            _default_frozen_data_dir(platform="win32", env={"LOCALAPPDATA": "/win/local"}, home=fake_home),
            Path("/win/local/TouHou"),
        )
        self.assertNotIn("AppData", str(_default_frozen_data_dir(platform="linux", env={}, home=fake_home)))
        self.assertNotIn("AppData", str(_default_frozen_data_dir(platform="darwin", env={}, home=fake_home)))

        self.assertTrue(_is_valid_local_url("http://127.0.0.1:8000"))
        self.assertTrue(_is_valid_local_url("http://localhost:8000"))
        self.assertTrue(_is_valid_local_url("http://localhost:18080/"))
        self.assertFalse(_is_valid_local_url("http://localhost:0"))
        self.assertFalse(_is_valid_local_url("http://localhost:70000"))
        self.assertFalse(_is_valid_local_url("http://evil.localhost:8000"))

        class _FakeFn:
            argtypes = None
            restype = None

        class _FakeKernel32:
            def __init__(self):
                self.CreateMutexW = _FakeFn()
                self.CloseHandle = _FakeFn()
                self.GetLastError = _FakeFn()

        kernel32 = _FakeKernel32()
        _configure_win32_mutex_api(kernel32)
        self.assertEqual(ctypes.sizeof(kernel32.CreateMutexW.restype), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(ctypes.sizeof(kernel32.CloseHandle.argtypes[0]), ctypes.sizeof(ctypes.c_void_p))
        self.assertIsNotNone(kernel32.GetLastError.restype)

    def test_p2_10_select_npc_initiative_enforces_chain_ready(self):
        from backend.services.dynamic_event_service import select_npc_initiative

        with tempfile.TemporaryDirectory() as tmp:
            events_path = Path(tmp) / "events.json"
            events_path.write_text(
                json.dumps(
                    {
                        "personal_events": [
                            {
                                "id": "pe_chain_stage2",
                                "title": "第二阶段来信",
                                "npc": "雾雨魔理沙",
                                "chain": "marisa_chain",
                                "stage": 2,
                                "scenes": ["魔法之森"],
                                "description": "需要完成阶段1才能触发",
                                "hooks": ["回信"],
                            }
                        ],
                        "ambient_events": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Pick a character_id whose deterministic roll passes (< 45) for day=2, hour=0
            passing_cid = None
            for idx in range(200):
                cid = f"char_init_{idx}"
                probe = {
                    "character_id": cid,
                    "time": {"current_day": 2, "current_hour": 0},
                    "relationship_progress": {"雾雨魔理沙": {"score": 60}},
                    "life_state": {
                        "events": {
                            "pe_chain_stage1": {
                                "id": "pe_chain_stage1",
                                "chain": "marisa_chain",
                                "stage": 1,
                                "status": "completed",
                            }
                        }
                    },
                }
                if select_npc_initiative(probe, events_path, "博丽神社", []) is not None:
                    passing_cid = cid
                    break
            self.assertIsNotNone(passing_cid)

            # Without stage 1 completed, stage 2 must NOT trigger
            blocked_char = {
                "character_id": passing_cid,
                "time": {"current_day": 2, "current_hour": 0},
                "relationship_progress": {"雾雨魔理沙": {"score": 60}},
                "life_state": {
                    "events": {
                        "pe_chain_stage1": {
                            "id": "pe_chain_stage1",
                            "chain": "marisa_chain",
                            "stage": 1,
                            "status": "participating",
                        }
                    }
                },
            }
            self.assertIsNone(select_npc_initiative(blocked_char, events_path, "博丽神社", []))

            # Once stage 1 is completed, stage 2 triggers cleanly
            ready_char = {
                "character_id": passing_cid,
                "time": {"current_day": 2, "current_hour": 0},
                "relationship_progress": {"雾雨魔理沙": {"score": 60}},
                "life_state": {
                    "events": {
                        "pe_chain_stage1": {
                            "id": "pe_chain_stage1",
                            "chain": "marisa_chain",
                            "stage": 1,
                            "status": "completed",
                        }
                    }
                },
            }
            result = select_npc_initiative(ready_char, events_path, "博丽神社", [])
            self.assertIsNotNone(result)
            self.assertEqual(result["id"], "initiative_pe_chain_stage2")

    def test_p2_11_turn_workflow_coordinates_raw_sql_and_saver_lock_under_concurrency(self):
        from backend.services import turn_workflow

        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "turn_checkpoints.sqlite3"

                async def fake_model(_prompt, **_kwargs):
                    return json.dumps({"description": "博丽神社微风轻拂。", "time_cost": 0}, ensure_ascii=False)

                with patch.object(turn_workflow, "CHECKPOINT_PATH", db_path), patch.object(
                    turn_workflow, "call_ai_async", new=fake_model
                ):
                    try:
                        runtime = await turn_workflow._get_runtime("environment")
                        # Raw SQL lock must be the exact same asyncio.Lock instance used by AsyncSqliteSaver
                        self.assertIs(turn_workflow._connection_lock(runtime), runtime["saver"].lock)

                        async def worker(idx: int):
                            tid = f"c1:environment:turn_{idx}"
                            res = await turn_workflow.run_turn_workflow(
                                kind="environment",
                                prompt=f"prompt-{idx}",
                                thread_id=tid,
                            )
                            self.assertIn("description", res["result"])
                            if idx % 3 == 0:
                                await turn_workflow._garbage_collect(runtime, force=True)
                            await turn_workflow.get_checkpoint_metrics()
                            await turn_workflow.clear_turn_checkpoint(tid, strict=True)

                        await asyncio.gather(*(worker(i) for i in range(12)))
                        metrics = await turn_workflow.get_checkpoint_metrics()
                        self.assertEqual(metrics["active_threads"], 0)
                    finally:
                        await turn_workflow.close_workflow_runtime(db_path)

        asyncio.run(_run())

    def test_p2_12_build_identity_includes_api_release_onedir_spec(self):
        import build_identity

        repo_info = build_identity.build_identity(REPO_ROOT, source_worlds=True)
        self.assertIn("api_release_onedir.spec", repo_info["files"])
        self.assertIn("api_release.spec", repo_info["files"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (
                "index.html",
                "api_release.spec",
                "api_release_onedir.spec",
                "build_identity.py",
                "requirements.txt",
            ):
                (root / name).write_text("fixture", encoding="utf-8")
            (root / "version.json").write_text('{"version":"test"}', encoding="utf-8")
            (root / "release" / "build_worlds_clean").mkdir(parents=True)

            before = build_identity.build_identity(root)
            (root / "api_release_onedir.spec").write_text("modified-onedir-spec", encoding="utf-8")
            after = build_identity.build_identity(root)
            self.assertNotEqual(before["build_id"], after["build_id"])

    def test_p2_13_build_release_uses_platform_appropriate_binary_name(self):
        mod = _load_build_release_module()
        self.assertEqual(mod._release_artifact_path("onedir", platform="win32").name, "touhou")
        self.assertEqual(mod._release_artifact_path("onedir", platform="linux").name, "touhou")
        self.assertEqual(mod._release_artifact_path("onedir", platform="darwin").name, "touhou")
        self.assertEqual(mod._release_artifact_path("onefile", platform="win32").name, "touhou.exe")
        self.assertEqual(mod._release_artifact_path("onefile", platform="linux").name, "touhou")
        self.assertEqual(mod._release_artifact_path("onefile", platform="darwin").name, "touhou")


if __name__ == "__main__":
    unittest.main()
