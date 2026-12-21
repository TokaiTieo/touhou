"""End-to-end & TestClient regression tests for all 13 Round 2 adversarial audit defects."""

import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import app
from backend.routes import ghost as ghost_route
from backend.routes.ghost_helpers import select_compact_helper_context
from backend.security import SESSION_TOKEN
from backend.services.ai_provider_service import normalize_base_url
from backend.services.ai_service import AIService
from backend.services.character_fields_service import energy_from_fatigue, ensure_character_fields
from backend.services.codex_service import load_codex, sync_character_to_codex
from backend.services.game_rules import ENEMY_INTENT_ARCHETYPES, _energy, preview_turn_ruling
from backend.services.npc_agent_runtime import BudgetLedger
from backend.services.onboarding_service import default_onboarding
from backend.services.progression_service import (
    SPELLCARD_TRAITS,
    create_custom_spellcard,
    delete_custom_spellcard,
    maybe_learn_boss_spellcard,
)
from backend.services.story_summary_service import rebuild_story_summary
from backend.services.turn_history_service import append_turn_history
from backend.services.turn_models import TurnContext, TurnInput
from backend.world_manager import _energy_from_fatigue
import backend.world_manager as wm


REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeAsyncStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._chunks:
            raise StopAsyncIteration
        await asyncio.sleep(0)
        return self._chunks.pop(0)

    async def close(self):
        self.closed = True


class _FakeAsyncCompletions:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return await self._handler(kwargs)


class _FakeAsyncClient:
    def __init__(self, handler):
        self.chat = SimpleNamespace(completions=_FakeAsyncCompletions(handler))
        self.closed = False

    async def close(self):
        self.closed = True


class Round2AuditP0FixesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {"X-Touhou-Token": SESSION_TOKEN}

    def test_defect_01_acall_native_str_prompt_retry_streaming_usage_and_concurrency(self):
        """#1: acall_native unpacks compress_prompt, retries rate_limit, keeps stream usage, isolates async tasks."""
        svc = AIService()
        orig_has_key = svc._has_key
        orig_make_async = svc._make_async_client
        orig_models = list(svc._available_models)
        orig_model = svc._model
        try:
            svc._has_key = True
            svc._available_models = ["deepseek-v4-flash"]
            svc._model = "deepseek-v4-flash"

            # 1a) Non-streaming with huge prompt + transient 429 retry on attempt 1 -> succeeds on attempt 2
            nonstream_calls = []

            async def nonstream_handler(kwargs):
                nonstream_calls.append(kwargs)
                self.assertIsInstance(kwargs["messages"][0]["content"], str)
                if len(nonstream_calls) == 1:
                    raise RuntimeError("HTTP 429 rate limit exceeded")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="retry-ok"), finish_reason="stop")],
                    usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30, total_tokens=150),
                )

            fake_client_1 = _FakeAsyncClient(nonstream_handler)
            svc._make_async_client = lambda: fake_client_1

            huge_prompt = "测试设定\n" * 12000

            async def run_nonstream():
                text = await svc.acall_native(huge_prompt, 0.5)
                return text, svc.last_usage, svc.last_runtime

            out, usage_1, runtime_1 = asyncio.run(run_nonstream())
            self.assertEqual(out, "retry-ok")
            self.assertEqual(len(nonstream_calls), 2)
            self.assertTrue(fake_client_1.closed)
            self.assertEqual(
                usage_1,
                {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                    "cached_tokens": 0,
                    "cache_hit_ratio": 0.0,
                },
            )
            self.assertEqual(runtime_1.get("attempts"), 2)
            self.assertTrue(runtime_1.get("compressed"))

            # 1b) Streaming passes stream_options={"include_usage": True} and captures chunk.usage
            stream_calls = []

            async def stream_handler(kwargs):
                stream_calls.append(kwargs)
                self.assertIsInstance(kwargs["messages"][0]["content"], str)
                self.assertEqual(kwargs.get("stream_options"), {"include_usage": True})
                return _FakeAsyncStream([
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="幻想"))], usage=None),
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="乡"))], usage=None),
                    SimpleNamespace(
                        choices=[],
                        usage=SimpleNamespace(prompt_tokens=40, completion_tokens=15, total_tokens=55),
                    ),
                ])

            fake_client_2 = _FakeAsyncClient(stream_handler)
            svc._make_async_client = lambda: fake_client_2
            chunks = []

            async def run_stream():
                text = await svc.acall_native("短提示词", 0.5, on_chunk=chunks.append)
                return text, svc.last_usage

            streamed, usage_2 = asyncio.run(run_stream())
            self.assertEqual(streamed, "幻想乡")
            self.assertEqual(chunks, ["幻想", "乡"])
            self.assertEqual(
                usage_2,
                {
                    "prompt_tokens": 40,
                    "completion_tokens": 15,
                    "total_tokens": 55,
                    "cached_tokens": 0,
                    "cache_hit_ratio": 0.0,
                },
            )

            # 1c) Concurrent asyncio tasks do not clobber each other's ContextVar usage/runtime
            async def concurrent_check():
                async def run_task(tag, prompt_tokens, delay):
                    async def h(kwargs):
                        await asyncio.sleep(delay)
                        return SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content=f"ok-{tag}"), finish_reason="stop")],
                            usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=5, total_tokens=prompt_tokens + 5),
                        )

                    with patch.object(svc, "_make_async_client", return_value=_FakeAsyncClient(h)):
                        text = await svc.acall_native(f"prompt-{tag}", 0.5)
                    # Yield back to event loop so the other task finishes while we inspect our ContextVar
                    await asyncio.sleep(0.02)
                    return text, svc.last_usage

                return await asyncio.gather(run_task("A", 111, 0.01), run_task("B", 222, 0.02))

            (txt_a, usage_a), (txt_b, usage_b) = asyncio.run(concurrent_check())
            self.assertEqual(txt_a, "ok-A")
            self.assertEqual(txt_b, "ok-B")
            self.assertEqual(usage_a["prompt_tokens"], 111)
            self.assertEqual(usage_b["prompt_tokens"], 222)
        finally:
            svc._has_key = orig_has_key
            svc._make_async_client = orig_make_async
            svc._available_models = orig_models
            svc._model = orig_model

    def test_defect_02_all_five_new_post_endpoints_exact_ui_payloads(self):
        """#2: All 5 new POST routes accept exact js/api.js + js/vue/*.js payloads with zero 422/500."""
        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp) / "characters"
            chars_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "get_characters_dir", return_value=chars_dir):
                char_id = "audit_five_routes"
                char = ensure_character_fields({
                    "character_id": char_id,
                    "profile": {"name": "灵梦访客", "age": 20, "identity": "旅人"},
                    "status": {"current_scene": "博丽神社", "health": 100, "is_dead": False},
                    "relationships_map": {"博丽灵梦": "友好"},
                    "relationship_progress": {"博丽灵梦": {"score": 60}},
                })
                wm.save_character(char_id, char)

                # 1. POST /api/ghost/promises (exact game-dialogs.js payloads: add, complete, dismiss)
                r_add = self.client.post(
                    "/api/ghost/promises",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-prom-add",
                        "action": "add",
                        "promise_id": "",
                        "text": "明晚带团子去博丽神社赏月",
                        "npc_name": "博丽灵梦",
                    },
                )
                self.assertEqual(r_add.status_code, 200, r_add.text)
                entry_id = r_add.json()["entry"]["id"]
                self.assertEqual(r_add.json()["entry"]["status"], "active")
                self.assertEqual(r_add.json()["entry"]["npc_name"], "博丽灵梦")

                r_comp = self.client.post(
                    "/api/ghost/promises",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-prom-comp",
                        "action": "complete",
                        "promise_id": entry_id,
                        "text": "",
                        "npc_name": "",
                    },
                )
                self.assertEqual(r_comp.status_code, 200, r_comp.text)
                self.assertEqual(r_comp.json()["entry"]["status"], "fulfilled")

                r_dism = self.client.post(
                    "/api/ghost/promises",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-prom-dism",
                        "action": "dismiss",
                        "promise_id": entry_id,
                        "text": "",
                        "npc_name": "",
                    },
                )
                self.assertEqual(r_dism.status_code, 200, r_dism.text)
                self.assertEqual(r_dism.json()["promises_ledger"], [])

                # 2. POST /api/ghost/narrative_preferences (exact settings-dialog.js payload + partial update)
                r_pref = self.client.post(
                    "/api/ghost/narrative_preferences",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-pref-1",
                        "style": "epic",
                        "length": "detailed",
                        "npc_initiative": "proactive",
                    },
                )
                self.assertEqual(r_pref.status_code, 200, r_pref.text)
                self.assertEqual(
                    r_pref.json()["narrative_preferences"],
                    {"style": "epic", "length": "detailed", "npc_initiative": "proactive"},
                )
                # Partial update must NOT clobber omitted fields with None
                r_pref_partial = self.client.post(
                    "/api/ghost/narrative_preferences",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-pref-2",
                        "style": "slice_of_life",
                    },
                )
                self.assertEqual(r_pref_partial.status_code, 200, r_pref_partial.text)
                self.assertEqual(
                    r_pref_partial.json()["narrative_preferences"],
                    {"style": "slice_of_life", "length": "detailed", "npc_initiative": "proactive"},
                )

                # 3. POST /api/ghost/spellcard/custom (create w/ equip_now=True, create w/ equip_now=False, delete, maxlength)
                r_sc1 = self.client.post(
                    "/api/ghost/spellcard/custom",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-sc-1",
                        "action": "create",
                        "name": "星符「流光幻阵」",
                        "trait": "homing",
                        "description": "精准追尾结界防反",
                        "equip_now": True,
                    },
                )
                self.assertEqual(r_sc1.status_code, 200, r_sc1.text)
                self.assertIn("星符「流光幻阵」", r_sc1.json()["spellcard_loadout"])

                r_sc2 = self.client.post(
                    "/api/ghost/spellcard/custom",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-sc-2",
                        "action": "create",
                        "name": "风符「备用疾影」",
                        "trait": "laser",
                        "description": "不立即装备的备用卡",
                        "equip_now": False,
                    },
                )
                self.assertEqual(r_sc2.status_code, 200, r_sc2.text)
                self.assertNotIn("风符「备用疾影」", r_sc2.json()["spellcard_loadout"])

                r_sc_over = self.client.post(
                    "/api/ghost/spellcard/custom",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-sc-over",
                        "action": "create",
                        "name": "超" * 41,
                        "trait": "homing",
                    },
                )
                self.assertEqual(r_sc_over.status_code, 422)

                r_sc_del = self.client.post(
                    "/api/ghost/spellcard/custom",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-sc-del",
                        "action": "delete",
                        "name": "星符「流光幻阵」",
                    },
                )
                self.assertEqual(r_sc_del.status_code, 200, r_sc_del.text)
                self.assertNotIn("星符「流光幻阵」", r_sc_del.json()["spellcard_loadout"])

                # 4. POST /api/ghost/bond_track (exact setBondTrack payload)
                r_bond = self.client.post(
                    "/api/ghost/bond_track",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "npc_name": "博丽灵梦",
                        "archetype": "confidant",
                        "operation_id": "op-bond-1",
                    },
                )
                self.assertEqual(r_bond.status_code, 200, r_bond.text)
                self.assertEqual(r_bond.json()["bond"]["bond_archetype"], "confidant")

                # 5. POST /api/ghost/custom_npcs (upsert, import, delete with operation_id)
                r_npc_up = self.client.post(
                    "/api/ghost/custom_npcs",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-cnpc-1",
                        "action": "upsert",
                        "npc": {"id": "custom_fox", "name": "狐面茶商", "location_id": "human_village"},
                    },
                )
                self.assertEqual(r_npc_up.status_code, 200, r_npc_up.text)

                r_npc_imp = self.client.post(
                    "/api/ghost/custom_npcs",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-cnpc-2",
                        "action": "import",
                        "npcs": [{"id": "custom_owl", "name": "夜枭书童", "location_id": "magic_forest"}],
                    },
                )
                self.assertEqual(r_npc_imp.status_code, 200, r_npc_imp.text)
                self.assertEqual(r_npc_imp.json()["imported"], 1)
                self.assertEqual(len(r_npc_imp.json()["custom_npcs"]), 2)

                r_npc_del = self.client.post(
                    "/api/ghost/custom_npcs",
                    headers=self.headers,
                    json={
                        "character_id": char_id,
                        "operation_id": "op-cnpc-3",
                        "action": "delete",
                        "npc_id": "custom_fox",
                    },
                )
                self.assertEqual(r_npc_del.status_code, 200, r_npc_del.text)
                self.assertEqual(len(r_npc_del.json()["custom_npcs"]), 1)

    def test_defect_03_ipv4_mapped_ipv6_ssrf_blocked_while_local_lan_allowed(self):
        """#3: IPv4-mapped IPv6 IMDS & plaintext public IPv4 are rejected; local/LAN LLMs still work."""
        for bad in (
            "http://[::ffff:169.254.169.254]/latest/meta-data",
            "https://[::ffff:169.254.169.254]/latest/meta-data",
            "http://[::ffff:a9fe:a9fe]/latest/meta-data",
            "http://[::ffff:8.8.8.8]/v1",
            "http://[::ffff:0.0.0.0]/v1",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_base_url(bad)

        for good in (
            "http://127.0.0.1:11434/v1",
            "http://localhost:11434/v1",
            "http://192.168.1.10:8000/v1",
            "http://[::1]:11434/v1",
            "http://[::ffff:192.168.1.10]:8000/v1",
            "https://api.openai.com/v1",
        ):
            with self.subTest(good=good):
                self.assertEqual(normalize_base_url(good), good)

    def test_defect_04_budget_ledger_no_leaked_handles_or_cross_thread_close_errors(self):
        """#4: BudgetLedger closes connections cleanly per operation and allows cross-thread close + file removal."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "turn_checkpoints.sqlite3"
            ledgers = []
            errors = []

            def worker(idx):
                try:
                    ledger = BudgetLedger(db_path, f"scope_{idx}", 5000, 10)
                    ledger.reserve({f"job_{idx}": 100})
                    ledgers.append(ledger)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            # Calling close() from main thread on worker-created ledgers never fails
            for ledger in ledgers:
                ledger.close()
            # File can be immediately unlinked/quarantined with zero leaked locks
            db_path.unlink()
            self.assertFalse(db_path.exists())

            # R1: Simulate LangGraph checkpointer recreating a non-empty SQLite DB at the same path
            # (reusing the freed inode) without agent_jobs; BudgetLedger must recreate its schema cleanly.
            import contextlib
            import sqlite3
            with contextlib.closing(sqlite3.connect(db_path)) as recreated:
                recreated.execute("CREATE TABLE checkpoints (thread_id TEXT PRIMARY KEY)")
                recreated.execute("INSERT INTO checkpoints VALUES ('t1')")
                recreated.commit()
            self.assertGreater(db_path.stat().st_size, 0)

            rebuilt = BudgetLedger(db_path, "after_recreate", 5000, 10)
            rebuilt.reserve({"job_recreate": 120})
            rebuilt.close()


class Round2AuditP1P2FixesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {"X-Touhou-Token": SESSION_TOKEN}

    def test_defect_05_spellcard_traits_match_enemy_intents_and_trigger_bonus(self):
        """#5: Every SPELLCARD_TRAITS counters_intent maps to real ENEMY_INTENT_ARCHETYPES and grants +4."""
        real_intent_ids = {item["id"] for item in ENEMY_INTENT_ARCHETYPES}
        for trait_id, meta in SPELLCARD_TRAITS.items():
            self.assertIn(meta["counters_intent"], real_intent_ids, f"{trait_id} counters unknown intent")

        for trait_id, meta in SPELLCARD_TRAITS.items():
            target_intent = next(item for item in ENEMY_INTENT_ARCHETYPES if item["id"] == meta["counters_intent"])
            other_intent = next(item for item in ENEMY_INTENT_ARCHETYPES if item["id"] != meta["counters_intent"])

            char_hit = ensure_character_fields({
                "character_id": f"duel_hit_{trait_id}",
                "status": {"current_scene": "博丽神社"},
                "player_state": {"灵力": 60, "体力": 80, "疲劳": 10, "弹幕熟练度": 30},
            })
            create_custom_spellcard(char_hit, f"测试符「{trait_id}」", trait_id, "测试")
            char_hit["active_duel"] = {
                "status": "active",
                "opponent": "博丽灵梦",
                "phase": 2,
                "max_phases": 3,
                "enemy_intent": dict(target_intent),
                "observed_pattern": False,
            }
            ruling_hit = preview_turn_ruling(
                char_hit, f"展开终符 测试符「{trait_id}」", [{"name": "博丽灵梦"}], "博丽灵梦"
            )
            self.assertEqual(ruling_hit.get("trait_counter_bonus"), 4.0)

            char_miss = ensure_character_fields({
                "character_id": f"duel_miss_{trait_id}",
                "status": {"current_scene": "博丽神社"},
                "player_state": {"灵力": 60, "体力": 80, "疲劳": 10, "弹幕熟练度": 30},
            })
            create_custom_spellcard(char_miss, f"测试符「{trait_id}」", trait_id, "测试")
            char_miss["active_duel"] = {
                "status": "active",
                "opponent": "博丽灵梦",
                "phase": 2,
                "max_phases": 3,
                "enemy_intent": dict(other_intent),
                "observed_pattern": False,
            }
            ruling_miss = preview_turn_ruling(
                char_miss, f"展开终符 测试符「{trait_id}」", [{"name": "博丽灵梦"}], "博丽灵梦"
            )
            self.assertEqual(ruling_miss.get("trait_counter_bonus"), 0.0)

    def test_defect_06_five_step_onboarding_completes_all_steps_end_to_end(self):
        """#6: All 5 onboarding steps advance cleanly via real endpoints without getting stuck at Step 3."""
        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp) / "characters"
            chars_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "get_characters_dir", return_value=chars_dir):
                char_id = "audit_onboarding"
                char = ensure_character_fields({
                    "character_id": char_id,
                    "status": {"current_scene": "博丽神社"},
                    "onboarding": default_onboarding(enabled=True),
                    "inventory_state": {"currency": 80, "capacity": 30, "items": [], "equipped": []},
                    "aya_news": [{"id": "news_1", "title": "号外", "read": False}],
                })
                wm.save_character(char_id, char)

                # Step 1 & 2 via /onboarding
                for action, expected_next in (("turn", "first_dialogue"), ("dialogue", "check_news_or_incident")):
                    r = self.client.post(
                        "/api/ghost/onboarding",
                        headers=self.headers,
                        json={"character_id": char_id, "action": action},
                    )
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertEqual(r.json()["onboarding"]["step"]["id"], expected_next)

                # Step 3 via real /aya_news/read (auto-advances check_news_or_incident)
                r_news = self.client.post(
                    "/api/ghost/aya_news/read",
                    headers=self.headers,
                    json={"character_id": char_id, "operation_id": "op-ob-news"},
                )
                self.assertEqual(r_news.status_code, 200, r_news.text)
                self.assertEqual(r_news.json()["onboarding"]["step"]["id"], "try_world_service")

                # Step 4 via real /world_service_action (auto-advances try_world_service)
                r_svc = self.client.post(
                    "/api/ghost/world_service_action",
                    headers=self.headers,
                    json={"character_id": char_id, "action": "shrine_donate", "amount": 10, "operation_id": "op-ob-svc"},
                )
                self.assertEqual(r_svc.status_code, 200, r_svc.text)
                self.assertEqual(r_svc.json()["onboarding"]["step"]["id"], "open_journal")

                # Step 5 via /onboarding journal -> finishes onboarding
                r_fin = self.client.post(
                    "/api/ghost/onboarding",
                    headers=self.headers,
                    json={"character_id": char_id, "action": "journal"},
                )
                self.assertEqual(r_fin.status_code, 200, r_fin.text)
                self.assertFalse(r_fin.json()["onboarding"]["enabled"])
                self.assertEqual(len(r_fin.json()["onboarding"]["completed_steps"]), 5)

        game_screen_src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("step.id === 'check_news_or_incident'", game_screen_src)
        self.assertIn("step.id === 'try_world_service'", game_screen_src)

    def test_defect_07_recover_from_defeat_returns_summary_and_schema_complete_history(self):
        """#7: /recover_defeat returns both narration & summary and writes message_id + role to history."""
        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp) / "characters"
            chars_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "get_characters_dir", return_value=chars_dir):
                char_id = "audit_rescue"
                char = ensure_character_fields({
                    "character_id": char_id,
                    "status": {"current_scene": "红魔馆", "health": 0, "is_dead": True},
                    "player_state": {"体力": 0, "灵力": 5, "重伤": 90, "疲劳": 95},
                    "inventory_state": {"currency": 100, "capacity": 30, "items": [], "equipped": []},
                })
                wm.save_character(char_id, char)

                res = self.client.post(
                    "/api/ghost/recover_defeat",
                    headers=self.headers,
                    json={"character_id": char_id, "destination": "永远亭", "operation_id": "op-rescue-1"},
                )
                self.assertEqual(res.status_code, 200, res.text)
                recovery = res.json()["recovery"]
                self.assertTrue(recovery.get("narration"))
                self.assertEqual(recovery.get("summary"), recovery.get("narration"))

                reloaded = wm.load_character(char_id)
                last_msg = reloaded["conversation_history"][-1]
                self.assertTrue(last_msg.get("message_id"))
                self.assertEqual(last_msg.get("role"), "assistant")

    def test_defect_08_codex_syncs_incident_history_and_blocks_custom_spellcard_farming(self):
        """#8: sync_character_to_codex reads incident_history and custom cards cannot farm learned_spellcards."""
        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp)
            char = ensure_character_fields({
                "character_id": "codex_tester",
                "incident_history": [
                    {"id": "inc_perfect_cherry", "title": "春雪异变", "path_title": "和平调解", "cycle": 1}
                ],
                "campaign_state": {
                    "cycle": 1,
                    "epilogues": [{"cycle": 1, "total_days": 10, "resolved_count": 1, "summary": "终章摘要"}],
                },
            })
            # Spam create & delete 5 custom spellcards
            for i in range(5):
                cname = f"刷分符「垃圾卡{i}」"
                create_custom_spellcard(char, cname, "homing", "测试刷分")
                delete_custom_spellcard(char, cname)
            maybe_learn_boss_spellcard(char, "雾雨魔理沙", "胜利")

            sync_character_to_codex(char, data_dir=codex_dir)
            codex = load_codex(data_dir=codex_dir)
            self.assertIn("inc_perfect_cherry", codex["solved_incidents"])
            self.assertIn("和平调解", codex["solved_incidents"]["inc_perfect_cherry"]["routes"])
            self.assertEqual(list(codex["learned_spellcards"].keys()), ["恋符「迷你极限火花」"])

    def test_defect_09_persisted_turn_cards_preserve_npc_name_scene_and_learned_spellcard(self):
        """#9: append_turn_history preserves dynamic_event.npc_name + scene and spellcard.learned_spellcard."""
        char = ensure_character_fields({"character_id": "cards_test", "status": {"current_scene": "雾之湖"}})
        turn = TurnInput(
            kind="environment",
            character_id="cards_test",
            scene="雾之湖",
            player_name="旅人",
            action_text="迎战对手并观察湖畔见闻",
            record_history=True,
        )
        ctx = TurnContext(turn=turn, character=char, tasks={})
        result = {
            "description": "弹幕散去，湖面泛起涟漪。",
            "spellcard_result": {
                "opponent": "博丽灵梦",
                "spellcard_name": "灵符「梦想封印」",
                "outcome": "胜利",
                "learned_spellcard": {"name": "灵符「梦想封印·仿」", "trait": "homing"},
            },
            "dynamic_event": {
                "id": "ev_lake_ice",
                "title": "湖畔寒霜",
                "description": "琪露诺在湖边堆起冰晶阵。",
                "npc_name": "琪露诺",
                "scene": "雾之湖",
                "kind": "personal",
            },
        }
        append_turn_history(ctx, result)
        cards = char["conversation_history"][-1]["cards"]
        self.assertEqual(cards["event"]["npc"], "琪露诺")
        self.assertEqual(cards["event"]["npc_name"], "琪露诺")
        self.assertEqual(cards["event"]["scene"], "雾之湖")
        self.assertEqual(cards["spellcard"]["learned_spellcard"]["name"], "灵符「梦想封印·仿」")

    def test_defect_10_auto_extracted_promises_include_status_npc_name_and_sync_top_level(self):
        """#10: Auto-extracted promises include status='active' & npc_name and sync character['promises_ledger']."""
        char = ensure_character_fields({
            "character_id": "auto_promise_test",
            "conversation_history": [
                {
                    "message_id": "msg_p1",
                    "role": "assistant",
                    "speaker": "博丽灵梦",
                    "content": "我答应你，今晚异变平息后一起在神社喝茶。",
                    "scene": "博丽神社",
                }
            ],
        })
        rebuild_story_summary(char, {})
        self.assertTrue(char.get("promises_ledger"))
        self.assertIs(char["promises_ledger"], char["story_summary"]["promises_ledger"])
        entry = char["promises_ledger"][0]
        self.assertEqual(entry["status"], "active")
        self.assertEqual(entry["npc_name"], "博丽灵梦")

    def test_defect_11_system_helper_context_reads_nested_npc_profile(self):
        """#11: select_compact_helper_context reads profile.{species,ability,faction} across real npc_index.json."""
        npc_doc = json.loads((REPO_ROOT / "worlds" / "world_touhou" / "npcs" / "npc_index.json").read_text(encoding="utf-8"))
        npcs = npc_doc["npcs"]
        _, compact_npcs = select_compact_helper_context(
            query="红魔馆 吸血鬼 操纵命运",
            current_scene="红魔馆",
            locations_data={},
            npcs_data=npcs,
            active_tasks=[],
            current_relationships="",
        )
        self.assertTrue(compact_npcs)
        remilia = next((c for c in compact_npcs if "蕾米莉亚" in c["name"]), None)
        self.assertIsNotNone(remilia, f"Remilia missing from compact NPCs: {[c['name'] for c in compact_npcs]}")
        self.assertTrue(remilia["species"])
        self.assertTrue(remilia["ability"])
        self.assertTrue(remilia["faction"])

    def test_defect_12_energy_from_fatigue_single_canonical_ladder(self):
        """#12: Canonical 90/70/45/20 ladder including '灵力枯竭' matches across all 4 modules."""
        expected = [
            (0, "精力充沛"),
            (19, "精力充沛"),
            (20, "略有疲惫"),
            (44, "略有疲惫"),
            (45, "感到疲倦"),
            (69, "感到疲倦"),
            (70, "疲惫不堪"),
            (89, "疲惫不堪"),
            (90, "灵力枯竭"),
            (100, "灵力枯竭"),
        ]
        for fatigue, label in expected:
            self.assertEqual(energy_from_fatigue(fatigue), label, f"character_fields_service({fatigue})")
            self.assertEqual(_energy_from_fatigue(fatigue), label, f"world_manager({fatigue})")
            self.assertEqual(_energy(fatigue), label, f"game_rules({fatigue})")
            self.assertEqual(ghost_route.energy_from_fatigue(fatigue), label, f"ghost({fatigue})")

    def test_defect_13_session_passes_character_id_to_get_all_npcs_for_avatar_map(self):
        """#13: session.js passes characterId to apiGetAllNPCs and /npcs/all scopes custom NPCs per save."""
        session_src = (REPO_ROOT / "js" / "ghost" / "core" / "session.js").read_text(encoding="utf-8")
        self.assertIn("apiGetAllNPCs(effectiveId)", session_src)
        dialogs_src = (REPO_ROOT / "js" / "vue" / "game-dialogs.js").read_text(encoding="utf-8")
        self.assertIn("refreshNpcAvatarMap", dialogs_src)

        with tempfile.TemporaryDirectory() as tmp:
            chars_dir = Path(tmp) / "characters"
            chars_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "get_characters_dir", return_value=chars_dir):
                save_a, save_b = "avatar_save_a", "avatar_save_b"
                wm.save_character(save_a, ensure_character_fields({"character_id": save_a, "status": {"current_scene": "博丽神社"}}))
                wm.save_character(save_b, ensure_character_fields({"character_id": save_b, "status": {"current_scene": "博丽神社"}}))

                res_add = self.client.post(
                    "/api/ghost/custom_npcs",
                    headers=self.headers,
                    json={
                        "character_id": save_a,
                        "operation_id": "op-av-1",
                        "action": "upsert",
                        "npc": {"id": "custom_crane", "name": "折纸鹤仙", "location_id": "hakurei_shrine"},
                    },
                )
                self.assertEqual(res_add.status_code, 200, res_add.text)

                npcs_a = self.client.get(f"/api/ghost/npcs/all?character_id={save_a}", headers=self.headers).json()["npcs"]
                npcs_b = self.client.get(f"/api/ghost/npcs/all?character_id={save_b}", headers=self.headers).json()["npcs"]
                self.assertTrue(any(n.get("id") == "custom_crane" for n in npcs_a))
                self.assertFalse(any(n.get("id") == "custom_crane" for n in npcs_b))


if __name__ == "__main__":
    unittest.main()
