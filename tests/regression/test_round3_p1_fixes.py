"""Comprehensive Round 3 P1 regression tests covering E-P1-1..5 and G-P1-1..3."""

import asyncio
import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class TestEP11StreamingAndReconnect(unittest.TestCase):
    def test_json_description_extractor_ignores_nested_descriptions_and_handles_escapes(self):
        from backend.routes.ghost import JsonDescriptionExtractor

        payload = (
            '{"location_update":{"name":"红魔馆","description":"NESTED_LOC_DESC"},'
            '"task_updates":[{"id":"t1","description":"NESTED_TASK_DESC"}],'
            '"description":"第一行：\\"灵梦\\"轻笑。\\n第二行：结界微光。",'
            '"npc_actions":[{"description":"NESTED_NPC_DESC"}]}'
        )
        # Feed 1-char chunks to stress chunk-split + escape + brace-depth handling
        chunks = []
        extractor = JsonDescriptionExtractor(emit=chunks.append)
        for ch in payload:
            extractor.feed(ch)
        text = "".join(chunks)
        self.assertEqual(text, '第一行："灵梦"轻笑。\n第二行：结界微光。')
        self.assertNotIn("NESTED_LOC_DESC", text)
        self.assertNotIn("NESTED_TASK_DESC", text)
        self.assertNotIn("NESTED_NPC_DESC", text)

    def test_turn_coordinator_sse_replay_and_cleanup(self):
        from backend.services.turn_coordinator import TurnCoordinator

        async def scenario():
            coord = TurnCoordinator()
            coord.publish_stream("char_sse", "turn_001", "token", {"text": "A"})
            coord.publish_stream("char_sse", "turn_001", "token", {"text": "B"})
            await asyncio.sleep(0)

            # Reconnect client subscribes to the same in-flight turn_id
            q, backlog = coord.subscribe_stream("char_sse", "turn_001")
            self.assertEqual(len(backlog), 2)
            self.assertEqual(backlog[0], ("token", {"text": "A"}))
            self.assertEqual(backlog[1], ("token", {"text": "B"}))

            coord.publish_stream("char_sse", "turn_001", "token", {"text": "C"})
            live = await asyncio.wait_for(q.get(), timeout=1.0)
            self.assertEqual(live, ("token", {"text": "C"}))

            coord.unsubscribe_stream("char_sse", "turn_001", q)
            await asyncio.sleep(0)
            self.assertEqual(len(coord._stream_channels), 0)

        asyncio.run(scenario())


class TestEP12StorageCachingAndIsolation(unittest.TestCase):
    def test_schedule_loader_mtime_cache_invalidates_on_change(self):
        from backend.services import npc_schedule_service

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "npc_schedules.json"
            p.write_text(json.dumps({"schedules": {"博丽灵梦": {"morning": "博丽神社"}}}, ensure_ascii=False), encoding="utf-8")
            npc_schedule_service._load_schedules_cached.cache_clear()
            first = npc_schedule_service.load_schedules(path=p)
            self.assertEqual(first["博丽灵梦"]["morning"], "博丽神社")
            # Mutate file & bump mtime
            p.write_text(json.dumps({"schedules": {"博丽灵梦": {"morning": "人间之里"}}}, ensure_ascii=False), encoding="utf-8")
            st = p.stat()
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
            second = npc_schedule_service.load_schedules(path=p)
            self.assertEqual(second["博丽灵梦"]["morning"], "人间之里")

    def test_custom_location_is_save_private_and_legacy_dynamic_compatible(self):
        from backend.services.turn_orchestrator import TurnContext, TurnInput, TurnOrchestrator
        from backend.routes.location import get_locations_tree
        from backend import world_manager

        with tempfile.TemporaryDirectory() as tmp:
            world_dir = Path(tmp) / "world_touhou"
            loc_dir = world_dir / "locations"
            loc_dir.mkdir(parents=True)
            base_src = REPO_ROOT / "worlds" / "world_touhou" / "locations" / "location_base.json"
            (loc_dir / "location_base.json").write_text(base_src.read_text(encoding="utf-8"), encoding="utf-8")
            # Legacy global location_dynamic.json should still load cleanly
            (loc_dir / "location_dynamic.json").write_text(
                json.dumps({"regions": [], "locations": [{"id": "loc_legacy_tea", "name": "旧版茶亭", "parent": "reg_hakurei_village"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            char_a = {"character_id": "char_a", "status": {"current_scene": "博丽神社"}, "unlocked_locations": {}}
            char_b = {"character_id": "char_b", "status": {"current_scene": "博丽神社"}, "unlocked_locations": {}}
            turn = TurnInput(
                character_id="char_a",
                kind="environment",
                scene="博丽神社",
                player_name="旅人",
                action="前往星辉密室",
            )
            ctx = TurnContext(
                turn=turn,
                character=char_a,
                tasks={},
                world_changes={},
            )
            result = {"new_location": {"name": "星辉密室", "type": "new", "parent_id": "reg_hakurei_village", "description": "仅存档A可见的密室"}}

            with mock.patch.object(world_manager, "get_locations_dir", return_value=loc_dir), \
                 mock.patch("backend.routes.character.load_character", side_effect=lambda cid: ctx.character if cid == "char_a" else char_b), \
                 mock.patch("backend.routes.location.get_locations_dir", return_value=loc_dir):
                TurnOrchestrator._apply_location(ctx, result, turn)
                self.assertEqual(ctx.pending_world_changes, {})
                self.assertTrue(any(loc["name"] == "星辉密室" for loc in ctx.character.get("custom_locations", [])))
                self.assertFalse(char_b.get("custom_locations"))

                tree_a = asyncio.run(get_locations_tree(character_id="char_a"))
                tree_b = asyncio.run(get_locations_tree(character_id="char_b"))
                names_a = {loc["name"] for reg in tree_a["tree"] for loc in reg["locations"]}
                names_b = {loc["name"] for reg in tree_b["tree"] for loc in reg["locations"]}
                self.assertIn("星辉密室", names_a)
                self.assertNotIn("星辉密室", names_b)
                self.assertIn("旧版茶亭", names_a)
                self.assertIn("旧版茶亭", names_b)

    def test_gc_orphan_history_chunks_preserves_referenced_and_removes_unreferenced(self):
        from backend.services.conversation_archive_service import gc_orphan_history_chunks

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chunks_dir = root / "_history"
            chunks_dir.mkdir(parents=True)
            keep_chunk = chunks_dir / "keep_001.json"
            snap_chunk = chunks_dir / "snap_001.json"
            orphan_chunk = chunks_dir / "orphan_001.json"
            for p in (keep_chunk, snap_chunk, orphan_chunk):
                p.write_text("[]", encoding="utf-8")

            (root / "char_1.json").write_text(
                json.dumps({"conversation_archive": {"chunks": [{"id": "keep_001"}]}}),
                encoding="utf-8",
            )
            snaps = root / "_snapshots" / "char_1"
            snaps.mkdir(parents=True)
            (snaps / "s1.json").write_text(
                json.dumps({"character": {"conversation_archive": {"chunks": [{"id": "snap_001"}]}}}),
                encoding="utf-8",
            )

            # Test both backup directories (_deleted, _recovery, _migrations) and mtime grace window
            deleted_chunk = chunks_dir / "deleted_001.json"
            recovery_chunk = chunks_dir / "recovery_001.json"
            migration_chunk = chunks_dir / "migration_001.json"
            fresh_chunk = chunks_dir / "fresh_inflight.json"
            for p in (deleted_chunk, recovery_chunk, migration_chunk, fresh_chunk):
                p.write_text("[]", encoding="utf-8")

            for sub_name, cid_ref in (
                ("_deleted", "deleted_001"),
                ("_recovery", "recovery_001"),
                ("_migrations", "migration_001"),
            ):
                d = root / sub_name
                d.mkdir(parents=True, exist_ok=True)
                (d / "backup.json").write_text(
                    json.dumps({"conversation_archive": {"chunks": [{"id": cid_ref}]}}),
                    encoding="utf-8",
                )

            # Backdate orphan_chunk so it's past the 60s grace window while fresh_chunk stays inside it
            old_ts = os.path.getmtime(orphan_chunk) - 120.0
            os.utime(orphan_chunk, (old_ts, old_ts))

            removed = gc_orphan_history_chunks(root, min_age_seconds=60.0)
            self.assertEqual(removed, 1)
            self.assertTrue(keep_chunk.exists())
            self.assertTrue(snap_chunk.exists())
            self.assertTrue(deleted_chunk.exists())
            self.assertTrue(recovery_chunk.exists())
            self.assertTrue(migration_chunk.exists())
            self.assertTrue(fresh_chunk.exists())
            self.assertFalse(orphan_chunk.exists())


class TestEP13SqlitePruningAndPooling(unittest.TestCase):
    def test_prune_agent_tables_cascades_checkpoints_and_writes(self):
        import aiosqlite
        from backend.services.turn_workflow import _prune_agent_tables

        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "agent_state.db"
                async with aiosqlite.connect(db_path) as conn:
                    await conn.execute("CREATE TABLE agent_turns (scope TEXT PRIMARY KEY, status TEXT, updated REAL)")
                    await conn.execute("CREATE TABLE agent_jobs (scope TEXT, job TEXT, status TEXT, updated REAL)")
                    await conn.execute("CREATE TABLE checkpoints (thread_id TEXT, checkpoint_id TEXT)")
                    await conn.execute("CREATE TABLE writes (thread_id TEXT, task_id TEXT)")
                    await conn.execute("INSERT INTO agent_turns VALUES ('scope_old', 'completed', 100.0)")
                    await conn.execute("INSERT INTO agent_turns VALUES ('scope_new', 'completed', 9999999999.0)")
                    await conn.execute("INSERT INTO agent_jobs VALUES ('scope_old', 'job_old', 'completed', 100.0)")
                    await conn.execute("INSERT INTO agent_jobs VALUES ('scope_new', 'job_new', 'completed', 9999999999.0)")
                    await conn.execute("INSERT INTO checkpoints VALUES ('agent-v1:job_old', 'cp1')")
                    await conn.execute("INSERT INTO checkpoints VALUES ('agent-v1:job_new', 'cp2')")
                    await conn.execute("INSERT INTO writes VALUES ('agent-v1:job_old', 't1')")
                    await conn.execute("INSERT INTO writes VALUES ('agent-v1:job_new', 't2')")
                    await conn.commit()

                    pruned = await _prune_agent_tables(conn, cutoff=1000.0)
                    await conn.commit()
                    self.assertTrue(pruned)

                    jobs = [r[0] for r in await (await conn.execute("SELECT job FROM agent_jobs")).fetchall()]
                    cps = [r[0] for r in await (await conn.execute("SELECT thread_id FROM checkpoints")).fetchall()]
                    wr = [r[0] for r in await (await conn.execute("SELECT thread_id FROM writes")).fetchall()]
                    self.assertEqual(jobs, ["job_new"])
                    self.assertEqual(cps, ["agent-v1:job_new"])
                    self.assertEqual(wr, ["agent-v1:job_new"])

        asyncio.run(scenario())

    def test_budget_ledger_session_pool_and_recreation_safety(self):
        from backend.services.npc_agent_runtime import BudgetLedger

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "budget.db"
            ledger = BudgetLedger(db_path, scope="turn_scope_1", token_limit=10000, request_limit=20)
            ledger.enable_session()
            try:
                ledger.reserve({"job_1": 100})
                with ledger.connect() as conn:
                    rows = conn.execute("SELECT job, reservation FROM agent_jobs").fetchall()
                self.assertEqual(rows, [("job_1", 100)])
            finally:
                ledger.close()

            # Remove DB and recreate at identical path; sqlite_master check must recreate schema safely
            db_path.unlink()
            ledger.ensure_schema()
            ledger.reserve({"job_2": 100})
            with ledger.connect() as conn:
                rows = conn.execute("SELECT job, reservation FROM agent_jobs").fetchall()
            self.assertEqual(rows, [("job_2", 100)])

    def test_incident_service_fallback_without_dotenv(self):
        from backend.services import incident_service

        real_import = __import__

        def block_config(name, *args, **kwargs):
            if name == "backend.config":
                raise ImportError("simulated missing dotenv")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=block_config):
            defs = incident_service.load_incident_definitions()
        self.assertEqual(len(defs), 12)
        self.assertEqual(defs[3]["id"], "phantom_spring_echo")


class TestEP14SecurityAndIsolation(unittest.TestCase):
    def _csrf_headers(self):
        from backend.security import SESSION_TOKEN, TOKEN_HEADER
        return {TOKEN_HEADER: SESSION_TOKEN, "Origin": "http://127.0.0.1:8000"}

    def test_add_npc_rejects_save_scope_without_character_id(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        resp = client.post(
            "/api/ghost/add_npc",
            json={"npc": {"name": "孤立测试角色", "location_id": "loc_hakurei"}, "scope": "save", "character_id": ""},
            headers=self._csrf_headers(),
        )
        self.assertEqual(resp.status_code, 400)

    def test_codex_filters_save_private_custom_npcs(self):
        from backend.services import codex_service

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            char = {"custom_npcs": [{"name": "自定义密友"}]}
            codex_service.record_bond_milestone("自定义密友", "confidant", character=char, data_dir=data_dir)
            codex_service.record_bond_milestone("博丽灵梦", "confidant", character=char, data_dir=data_dir)
            codex = codex_service.load_codex(data_dir)
            self.assertNotIn("自定义密友", codex["bond_milestones"])
            self.assertIn("博丽灵梦", codex["bond_milestones"])

    def test_secret_store_atomic_0600_permissions(self):
        from backend.utils import secret_store

        with tempfile.TemporaryDirectory() as tmp:
            secret_path = Path(tmp) / "secrets.bin"
            secret_store.save_secret(secret_path, "sk-test-12345")
            if sys.platform != "win32":
                mode = stat.S_IMODE(secret_path.stat().st_mode)
                self.assertEqual(mode, 0o600)
            self.assertEqual(secret_store.load_secret(secret_path), "sk-test-12345")

    def test_csp_header_hardened_without_unsafe_inline_scripts(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        resp = client.get("/api/health")
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("script-src 'self' 'unsafe-eval'", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertIn("media-src 'self' data: blob:", csp)
        self.assertIn("img-src 'self' data: blob:", csp)

    def test_pydantic_validation_on_post_routes(self):
        from backend.api import app

        client = TestClient(app, base_url="http://127.0.0.1:8000")
        # Invalid types / unknown Literal actions should produce 422 cleanly
        self.assertEqual(
            client.post("/api/world/select", json={"world_id": 12345}, headers=self._csrf_headers()).status_code,
            422,
        )
        self.assertEqual(
            client.post(
                "/api/ghost/world_service_action",
                json={"character_id": "c1", "action": "bad_action"},
                headers=self._csrf_headers(),
            ).status_code,
            422,
        )


class TestEP15PackagingAndCors(unittest.TestCase):
    def test_pyinstaller_specs_disable_upx_and_avoid_windows_backslashes(self):
        for spec_name in ("api_release.spec", "api_release_onedir.spec"):
            text = (REPO_ROOT / spec_name).read_text(encoding="utf-8")
            self.assertIn("upx=False", text, msg=spec_name)
            self.assertNotIn("upx=True", text, msg=spec_name)
            self.assertNotIn("backend\\\\", text, msg=spec_name)

    def test_cors_allows_dynamic_loopback_ports_and_blocks_external(self):
        from backend.api import app

        same_origin_client = TestClient(app, base_url="http://127.0.0.1:18423")
        ok_resp = same_origin_client.options(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:18423", "Access-Control-Request-Method": "GET"},
        )
        self.assertEqual(ok_resp.headers.get("access-control-allow-origin"), "http://127.0.0.1:18423")

        cross_port_index = same_origin_client.get(
            "/",
            headers={"Origin": "http://localhost:9999"},
        )
        self.assertIsNone(cross_port_index.headers.get("access-control-allow-origin"))

        client = TestClient(app)
        bad_resp = client.options(
            "/api/health",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        self.assertIsNone(bad_resp.headers.get("access-control-allow-origin"))

    def test_build_release_script_and_e2e_spec_present(self):
        self.assertTrue((REPO_ROOT / "scripts" / "build-release.py").exists())
        self.assertTrue((REPO_ROOT / "e2e" / "gameplay-loops.spec.mjs").exists())


class TestGP11SpellcardDuelDepth(unittest.TestCase):
    def _base_char(self):
        return {
            "character_id": "duel_test",
            "player_state": {"灵力": 65, "弹幕熟练度": 25, "结界共鸣": 55, "异变污染": 5, "疲劳": 5, "受伤": 0, "调查熟练度": 20},
            "status": {"current_scene": "红魔馆"},
            "time": {"current_day": 1, "current_hour": 14},
            "spellcard_loadout": ["灵符「梦想封印」", "恋符「极限火花」"],
            "spellcard_mastery": {},
            "spellcard_history": [],
            "opponent_adaptation": {"十六夜咲夜": {"battles": 6, "adaptation_bonus": 10.0}},
            "relationship_dimensions": {"博丽灵梦": {"bond_archetype": "faction_ally", "bond_tier": 2}},
            "inventory_state": {"items": [], "equipped": [], "currency": 100},
        }

    def test_act3_final_burst_consumes_setup_and_bypasses_adaptation(self):
        from backend.services.game_rules import preview_turn_ruling

        char = self._base_char()
        char["active_duel"] = {
            "opponent": "十六夜咲夜",
            "spellcard_name": "灵符「梦想封印」",
            "phase": 2,
            "max_phases": 3,
            "observed_pattern": True,
            "graze_stacks": 2,
            "adaptation_reset": False,
            "tactics_used": ["read_pattern", "graze"],
            "enemy_intent": {"id": "time_stop_blitz", "archetype_family": "homing_laser", "recommended_tactic": "read_pattern", "label": "时停银刃突袭"},
            "status": "active",
        }
        npcs = [{"name": "十六夜咲夜", "profile": {"ability": "操纵时间", "encounter_tier": "危险"}}]
        ruling_final = preview_turn_ruling(char, "释放终符决胜一击向十六夜咲夜倾泻全力", npcs)
        ruling_clash = preview_turn_ruling(char, "继续与十六夜咲夜弹幕对攻", npcs)

        self.assertTrue(ruling_final["final_burst_triggered"])
        self.assertGreaterEqual(ruling_final["final_burst_bonus"], 10.0)
        self.assertTrue(ruling_final["adaptation_reset"])
        self.assertGreater(ruling_final["score_margin"], ruling_clash["score_margin"] + 15.0)

    def test_switch_card_credits_mastery_to_switched_spellcard(self):
        from backend.services.game_rules import resolve_turn_rules

        char = self._base_char()
        char["active_duel"] = {
            "opponent": "十六夜咲夜",
            "spellcard_name": "灵符「梦想封印」",
            "phase": 2,
            "max_phases": 3,
            "observed_pattern": False,
            "graze_stacks": 0,
            "adaptation_reset": False,
            "tactics_used": ["declare", "graze"],
            "status": "active",
        }
        npcs = [{"name": "十六夜咲夜", "profile": {"encounter_tier": "普通"}}]
        result = {}
        resolve_turn_rules(char, result, "切卡变阵改用其他符卡迎战十六夜咲夜", npcs)
        self.assertEqual(result["spellcard_result"]["spellcard_name"], "恋符「极限火花」")
        self.assertIn("恋符「极限火花」", char["spellcard_mastery"])

    def test_signature_boss_intents_hard_mode_and_ally_assist(self):
        from backend.services.game_rules import _build_enemy_intent, _difficulty, preview_turn_ruling, resolve_turn_rules

        sakuya_intent = _build_enemy_intent(
            "十六夜咲夜", 1, "灵符「梦想封印」", 0,
            opponent_record={"name": "十六夜咲夜", "profile": {"ability": "操纵时间"}},
        )
        self.assertEqual(sakuya_intent["id"], "time_stop_blitz")

        patchouli_intent = _build_enemy_intent(
            "帕秋莉·诺蕾姬", 1, "灵符「梦想封印」", 0,
            opponent_record={"name": "帕秋莉·诺蕾姬", "profile": {"ability": "操纵七曜五行魔法"}},
        )
        self.assertEqual(patchouli_intent["id"], "five_element_cycle")

        char_normal = self._base_char()
        char_hard = self._base_char()
        char_hard["campaign_state"] = {"cycle": 2, "hard_mode": True}
        opp = {"name": "十六夜咲夜", "profile": {"encounter_tier": "危险"}}
        self.assertGreater(_difficulty(opp, char_hard), _difficulty(opp, char_normal) + 10.0)

        # Ally assist 1x per duel
        char_normal["active_duel"] = {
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
        npcs = [opp, {"name": "博丽灵梦", "profile": {"identity": "博丽巫女"}}]
        r1 = preview_turn_ruling(char_normal, "呼唤在场的博丽灵梦施展盟友援护", npcs)
        self.assertEqual(r1["assist_ally"], "博丽灵梦")
        self.assertTrue(r1["adaptation_reset"])
        res = {}
        resolve_turn_rules(char_normal, res, "呼唤在场的博丽灵梦施展盟友援护", npcs)
        self.assertTrue(char_normal["active_duel"]["ally_assist_used"])
        # Second assist attempt in the same duel must NOT re-trigger
        r2 = preview_turn_ruling(char_normal, "再次请求盟友援护", npcs)
        self.assertIsNone(r2.get("assist_ally"))


class TestGP12EconomyBondsWeatherAndCampaign(unittest.TestCase):
    def test_all_7_new_faction_shops_and_uniform_discount_parity(self):
        from backend.services.world_economy_service import SHOP_CATALOGS, get_world_services_view, perform_world_service_action

        new_shops = ("红魔馆", "妖怪之山", "地灵殿", "命莲寺", "虹龙洞集市", "白玉楼", "月之都")
        for loc in new_shops:
            self.assertIn(loc, SHOP_CATALOGS)
            self.assertGreaterEqual(len(SHOP_CATALOGS[loc]), 3)

        # Verify faction discount parity on Red Devil Mansion shop AND Eientei purify
        char = {
            "character_id": "shop_test",
            "status": {"current_scene": "红魔馆"},
            "time": {"current_day": 2, "current_hour": 10},
            "reputation": {"红魔馆": 80, "永远亭": 80},
            "player_state": {"受伤": 40, "异变污染": 30, "疲劳": 30},
            "inventory_state": {"items": [], "equipped": [], "currency": 200},
        }
        view = get_world_services_view(char)
        first_item = view["shop_items"][0]
        self.assertTrue(first_item["discounted"])
        self.assertLess(first_item["price"], first_item["original_price"])

        char["status"]["current_scene"] = "永远亭"
        e_view = get_world_services_view(char)
        self.assertEqual(e_view["eientei_purify_fee"], round(16 * 0.85))
        out = perform_world_service_action(char, "eientei_purify")
        self.assertEqual(out["fee"], round(16 * 0.85))

    def test_all_four_bond_tracks_have_mechanical_effects(self):
        from backend.services.game_rules import resolve_turn_rules
        from backend.services.incident_service import advance_incident_state

        # 1) confidant: +40% rest fatigue recovery (-25 vs -18)
        char_c = {
            "character_id": "b1",
            "player_state": {"疲劳": 40, "受伤": 10, "灵力": 40, "结界共鸣": 40, "异变污染": 10},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 12},
            "relationship_dimensions": {"博丽灵梦": {"bond_archetype": "confidant", "bond_tier": 1}},
        }
        res_c = {}
        resolve_turn_rules(char_c, res_c, "坐下喝茶休息片刻", [{"name": "博丽灵梦"}])
        self.assertEqual(char_c["player_state"]["疲劳"], 15)  # 40 - 25

        # 2) romance: +3 barrier resonance recovery when present
        char_r = copy.deepcopy(char_c)
        char_r["relationship_dimensions"] = {"雾雨魔理沙": {"bond_archetype": "romance", "bond_tier": 1}}
        res_r = {}
        resolve_turn_rules(char_r, res_r, "散步观察四周", [{"name": "雾雨魔理沙"}])
        self.assertGreaterEqual(char_r["player_state"]["结界共鸣"], 43)

        # 3) danmaku_rival: x1.5 mastery XP
        char_d = {
            "character_id": "b3",
            "player_state": {"灵力": 80, "弹幕熟练度": 40, "结界共鸣": 60, "异变污染": 0, "疲劳": 0, "受伤": 0},
            "status": {"current_scene": "魔法之森"},
            "time": {"current_day": 1, "current_hour": 12},
            "spellcard_loadout": ["灵符「梦想封印」"],
            "spellcard_mastery": {},
            "relationship_dimensions": {"雾雨魔理沙": {"bond_archetype": "danmaku_rival", "bond_tier": 1}},
        }
        res_d = {}
        resolve_turn_rules(char_d, res_d, "与雾雨魔理沙进行弹幕对战", [{"name": "雾雨魔理沙", "profile": {"encounter_tier": "普通"}}])
        xp_rival = char_d["spellcard_mastery"]["灵符「梦想封印」"]["experience"]

        char_plain = copy.deepcopy(char_d)
        char_plain["spellcard_mastery"] = {}
        char_plain["relationship_dimensions"] = {}
        resolve_turn_rules(char_plain, {}, "与雾雨魔理沙进行弹幕对战", [{"name": "雾雨魔理沙", "profile": {"encounter_tier": "普通"}}])
        xp_plain = char_plain["spellcard_mastery"]["灵符「梦想封印」"]["experience"]
        self.assertGreater(xp_rival, xp_plain * 1.4)

        # 4) faction_ally: +4 investigation progress
        char_f = {
            "character_id": "b4",
            "player_state": {"调查熟练度": 0},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 12, "chapter_time_remaining": 72},
            "incident_state": {"id": "touhou_rift", "title": "结界裂隙异变", "status": "active", "investigation_progress": 0, "threat_progress": 0, "base_hours": 72},
            "relationship_dimensions": {"八云紫": {"bond_archetype": "faction_ally", "bond_tier": 1}},
        }
        inc_f = advance_incident_state(char_f, {"time_cost": 1}, "仔细调查神社周边的结界线索", {})
        self.assertEqual(inc_f["investigation_progress"], 10)  # 6 base + 4 faction_ally

    def test_chapter4_spring_snow_weather_and_all_12_incidents_mapped(self):
        from backend.services.incident_service import load_incident_definitions
        from backend.services.world_economy_service import INCIDENT_WEATHER_MAP, get_season_and_weather

        defs = load_incident_definitions()
        for d in defs:
            self.assertIn(d["id"], INCIDENT_WEATHER_MAP)

        char = {
            "time": {"current_day": 3},
            "incident_state": {
                "id": "phantom_spring_echo",
                "title": "反季樱花异变",
                "status": "active",
                "escalation_level": 0,
            },
        }
        info = get_season_and_weather(char)
        self.assertEqual(info["weather"], "寒雪")

    def test_ng_plus_hard_mode_inheritance_and_peace_mode_guard(self):
        from backend.services.campaign_service import advance_campaign_state, enter_peace_mode
        from backend.services.incident_service import load_incident_definitions, start_next_incident

        defs = load_incident_definitions()
        # Peace mode MUST NOT exit on casual "传闻" / "继续调查"
        char_peace = {
            "character_id": "peace_1",
            "time": {"current_day": 10, "current_hour": 12},
            "incident_state": {
                "id": defs[-1]["id"],
                "title": defs[-1]["title"],
                "sequence_index": len(defs) - 1,
                "status": "resolved",
            },
            "campaign_state": {"cycle": 1, "status": "roaming"},
        }
        enter_peace_mode(char_peace)
        res = {}
        advance_campaign_state(char_peace, res, "随便打听一下人里的传闻，继续调查风景", {"active_tasks": []})
        self.assertNotIn("new_incident", res)
        self.assertTrue(char_peace["campaign_state"]["peace_mode"])
        self.assertEqual(char_peace["campaign_state"]["status"], "peace")

        # NG+ hard_mode inherits to Chapter 2 with 0.85x base_hours
        char_ng = {
            "character_id": "ng_1",
            "time": {"current_day": 20, "current_hour": 12},
            "campaign_state": {"cycle": 2, "hard_mode": True, "status": "active"},
            "incident_state": {
                "id": defs[0]["id"],
                "title": defs[0]["title"],
                "sequence_index": 0,
                "status": "resolved",
                "hard_mode": True,
            },
        }
        tasks = {"active_tasks": [], "completed_tasks": []}
        ch2 = start_next_incident(char_ng, tasks)
        self.assertEqual(ch2["id"], defs[1]["id"])
        self.assertTrue(char_ng["incident_state"]["hard_mode"])
        raw_h = float(defs[1].get("base_hours", 72))
        self.assertEqual(char_ng["incident_state"]["base_hours"], max(24.0, round(raw_h * 0.85, 1)))


class TestGP13RegionsCopperSinksAndContentEnrichment(unittest.TestCase):
    def test_region_groups_covers_all_20_real_locations_with_zero_ghosts(self):
        from backend.services.world_economy_service import REGION_GROUPS

        loc_data = json.loads((REPO_ROOT / "worlds" / "world_touhou" / "locations" / "location_base.json").read_text(encoding="utf-8-sig"))
        real_names = {loc["name"] for loc in loc_data["locations"]}
        self.assertEqual(len(real_names), 20)
        self.assertEqual(set(REGION_GROUPS.keys()), real_names)
        region_ids = {r["id"] for r in loc_data["regions"]}
        self.assertEqual(len(region_ids), 5)
        self.assertEqual(set(REGION_GROUPS.values()), region_ids)

    def test_copper_sinks_engrave_banquet_custom_gift_and_ability_cards(self):
        from backend.services.game_rules import preview_turn_ruling
        from backend.services.world_economy_service import get_rotating_ability_cards, get_world_services_view, perform_world_service_action

        char = {
            "character_id": "sink_test",
            "status": {"current_scene": "雾雨魔法店"},
            "time": {"current_day": 1, "current_hour": 12},
            "player_state": {"疲劳": 30, "灵力": 50, "结界共鸣": 40, "弹幕熟练度": 20, "异变污染": 5, "受伤": 0},
            "spellcard_loadout": ["星符「星辰射线」"],
            "inventory_state": {"items": [], "equipped": [], "currency": 500},
        }
        # 1) Engrave spellcard & verify live duel bonus
        out_eng = perform_world_service_action(char, "engrave_spellcard", spellcard_name="星符「星辰射线」", trait="破阵")
        self.assertEqual(out_eng["trait"], "破阵")
        self.assertEqual(char["spellcard_engravings"]["星符「星辰射线」"]["trait"], "破阵")
        ruling = preview_turn_ruling(char, "与琪露诺展开弹幕对战", [{"name": "琪露诺"}])
        self.assertEqual(ruling["engraving_trait"], "破阵")

        # 2) Tea banquet
        out_tea = perform_world_service_action(char, "host_tea_banquet")
        self.assertEqual(out_tea["fee"], 60)
        self.assertLess(char["player_state"]["疲劳"], 30)

        # 3) Custom gift
        out_gift = perform_world_service_action(char, "custom_gift", npc_name="博丽灵梦")
        self.assertEqual(out_gift["npc_name"], "博丽灵梦")
        self.assertEqual(out_gift["fee"], 90)

        # 4) Rotating 7-day ability cards at Rainbow Dragon Cave Market
        char["status"]["current_scene"] = "虹龙洞集市"
        week1 = get_rotating_ability_cards(1)
        week2 = get_rotating_ability_cards(8)
        self.assertEqual(len(week1), 3)
        self.assertNotEqual([c["id"] for c in week1], [c["id"] for c in week2])
        view = get_world_services_view(char)
        self.assertEqual(len(view["ability_cards"]), 3)
        out_card = perform_world_service_action(char, "buy_ability_card", item_id=week1[0]["id"])
        self.assertEqual(out_card["item"], week1[0]["name"])

    def test_content_enrichment_completeness_and_non_destructive_upgrade_backfill(self):
        from backend.services.life_simulation_service import active_festival_for_day
        from backend.world_manager import _upgrade_location_regions

        root = REPO_ROOT / "worlds" / "world_touhou"
        npcs = json.loads((root / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))["npcs"]
        self.assertEqual(len(npcs), 94)
        for npc in npcs:
            prof = npc.get("profile") or {}
            self.assertTrue(str(prof.get("story_hook") or "").strip(), msg=f"missing story_hook: {npc.get('id')}")
            self.assertTrue(str(prof.get("initial_attitude") or "").strip(), msg=f"missing initial_attitude: {npc.get('id')}")

        schedules = json.loads((root / "npc_schedules.json").read_text(encoding="utf-8-sig"))["schedules"]
        self.assertGreaterEqual(len(schedules), 72)

        events = json.loads((root / "events.json").read_text(encoding="utf-8-sig"))["ambient_events"]
        self.assertEqual(len(events), 15)
        for ev in events:
            self.assertTrue(str(ev.get("activity_id") or "").strip(), msg=f"missing activity_id: {ev.get('id')}")

        fest28 = active_festival_for_day(28)
        self.assertIsNotNone(fest28)
        self.assertEqual(fest28["id"], "winter_hearth")

        # Verify non-destructive region backfill preserves custom desktop locations
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "world_touhou"
            (installed / "locations").mkdir(parents=True)
            legacy_doc = {
                "version": 1,
                "regions": [{"id": "gensokyo_r", "name": "幻想乡", "description": "legacy"}],
                "locations": [
                    {"id": "loc_hakurei", "name": "博丽神社", "parent": "gensokyo_r", "description": "自定义描述"},
                    {"id": "loc_custom_user", "name": "玩家自建庭院", "parent": "custom_reg", "description": "用户自建"},
                ],
            }
            (installed / "locations" / "location_base.json").write_text(json.dumps(legacy_doc, ensure_ascii=False), encoding="utf-8")
            changed = _upgrade_location_regions(root, installed)
            self.assertTrue(changed)
            upgraded = json.loads((installed / "locations" / "location_base.json").read_text(encoding="utf-8"))
            by_id = {loc["id"]: loc for loc in upgraded["locations"]}
            self.assertEqual(by_id["loc_hakurei"]["parent"], "reg_hakurei_village")
            self.assertEqual(by_id["loc_hakurei"]["description"], "自定义描述")
            self.assertEqual(by_id["loc_custom_user"]["parent"], "custom_reg")
            self.assertEqual(len(upgraded["regions"]), 5)


class TestRound3P1AuditFixes(unittest.TestCase):
    """Targeted regression tests for all 7 Stage 2 audit defects and 3 advisories."""

    def test_defect1_e2e_gameplay_loops_uses_vue3_selectors(self):
        spec = (REPO_ROOT / "e2e" / "gameplay-loops.spec.mjs").read_text(encoding="utf-8")
        self.assertIn(".th-composer textarea", spec)
        self.assertIn(".th-send", spec)
        self.assertIn(".th-message", spec)
        self.assertNotIn("#chatInput", spec)
        self.assertNotIn("#sendBtn", spec)
        self.assertNotIn(".chat-message", spec)

    def test_defect2_budget_ledger_cross_thread_session_closes_cleanly(self):
        import concurrent.futures
        from backend.services.npc_agent_runtime import BudgetLedger

        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "cross_thread_budget.db"
                ledger = BudgetLedger(db_path, scope="scope_x", token_limit=5000, request_limit=20)
                ledger.enable_session()
                try:
                    # Run operations across distinct worker threads via ThreadPoolExecutor
                    loop = asyncio.get_running_loop()
                    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                        t1 = await loop.run_in_executor(pool, lambda: (ledger.reserve({"j1": 50}), os.getpid()))
                        self.assertIsNotNone(t1)
                        conn_ref = ledger._session_conn
                        self.assertIsNotNone(conn_ref)
                        # Close from a different worker thread — must NOT raise ProgrammingError
                        await loop.run_in_executor(pool, ledger.close)
                        self.assertIsNone(ledger._session_conn)
                        # Confirm underlying connection is genuinely closed
                        import sqlite3
                        with self.assertRaises(sqlite3.ProgrammingError):
                            conn_ref.execute("SELECT 1")
                finally:
                    ledger.close()

        asyncio.run(scenario())

    def test_defect4_locations_all_merges_save_private_custom_locations(self):
        from backend.routes.location import get_all_locations_endpoint
        from backend import world_manager

        with tempfile.TemporaryDirectory() as tmp:
            loc_dir = Path(tmp) / "locations"
            loc_dir.mkdir(parents=True)
            base_src = REPO_ROOT / "worlds" / "world_touhou" / "locations" / "location_base.json"
            (loc_dir / "location_base.json").write_text(base_src.read_text(encoding="utf-8"), encoding="utf-8")

            char_a = {
                "character_id": "char_a",
                "custom_locations": [
                    {"id": "dyn_1", "name": "隐秘星台", "parent": None, "description": "仅A可见"}
                ],
            }
            char_b = {"character_id": "char_b", "custom_locations": []}

            with mock.patch.object(world_manager, "get_locations_dir", return_value=loc_dir), \
                 mock.patch("backend.routes.location.get_locations_dir", return_value=loc_dir), \
                 mock.patch("backend.routes.character.load_character", side_effect=lambda cid: char_a if cid == "char_a" else char_b):
                data_a = asyncio.run(get_all_locations_endpoint(character_id="char_a"))
                data_b = asyncio.run(get_all_locations_endpoint(character_id="char_b"))
                data_none = asyncio.run(get_all_locations_endpoint())

            self.assertTrue(any(loc["name"] == "隐秘星台" for loc in data_a["locations"]))
            self.assertTrue(any(reg["id"] == "custom_discovered" for reg in data_a["regions"]))
            self.assertFalse(any(loc["name"] == "隐秘星台" for loc in data_b["locations"]))
            self.assertFalse(any(loc["name"] == "隐秘星台" for loc in data_none["locations"]))

        # Verify frontend callers forward character_id to /api/ghost/locations/all
        ctrl = (REPO_ROOT / "js" / "vue" / "game-controller.js").read_text(encoding="utf-8")
        loc_mod = (REPO_ROOT / "js" / "ghost" / "modules" / "location.js").read_text(encoding="utf-8")
        self.assertIn("locations/all${query}", ctrl)
        self.assertIn("locations/all${query}", loc_mod)

    def test_defect5_delete_and_archive_never_touch_sibling_character_prefix(self):
        from backend.routes.character import delete_character_endpoint
        from backend.routes.records import archive_character

        with tempfile.TemporaryDirectory() as tmp:
            chars = Path(tmp)
            for cid in ("alice", "alice_2"):
                (chars / f"{cid}.json").write_text(json.dumps({"character_id": cid}), encoding="utf-8")
                (chars / "_transactions").mkdir(exist_ok=True)
                (chars / "_transactions" / f"{cid}.json").write_text("{}", encoding="utf-8")
                (chars / "_migrations" / cid).mkdir(parents=True, exist_ok=True)
                (chars / "_migrations" / cid / "m.json").write_text("{}", encoding="utf-8")

            with mock.patch("backend.routes.character.get_characters_dir", return_value=chars):
                asyncio.run(delete_character_endpoint("alice"))

            self.assertFalse((chars / "_transactions" / "alice.json").exists())
            self.assertFalse((chars / "_migrations" / "alice").exists())
            # Sibling alice_2 MUST remain 100% intact!
            self.assertTrue((chars / "_transactions" / "alice_2.json").exists())
            self.assertTrue((chars / "_migrations" / "alice_2" / "m.json").exists())

            # Now test archive_character on bob vs bob_2
            for cid in ("bob", "bob_2"):
                (chars / f"{cid}.json").write_text(json.dumps({"character_id": cid}), encoding="utf-8")
                (chars / "_transactions" / f"{cid}.json").write_text("{}", encoding="utf-8")
                (chars / "_migrations" / cid).mkdir(parents=True, exist_ok=True)
                (chars / "_migrations" / cid / "m.json").write_text("{}", encoding="utf-8")

            from backend.models.requests import ArchiveCharacterRequest
            with mock.patch("backend.routes.records.get_characters_dir", return_value=chars), \
                 mock.patch("backend.routes.records._require_character", return_value={"character_id": "bob"}):
                asyncio.run(archive_character(ArchiveCharacterRequest(character_id="bob")))

            self.assertFalse((chars / "_transactions" / "bob.json").exists())
            self.assertFalse((chars / "_migrations" / "bob").exists())
            self.assertTrue((chars / "_transactions" / "bob_2.json").exists())
            self.assertTrue((chars / "_migrations" / "bob_2" / "m.json").exists())

    def test_defect6_late_publish_stream_does_not_resurrect_closed_channel(self):
        from backend.services.turn_coordinator import TurnCoordinator

        async def scenario():
            coord = TurnCoordinator()

            async def op():
                coord.publish_stream("c_late", "t_late", "token", {"text": "ok"})
                return {"done": True}

            res = await coord.execute(character_id="c_late", turn_id="t_late", kind="environment", operation=op)
            self.assertEqual(res, {"done": True})
            await asyncio.sleep(0)
            self.assertEqual(len(coord._stream_channels), 0)

            # Late publish after _finish_inflight MUST be dropped without recreating an orphan channel
            coord.publish_stream("c_late", "t_late", "token", {"text": "late_orphan"})
            await asyncio.sleep(0)
            self.assertEqual(len(coord._stream_channels), 0)

        asyncio.run(scenario())

    def test_defect7_world_service_action_idempotency_includes_spellcard_and_trait_and_js_scope(self):
        from backend.routes.records import world_service_action
        from backend.models.requests import WorldServiceActionRequest

        captured_payloads = []

        async def fake_exec(character_id, op_id, payload, fn, create_snapshot=True):
            captured_payloads.append(dict(payload))
            return {"status": "ok"}

        with mock.patch("backend.routes.records.execute_character_command", side_effect=fake_exec):
            asyncio.run(
                world_service_action(
                    WorldServiceActionRequest(
                        character_id="c1",
                        action="engrave_spellcard",
                        spellcard_name="星符「星辰射线」",
                        trait="破阵",
                        operation_id="op_eng_1",
                    )
                )
            )
        self.assertEqual(captured_payloads[0]["spellcard_name"], "星符「星辰射线」")
        self.assertEqual(captured_payloads[0]["trait"], "破阵")

        # Verify js/api.js:addNPC always attaches explicit scope even when characterId is null
        api_js = (REPO_ROOT / "js" / "api.js").read_text(encoding="utf-8")
        self.assertIn("if (scope) {\n        body.scope = scope;\n    }", api_js)

    def test_advisory1_bare_assist_word_does_not_hijack_non_duel_dialogue(self):
        from backend.services.game_rules import is_battle_action

        non_duel_char = {"character_id": "c_peace", "active_duel": None}
        self.assertFalse(is_battle_action("向博丽灵梦请求援护帮忙搬运塞钱箱", character=non_duel_char))

        duel_char = {"character_id": "c_duel", "active_duel": {"status": "active", "opponent": "十六夜咲夜", "phase": 1}}
        self.assertTrue(is_battle_action("向博丽灵梦请求援护", character=duel_char))

    def test_advisory2_secret_store_closes_raw_fd_on_early_fchmod_failure(self):
        from backend.utils import secret_store

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sec.bin"
            closed_fds = []
            real_close = os.close

            def spy_close(fd):
                closed_fds.append(fd)
                return real_close(fd)

            fake_os = mock.MagicMock(wraps=os)
            fake_os.name = "posix"
            fake_os.fchmod = mock.MagicMock(side_effect=RuntimeError("fchmod boom"))
            fake_os.close = mock.MagicMock(side_effect=spy_close)
            with mock.patch.object(secret_store, "os", fake_os):
                with self.assertRaises(RuntimeError):
                    secret_store.save_secret(target, "secret_val")
            self.assertTrue(len(closed_fds) >= 1)
            self.assertEqual(list(Path(tmp).glob(".secret_*.tmp")), [])

    def test_advisory3_location_manager_signature_includes_file_size(self):
        from backend.location_manager import _dir_mtime_signature

        with tempfile.TemporaryDirectory() as tmp:
            loc_dir = Path(tmp)
            base = loc_dir / "location_base.json"
            base.write_text('{"regions":[],"locations":[]}', encoding="utf-8")
            sig1 = _dir_mtime_signature(loc_dir)
            self.assertEqual(len(sig1), 4)
            st = base.stat()
            base.write_text('{"regions":[],"locations":[{"id":"a","name":"A"}]}', encoding="utf-8")
            # Force identical mtime_ns to prove st_size alone busts the signature
            os.utime(base, ns=(st.st_atime_ns, st.st_mtime_ns))
            sig2 = _dir_mtime_signature(loc_dir)
            self.assertNotEqual(sig1, sig2)


if __name__ == "__main__":
    unittest.main()
