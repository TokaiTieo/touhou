"""v0.19.3 Stage 0 engineering hygiene, cross-table validation & API contract regression tests.

Strictly Windows Python 3.13 compatible (no POSIX-only syscalls, explicit UTF-8 encoding).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import backend.routes as routes_pkg
from backend import world_manager
from backend.services import content_validation_service
from tests.unit.test_api_contract import _extract_js_api_calls

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_ROOT = REPO_ROOT / "worlds" / "world_touhou"


class V0193Stage0HygieneTests(unittest.TestCase):
    def test_1_story_bookmarks_defensively_handles_corrupt_outings(self):
        # Malformed outings payload or unexpected non-ValueError exception must never crash list_characters
        character = {
            "character_id": "stage0_outings_guard",
            "life_state": {
                "outings": {"version": "corrupt", "active": 12345},
            },
        }
        with mock.patch(
            "backend.services.outings.presentation.summary",
            side_effect=KeyError("broken_outings_field"),
        ):
            bookmarks = world_manager._story_bookmarks(character)
            self.assertNotIn("outings", bookmarks)

        # Even if summary() returns a dict missing "count", the guard absorbs KeyError/TypeError cleanly
        with mock.patch(
            "backend.services.outings.presentation.summary",
            return_value={"actor": ""},
        ):
            bookmarks = world_manager._story_bookmarks(character)
            self.assertEqual(bookmarks, {})

    def test_2_routes_all_exports_every_imported_router(self):
        expected_routers = {
            name
            for name in vars(routes_pkg)
            if name.endswith("_router")
        }
        expected_exports = expected_routers | {"register_routes"}
        exported = set(routes_pkg.__all__)
        self.assertIn("outings_router", exported)
        self.assertIn("soundwalk_router", exported)
        self.assertEqual(
            exported,
            expected_exports,
            f"backend.routes.__all__ drift: missing={expected_exports - exported}, extra={exported - expected_exports}",
        )

    def test_3_content_validation_covers_all_five_offline_subsystems(self):
        report = content_validation_service.validate_world_content(WORLD_ROOT, check_code_tables=True)
        self.assertTrue(report["valid"], report["errors"])
        counts = report["counts"]
        for key in (
            "offline_press_issues",
            "offline_lantern_guides",
            "offline_lantern_endings",
            "offline_lantern_letters",
            "offline_soundwalk_fields",
            "offline_soundwalk_voices",
            "offline_outings_companions",
            "offline_outings_walks",
            "offline_kites_invites",
        ):
            self.assertGreater(counts.get(key, 0), 0, f"Expected positive count for {key}")

    def test_4_offline_subsystem_validator_detects_broken_references(self):
        errors: list[str] = []
        content_validation_service._validate_offline_subsystems(
            location_names={"博丽神社"},
            npc_names={"博丽灵梦"},
            incident_items=[{"id": "touhou_rift", "resolution_paths": {"combat": {}}}],
            errors=errors,
        )
        # Every one of the 5 subsystems must emit cross-table diagnostics when world tables shrink
        joined = "\n".join(errors)
        for subsystem in ("press.", "lantern.", "soundwalk.", "outings.", "kites."):
            self.assertIn(subsystem, joined, f"Missing cross-table validation errors for {subsystem}")

    def test_5_api_contract_extractor_covers_variable_bound_endpoints(self):
        calls = _extract_js_api_calls()
        by_file_method_path = {(rel, method, path) for rel, method, path in calls}
        self.assertIn(("js/vue/kite-journal.js", "GET", "/api/ghost/kites"), by_file_method_path)
        self.assertIn(("js/vue/kite-journal.js", "POST", "/api/ghost/kites"), by_file_method_path)
        self.assertIn(("js/vue/sky-dialog.js", "GET", "/api/ghost/press/photo"), by_file_method_path)
        self.assertIn(("js/vue/sky-dialog.js", "POST", "/api/ghost/press/photo"), by_file_method_path)
        self.assertIn(("js/api.js", "GET", "/api/ghost/list_characters"), by_file_method_path)

    def test_6_package_json_exposes_full_and_smoke_e2e_scripts(self):
        pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
        scripts = pkg.get("scripts") or {}
        self.assertEqual(scripts.get("test:e2e"), "node scripts/run-e2e.mjs")
        smoke = scripts.get("test:e2e:smoke", "")
        self.assertTrue(smoke.startswith("node scripts/run-e2e.mjs "), smoke)
        specs = [part for part in smoke.split() if part.startswith("e2e/") and part.endswith(".spec.mjs")]
        self.assertGreaterEqual(len(specs), 5)
        for spec in specs:
            self.assertTrue((REPO_ROOT / spec).is_file(), f"Missing smoke E2E spec: {spec}")


if __name__ == "__main__":
    unittest.main()
