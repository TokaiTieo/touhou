"""Round 5 Stage 4 (P2) regression tests covering all 11 Low items (L1-L11).

Strictly Windows Python 3.13 compatible:
- POSIX fcntl assertions guarded by `os.name != "nt"` / `desktop_launcher.fcntl is not None`.
- TestClient always used inside `with TestClient(...) as client:`.
- All file writes use explicit `encoding="utf-8"`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend import desktop_launcher
from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services import (
    ai_provider_service,
    content_validation_service,
    item_effects,
    relationship_policy_service,
    snapshot_service,
    world_economy_service,
)
from backend.world_manager import _merge_bundled_content, _parse_content_version

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_ROOT = REPO_ROOT / "worlds" / "world_touhou"


class Round5FrontendP2Tests(unittest.TestCase):
    """L1-L3: Frontend UX & layout polish checks."""

    def test_l1_describe_arrival_resets_flag_when_ai_call_fails(self):
        chat_src = (REPO_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")
        gs_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("renderActionSuggestions();\n        return true;", chat_src)
        self.assertIn("showToast('已停止生成', 1500);\n            return false;", chat_src)
        self.assertIn("if (!ok) arrivalCard.described = false;", gs_src)

    def test_l2_life_panel_empty_copy_checks_agent_pending(self):
        src = (REPO_ROOT / "js" / "vue" / "life-panel.js").read_text(encoding="utf-8")
        self.assertIn('v-if="!data.proposals.length && !(agent?.pending?.length)"', src)

    def test_l3_clock_rounding_never_emits_60_and_loadout_bar_spans_full_grid(self):
        gs_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        lp_src = (REPO_ROOT / "js" / "vue" / "life-panel.js").read_text(encoding="utf-8")
        css_src = (REPO_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")

        self.assertIn("const totalMinutes = Math.round((baseDay - 1) * 1440 + hourRaw * 60);", gs_src)
        self.assertIn("const totalMinutes = Math.round(Number(value || 0) * 60);", lp_src)
        self.assertIn(".th-loadout-bar {\n    grid-column: 1 / -1;", css_src)

        # Verify actual JS math via Node if available
        node_check = (
            "function fmt(day, hourRaw){"
            "const tm=Math.round((Math.max(1,day)-1)*1440+hourRaw*60);"
            "const d=Math.floor(tm/1440)+1;"
            "const dm=((tm%1440)+1440)%1440;"
            "return `第${d}天 ${Math.floor(dm/60)}:${String(dm%60).padStart(2,'0')}`;"
            "}"
            "if(fmt(1,8.995)!=='第1天 9:00') process.exit(2);"
            "if(fmt(1,23.995)!=='第2天 0:00') process.exit(3);"
        )
        res = subprocess.run(["node", "-e", node_check], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)


class Round5BackendDesktopP2Tests(unittest.TestCase):
    """L4-L8: Snapshot, semver merge, desktop single-instance/port TOCTOU, model validation."""

    def test_l4_snapshot_branch_whitespace_name_falls_back_cleanly(self):
        payload = {
            "character": {"character_id": "orig_1", "profile": {"name": "博丽旅人"}},
            "tasks": {"active_tasks": [], "completed_tasks": [], "abandoned_tasks": []},
        }
        res = snapshot_service.prepare_restore_payload(
            "orig_1",
            payload,
            ensure_fields=lambda c: c,
            default_tasks=lambda: {"active_tasks": [], "completed_tasks": [], "abandoned_tasks": []},
            branch=True,
            branch_name="   \t\n  ",
            snapshot_id="snap_1",
        )
        self.assertEqual(res["character"]["profile"]["name"], "博丽旅人 · 分支")

    def test_l5_get_snapshots_is_strictly_read_only_and_does_not_mutate_disk(self):
        import shutil
        from backend.world_manager import load_character

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp) / "characters"
            chars_dir.mkdir(parents=True)
            cid = "readonly_snap_test"
            char_payload = {
                "character_id": cid,
                "save_schema": 14,
                "profile": {"name": "测试者", "identity": "旅人", "personality": "平和", "appearance": "普通", "background": "测试"},
                "status": {"current_scene": "博丽神社", "health": 100},
                "time": {"current_day": 1, "current_hour": 8.0},
            }
            (chars_dir / f"{cid}.json").write_text(json.dumps(char_payload, ensure_ascii=False), encoding="utf-8")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                # Materialize initial schema fields once, then clear snapshots to verify GET /snapshots does not write
                self.assertIsNotNone(load_character(cid))
                shutil.rmtree(chars_dir / "_snapshots", ignore_errors=True)
                auth_headers = {TOKEN_HEADER: SESSION_TOKEN, "Origin": "http://127.0.0.1:8000"}
                with TestClient(app, base_url="http://127.0.0.1:8000") as client:
                    res = client.get(f"/api/ghost/snapshots?character_id={cid}", headers=auth_headers)
                    self.assertEqual(res.status_code, 200, res.text)
                    self.assertEqual(res.json(), {"snapshots": []})
                    self.assertFalse((chars_dir / "_snapshots" / cid).exists())

    def test_l6_merge_bundled_content_handles_semver_string_versions(self):
        self.assertEqual(_parse_content_version("1.0"), 1)
        self.assertEqual(_parse_content_version("2.3.4"), 2)
        self.assertEqual(_parse_content_version("bad"), 1)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundled_root = tmp_path / "bundled"
            worlds_root = tmp_path / "worlds"
            rel = Path("world_test") / "world_info.json"
            (bundled_root / "worlds" / rel).parent.mkdir(parents=True)
            (worlds_root / rel).parent.mkdir(parents=True)
            (bundled_root / "worlds" / rel).write_text(
                json.dumps({"content_version": 2, "entries": [{"id": "e1"}, {"id": "e2"}]}),
                encoding="utf-8",
            )
            (worlds_root / rel).write_text(
                json.dumps({"version": "1.0", "entries": [{"id": "e1"}]}),
                encoding="utf-8",
            )
            with (
                mock.patch("backend.world_manager.BASE_DIR", bundled_root),
                mock.patch("backend.world_manager.WORLDS_DIR", worlds_root),
                mock.patch("backend.world_manager.DATA_DIR", tmp_path / "data"),
            ):
                changed = _merge_bundled_content(rel, "entries")
                self.assertTrue(changed)
                merged = json.loads((worlds_root / rel).read_text(encoding="utf-8-sig"))
                self.assertEqual([e["id"] for e in merged["entries"]], ["e1", "e2"])

    def test_l7_desktop_launcher_posix_single_instance_lock_and_reserved_socket(self):
        port, sock = desktop_launcher._reserve_port_socket("127.0.0.1", 0)
        try:
            self.assertGreater(port, 0)
            self.assertEqual(sock.getsockname()[1], port)
        finally:
            sock.close()

        if os.name != "nt" and sys.platform != "win32" and desktop_launcher.fcntl is not None:
            with tempfile.TemporaryDirectory() as tmp:
                runtime_path = Path(tmp) / "runtime.json"
                runtime_path.write_text('{"url": "http://127.0.0.1:8765"}', encoding="utf-8")
                with mock.patch.object(desktop_launcher.webbrowser, "open") as open_mock:
                    first = desktop_launcher._acquire_single_instance(runtime_path)
                    self.assertIsNotNone(first)
                    try:
                        second = desktop_launcher._acquire_single_instance(runtime_path)
                        self.assertIsNone(second)
                        open_mock.assert_called_once_with("http://127.0.0.1:8765")
                    finally:
                        desktop_launcher._release_single_instance(first)
                    # After releasing, acquiring succeeds again
                    third = desktop_launcher._acquire_single_instance(runtime_path)
                    self.assertIsNotNone(third)
                    desktop_launcher._release_single_instance(third)

    def test_l8_normalize_models_and_provider_descriptor_reject_control_chars_on_first_pass(self):
        with self.assertRaises(ValueError):
            ai_provider_service.normalize_models([], "deepseek-v4-flash\nINJECT=1")
        with self.assertRaises(ValueError):
            ai_provider_service.provider_descriptor("https://api.deepseek.com", [], "deepseek-v4-flash\nINJECT=1")
        with self.assertRaises(ValueError):
            ai_provider_service.normalize_models([], "x" * 161)


class Round5GameplayContentP2Tests(unittest.TestCase):
    """L9-L11: custom_gift validation, convert_to_npc loc_* ID, GM prompt & stale NPC tables."""

    def test_l9_custom_gift_rejects_nonexistent_npc_without_charging_or_polluting(self):
        ch = {
            "time": {"current_day": 1, "current_hour": 10.0},
            "status": {"current_scene": "博丽神社"},
            "inventory_state": {"currency": 100, "items": []},
            "relationships_map": {},
            "relationship_progress": {},
            "custom_npcs": [{"id": "npc_custom_ok", "name": "自建旅伴"}],
        }
        with self.assertRaises(ValueError):
            world_economy_service.perform_world_service_action(
                ch, action="custom_gift", npc_name="不存在的假NPC_XYZ"
            )
        self.assertEqual(ch["inventory_state"]["currency"], 100)
        self.assertNotIn("不存在的假NPC_XYZ", ch["relationships_map"])

        # Built-in NPC and save-scoped custom NPC both remain allowed
        res = world_economy_service.perform_world_service_action(
            ch, action="custom_gift", npc_name="博丽灵梦"
        )
        self.assertEqual(res["npc_name"], "博丽灵梦")
        self.assertEqual(ch["inventory_state"]["currency"], 10)

    def test_l10_convert_to_npc_writes_canonical_loc_id_and_passes_content_validation(self):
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

            # Copy all schema-checked files so validate_world_content can run on the modified world
            for rel in (
                "locations/location_base.json",
                "npcs/npc_index.json",
                "npc_schedules.json",
                "events.json",
                "incidents.json",
                "world_info.json",
            ):
                dst = world_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((WORLD_ROOT / rel).read_text(encoding="utf-8-sig"), encoding="utf-8")

            cid = "c0ffee123456"
            char_payload = {
                "character_id": cid,
                "save_schema": 14,
                "profile": {"name": "雾湖旅者", "identity": "旅人", "personality": "爽朗", "appearance": "青衣", "background": "游历幻想乡"},
                "status": {"current_scene": "雾之湖", "health": 100},
                "time": {"current_day": 1, "current_hour": 10.0},
            }
            (chars_dir / f"{cid}.json").write_text(json.dumps(char_payload, ensure_ascii=False), encoding="utf-8")

            with (
                mock.patch("backend.config.WORLDS_DIR", worlds_dir),
                mock.patch("backend.world_manager.WORLDS_DIR", worlds_dir),
                mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir),
                mock.patch("backend.routes.character.get_characters_dir", return_value=chars_dir),
                mock.patch("backend.world_manager.get_npcs_dir", return_value=npcs_dir),
                mock.patch("backend.world_manager.get_locations_dir", return_value=locs_dir),
                mock.patch("backend.routes.character.get_locations_dir", return_value=locs_dir),
            ):
                auth_headers = {TOKEN_HEADER: SESSION_TOKEN, "Origin": "http://127.0.0.1:8000"}
                with TestClient(app, base_url="http://127.0.0.1:8000") as client:
                    res = client.post(
                        "/api/ghost/convert_to_npc",
                        json={"character_id": cid, "npc_name": "雾湖旅者"},
                        headers=auth_headers,
                    )
                    self.assertEqual(res.status_code, 200, res.text)

            npc_doc = json.loads((npcs_dir / "npc_index.json").read_text(encoding="utf-8-sig"))
            added = next((n for n in npc_doc["npcs"] if n.get("id") == "npc_c0ffee12"), None)
            self.assertIsNotNone(added)
            self.assertEqual(added["location_id"], "loc_lake")

            report = content_validation_service.validate_world_content(world_dir, check_code_tables=False)
            self.assertTrue(report["valid"], report["errors"])

    def test_l11_gm_mode_prompt_has_no_double_braces_and_npc_tables_are_canonical(self):
        ghost_src = (REPO_ROOT / "backend" / "routes" / "ghost.py").read_text(encoding="utf-8")
        self.assertNotIn('{{"name": "地点名称"', ghost_src)
        self.assertNotIn('{{"name": "新地点名称"', ghost_src)
        self.assertIn('{"name": "地点名称", "type": "existing"}', ghost_src)

        npc_doc = json.loads((WORLD_ROOT / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))
        canonical_names = {n["name"] for n in npc_doc["npcs"]}
        for name in relationship_policy_service.CLEARLY_ADULT_NPCS:
            self.assertIn(name, canonical_names, f"Stale CLEARLY_ADULT_NPCS entry: {name}")
        for name in item_effects.PREFERENCES:
            self.assertIn(name, canonical_names, f"Non-canonical item_effects.PREFERENCES entry: {name}")


if __name__ == "__main__":
    unittest.main()
