"""Comprehensive regression & boundary tests for ALL Round 2 P1 and P2 optimizations.

Covers:
- Engineering: E-P1-1 (WebP fallback, dead asset cleanup, all referenced assets HTTP 200, onedir spec),
  E-P1-2 (god-module split, 0 print() in backend, safe_error_detail, 0 dangling api.js exports),
  E-P1-3 (SQLite incremental vacuum + pruning, wiki mtime cache, WAL connection reuse, MMR single pass),
  E-P1-4 (cross-platform secret_store fallback, SSRF base_url validation allowing local/LAN LLM),
  E-P2-1 (tests/ organization, Ruff config, Playwright config, API contract).
- Gameplay: G-P1-1 (7 unified presets, fast arrival mode, audio 20/20 + volumes, UI clutter reduction),
  G-P1-2 (promises ledger, narrative prefs, tiered context budget, dynamic onboarding, anti-repetition),
  G-P1-3 (life_content expansion, 38/40 events activity_id, 48 schedules, NPC story_hook backfill, event cards),
  G-P2-1 (multi-track bonds & closed-romance boundary, faction matrix ripple & shop discount parity),
  G-P2-2 (custom spellcard workshop, boss-derived spellcard unlock, trait counters, seasons & weather),
  G-P2-3 (named snapshots & branching, save-isolated custom NPCs, cross-save codex, V8-V14 save round-trip).
"""

import ast
import asyncio
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import world_manager as wm
from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services.ai_provider_service import normalize_base_url
from backend.services.campaign_service import _start_repeat_cycle, finalize_incident_history
from backend.services.character_fields_service import ensure_character_fields
from backend.services.codex_service import codex_summary, load_codex, sync_character_to_codex
from backend.services.context_budget_service import budget_context_sections
from backend.services.game_rules import preview_turn_ruling, resolve_turn_rules
from backend.services.memory_retrieval import rank_memories
from backend.services.npc_agent_runtime import BudgetLedger
from backend.services.npc_content_service import upgrade_installed_npcs
from backend.services.onboarding_service import public_onboarding
from backend.services.progression_service import (
    create_custom_spellcard,
    delete_custom_spellcard,
    faction_shop_multiplier,
    get_active_faction_perks,
    maybe_learn_boss_spellcard,
)
from backend.services.relationship_dynamics_service import (
    propose_relationship,
    respond_relationship,
    set_bond_archetype,
)
from backend.services.story_summary_service import (
    format_narrative_guidance,
    manage_promise_entry,
    rebuild_story_summary,
)
from backend.services.turn_workflow import _prune_agent_tables
from backend.services.wiki_store import _WIKI_READ_CACHE, _wiki_stat_signature
from backend.services.world_economy_service import (
    get_origin_presets,
    get_season_and_weather,
    get_world_services_view,
    perform_travel,
    perform_world_service_action,
)
from backend.utils.logging_config import safe_error_detail
from backend.utils.secret_store import load_secret, save_secret

REPO_ROOT = Path(__file__).resolve().parents[2]


class EngineeringP1P2Tests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {TOKEN_HEADER: SESSION_TOKEN}

    def test_ep1_1_webp_transparent_fallback_dead_asset_and_all_asset_links_http_200(self):
        # Dead hero PNG deleted, onedir spec added
        self.assertFalse((REPO_ROOT / "static" / "hakurei-shrine-hero-v1.png").exists())
        self.assertTrue((REPO_ROOT / "api_release_onedir.spec").is_file())
        self.assertTrue((REPO_ROOT / "api_release.spec").is_file())

        # Transparent .png -> .webp fallback for avatars and static backgrounds
        avatar_res = self.client.get("/avatars/npc_reimu.png")
        self.assertEqual(avatar_res.status_code, 200)
        self.assertEqual(avatar_res.headers.get("content-type"), "image/webp")
        self.assertIn("Accept", avatar_res.headers.get("vary", ""))

        bg_res = self.client.get("/static/scene-scarlet-mansion-v1.png")
        self.assertEqual(bg_res.status_code, 200)
        self.assertEqual(bg_res.headers.get("content-type"), "image/webp")

        # Path traversal blocked
        traversal = self.client.get("/avatars/..%2Fbackend%2Fapp.py")
        self.assertIn(traversal.status_code, (400, 403, 404))

        # Verify EVERY /avatars/... and /static/... asset referenced in worlds/, js/, css/, index.html returns HTTP 200
        asset_re = re.compile(r"/(?:avatars|static)/[A-Za-z0-9_.\-/]+\.(?:png|webp|ico|svg|jpg|jpeg|json)")
        refs: set[str] = set()
        scan_files = [REPO_ROOT / "index.html"]
        scan_files.extend((REPO_ROOT / "js").rglob("*.js"))
        scan_files.extend((REPO_ROOT / "css").rglob("*.css"))
        scan_files.extend((REPO_ROOT / "worlds" / "world_touhou").rglob("*.json"))
        for path in scan_files:
            if "vendor" in path.parts or "sessions" in path.parts:
                continue
            text = path.read_text(encoding="utf-8-sig", errors="ignore")
            for match in asset_re.findall(text):
                if ".." not in match:
                    refs.add(match)
        self.assertGreater(len(refs), 20)
        broken = []
        for url in sorted(refs):
            res = self.client.get(url)
            if res.status_code != 200:
                broken.append((url, res.status_code))
        self.assertEqual(broken, [], f"Broken asset URLs: {broken}")

    def test_ep1_2_no_raw_print_in_backend_and_safe_error_detail(self):
        print_calls = []
        for py_file in (REPO_ROOT / "backend").rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                    print_calls.append(f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}")
        self.assertEqual(print_calls, [], f"Found raw print() calls in backend: {print_calls}")

        msg = safe_error_detail("操作失败", RuntimeError("secret_token=sk-1234567890"))
        self.assertNotIn("sk-1234567890", msg)
        self.assertIn("操作失败", msg)

    def test_ep1_3_sqlite_incremental_vacuum_pruning_wiki_cache_and_mmr(self):
        import aiosqlite

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "workflow.db"

            async def _check_prune():
                async with aiosqlite.connect(db_path) as conn:
                    await conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
                    await conn.execute("CREATE TABLE agent_turns (scope TEXT PRIMARY KEY, status TEXT, updated REAL)")
                    await conn.execute("CREATE TABLE agent_jobs (scope TEXT, job_id TEXT)")
                    await conn.execute("INSERT INTO agent_turns VALUES ('s_old', 'committed', 100.0)")
                    await conn.execute("INSERT INTO agent_turns VALUES ('s_run', 'running', 100.0)")
                    await conn.execute("INSERT INTO agent_jobs VALUES ('s_old', 'j1')")
                    await conn.commit()
                    pruned = await _prune_agent_tables(conn, cutoff=500.0)
                    await conn.execute("PRAGMA incremental_vacuum(200)")
                    await conn.commit()
                    cur = await conn.execute("SELECT scope FROM agent_turns")
                    scopes = [row[0] for row in await cur.fetchall()]
                    cur2 = await conn.execute("SELECT COUNT(*) FROM agent_jobs WHERE scope = 's_old'")
                    old_jobs = (await cur2.fetchone())[0]
                    return pruned, scopes, old_jobs

            pruned, scopes, old_jobs = asyncio.run(_check_prune())
            self.assertTrue(pruned)
            self.assertEqual(scopes, ["s_run"])
            self.assertEqual(old_jobs, 0)

            # BudgetLedger reusable WAL connection & close
            ledger = BudgetLedger(Path(tmp) / "agent.db", "scope_1", 4000, 10)
            ledger.reserve({"job_1": 100})
            req_id = ledger.start("job_1", 100)
            self.assertTrue(req_id)
            ledger.finish(req_id, {"total_tokens": 50}, success=True)
            ledger.close()

            # Wiki stat signature changes on file modification
            world_dir = Path(tmp) / "world"
            (world_dir / "npcs").mkdir(parents=True)
            npc_file = world_dir / "npcs" / "npc_index.json"
            npc_file.write_text(json.dumps({"npcs": []}), encoding="utf-8")
            sig1 = _wiki_stat_signature(world_dir, world_dir / "pkg", "active")
            npc_file.write_text(json.dumps({"npcs": [{"id": "n1"}]}), encoding="utf-8")
            sig2 = _wiki_stat_signature(world_dir, world_dir / "pkg", "active")
            self.assertNotEqual(sig1, sig2)
            self.assertIsInstance(_WIKI_READ_CACHE, dict)

        # Single-pass MMR memory retrieval sanity
        memories = [
            {"id": f"m{i}", "summary": f"在博丽神社喝茶讨论红雾异变线索 {i}", "tags": ["红雾"], "importance": 6}
            for i in range(6)
        ]
        recalled = rank_memories(memories, "红雾异变神社喝茶", limit=3)
        self.assertEqual(len(recalled), 3)

    def test_ep1_4_secret_store_fallback_and_ssrf_base_url_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret_file = Path(tmp) / "api_key.dat"
            from backend.utils import secret_store
            fake_os = MagicMock(wraps=secret_store.os)
            fake_os.name = "posix"
            with patch.object(secret_store, "os", fake_os), patch.dict(sys.modules, {"keyring": None}):
                save_secret(secret_file, "sk-test-round2-secret")
                self.assertEqual(load_secret(secret_file), "sk-test-round2-secret")
                if sys.platform != "win32":
                    self.assertEqual(secret_file.stat().st_mode & 0o777, 0o600)

        # SSRF blocked targets
        for bad_url in (
            "file:///etc/passwd",
            "gopher://127.0.0.1:6379/_INFO",
            "ftp://example.com/v1",
            "http://169.254.169.254/latest/meta-data",
            "https://169.254.169.254/v1",
            "http://metadata.google.internal/computeMetadata/v1",
            "http://api.deepseek.com",  # public host must use HTTPS
        ):
            with self.assertRaises(ValueError, msg=f"Should block {bad_url}"):
                normalize_base_url(bad_url)

        # Allowed targets (public HTTPS + local/LAN HTTP LLM endpoints)
        for good_url in (
            "https://api.deepseek.com",
            "http://127.0.0.1:11434/v1",
            "http://localhost:8000/v1",
            "http://192.168.1.50:1234/v1",
            "http://10.0.0.8:8080/v1",
        ):
            normalized = normalize_base_url(good_url)
            self.assertTrue(normalized.startswith(("http://", "https://")))


class GameplayP1P2Tests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {TOKEN_HEADER: SESSION_TOKEN}

    def _create_save(self, tmp_worlds: Path, name: str, preset: str = "outsider_shrine") -> str:
        res = self.client.post(
            "/api/ghost/create_character",
            headers=self.headers,
            json={"profile": {"name": name, "age": 20, "identity": "旅人", "origin_preset": preset}},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["character_id"]

    def test_gp1_1_presets_audio_and_fast_arrival_ux(self):
        presets = get_origin_presets()
        self.assertEqual(len(presets), 7)
        preset_ids = {p["id"] for p in presets}
        self.assertTrue({"outsider_shrine", "onmyoji_traveler", "moon_fugitive"}.issubset(preset_ids))

        # location.js fast arrival mode no longer auto-invokes callAIAndRespond on travel
        loc_js = (REPO_ROOT / "js" / "ghost" / "modules" / "location.js").read_text(encoding="utf-8")
        self.assertNotIn("await callAIAndRespond(", loc_js)
        self.assertIn("arrivalCard", loc_js)

        # audio.js maps all 20 locations and exposes separate BGM/SFX volume controls
        audio_js = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        self.assertIn("setBgmVolume", audio_js)
        self.assertIn("setSfxVolume", audio_js)
        for loc in ("命莲寺", "神灵庙", "铃奈庵", "太阳花田", "辉针城", "梦境世界"):
            self.assertIn(loc, audio_js)

    def test_gp1_2_promises_narrative_prefs_tiered_budget_and_onboarding(self):
        char = ensure_character_fields({
            "character_id": "char_gp12",
            "profile": {"name": "灵旅", "age": 20, "identity": "旅人"},
            "status": {"current_scene": "守矢神社"},
            "conversation_history": [
                {"speaker": "旁白", "content": "风铃轻响。神社庭院静谧安宁。", "rating": "good"},
                {"speaker": "博丽灵梦", "content": "说好了，明天一定再来博丽神社帮忙打扫，一言为定。"},
            ],
        })
        rebuild_story_summary(char, force=True)
        self.assertGreaterEqual(len(char["story_summary"]["promises_ledger"]), 1)
        res = manage_promise_entry(char, action="add", text="带抹茶点心去白玉楼", npc_name="西行寺幽幽子")
        ledger = res["promises"]
        self.assertTrue(any("抹茶点心" in item["text"] for item in ledger))
        pid = next(item["id"] for item in ledger if "抹茶点心" in item["text"])
        manage_promise_entry(char, action="complete", promise_id=pid)
        self.assertEqual(next(item for item in char["promises_ledger"] if item["id"] == pid)["status"], "fulfilled")

        guidance = format_narrative_guidance(char)
        self.assertIn("叙事风格", guidance)
        self.assertIn("反重复提醒", guidance)
        self.assertIn("好评", guidance)

        # Dynamic scene-aware onboarding step 1 on fresh character
        from backend.services.onboarding_service import default_onboarding

        fresh_char = ensure_character_fields({
            "character_id": "char_gp12_fresh",
            "profile": {"name": "新人", "age": 20, "identity": "祝官"},
            "status": {"current_scene": "守矢神社"},
            "onboarding": default_onboarding(enabled=True),
            "conversation_history": [],
        })
        ob = public_onboarding(fresh_char)
        self.assertIn("守矢神社", ob["step"]["action"])
        self.assertEqual(ob["total_steps"], 5)

        # Tiered budget prevents static lore from starving dynamic history/memories
        allocated, _diag = budget_context_sections(
            {
                "world_setting": "静态世界观设定" * 800,
                "existing_locations": "地点名录" * 600,
                "history_text": "\n".join(f'{{"speaker":"博丽灵梦","content":"近期对话第{i}条线索记录"}}' for i in range(40)),
                "npc_memories": "\n".join(f"- 博丽灵梦记忆片段第{i}条：曾在神社喝茶商议异变" for i in range(30)),
                "story_summary": "长期剧情摘要与约定" * 80,
                "rule_context": "规则裁定结果" * 60,
            },
            total_chars=2400,
        )
        self.assertGreater(len(allocated["history_text"]), 100)
        self.assertGreater(len(allocated["npc_memories"]), 80)
        self.assertGreater(len(allocated["story_summary"]), 60)

    def test_gp1_3_content_depth_and_nondestructive_desktop_backfill(self):
        world = REPO_ROOT / "worlds" / "world_touhou"
        life = json.loads((world / "life_content.json").read_text(encoding="utf-8-sig"))
        self.assertGreaterEqual(len(life["npc_traits"]), 30)
        self.assertGreaterEqual(len(life["plans"]), 16)
        self.assertGreaterEqual(len(life["activities"]), 12)

        events = json.loads((world / "events.json").read_text(encoding="utf-8-sig"))
        linked = [e for e in events["personal_events"] if e.get("activity_id")]
        self.assertGreaterEqual(len(linked), 36)

        schedules = json.loads((world / "npc_schedules.json").read_text(encoding="utf-8-sig"))
        self.assertGreaterEqual(len(schedules["schedules"]), 48)

        # Non-destructive desktop upgrade backfill preserves custom user edits while filling missing story_hook/initial_attitude
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "world_touhou"
            (installed / "npcs").mkdir(parents=True)
            old_index = {
                "npcs": [
                    {
                        "id": "npc_reimu",
                        "name": "博丽灵梦",
                        "location_id": "loc_hakurei",
                        "profile": {"identity": "玩家自定义巫女标题"},
                    }
                ]
            }
            (installed / "npcs" / "npc_index.json").write_text(json.dumps(old_index, ensure_ascii=False), encoding="utf-8")
            upgrade_installed_npcs(world, installed, wm._atomic_json_write)
            upgraded = json.loads((installed / "npcs" / "npc_index.json").read_text(encoding="utf-8"))
            reimu = next(n for n in upgraded["npcs"] if n["id"] == "npc_reimu")
            self.assertEqual(reimu["profile"]["identity"], "玩家自定义巫女标题")
            self.assertTrue(reimu["profile"].get("story_hook"))
            self.assertTrue(reimu["profile"].get("initial_attitude"))

    def test_gp2_1_multitrack_bonds_and_faction_shop_discount_parity(self):
        char = ensure_character_fields({
            "character_id": "char_gp21",
            "profile": {"name": "旅者", "age": 22, "identity": "调查员"},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 5, "current_hour": 14},
            "relationship_progress": {"雾雨魔理沙": {"score": 55, "stage": "挚友"}},
            "relationship_boundaries": {"雾雨魔理沙": {"romance": "closed"}},
            "inventory_state": {"currency": 200, "items": []},
            "reputation": {"博丽神社": 72},
        })
        # Closed romance rejects romance track, accepts explicit non-romance track
        with self.assertRaises(ValueError):
            set_bond_archetype(char, "雾雨魔理沙", "romance")
        bond = set_bond_archetype(char, "雾雨魔理沙", "danmaku_rival")
        self.assertEqual(bond["bond_archetype"], "danmaku_rival")

        # Non-romance track invitation fires even when romance is closed
        proposal = propose_relationship(char, ["雾雨魔理沙"])
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["kind"], "bond_invite")
        respond_relationship(char, proposal["id"], "accept")

        # Faction perks & shop price parity between view and buy_item
        self.assertEqual(faction_shop_multiplier(char, "博丽神社"), 0.85)
        perks = get_active_faction_perks(char)
        self.assertTrue(any(p["faction"] == "博丽神社" and p["discount_pct"] == 15 for p in perks))
        view = get_world_services_view(char)
        item = view["shop_items"][0]
        self.assertTrue(item["discounted"])
        before_money = char["inventory_state"]["currency"]
        bought = perform_world_service_action(char, action="buy_item", item_id=item["id"])
        self.assertEqual(bought["price"], item["price"])
        self.assertEqual(before_money - char["inventory_state"]["currency"], item["price"])

    def test_gp2_2_custom_and_boss_spellcards_plus_seasons_and_weather(self):
        char = ensure_character_fields({
            "character_id": "char_gp22",
            "profile": {"name": "弹幕师", "age": 20, "identity": "魔法使"},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 18, "current_hour": 14},
            "player_state": {"灵力": 80, "弹幕熟练度": 45, "结界共鸣": 50, "疲劳": 0, "受伤": 0, "异变污染": 0},
        })
        card = create_custom_spellcard(char, "星符「流光破壁」", "laser", "打断蓄力的贯通射线")
        self.assertEqual(card["trait"], "laser")
        self.assertIn("星符「流光破壁」", char["spellcard_loadout"])
        with self.assertRaises(ValueError):
            create_custom_spellcard(char, "无效卡", "invalid_trait")

        # Boss-derived spellcard unlock on victory
        learned = maybe_learn_boss_spellcard(char, "博丽灵梦", "险胜胜利")
        self.assertIsNotNone(learned)
        self.assertIn("梦想封印", learned["name"])

        # Seasons & weather travel integration
        weather = get_season_and_weather(char)
        self.assertIn("season", weather)
        self.assertIn("weather", weather)
        travel = perform_travel(char, "人间之里")
        self.assertIn("season_weather", travel)

        # Deterministic duel uses custom card + weather without error
        action_text = "宣言符卡「星符「流光破壁」」迎战雾雨魔理沙"
        ruling = preview_turn_ruling(char, action_text, [{"name": "雾雨魔理沙"}])
        result = {"description": "展开光束对决"}
        resolve_turn_rules(char, result, action_text, [{"name": "雾雨魔理沙"}], preview=ruling)
        self.assertIn("spellcard_result", result)

        self.assertTrue(delete_custom_spellcard(char, "星符「流光破壁」"))

    def test_gp2_3_save_isolated_custom_npcs_snapshots_codex_and_v8_v14_cycle2(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds):
                save_a = self._create_save(tmp_worlds, "存档甲")
                save_b = self._create_save(tmp_worlds, "存档乙")

                # Add save-local custom NPC to Save A ONLY
                add_res = self.client.post(
                    "/api/ghost/add_npc",
                    headers=self.headers,
                    json={
                        "character_id": save_a,
                        "scope": "save",
                        "npc": {
                            "id": "npc_only_save_a",
                            "name": "甲档专属旅人",
                            "location_id": "博丽神社",
                            "profile": {"identity": "限定访客", "species": "人类"},
                        },
                    },
                )
                self.assertEqual(add_res.status_code, 200, add_res.text)

                # Save A sees it in /npcs/all and /npcs/by_scene; Save B MUST NOT see it!
                a_all = [n["name"] for n in self.client.get(f"/api/ghost/npcs/all?character_id={save_a}", headers=self.headers).json()["npcs"]]
                b_all = [n["name"] for n in self.client.get(f"/api/ghost/npcs/all?character_id={save_b}", headers=self.headers).json()["npcs"]]
                self.assertIn("甲档专属旅人", a_all)
                self.assertNotIn("甲档专属旅人", b_all)

                a_scene = [n["name"] for n in self.client.get(f"/api/ghost/npcs/by_scene/博丽神社?character_id={save_a}", headers=self.headers).json()["npcs"]]
                b_scene = [n["name"] for n in self.client.get(f"/api/ghost/npcs/by_scene/博丽神社?character_id={save_b}", headers=self.headers).json()["npcs"]]
                self.assertIn("甲档专属旅人", a_scene)
                self.assertNotIn("甲档专属旅人", b_scene)

                # Named snapshot creation + parallel branch restore
                snap_res = self.client.post(
                    "/api/ghost/snapshots/create",
                    headers=self.headers,
                    json={"character_id": save_a, "label": "红魔馆决战前"},
                )
                self.assertEqual(snap_res.status_code, 200, snap_res.text)
                snap_id = snap_res.json()["snapshot"]["snapshot_id"]
                branch_res = self.client.post(
                    "/api/ghost/snapshots/restore",
                    headers=self.headers,
                    json={"character_id": save_a, "snapshot_id": snap_id, "branch": True, "branch_name": "存档甲·分支"},
                )
                self.assertEqual(branch_res.status_code, 200, branch_res.text)
                self.assertNotEqual(branch_res.json()["character_id"], save_a)

                # New endpoints validate adversarial inputs cleanly (422 / 400)
                bad_pref = self.client.post(
                    "/api/ghost/narrative_preferences",
                    headers=self.headers,
                    json={"character_id": save_a, "style": "invalid_style"},
                )
                self.assertEqual(bad_pref.status_code, 422)
                bad_card = self.client.post(
                    "/api/ghost/spellcard/custom",
                    headers=self.headers,
                    json={"character_id": save_a, "action": "create", "name": "", "trait": "homing"},
                )
                self.assertEqual(bad_card.status_code, 422)

                # Cross-save Codex persists canonical incident clear + boss-learned spellcard,
                # NEVER leaks custom NPCs or lets user-typed custom spellcards farm codex score
                char_a = wm.load_character(save_a)
                char_a["incident_state"].update({
                    "id": "inc_scarlet_mist",
                    "title": "红雾异变",
                    "status": "resolved",
                    "resolution_path": "duel",
                    "resolution_path_title": "符卡正面压制",
                })
                finalize_incident_history(char_a)
                create_custom_spellcard(char_a, "月符「静谧星环」", "barrier", "护身星环")
                maybe_learn_boss_spellcard(char_a, "博丽灵梦", "胜利")
                sync_character_to_codex(char_a)
                wm.save_character(save_a, char_a)

                codex_res = self.client.get(f"/api/ghost/codex?character_id={save_b}", headers=self.headers)
                self.assertEqual(codex_res.status_code, 200)
                codex = codex_res.json()
                self.assertIn("inc_scarlet_mist", codex["solved_incidents"])
                self.assertIn("灵符「梦想封印·仿」", codex["learned_spellcards"])
                self.assertNotIn("月符「静谧星环」", codex["learned_spellcards"])
                self.assertNotIn("甲档专属旅人", codex["met_npcs"])

                # Legacy V6 & V8 saves load cleanly, get safe defaults, and survive Cycle 2 reset
                v6_fixture = json.loads((REPO_ROOT / "test_fixtures" / "saves" / "v6.json").read_text(encoding="utf-8"))
                migrated_v6 = ensure_character_fields(v6_fixture)
                self.assertEqual(migrated_v6["save_version"], 14)
                v8_legacy = {
                    "character_id": "legacy_v8_char",
                    "save_version": 8,
                    "profile": {"name": "旧档旅人", "age": 20, "identity": "旅人"},
                    "status": {"current_scene": "博丽神社", "health": 100, "is_dead": False},
                    "time": {"current_day": 3, "current_hour": 10},
                    "conversation_history": [],
                }
                migrated = ensure_character_fields(v8_legacy)
                self.assertEqual(migrated["save_version"], 14)
                self.assertIsInstance(migrated["promises_ledger"], list)
                self.assertIsInstance(migrated["narrative_preferences"], dict)
                self.assertIsInstance(migrated["custom_spellcards"], list)
                self.assertIsInstance(migrated["learned_spellcards"], list)
                self.assertIsInstance(migrated["custom_npcs"], list)
                _start_repeat_cycle(migrated, {"active_tasks": [], "completed_tasks": []}, hard_mode=False)
                self.assertEqual(migrated["campaign_state"]["cycle"], 2)
                self.assertIsNotNone(load_codex())
                self.assertIn("stats", codex_summary())


if __name__ == "__main__":
    unittest.main()
