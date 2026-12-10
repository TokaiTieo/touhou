"""Comprehensive Round 4 P0 regression tests covering all 12 Critical & High bugs (#1-#12)."""

import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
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


class TestR4P0Bug01BondPerksAndAllyAssist(unittest.TestCase):
    """P0 #1 (C1): set_bond_archetype writes relationship_dimensions and all 4 perks + ally_assist work."""

    def test_end_to_end_bond_archetypes_via_set_bond_archetype(self):
        from backend.services.game_rules import (
            _eligible_assist_ally,
            _present_bond_tracks,
            preview_turn_ruling,
            resolve_turn_rules,
        )
        from backend.services.incident_service import advance_incident_state
        from backend.services.relationship_dynamics_service import set_bond_archetype

        char = _make_character(
            "r4_bond_e2e",
            relationship_progress={
                "博丽灵梦": {"score": 80, "stage": "挚友"},
                "雾雨魔理沙": {"score": 80, "stage": "挚友"},
                "八云紫": {"score": 80, "stage": "挚友"},
                "东风谷早苗": {"score": 80, "stage": "挚友"},
            },
        )
        set_bond_archetype(char, "博丽灵梦", "confidant")
        set_bond_archetype(char, "雾雨魔理沙", "danmaku_rival")
        set_bond_archetype(char, "八云紫", "faction_ally")
        set_bond_archetype(char, "东风谷早苗", "romance")

        # Writer populates relationship_dimensions (not relationship_dynamics)
        self.assertIn("博丽灵梦", char["relationship_dimensions"])
        self.assertIsNone(char.get("relationship_dynamics"))

        # 1) Duel ally_assist finds confidant / faction_ally
        self.assertEqual(_eligible_assist_ally(char, [{"name": "博丽灵梦"}], "雾雨魔理沙"), "博丽灵梦")
        self.assertEqual(_eligible_assist_ally(char, [{"name": "八云紫"}], "雾雨魔理沙"), "八云紫")

        char_duel = copy.deepcopy(char)
        char_duel["active_duel"] = {
            "opponent": "十六夜咲夜",
            "spellcard_name": "灵符「梦想封印」",
            "phase": 1,
            "max_phases": 3,
            "observed_pattern": False,
            "graze_stacks": 0,
            "adaptation_reset": False,
            "ally_assist_used": False,
            "tactics_used": ["declare"],
            "status": "active",
        }
        ruling = preview_turn_ruling(
            char_duel,
            "呼唤在场的博丽灵梦施展盟友援护",
            [{"name": "十六夜咲夜", "profile": {"encounter_tier": "危险"}}, {"name": "博丽灵梦"}],
        )
        self.assertEqual(ruling["assist_ally"], "博丽灵梦")

        # 2) _present_bond_tracks finds all 4 archetypes
        tracks = _present_bond_tracks(
            char,
            [{"name": "博丽灵梦"}, {"name": "雾雨魔理沙"}, {"name": "八云紫"}, {"name": "东风谷早苗"}],
        )
        self.assertEqual(tracks["confidant"], ["博丽灵梦"])
        self.assertEqual(tracks["danmaku_rival"], ["雾雨魔理沙"])
        self.assertEqual(tracks["faction_ally"], ["八云紫"])
        self.assertEqual(tracks["romance"], ["东风谷早苗"])

        # 3) confidant: +40% rest recovery (-25 vs -18)
        char_rest = copy.deepcopy(char)
        resolve_turn_rules(char_rest, {}, "坐下喝茶休息片刻", [{"name": "博丽灵梦"}])
        self.assertEqual(char_rest["player_state"]["疲劳"], 15)

        # 4) romance: +3 barrier resonance recovery when present
        char_rom = copy.deepcopy(char)
        resolve_turn_rules(char_rom, {}, "散步观察四周", [{"name": "东风谷早苗"}])
        self.assertGreaterEqual(char_rom["player_state"]["结界共鸣"], 53)

        # 5) danmaku_rival: 1.5x spellcard mastery XP
        char_rival = copy.deepcopy(char)
        resolve_turn_rules(
            char_rival,
            {},
            "与雾雨魔理沙进行弹幕对战",
            [{"name": "雾雨魔理沙", "profile": {"encounter_tier": "普通"}}],
        )
        xp_rival = char_rival["spellcard_mastery"]["灵符「梦想封印」"]["experience"]

        char_plain = copy.deepcopy(char)
        char_plain["relationship_dimensions"] = {}
        resolve_turn_rules(
            char_plain,
            {},
            "与雾雨魔理沙进行弹幕对战",
            [{"name": "雾雨魔理沙", "profile": {"encounter_tier": "普通"}}],
        )
        xp_plain = char_plain["spellcard_mastery"]["灵符「梦想封印」"]["experience"]
        self.assertAlmostEqual(xp_rival, round(xp_plain * 1.5, 2), places=2)

        # 6) faction_ally: +4% investigation progress
        char_inv = copy.deepcopy(char)
        char_inv["incident_state"] = {
            "id": "touhou_rift",
            "title": "结界裂隙异变",
            "status": "active",
            "investigation_progress": 0,
            "threat_progress": 0,
            "base_hours": 72,
        }
        inc = advance_incident_state(char_inv, {"time_cost": 1}, "仔细调查神社周边的结界线索", {})
        self.assertEqual(inc["investigation_progress"], 10)  # 6 base + 4 faction_ally

    def test_no_stray_relationship_dynamics_dict_lookups_in_backend(self):
        for py_file in (REPO_ROOT / "backend").rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn('"relationship_dynamics"', content, msg=str(py_file))
            self.assertNotIn("'relationship_dynamics'", content, msg=str(py_file))


class TestR4P0Bug02And03TurnRecoveryAndStreaming(unittest.TestCase):
    """P0 #2 & #3 (FE #1 & #2): /turn_cancel unknown handling, pending-turn clear, streaming badge & error detail."""

    def test_backend_turn_cancel_handles_unregistered_unknown_turn_and_protects_settling(self):
        from backend.api import app
        from backend.services.turn_coordinator import TurnStatus, turn_coordinator

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = "r4_turn_cancel_char"
            (chars_dir / f"{cid}.json").write_text(
                json.dumps(_make_character(cid), ensure_ascii=False),
                encoding="utf-8",
            )
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                # 1) Unknown / unregistered turn_id -> safely returns cancelled so UI never soft-locks
                resp = client.post(
                    "/api/ghost/turn_cancel",
                    json={"character_id": cid, "turn_id": "never_reached_backend_429"},
                    headers=_auth_headers(),
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                body = resp.json()
                self.assertTrue(body["cancelled"])
                self.assertEqual(body["state"], "cancelled")

                # 2) Active turn in settling state -> MUST NOT falsely cancel
                settling_tid = "in_flight_settling_turn"
                turn_coordinator._statuses[(cid, settling_tid)] = TurnStatus(
                    character_id=cid,
                    turn_id=settling_tid,
                    kind="environment",
                    state="settling",
                )
                try:
                    resp2 = client.post(
                        "/api/ghost/turn_cancel",
                        json={"character_id": cid, "turn_id": settling_tid},
                        headers=_auth_headers(),
                    )
                    self.assertEqual(resp2.status_code, 200, resp2.text)
                    body2 = resp2.json()
                    self.assertFalse(body2["cancelled"])
                    self.assertEqual(body2["state"], "settling")
                finally:
                    turn_coordinator._statuses.pop((cid, settling_tid), None)

    def test_frontend_pending_turn_and_streaming_error_handling_in_node(self):
        # Verify real JS behavior via Node ESM for pending-turn helpers + inspect chat/dialogue/api contracts
        script = r"""
import assert from 'node:assert/strict';
import { isTerminalPreStreamError } from './js/ghost/core/pending-turn.js';

for (const code of [400, 404, 422, 429]) {
    const err = new Error('server msg');
    err.status = code;
    err.beforeStream = true;
    assert.equal(isTerminalPreStreamError(err), true, `expected ${code} to be terminal pre-stream`);
}
for (const code of [500, 502, 503, 504]) {
    const err = new Error('transient');
    err.status = code;
    err.beforeStream = true;
    assert.equal(isTerminalPreStreamError(err), false, `expected ${code} to allow recovery`);
}
const midDrop = new Error('network dropped');
assert.equal(isTerminalPreStreamError(midDrop), false);
console.log('PENDING_TURN_OK');
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("PENDING_TURN_OK", proc.stdout)

        pending_src = (REPO_ROOT / "js" / "ghost" / "core" / "pending-turn.js").read_text(encoding="utf-8")
        self.assertIn("'unknown'", pending_src)
        self.assertIn("status.persisted", pending_src)

        api_src = (REPO_ROOT / "js" / "api.js").read_text(encoding="utf-8")
        self.assertIn("error.beforeStream = true;", api_src)
        self.assertIn("error.status = response.status;", api_src)

        for rel in ("js/ghost/modules/chat.js", "js/ghost/modules/dialogue.js"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("isTerminalPreStreamError(streamError)", src, msg=rel)
            self.assertIn("assistantMsg.isStreaming = false;", src, msg=rel)
            self.assertIn("streamError?.message", src, msg=rel)


class TestR4P0Bug04CorsTokenIsolation(unittest.TestCase):
    """P0 #4 (H1): GET / never leaks SESSION_TOKEN via cross-port localhost CORS."""

    def test_get_index_never_emits_cors_headers_and_cross_port_blocked(self):
        from backend.api import app
        from backend.security import SESSION_TOKEN

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        resp_cross = client.get("/", headers={"Origin": "http://localhost:9999"})
        self.assertEqual(resp_cross.status_code, 200)
        self.assertIn(SESSION_TOKEN, resp_cross.text)
        self.assertIsNone(resp_cross.headers.get("access-control-allow-origin"))

        resp_same = client.get("/", headers={"Origin": "http://127.0.0.1:8000"})
        self.assertEqual(resp_same.status_code, 200)
        self.assertIsNone(resp_same.headers.get("access-control-allow-origin"))

        # Cross-port localhost must also be blocked on /api/*
        api_cross_opt = client.options(
            "/api/health",
            headers={"Origin": "http://localhost:9999", "Access-Control-Request-Method": "GET"},
        )
        self.assertIsNone(api_cross_opt.headers.get("access-control-allow-origin"))

        api_cross_get = client.get("/api/health", headers={"Origin": "http://localhost:9999"})
        self.assertEqual(api_cross_get.status_code, 200)
        self.assertIsNone(api_cross_get.headers.get("access-control-allow-origin"))

        # Same-origin dynamic desktop loopback port works cleanly on /api/*
        desktop_client = TestClient(app, base_url="http://127.0.0.1:24567")
        desktop_opt = desktop_client.options(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:24567", "Access-Control-Request-Method": "GET"},
        )
        self.assertEqual(desktop_opt.status_code, 200)
        self.assertEqual(desktop_opt.headers.get("access-control-allow-origin"), "http://127.0.0.1:24567")

        # Even explicit TOUHOU_CORS_ORIGINS allows /api/* but NEVER exposes GET /
        with mock.patch.dict(os.environ, {"TOUHOU_CORS_ORIGINS": "http://localhost:5173"}):
            dev_api = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
            self.assertEqual(dev_api.headers.get("access-control-allow-origin"), "http://localhost:5173")
            dev_index = client.get("/", headers={"Origin": "http://localhost:5173"})
            self.assertIsNone(dev_index.headers.get("access-control-allow-origin"))


class TestR4P0Bug05ImportCharacterGmEscalation(unittest.TestCase):
    """P0 #5 (H2): /api/ghost/import_character strips gm_mode unless authorized."""

    def test_import_strips_gm_mode_without_grant_and_blocks_producer_console(self):
        from backend.api import app
        from backend.security import issue_gm_grant

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            payload = {
                "character_data": {
                    "profile": {"name": "越权测试者", "identity": "外来者", "gm_mode": True},
                    "gm_mode": True,
                }
            }
            clean_env = {k: v for k, v in os.environ.items() if k not in ("TOUHOU_ENABLE_GM", "TOUHOU_E2E_MOCK_AI")}
            with mock.patch.dict(os.environ, clean_env, clear=True), \
                 mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.records.get_characters_dir", return_value=chars_dir):
                resp = client.post("/api/ghost/import_character", json=payload, headers=_auth_headers())
                self.assertEqual(resp.status_code, 200, resp.text)
                imported_id = resp.json()["character_id"]
                saved = json.loads((chars_dir / f"{imported_id}.json").read_text(encoding="utf-8"))
                self.assertFalse(saved.get("gm_mode"))
                self.assertFalse((saved.get("profile") or {}).get("gm_mode", False))

                # Producer console must reject the non-GM imported character
                prod = client.get(
                    f"/api/ghost/producer_console/content?character_id={imported_id}",
                    headers=_auth_headers(),
                )
                self.assertEqual(prod.status_code, 403)

                # With valid one-time GM grant token, gm_mode is allowed once
                token = issue_gm_grant()
                grant_resp = client.post(
                    "/api/ghost/import_character",
                    json={"character_data": {"profile": {"name": "授权制作人"}, "gm_mode": True}, "gm_grant": token},
                    headers=_auth_headers(),
                )
                self.assertEqual(grant_resp.status_code, 200, grant_resp.text)
                gm_id = grant_resp.json()["character_id"]
                gm_saved = json.loads((chars_dir / f"{gm_id}.json").read_text(encoding="utf-8"))
                self.assertTrue(gm_saved.get("gm_mode"))

                # Replaying the same one-time grant token must NOT grant GM
                replay_resp = client.post(
                    "/api/ghost/import_character",
                    json={"character_data": {"profile": {"name": "重放测试"}, "gm_mode": True}, "gm_grant": token},
                    headers=_auth_headers(),
                )
                self.assertEqual(replay_resp.status_code, 200)
                replay_saved = json.loads(
                    (chars_dir / f"{replay_resp.json()['character_id']}.json").read_text(encoding="utf-8")
                )
                self.assertFalse(replay_saved.get("gm_mode"))


class TestR4P0Bug06Chapter12EndingAndCodexDedupe(unittest.TestCase):
    """P0 #6 (H3): Ch12 applies resolution_path before ending classification and records codex clear once."""

    def test_chapter12_spellcard_clear_yields_danmaku_master_and_single_codex_count(self):
        from backend import world_manager
        from backend.services import codex_service
        from backend.services.campaign_service import finalize_incident_history
        from backend.services.incident_service import load_incident_definitions
        from backend.services.turn_models import TurnInput
        from backend.services.turn_orchestrator import TurnOrchestrator

        defs = load_incident_definitions()
        final_def = defs[-1]
        self.assertEqual(final_def["id"], "four_season_bloom")

        with tempfile.TemporaryDirectory() as tmp:
            worlds_dir = Path(tmp)
            char = _make_character(
                "r4_ch12_ending",
                incident_history=[
                    {"key": f"1:ch{i}", "id": defs[i]["id"], "title": defs[i]["title"], "cycle": 1, "path": "spellcard", "path_title": "弹幕决斗"}
                    for i in range(4)
                ],
                incident_state={
                    "id": final_def["id"],
                    "title": final_def["title"],
                    "sequence_index": len(defs) - 1,
                    "completion_task_id": final_def["completion_task_id"],
                    "status": "active",
                    "final_chapter": True,
                },
                campaign_state={"cycle": 1, "status": "active", "hard_mode": False},
            )
            tasks = {
                "active_tasks": [{"id": final_def["completion_task_id"], "name": final_def["task_name"]}],
                "completed_tasks": [],
                "applied_turn_ids": [],
            }
            turn = TurnInput(
                character_id="r4_ch12_ending",
                kind="environment",
                scene="后户之国",
                player_name="旅人",
                action_text="展开终符弹幕决斗击败四季异变源头",
                turn_id="turn_ch12_final",
            )
            result = {
                "task_updates": [
                    {"task_id": final_def["completion_task_id"], "action": "complete", "info": "以符卡决斗平息异变"}
                ]
            }

            with mock.patch.object(world_manager, "WORLDS_DIR", worlds_dir):
                TurnOrchestrator._apply_tasks(char, tasks, result, turn)
                finalize_incident_history(char, result)

                self.assertEqual(char["incident_state"]["resolution_path"], "spellcard")
                self.assertEqual(char["incident_state"]["ending_id"], "ending_danmaku_master")
                self.assertIn("ending_danmaku_master", char.get("unlocked_endings", []))
                self.assertNotIn("ending_shrine_guardian", char.get("unlocked_endings", []))

                codex = codex_service.load_codex()
                solved = codex["solved_incidents"].get("four_season_bloom")
                self.assertIsNotNone(solved)
                self.assertEqual(solved["clears"], 1)
                self.assertNotIn("自由解决", solved["routes"])
                self.assertEqual(len(solved["routes"]), 1)
                self.assertIn("ending_danmaku_master", codex["endings"])
                self.assertNotIn("ending_shrine_guardian", codex["endings"])


class TestR4P0Bug07SaveHealthRepairCrash(unittest.TestCase):
    """P0 #7 (H4): /api/ghost/save_health/repair repairs type-corrupted saves cleanly without HTTP 500."""

    def test_history_count_defends_against_corrupt_types(self):
        from backend.services.conversation_archive_service import history_count

        self.assertEqual(history_count(None), 0)
        self.assertEqual(history_count({"conversation_history": 12345}), 0)
        self.assertEqual(history_count({"conversation_history": "bad", "conversation_archive": None}), 0)
        self.assertEqual(history_count({"conversation_archive": "bad", "conversation_history": [1, 2]}), 2)
        self.assertEqual(
            history_count({"conversation_archive": {"chunks": [None, {"count": "x"}, {"count": 5}]}, "conversation_history": [1]}),
            6,
        )

    def test_save_health_repair_endpoint_repairs_corrupted_history_and_containers(self):
        from backend.api import app

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = "r4_corrupt_repair"
            corrupt_save = {
                "character_id": cid,
                "save_version": 14,
                "profile": {"name": "待修复角色", "identity": "旅人"},
                "conversation_history": 12345,
                "status": "corrupt_status",
                "time": ["bad_time"],
                "player_state": 999,
            }
            (chars_dir / f"{cid}.json").write_text(json.dumps(corrupt_save, ensure_ascii=False), encoding="utf-8")

            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir), \
                 mock.patch("backend.routes.records.get_characters_dir", return_value=chars_dir):
                health = client.get(f"/api/ghost/save_health?character_id={cid}", headers=_auth_headers())
                self.assertEqual(health.status_code, 200, health.text)
                self.assertEqual(health.json()["status"], "warning")
                self.assertTrue(health.json()["repairable"])

                repaired = client.post(
                    "/api/ghost/save_health/repair",
                    json={"character_id": cid},
                    headers=_auth_headers(),
                )
                self.assertEqual(repaired.status_code, 200, repaired.text)
                body = repaired.json()
                self.assertEqual(body["status"], "repaired")
                self.assertIn("conversation_history", body["repaired_fields"])
                self.assertEqual(body["health"]["status"], "healthy")

                disk = json.loads((chars_dir / f"{cid}.json").read_text(encoding="utf-8"))
                self.assertIsInstance(disk["conversation_history"], list)
                self.assertEqual(disk["recovered_invalid_fields"]["conversation_history"], 12345)


class TestR4P0Bug08GcScansTransactions(unittest.TestCase):
    """P0 #8 (H5): gc_orphan_history_chunks preserves chunks referenced inside _transactions/."""

    def test_gc_preserves_transaction_top_level_character_and_payload_chunks(self):
        from backend.services.conversation_archive_service import gc_orphan_history_chunks

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history_dir = root / "_history"
            tx_dir = root / "_transactions"
            history_dir.mkdir(parents=True)
            tx_dir.mkdir(parents=True)

            chunks = {
                "tx_top": history_dir / "tx_top.json",
                "tx_char": history_dir / "tx_char.json",
                "tx_payload": history_dir / "tx_payload.json",
                "true_orphan": history_dir / "true_orphan.json",
            }
            for p in chunks.values():
                p.write_text("[]", encoding="utf-8")
                old = p.stat().st_mtime - 180.0
                os.utime(p, (old, old))

            (tx_dir / "c1.json").write_text(
                json.dumps({"conversation_archive": {"chunks": [{"id": "tx_top", "count": 1}]}}),
                encoding="utf-8",
            )
            (tx_dir / "c2.json").write_text(
                json.dumps({"character": {"conversation_archive": {"chunks": [{"id": "tx_char", "count": 1}]}}}),
                encoding="utf-8",
            )
            (tx_dir / "c3.json").write_text(
                json.dumps({"payload": {"character": {"conversation_archive": {"chunks": [{"id": "tx_payload", "count": 1}]}}}}),
                encoding="utf-8",
            )

            removed = gc_orphan_history_chunks(root, min_age_seconds=60.0)
            self.assertEqual(removed, 1)
            self.assertTrue(chunks["tx_top"].exists())
            self.assertTrue(chunks["tx_char"].exists())
            self.assertTrue(chunks["tx_payload"].exists())
            self.assertFalse(chunks["true_orphan"].exists())


class TestR4P0Bug09IncidentCommandGuards(unittest.TestCase):
    """P0 #9 (H6): /api/ghost/incident_command enforces progression guards for non-GM characters."""

    def test_incident_command_blocks_day1_skips_and_allows_legitimate_progression_and_gm(self):
        from backend import world_manager
        from backend.api import app
        from backend.services.incident_service import load_incident_definitions

        defs = load_incident_definitions()
        with tempfile.TemporaryDirectory() as tmp:
            worlds_dir = Path(tmp)
            chars_dir = worlds_dir / "world_touhou" / "sessions" / "characters"
            chars_dir.mkdir(parents=True)

            cid = "r4_inc_guard"
            char = _make_character(cid)
            (chars_dir / f"{cid}.json").write_text(json.dumps(char, ensure_ascii=False), encoding="utf-8")

            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch.object(world_manager, "WORLDS_DIR", worlds_dir), \
                 mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                # Day-1 Ch1 active: all 3 progression commands must be rejected
                for act, op in (
                    ("start_next", "op_d1_next"),
                    ("enter_peace_mode", "op_d1_peace"),
                    ("start_ng_plus", "op_d1_ng"),
                ):
                    r = client.post(
                        "/api/ghost/incident_command",
                        json={"character_id": cid, "action": act, "operation_id": op},
                        headers=_auth_headers(),
                    )
                    self.assertEqual(r.status_code, 400, f"expected 400 for {act}: {r.text}")

                # Mark Ch1 resolved: start_next allowed, peace/NG+ still blocked
                saved = json.loads((chars_dir / f"{cid}.json").read_text(encoding="utf-8"))
                saved["incident_state"]["status"] = "resolved"
                saved["incident_state"]["resolution_path"] = "negotiation"
                (chars_dir / f"{cid}.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

                self.assertEqual(
                    client.post(
                        "/api/ghost/incident_command",
                        json={"character_id": cid, "action": "enter_peace_mode", "operation_id": "op_ch1_peace"},
                        headers=_auth_headers(),
                    ).status_code,
                    400,
                )
                r_next = client.post(
                    "/api/ghost/incident_command",
                    json={"character_id": cid, "action": "start_next", "operation_id": "op_ch1_next"},
                    headers=_auth_headers(),
                )
                self.assertEqual(r_next.status_code, 200, r_next.text)
                self.assertEqual(r_next.json()["incident_state"]["id"], defs[1]["id"])

                # Mark Ch12 resolved with resolution_path: start_ng_plus succeeds and finalizes Ch12 history
                saved = json.loads((chars_dir / f"{cid}.json").read_text(encoding="utf-8"))
                saved["incident_state"].update({
                    "id": defs[-1]["id"],
                    "title": defs[-1]["title"],
                    "sequence_index": len(defs) - 1,
                    "status": "resolved",
                    "resolution_path": "negotiation",
                    "resolution_path_title": "四季调停",
                    "final_chapter": True,
                })
                (chars_dir / f"{cid}.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

                r_ng = client.post(
                    "/api/ghost/incident_command",
                    json={"character_id": cid, "action": "start_ng_plus", "hard_mode": True, "operation_id": "op_ch12_ng"},
                    headers=_auth_headers(),
                )
                self.assertEqual(r_ng.status_code, 200, r_ng.text)
                disk = json.loads((chars_dir / f"{cid}.json").read_text(encoding="utf-8"))
                self.assertEqual(disk["campaign_state"]["cycle"], 2)
                self.assertTrue(any(item.get("id") == defs[-1]["id"] for item in disk.get("incident_history", [])))

                # GM character bypasses Day-1 progression guards
                gm_id = "r4_inc_gm"
                gm_char = _make_character(gm_id, gm_mode=True)
                (chars_dir / f"{gm_id}.json").write_text(json.dumps(gm_char, ensure_ascii=False), encoding="utf-8")
                r_gm = client.post(
                    "/api/ghost/incident_command",
                    json={"character_id": gm_id, "action": "start_next", "operation_id": "op_gm_next"},
                    headers=_auth_headers(),
                )
                self.assertEqual(r_gm.status_code, 200, r_gm.text)


class TestR4P0Bug10DeadStateBypasses(unittest.TestCase):
    """P0 #10 (H7): Dead characters cannot shop, use inventory, teleport scenes, or run incident commands."""

    def test_dead_character_rejected_everywhere_except_recover_defeat(self):
        from backend.api import app
        from backend.services.progression_service import perform_inventory_action
        from backend.services.world_economy_service import perform_world_service_action

        dead_char = _make_character(
            "r4_dead_char",
            status={"current_scene": "人间之里", "health": 0, "is_dead": True, "death_cause": "重伤昏迷"},
            player_state={"受伤": 100, "疲劳": 90, "灵力": 10, "结界共鸣": 20, "异变污染": 30},
        )
        # Direct service rejections
        with self.assertRaises(ValueError):
            perform_world_service_action(dead_char, "buy_item", item_id="便当")
        with self.assertRaises(ValueError):
            perform_inventory_action(dead_char, action="use", item_name="恢复药")
        self.assertEqual(dead_char["player_state"]["受伤"], 100)

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp)
            cid = dead_char["character_id"]
            (chars_dir / f"{cid}.json").write_text(json.dumps(dead_char, ensure_ascii=False), encoding="utf-8")

            client = TestClient(app, base_url="http://127.0.0.1:8000")
            with mock.patch("backend.world_manager.get_characters_dir", return_value=chars_dir):
                # World service rejected
                self.assertEqual(
                    client.post(
                        "/api/ghost/world_service_action",
                        json={"character_id": cid, "action": "buy_item", "item_id": "便当", "operation_id": "op_dead_buy"},
                        headers=_auth_headers(),
                    ).status_code,
                    400,
                )
                # Inventory action rejected
                self.assertEqual(
                    client.post(
                        "/api/ghost/inventory_action",
                        json={"character_id": cid, "action": "use", "item_name": "恢复药", "operation_id": "op_dead_inv"},
                        headers=_auth_headers(),
                    ).status_code,
                    400,
                )
                # update_scene rejected with 409
                self.assertEqual(
                    client.post(
                        "/api/ghost/update_scene",
                        json={"character_id": cid, "scene": "博丽神社"},
                        headers=_auth_headers(),
                    ).status_code,
                    409,
                )
                # incident_command rejected with 409
                self.assertEqual(
                    client.post(
                        "/api/ghost/incident_command",
                        json={"character_id": cid, "action": "start_next", "operation_id": "op_dead_inc"},
                        headers=_auth_headers(),
                    ).status_code,
                    409,
                )
                # recover_defeat succeeds and restores alive state
                rec = client.post(
                    "/api/ghost/recover_defeat",
                    json={"character_id": cid, "destination": "永远亭", "operation_id": "op_dead_rec"},
                    headers=_auth_headers(),
                )
                self.assertEqual(rec.status_code, 200, rec.text)
                self.assertFalse(rec.json()["character"]["status"]["is_dead"])


class TestR4P0Bug11BuildReleaseCleanWorlds(unittest.TestCase):
    """P0 #11 (H8): scripts/build-release.py aligns with sync-release-worlds.ps1 and passes build_identity."""

    def test_prepare_clean_worlds_copies_index_excludes_sessions_and_passes_build_identity(self):
        import build_identity

        spec = importlib.util.spec_from_file_location("build_release_mod", REPO_ROOT / "scripts" / "build-release.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            # Minimal repo skeleton for build_identity + prepare_clean_worlds
            for name in ("version.json", "index.html", "api_release.spec", "build_identity.py", "requirements.txt"):
                (fake_root / name).write_bytes((REPO_ROOT / name).read_bytes())
            worlds_src = fake_root / "worlds" / "world_touhou"
            worlds_src.mkdir(parents=True)
            (fake_root / "worlds" / "worlds_index.json").write_text('{"worlds":["world_touhou"]}', encoding="utf-8")
            (worlds_src / "world.json").write_text('{"id":"world_touhou"}', encoding="utf-8")
            # Runtime files under sessions/ MUST be completely excluded
            (worlds_src / "sessions" / "characters").mkdir(parents=True)
            (worlds_src / "sessions" / "stray_runtime.json").write_text("{}", encoding="utf-8")
            (worlds_src / "sessions" / "characters" / "player.json").write_text("{}", encoding="utf-8")

            clean_dest = fake_root / "release" / "build_worlds_clean"
            with mock.patch.object(mod, "ROOT", fake_root):
                mod.prepare_clean_worlds(clean_dest)

            self.assertTrue((clean_dest / "worlds_index.json").is_file())
            self.assertTrue((clean_dest / "world_touhou" / "sessions" / "characters").is_dir())
            self.assertFalse((clean_dest / "world_touhou" / "characters").exists())
            self.assertEqual(
                [p for p in (clean_dest / "world_touhou" / "sessions").rglob("*") if p.is_file()],
                [],
            )

            identity = build_identity.build_identity(fake_root)
            self.assertIn("worlds/worlds_index.json", identity["files"])
            self.assertTrue(identity["build_id"])


class TestR4P0Bug12BaseDirFallback(unittest.TestCase):
    """P0 #12 (H9): incident_service and npc_schedule_service fall back to BASE_DIR/worlds/world_touhou."""

    def test_fresh_worlds_dir_falls_back_to_bundled_base_dir_files(self):
        from backend import config
        from backend.services import incident_service, npc_schedule_service

        with tempfile.TemporaryDirectory() as tmp:
            empty_worlds = Path(tmp)
            npc_schedule_service._load_schedules_cached.cache_clear()
            with mock.patch.object(config, "WORLDS_DIR", empty_worlds):
                defs = incident_service.load_incident_definitions()
                schedules = npc_schedule_service.load_schedules()

            self.assertEqual(len(defs), 12)
            self.assertEqual(defs[-1]["id"], "four_season_bloom")
            self.assertGreaterEqual(len(schedules), 72)


if __name__ == "__main__":
    unittest.main()
