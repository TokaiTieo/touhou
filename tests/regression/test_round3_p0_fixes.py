"""Regression and boundary tests for Round 3 P0 fixes (E-P0-1..3 & G-P0-1..2)."""

import asyncio
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from openai import AsyncOpenAI

from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services import agent_scheduler, ai_service as ai_module, turn_workflow
from backend.services.agent_contracts import (
    AgentLimits,
    HostNarration,
    compact_host_schema,
    default_agent_state,
)
from backend.services.ai_service import (
    AIService,
    _build_messages,
    _outer_timeout_seconds,
    _per_attempt_timeout,
    call_ai_async,
    reset_stream_context,
    set_stream_context,
)
from backend.services.incident_service import (
    ensure_incident_state,
    load_incident_definitions,
)
from backend.services.npc_agent_runtime import NPCRuntime, estimate_prompt_tokens
from backend.services.turn_models import TurnContext, TurnInput
from backend.services.turn_prompt_service import render_prompt_parts
from backend.services.world_economy_service import (
    ensure_aya_news_edition,
    perform_travel,
    recover_from_defeat,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed_character(characters_dir: Path, character_id: str, overrides: dict | None = None, tasks: dict | None = None):
    char = {
        "character_id": character_id,
        "profile": {
            "name": "测试旅人",
            "identity": "异界旅人",
            "appearance": "黑色斗篷",
            "personality": "冷静好奇",
            "background": "穿越大结界的旅人",
        },
        "status": {"current_scene": "博丽神社", "is_dead": False, "health": 100},
        "time": {
            "current_day": 1,
            "current_hour": 5.5,
            "energy_state": "精力充沛",
            "chapter_time_remaining": 72,
            "anomaly_state": "active",
        },
        "player_state": {"灵力": 80, "体力": 90, "疲劳": 10, "受伤": 0, "异变污染": 0, "结界共鸣": 20},
        "inventory_state": {"items": [], "currency": 120, "equipped": []},
        "relationships_map": {},
        "conversation_history": [],
        "unlocked_locations": {"博丽神社": {"status": "entered"}},
    }
    if overrides:
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(char.get(key), dict):
                char[key].update(value)
            else:
                char[key] = value
    ensure_incident_state(char)
    (characters_dir / f"{character_id}.json").write_text(
        json.dumps(char, ensure_ascii=False),
        encoding="utf-8",
    )
    tasks_payload = tasks or {
        "active_tasks": [
            {
                "id": "main_touhou_rift_01",
                "name": "调查结界裂隙",
                "description": "调查博丽神社周边异常的结界波纹",
                "priority": 10,
            }
        ],
        "completed_tasks": [],
    }
    (characters_dir / f"{character_id}_tasks.json").write_text(
        json.dumps(tasks_payload, ensure_ascii=False),
        encoding="utf-8",
    )
    return char, tasks_payload


class Round3EP01RouteContractTests(unittest.TestCase):
    """E-P0-1: All 4 interactive command routes return bounded 'character' state + frontend sync."""

    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()
        cls.headers = {TOKEN_HEADER: SESSION_TOKEN}

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def test_ep01_travel_world_service_recover_and_incident_commands_return_character(self):
        with tempfile.TemporaryDirectory() as root:
            characters_dir = Path(root)
            _seed_character(characters_dir, "r3-ep01")
            with patch("backend.world_manager.get_characters_dir", return_value=characters_dir):
                # 1. POST /api/ghost/travel
                travel_resp = self.client.post(
                    "/api/ghost/travel",
                    headers=self.headers,
                    json={
                        "character_id": "r3-ep01",
                        "target_scene": "人间之里",
                        "operation_id": "op-travel-1",
                    },
                )
                self.assertEqual(travel_resp.status_code, 200, travel_resp.text)
                travel_data = travel_resp.json()
                self.assertIn("character", travel_data)
                self.assertEqual(travel_data["character"]["status"]["current_scene"], "人间之里")
                self.assertIn("time", travel_data["character"])
                self.assertIn("player_state", travel_data["character"])
                self.assertNotIn("conversation_history", travel_data["character"])

                # 2. POST /api/ghost/world_service_action
                svc_resp = self.client.post(
                    "/api/ghost/world_service_action",
                    headers=self.headers,
                    json={
                        "character_id": "r3-ep01",
                        "action": "buy_item",
                        "item_id": "village_bento",
                        "operation_id": "op-svc-1",
                    },
                )
                self.assertEqual(svc_resp.status_code, 200, svc_resp.text)
                svc_data = svc_resp.json()
                self.assertIn("character", svc_data)
                self.assertIn("time", svc_data["character"])
                self.assertIn("inventory_state", svc_data["character"])
                self.assertLess(svc_data["character"]["inventory_state"]["currency"], 120)

                # 3. POST /api/ghost/recover_defeat
                saved = json.loads((characters_dir / "r3-ep01.json").read_text(encoding="utf-8"))
                saved["status"]["is_dead"] = True
                saved["player_state"]["受伤"] = 80
                (characters_dir / "r3-ep01.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

                rec_resp = self.client.post(
                    "/api/ghost/recover_defeat",
                    headers=self.headers,
                    json={
                        "character_id": "r3-ep01",
                        "destination": "博丽神社",
                        "operation_id": "op-recover-1",
                    },
                )
                self.assertEqual(rec_resp.status_code, 200, rec_resp.text)
                rec_data = rec_resp.json()
                self.assertIn("character", rec_data)
                self.assertFalse(rec_data["character"]["status"]["is_dead"])
                self.assertEqual(rec_data["character"]["status"]["current_scene"], "博丽神社")
                self.assertIn("time", rec_data["character"])

                # 4. POST /api/ghost/incident_command (all 4 branches: banquet, start_next, enter_peace_mode, start_ng_plus)
                saved = json.loads((characters_dir / "r3-ep01.json").read_text(encoding="utf-8"))
                saved["incident_state"]["status"] = "resolved"
                saved["incident_state"]["banquet"] = {"available": True, "held": False}
                (characters_dir / "r3-ep01.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

                banquet_resp = self.client.post(
                    "/api/ghost/incident_command",
                    headers=self.headers,
                    json={"character_id": "r3-ep01", "action": "banquet", "operation_id": "op-inc-banquet"},
                )
                self.assertEqual(banquet_resp.status_code, 200, banquet_resp.text)
                self.assertIn("character", banquet_resp.json())
                self.assertTrue(banquet_resp.json()["character"]["incident_state"]["banquet"]["held"])

                defs = load_incident_definitions()
                next_resp = self.client.post(
                    "/api/ghost/incident_command",
                    headers=self.headers,
                    json={"character_id": "r3-ep01", "action": "start_next", "operation_id": "op-inc-next"},
                )
                self.assertEqual(next_resp.status_code, 200, next_resp.text)
                self.assertIn("character", next_resp.json())
                self.assertEqual(next_resp.json()["character"]["incident_state"]["id"], defs[1]["id"])

                # Mark final chapter resolved to test enter_peace_mode and start_ng_plus
                final_def = defs[-1]
                saved = json.loads((characters_dir / "r3-ep01.json").read_text(encoding="utf-8"))
                saved["incident_state"]["id"] = final_def["id"]
                saved["incident_state"]["status"] = "resolved"
                saved["incident_state"]["final_chapter"] = True
                (characters_dir / "r3-ep01.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

                peace_resp = self.client.post(
                    "/api/ghost/incident_command",
                    headers=self.headers,
                    json={"character_id": "r3-ep01", "action": "enter_peace_mode", "operation_id": "op-inc-peace"},
                )
                self.assertEqual(peace_resp.status_code, 200, peace_resp.text)
                self.assertIn("character", peace_resp.json())
                self.assertTrue(peace_resp.json()["character"]["incident_state"].get("peace_mode"))

                ng_resp = self.client.post(
                    "/api/ghost/incident_command",
                    headers=self.headers,
                    json={
                        "character_id": "r3-ep01",
                        "action": "start_ng_plus",
                        "hard_mode": True,
                        "operation_id": "op-inc-ngplus",
                    },
                )
                self.assertEqual(ng_resp.status_code, 200, ng_resp.text)
                self.assertIn("character", ng_resp.json())
                self.assertEqual(ng_resp.json()["character"]["incident_state"]["id"], defs[0]["id"])

    def test_ep01_frontend_time_sync_and_taskpanel_busy_binding(self):
        life_js = (REPO_ROOT / "js" / "vue" / "life-panel.js").read_text(encoding="utf-8")
        game_screen_js = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("if (character.time) state.currentSession.time = character.time;", life_js)
        self.assertIn(":busy=\"incidentBusy\"", game_screen_js)
        self.assertIn(":disabled=\"busy\"", game_screen_js)


class Round3EP02OffscreenSimulationAndNewsTests(unittest.TestCase):
    """E-P0-2: Offscreen NPC simulation during travel/recovery + Aya News reads real events."""

    def test_ep02_travel_and_recovery_advance_offscreen_npcs_and_feed_aya_news(self):
        char = {
            "character_id": "r3-ep02",
            "profile": {"name": "旅人"},
            "status": {"current_scene": "博丽神社", "is_dead": False},
            "time": {"current_day": 1, "current_hour": 5.5, "chapter_time_remaining": 72},
            "player_state": {"灵力": 80, "疲劳": 20, "受伤": 0},
            "inventory_state": {"items": [], "currency": 100, "equipped": []},
        }
        ensure_incident_state(char)

        # Cross 6:00 boundary via travel (博丽神社 -> 红魔馆 costs 1.0h: 5.5 -> 6.5)
        travel_res = perform_travel(char, "红魔馆", tasks_data={"active_tasks": [], "completed_tasks": []})
        self.assertTrue(travel_res["moved"])
        events = (char.get("npc_simulation") or {}).get("events") or []
        self.assertGreater(len(events), 0, "perform_travel must advance offscreen NPC simulation across 6h tick")

        # Aya News must format and include real offscreen NPC events cleanly (no duplicate NPC prefix or raw loc_ IDs)
        edition = ensure_aya_news_edition(char, force=True)
        self.assertIsNotNone(edition)
        npc_names = {str(ev.get("npc_name") or "") for ev in events[-2:] if ev.get("npc_name")}
        self.assertTrue(
            any(any(name in brief for name in npc_names) for brief in edition["briefs"]),
            f"Expected one of {npc_names} in {edition['briefs']}",
        )
        for brief in edition["briefs"]:
            self.assertNotIn("loc_", brief, f"Raw location ID leaked into Aya News: {brief}")
            for name in npc_names:
                self.assertNotIn(f"{name}：", brief, f"Duplicate NPC prefix leaked into Aya News: {brief}")

        # Defeat recovery advances 6.0 hours -> must generate new offscreen events
        count_before = len(events)
        char["status"]["is_dead"] = True
        recover_from_defeat(char, destination="永远亭")
        events_after = (char.get("npc_simulation") or {}).get("events") or []
        self.assertGreater(len(events_after), count_before)

    def test_ep02_aya_news_retains_backward_compatibility_with_legacy_recent_events_summary(self):
        char = {
            "character_id": "r3-ep02-legacy",
            "profile": {"name": "旧档旅人"},
            "status": {"current_scene": "博丽神社", "is_dead": False},
            "time": {"current_day": 2, "current_hour": 10},
            "npc_simulation": {"recent_events": [{"summary": "旧版记录：魔理沙在魔法森林整理魔导书"}]},
        }
        edition = ensure_aya_news_edition(char, force=True)
        self.assertIn("旧版记录：魔理沙在魔法森林整理魔导书", edition["briefs"])


class Round3EP03PrefixCachePoolAndTimeoutTests(unittest.IsolatedAsyncioTestCase):
    """E-P0-3: KV prefix caching split, pooled AsyncOpenAI, empty/cancelled stream, multi-model timeouts."""

    def test_ep03_prompt_templates_produce_byte_identical_static_system_prefix(self):
        env_tmpl = (REPO_ROOT / "prompts" / "environment_interact.txt").read_text(encoding="utf-8")
        dlg_tmpl = (REPO_ROOT / "prompts" / "npc_dialogue.txt").read_text(encoding="utf-8")

        base_values = {
            "world_setting": "幻想乡是被博丽大结界隔绝的秘境。",
            "dynamic_world_info": "词条A：红雾笼罩雾之湖。",
            "location_id": "博丽神社",
            "existing_locations": "博丽神社、红魔馆",
            "player_name": "旅人甲",
            "player_identity": "见习术士",
            "player_appearance": "黑发",
            "player_personality": "谨慎",
            "player_background": "初来乍到",
            "npc_info": "博丽灵梦",
            "history_text": "第一轮对话",
            "story_summary": "尚无摘要",
            "progression_context": "铜钱 100",
            "user_input": "观察神社鸟居",
            "current_day": 1,
            "current_hour": 9,
            "energy_state": "精力充沛",
            "time_remaining": 72,
            "current_relationships": "博丽灵梦:中立",
            "active_tasks": "- ID: main_touhou_rift_01",
            "npc_memories": "暂无",
        }
        sys1, user1 = render_prompt_parts(env_tmpl, base_values, "规则裁定A")
        changed_values = {
            **base_values,
            "dynamic_world_info": "词条B：红魔馆地下书库封锁。",
            "location_id": "红魔馆",
            "user_input": "推开地下书库大门",
            "current_day": 4,
            "current_hour": 22,
            "history_text": "第十轮对话",
        }
        sys2, user2 = render_prompt_parts(env_tmpl, changed_values, "规则裁定B")
        self.assertTrue(len(sys1) > 1000)
        self.assertEqual(sys1, sys2, "Static system prefix must stay byte-identical across turns")
        self.assertNotIn("观察神社鸟居", sys1)
        self.assertNotIn("词条A", sys1)
        self.assertIn("推开地下书库大门", user2)
        self.assertIn("词条B", user2)

        # NPC dialogue static prefix must also stay identical even when switching NPCs
        dlg_values_1 = {
            "world_setting": "幻想乡是被博丽大结界隔绝的秘境。",
            "dynamic_world_info": "词条1",
            "npc_name": "博丽灵梦",
            "npc_info": "灵梦档案",
            "player_info": "玩家档案",
            "scene": "博丽神社",
            "existing_locations": "博丽神社",
            "current_day": 1,
            "current_hour": 10,
            "energy_state": "精力充沛",
            "time_remaining": 70,
            "scene_npcs": "无",
            "history_text": "历史1",
            "story_summary": "摘要1",
            "current_relationships": "灵梦:中立",
            "npc_memories": "记忆1",
            "progression_context": "道具1",
            "active_tasks": "线索1",
            "user_input": "你好灵梦",
        }
        dlg_values_2 = {**dlg_values_1, "npc_name": "雾雨魔理沙", "npc_info": "魔理沙档案", "user_input": "借书吗"}
        dsys1, duser1 = render_prompt_parts(dlg_tmpl, dlg_values_1, "裁定1")
        dsys2, duser2 = render_prompt_parts(dlg_tmpl, dlg_values_2, "裁定2")
        self.assertEqual(dsys1, dsys2, "NPC dialogue system prefix must stay identical across different NPCs")
        self.assertIn("博丽灵梦", duser1)
        self.assertIn("雾雨魔理沙", duser2)

        msgs, comp = _build_messages(user1, sys1)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertTrue(comp["prefix_cache_split"])
        self.assertEqual(msgs[0]["content"], sys1)

    async def test_ep03_async_client_pool_reuses_invalidates_and_closes_cleanly(self):
        svc = AIService.__new__(AIService)
        svc._initialized = True
        svc._client_lock = threading.RLock()
        svc._async_clients = {}
        svc._api_key = "sk-pool-test-1"
        svc._has_key = True
        svc._base_url = "https://example.invalid/v1"
        svc._available_models = ["deepseek-v4-flash", "deepseek-v4-pro"]
        svc._model = "deepseek-v4-flash"
        svc.client = None

        c1, pooled1 = svc._get_async_client()
        c2, pooled2 = svc._get_async_client()
        self.assertIsInstance(c1, AsyncOpenAI)
        self.assertTrue(pooled1 and pooled2)
        self.assertIs(c1, c2, "Same event loop & credentials must reuse pooled AsyncOpenAI")

        # Rotating key invalidates old client and allocates fresh client
        svc.set_api_key("sk-pool-test-2")
        c3, pooled3 = svc._get_async_client()
        self.assertTrue(pooled3)
        self.assertIsNot(c1, c3)

        await svc.close_async_clients()
        self.assertEqual(len(svc._async_clients), 0)

    async def test_ep03_empty_and_cancelled_streams_never_return_ok_and_trigger_fallback(self):
        svc = AIService.__new__(AIService)
        svc._initialized = True
        svc._client_lock = threading.RLock()
        svc._async_clients = {}
        svc._api_key = "sk-stream-test"
        svc._has_key = True
        svc._base_url = "https://example.invalid/v1"
        svc._available_models = ["model-primary", "model-fallback"]
        svc._model = "model-primary"
        svc.client = None

        seen_calls = []

        class _FakeAsyncStream:
            def __init__(self, chunks):
                self._chunks = list(chunks)

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._chunks:
                    raise StopAsyncIteration
                text = self._chunks.pop(0)
                return SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content=text))],
                    usage=None,
                )

            async def close(self):
                return None

        class _FakeClient:
            def __init__(self, handler):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=handler))

            async def close(self):
                return None

        # 1. Empty stream on primary -> must NOT return ("", ..., {}, ok); must fall back to secondary
        async def empty_then_ok(**kwargs):
            seen_calls.append(kwargs)
            if kwargs["model"] == "model-primary":
                return _FakeAsyncStream(["", "   "])
            return _FakeAsyncStream(['{"description":"回退成功"}'])

        chunks = []
        with patch.object(svc, "_make_async_client", return_value=_FakeClient(empty_then_ok)), patch.dict(
            os.environ, {"TOUHOU_AI_MAX_ATTEMPTS": "1"}, clear=False
        ):
            text, _usage, err, rt = await svc._acall_native_capture(
                "测试",
                on_chunk=chunks.append,
                system_prompt="静态系统前缀",
            )
        self.assertEqual(err, {})
        self.assertEqual(text, '{"description":"回退成功"}')
        self.assertTrue(rt["fallback_used"])
        self.assertEqual(rt["used_model"], "model-fallback")
        self.assertEqual([c["model"] for c in seen_calls], ["model-primary", "model-fallback"])
        self.assertEqual([m["role"] for m in seen_calls[0]["messages"]], ["system", "user"])

        # 2. Cancelled stream mid-flight -> must return error tuple, NOT status="ok"
        cancel_ev = threading.Event()

        class _CancelStream(_FakeAsyncStream):
            async def __anext__(self):
                cancel_ev.set()
                return await super().__anext__()

        async def cancel_handler(**_kwargs):
            return _CancelStream(["半截"])

        with patch.object(svc, "_make_async_client", return_value=_FakeClient(cancel_handler)):
            text2, _usage2, err2, rt2 = await svc._acall_native_capture(
                "测试取消",
                on_chunk=lambda _c: None,
                cancelled=cancel_ev,
            )
        self.assertIn("AI调用失败", text2)
        self.assertEqual(err2.get("code"), "timeout")
        self.assertEqual(rt2.get("error_code"), "timeout")

    async def test_ep03_multimodel_timeout_budget_allows_fallback_after_primary_timeout(self):
        self.assertEqual(_per_attempt_timeout(False, 2), 45.0)
        self.assertGreaterEqual(_outer_timeout_seconds(False, 2, max_attempts=2), 135.0)

        # End-to-end async fallback when primary times out on fast test AI_TIMEOUT
        seen_models = []

        class _TimeoutFallbackClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            async def _create(self, **kwargs):
                seen_models.append((kwargs["model"], kwargs.get("timeout")))
                if kwargs["model"] == "model-primary":
                    await asyncio.sleep(0.06)
                    raise TimeoutError("primary timed out")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"description":"备用接管"}'), finish_reason="stop")],
                    usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                )

            async def close(self):
                return None

        orig_models = list(ai_module.ai_service._available_models)
        orig_model = ai_module.ai_service._model
        orig_has_key = ai_module.ai_service._has_key
        try:
            ai_module.ai_service._available_models = ["model-primary", "model-fallback"]
            ai_module.ai_service._model = "model-primary"
            ai_module.ai_service._has_key = True
            with (
                patch.object(ai_module, "AI_TIMEOUT", 0.15),
                patch.object(ai_module, "E2E_MOCK_AI", False),
                patch.object(ai_module.ai_service, "_uses_real_openai_client", return_value=True),
                patch.object(ai_module.ai_service, "_make_async_client", return_value=_TimeoutFallbackClient()),
                patch.dict(os.environ, {"TOUHOU_AI_MAX_ATTEMPTS": "1"}, clear=False),
            ):
                out = await call_ai_async("测试回退", system_prompt="静态规则")
            self.assertEqual(out, '{"description":"备用接管"}')
            self.assertEqual([m for m, _t in seen_models], ["model-primary", "model-fallback"])
        finally:
            ai_module.ai_service._available_models = orig_models
            ai_module.ai_service._model = orig_model
            ai_module.ai_service._has_key = orig_has_key


class Round3GP01CollaborativeAndRetrievalParityTests(unittest.IsolatedAsyncioTestCase):
    """G-P0-1: Unblock collaborative 12-chapter story, retrieval parity, and realistic token reservation."""

    def test_gp01_host_narration_contract_and_token_estimator(self):
        # Legacy minimal HostNarration still validates
        minimal = HostNarration.model_validate({"description": "庭院微风轻拂。", "cited_event_ids": []})
        self.assertEqual(minimal.task_updates, [])
        self.assertIsNone(minimal.new_location)
        self.assertIsNone(minimal.open_event)

        # Extended HostNarration with task_updates / new_location / open_event validates
        extended = HostNarration.model_validate({
            "description": "你与灵梦共同封住了结界裂隙，并移步红魔馆。",
            "cited_event_ids": ["ev_1"],
            "task_updates": [{"task_id": "main_touhou_rift_01", "action": "complete", "info": "封住裂隙"}],
            "new_location": {"name": "红魔馆", "type": "existing"},
            "open_event": {"title": "结界残响", "type": "异变线索", "description": "远方红雾散去"},
        })
        self.assertEqual(len(extended.task_updates), 1)

        # Compact schema remains strictly smaller than full JSON schema and preserves maxItems=0
        compact_non_empty = compact_host_schema(["ev_1"])
        self.assertLess(len(json.dumps(compact_non_empty)), len(json.dumps(HostNarration.model_json_schema())))
        self.assertEqual(compact_host_schema([])["properties"]["cited_event_ids"]["maxItems"], 0)

        # Token estimator uses ~0.75 tokens/char rather than 3x UTF-8 bytes
        zh_prompt = "幻想乡结界" * 400  # 2000 chars = 6000 UTF-8 bytes
        self.assertEqual(estimate_prompt_tokens(zh_prompt), 1500)
        self.assertLess(estimate_prompt_tokens(zh_prompt), len(zh_prompt.encode("utf-8")) // 2)

    async def test_gp01_collaborative_mode_completes_main_incident_moves_scene_and_reserves_bounded_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "collab-gp01.db"
            char = {
                "character_id": "r3-gp01-collab",
                "profile": {"name": "旅人"},
                "status": {"current_scene": "博丽神社", "is_dead": False},
                "time": {"current_day": 1, "current_hour": 10, "chapter_time_remaining": 72},
                "player_state": {"灵力": 85, "体力": 90, "疲劳": 10},
                "inventory_state": {"items": [], "currency": 50, "equipped": []},
                "relationships_map": {},
                "conversation_history": [],
                "agent_state": {**default_agent_state(), "mode": "collaborative"},
                "narrative_preferences": {"tone": "诗意和风", "length": "简练"},
                "gm_mode": True,
            }
            ensure_incident_state(char)
            tasks = {
                "active_tasks": [
                    {
                        "id": "main_touhou_rift_01",
                        "name": "调查结界裂隙",
                        "description": "修复博丽神社结界裂隙",
                        "priority": 10,
                    }
                ],
                "completed_tasks": [],
            }
            records = {
                "npc_reimu": {
                    "id": "npc_reimu",
                    "name": "博丽灵梦",
                    "profile": {
                        "identity": "博丽神社巫女",
                        "species": "人类",
                        "ability": "在空中飞翔程度的能力",
                        "speech_style": "慵懒直率",
                        "faction": "博丽神社",
                    },
                }
            }
            turn = TurnInput(
                character_id="r3-gp01-collab",
                kind="environment",
                scene="博丽神社",
                player_name="旅人",
                action_text="向博丽灵梦说明结界裂隙并请求一起封住裂隙",
                turn_id="collab-turn-1",
                scene_npcs=[records["npc_reimu"]],
            )
            ctx = TurnContext(turn=turn, character=char, tasks=tasks, base_character_revision=0, base_tasks_revision=0)
            captured_prompts = []

            async def fake_generate(prompt, temperature):
                captured_prompts.append(prompt)
                if "独立的人物" in prompt:
                    return json.dumps({
                        "commands": [{"kind": "speak", "text": "好，趁灵力稳定，立刻封口。", "target_id": "@player"}]
                    }, ensure_ascii=False)
                # Host returns task_updates completing chapter 1 + new_location + open_event
                return json.dumps({
                    "description": "御札金光贯通鸟居，神社后山的结界裂隙彻底闭合，你们随即动身前往人间之里。",
                    "cited_event_ids": [],
                    "task_updates": [
                        {"task_id": "main_touhou_rift_01", "action": "complete", "info": "与灵梦合力封住了博丽神社结界裂隙"}
                    ],
                    "new_location": {"name": "人间之里", "type": "existing"},
                    "open_event": {"title": "裂隙平息后的风铃", "type": "异变线索", "description": "神社风铃恢复清脆"},
                }, ensure_ascii=False)

            with patch.object(turn_workflow, "CHECKPOINT_PATH", db_path):
                runtime = NPCRuntime("gp01-collab", AgentLimits(max_tokens=500000, max_requests=10), path=db_path, generate=fake_generate)
                try:
                    result, candidate = await agent_scheduler.run_agent_turn(
                        ctx,
                        runtime=runtime,
                        records=records,
                        present_ids=["npc_reimu"],
                        world_entries=[],
                        persist=False,
                    )
                    # Dynamic slot count: 1 present NPC + 1 host = 2 jobs (NOT 7!)
                    with runtime.ledger.connect() as conn:
                        job_count = conn.execute("SELECT COUNT(*) FROM agent_jobs").fetchone()[0]
                    self.assertEqual(job_count, 2, "Only 1 NPC slot + 1 host slot should be reserved for 1 present NPC")
                finally:
                    await turn_workflow.close_workflow_runtime(db_path)

            host_prompt = captured_prompts[-1]
            host_payload = json.loads(host_prompt.splitlines()[-1])["publication"]
            for key in ("rule_preview", "narrative_guidance", "weather_context", "story_director", "active_tasks", "existing_locations"):
                self.assertIn(key, host_payload, f"Host publication missing {key}")
            self.assertIn("高权限叙事模式已激活", host_prompt)

            # Chapter 1 main incident is now genuinely resolved in collaborative mode!
            self.assertEqual(candidate.character["incident_state"]["status"], "resolved")
            self.assertEqual(candidate.character["status"]["current_scene"], "人间之里")
            self.assertEqual(result["new_location"], "人间之里")
            self.assertEqual(result["open_event"]["title"], "裂隙平息后的风铃")
            self.assertEqual(len(candidate.tasks["active_tasks"]), 0)
            self.assertEqual(len(candidate.tasks["completed_tasks"]), 1)

    async def test_gp01_retrieval_mode_injects_full_parity_context_and_enables_streaming(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "retrieval-gp01.db"
            char = {
                "character_id": "r3-gp01-ret",
                "profile": {"name": "旅人"},
                "status": {"current_scene": "博丽神社", "is_dead": False},
                "time": {"current_day": 1, "current_hour": 14, "chapter_time_remaining": 72},
                "player_state": {"灵力": 85, "体力": 90, "疲劳": 10},
                "inventory_state": {"items": [], "currency": 50, "equipped": []},
                "relationships_map": {},
                "conversation_history": [],
                "agent_state": {**default_agent_state(), "mode": "retrieval"},
            }
            ensure_incident_state(char)
            tasks = {"active_tasks": [{"id": "main_touhou_rift_01", "name": "调查裂隙", "description": "查明异常"}], "completed_tasks": []}
            turn = TurnInput(
                character_id="r3-gp01-ret",
                kind="environment",
                scene="博丽神社",
                player_name="旅人",
                action_text="向博丽灵梦发起符卡切磋并观察周围天色",
                turn_id="ret-turn-1",
            )
            ctx = TurnContext(turn=turn, character=char, tasks=tasks, base_character_revision=0, base_tasks_revision=0)
            captured_calls = []

            async def fake_call_ai_async(prompt, **kwargs):
                captured_calls.append((prompt, kwargs))
                return json.dumps({
                    "description": "红白御札在晴空下划出弧线，灵梦侧身避开试探弹幕。",
                    "is_dead": False,
                    "time_cost": 0.5,
                    "task_updates": [],
                    "memory_updates": [],
                }, ensure_ascii=False)

            mock_finalize = AsyncMock(side_effect=lambda _c, res, **_kw: res)
            cancel_ev = threading.Event()
            stream_token = set_stream_context(lambda _t: None, cancel_ev)
            try:
                with (
                    patch.object(turn_workflow, "CHECKPOINT_PATH", db_path),
                    patch("backend.services.npc_agent_runtime.call_ai_async", new=fake_call_ai_async),
                    patch("backend.services.npc_agent_runtime.get_last_ai_error", return_value={}),
                    patch("backend.services.npc_agent_runtime.get_last_ai_usage", return_value={"total_tokens": 50}),
                    patch("backend.services.npc_agent_runtime.get_last_ai_runtime", return_value={"used_model": "test"}),
                    patch("backend.services.turn_runner.turn_runner.finalize", new=mock_finalize),
                ):
                    await agent_scheduler.run_retrieval_turn(ctx)
            finally:
                reset_stream_context(stream_token)
                await turn_workflow.close_workflow_runtime(db_path)

            self.assertEqual(len(captured_calls), 1)
            user_json, kwargs = captured_calls[0]
            self.assertTrue(kwargs.get("allow_stream"), "Retrieval mode must enable streaming")
            self.assertTrue(kwargs.get("system_prompt"), "Retrieval mode should pass static instruction as system_prompt")
            payload = json.loads(user_json)
            for key in ("rule_preview", "narrative_guidance", "weather_context", "story_director", "active_tasks", "existing_locations"):
                self.assertIn(key, payload)
            reimu_entry = next((npc for npc in payload["npcs"] if npc["name"] == "博丽灵梦"), None)
            self.assertIsNotNone(reimu_entry)
            for field in ("speech_style", "ability", "species", "faction"):
                self.assertIn(field, reimu_entry["profile"], f"Retrieval NPC profile missing {field}")
            # rule_preview must be passed into finalize
            self.assertIn("rule_preview", mock_finalize.call_args.kwargs)


class Round3GP02NPCDialogueParityTests(unittest.TestCase):
    """G-P0-2: 1v1 npc_dialogue injects full NPC metadata + time/weather/locations and honors new_location & is_dead."""

    @classmethod
    def setUpClass(cls):
        cls._ctx = TestClient(app)
        cls.client = cls._ctx.__enter__()
        cls.headers = {TOKEN_HEADER: SESSION_TOKEN}

    @classmethod
    def tearDownClass(cls):
        cls._ctx.__exit__(None, None, None)

    def test_gp02_npc_dialogue_injects_full_profile_time_context_and_applies_location_and_death(self):
        with tempfile.TemporaryDirectory() as root:
            characters_dir = Path(root)
            _seed_character(characters_dir, "r3-gp02")
            captured = []

            async def fake_call_ai_async(prompt, **kwargs):
                captured.append((prompt, kwargs))
                return json.dumps({
                    "description": "（博丽灵梦收起御币，朝山下偏了偏头）‘既然线索指向那边，就跟我一起去红魔馆看看吧。’",
                    "is_dead": False,
                    "time_cost": 0.5,
                    "new_location": {"name": "红魔馆", "type": "existing"},
                    "relationship_update": "博丽灵梦:友好(携手调查红魔馆线索)",
                    "task_updates": [],
                    "memory_updates": [],
                    "exit_dialogue": False,
                }, ensure_ascii=False)

            with (
                patch("backend.world_manager.get_characters_dir", return_value=characters_dir),
                patch("backend.services.turn_workflow.workflow_enabled", return_value=False),
                patch("backend.routes.ghost.workflow_enabled", return_value=False),
                patch("backend.routes.ghost.call_ai_async", new=fake_call_ai_async),
            ):
                resp = self.client.post(
                    "/api/ghost/npc_dialogue",
                    headers=self.headers,
                    json={
                        "character_id": "r3-gp02",
                        "npc_id": "npc_reimu",
                        "npc_name": "博丽灵梦",
                        "scene": "博丽神社",
                        "player_name": "测试旅人",
                        "user_input": "我们一起去红魔馆查查吧",
                        "scene_npcs": [],
                        "turn_id": "gp02-move-1",
                    },
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                body = resp.json()
                self.assertEqual(body.get("new_location"), "红魔馆")
                self.assertFalse(body.get("is_dead"))

                saved = json.loads((characters_dir / "r3-gp02.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"]["current_scene"], "红魔馆")
                self.assertIn("红魔馆", saved["unlocked_locations"])

                # Verify prompt contained full NPC metadata + time state + locations + split system_prompt
                user_prompt, kwargs = captured[0]
                self.assertTrue(kwargs.get("system_prompt"), "npc_dialogue must pass static system_prompt for KV caching")
                for marker in ("种族：", "能力：", "势力：", "口癖语气：", "当前时间状态", "已有地点库"):
                    self.assertIn(marker, user_prompt, f"npc_dialogue prompt missing {marker}")

                # Verify is_dead=True is also respected in npc_dialogue
                async def fatal_ai(prompt, **kwargs):
                    return json.dumps({
                        "description": "（剧毒瞬间封住了经脉）‘都警告过你别碰那瓶秘药了。’",
                        "is_dead": True,
                        "time_cost": 0.25,
                        "new_location": None,
                        "task_updates": [],
                        "memory_updates": [],
                        "exit_dialogue": True,
                    }, ensure_ascii=False)

                with patch("backend.routes.ghost.call_ai_async", new=fatal_ai):
                    fatal_resp = self.client.post(
                        "/api/ghost/npc_dialogue",
                        headers=self.headers,
                        json={
                            "character_id": "r3-gp02",
                            "npc_id": "npc_reimu",
                            "npc_name": "博丽灵梦",
                            "scene": "红魔馆",
                            "player_name": "测试旅人",
                            "user_input": "饮下未知剧毒药剂",
                            "scene_npcs": [],
                            "turn_id": "gp02-death-1",
                        },
                    )
                self.assertEqual(fatal_resp.status_code, 200, fatal_resp.text)
                self.assertTrue(fatal_resp.json().get("is_dead"))
                saved_dead = json.loads((characters_dir / "r3-gp02.json").read_text(encoding="utf-8"))
                self.assertTrue(saved_dead["status"]["is_dead"])


class Round3P0AuditHardeningTests(unittest.IsolatedAsyncioTestCase):
    """Explicit regression tests for all 5 independent audit defects + advisories."""

    def test_audit_fix1_dialogue_scene_sync_no_double_travel_and_dead_guard(self):
        dialogue_js = (REPO_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        location_js = (REPO_ROOT / "js" / "ghost" / "modules" / "location.js").read_text(encoding="utf-8")
        chat_js = (REPO_ROOT / "js" / "ghost" / "modules" / "chat.js").read_text(encoding="utf-8")

        # 1. dialogue.js captures NPC name before any scene switch/exit, guards newLoc with !data.is_dead,
        #    passes { alreadyMoved: true } so it never re-POSTs /travel, and never dereferences null currentDialogueNPC.
        self.assertIn("const dialogueNpcName = state.currentDialogueNPC?.name || '';", dialogue_js)
        self.assertIn("if (newLoc && !data.is_dead && newLoc !== state.currentSession.currentScene)", dialogue_js)
        self.assertIn("await switchScene(newLoc, { alreadyMoved: true });", dialogue_js)
        exit_block = dialogue_js.split("if (exitDialogue && !data.is_dead)", 1)[1].split("} else {", 1)[0]
        self.assertNotIn("state.currentDialogueNPC.name", exit_block)
        self.assertIn("exitTargetLabel", exit_block)

        # 2. location.js supports { alreadyMoved: true } bypassing travelToLocation
        self.assertIn("export async function switchScene(newScene, options = {})", location_js)
        already_moved_block = location_js.split("if (alreadyMoved)", 1)[1].split("showLoading(", 1)[0]
        self.assertNotIn("travelToLocation(", already_moved_block)
        self.assertIn("await refreshNPCList();", already_moved_block)

        # 3. chat.js also guards !isDead and uses alreadyMoved: true
        self.assertIn("if (!isDead && newLocation && newLocation !== state.currentSession.currentScene)", chat_js)
        self.assertIn("await switchScene(newLocation, { alreadyMoved: true });", chat_js)

        # 4. Backend defense-in-depth: perform_travel refuses dead characters
        dead_char = {
            "character_id": "dead-guard",
            "status": {"current_scene": "博丽神社", "is_dead": True},
            "time": {"current_day": 1, "current_hour": 10.0},
            "player_state": {"体力": 0, "疲劳": 100},
        }
        with self.assertRaises(ValueError):
            perform_travel(dead_char, "人间之里")

    def test_audit_fix2_host_narration_accepts_null_task_updates_and_string_location(self):
        parsed = HostNarration.model_validate({
            "description": "神社檐下风声渐缓，你决定先移步红魔馆继续查访。",
            "cited_event_ids": None,
            "task_updates": None,
            "new_location": "红魔馆",
            "open_event": None,
        })
        self.assertEqual(parsed.task_updates, [])
        self.assertEqual(parsed.cited_event_ids, [])
        self.assertEqual(parsed.new_location, {"name": "红魔馆", "type": "existing"})

        schema = compact_host_schema(["ev_1"])
        self.assertEqual(schema["properties"]["task_updates"]["type"], ["array", "null"])
        self.assertLess(
            len(json.dumps(schema, ensure_ascii=False)),
            len(json.dumps(HostNarration.model_json_schema(), ensure_ascii=False)),
        )

    def test_audit_fix3_turn_workflow_timeouts_scale_with_outer_timeout(self):
        recorded = {}

        def fake_task(**kwargs):
            def decorator(fn):
                recorded[kwargs.get("name")] = kwargs.get("timeout")
                return fn
            return decorator

        def fake_entrypoint(**kwargs):
            def decorator(fn):
                recorded["entrypoint"] = kwargs.get("timeout")
                return fn
            return decorator

        deps = {
            "task": fake_task,
            "entrypoint": fake_entrypoint,
            "RetryPolicy": lambda **_kw: None,
        }
        for attempts in (1, 2, 3, 4):
            recorded.clear()
            with (
                patch.dict(os.environ, {"TOUHOU_AI_MAX_ATTEMPTS": str(attempts)}),
                patch.object(ai_module, "AI_TIMEOUT", 60),
                patch.object(ai_module.ai_service, "_available_models", ["deepseek-chat", "deepseek-reasoner"]),
            ):
                outer = ai_module.get_outer_timeout(single_attempt=False)
                turn_workflow._build_workflow(None, "environment", deps)
                gen_timeout = recorded["generate_turn_response"]
                entry_timeout = recorded["entrypoint"]
                self.assertGreaterEqual(
                    gen_timeout,
                    outer + 20,
                    f"gen_timeout ({gen_timeout}) must exceed outer_timeout ({outer}) + 20 for max_attempts={attempts}",
                )
                self.assertGreaterEqual(entry_timeout, gen_timeout + 20)

    async def test_audit_fix4_async_httpx_defaults_race_close_and_pending_task_refs(self):
        service = AIService.__new__(AIService)
        service._initialized = True
        service._client_lock = threading.RLock()
        service._async_clients = {}
        service._api_key = "sk-audit-test"
        service._has_key = True
        service._base_url = "https://api.deepseek.com"
        service._available_models = ["deepseek-chat"]
        service._model = "deepseek-chat"

        # 1. AsyncOpenAI httpx client preserves follow_redirects=True and explicit connect/read timeout
        client = service._make_async_client()
        self.assertIsInstance(client, AsyncOpenAI)
        try:
            http_client = getattr(client, "_client", None)
            self.assertIsNotNone(http_client)
            self.assertTrue(getattr(http_client, "follow_redirects", False))
            self.assertEqual(http_client.timeout.connect, 10.0)
            self.assertEqual(http_client.timeout.read, float(ai_module.AI_TIMEOUT))
        finally:
            await client.close()

        # 2. Cold-start concurrent race closes losing client cleanly instead of leaking sockets
        winner = service._make_async_client()
        loser = service._make_async_client()
        loser_closed = asyncio.Event()
        orig_loser_close = loser.close

        async def tracked_loser_close():
            await orig_loser_close()
            loser_closed.set()

        loser.close = tracked_loser_close
        loop = asyncio.get_running_loop()
        key = (service._base_url, service._api_key, id(loop))

        def racing_make():
            # Simulate another coroutine inserting winner before loser acquires the lock
            service._async_clients[key] = (ai_module.weakref.ref(loop), winner)
            return loser

        with patch.object(service, "_make_async_client", side_effect=racing_make):
            returned, pooled = service._get_async_client()
            self.assertIs(returned, winner)
            self.assertTrue(pooled)
            await asyncio.wait_for(loser_closed.wait(), timeout=2.0)

        # 3. _invalidate_async_clients retains strong reference in _PENDING_CLOSE_TASKS until close completes
        close_gate = asyncio.Event()
        close_started = asyncio.Event()
        orig_winner_close = winner.close

        async def gated_winner_close():
            close_started.set()
            await close_gate.wait()
            await orig_winner_close()

        winner.close = gated_winner_close
        service._invalidate_async_clients()
        await asyncio.wait_for(close_started.wait(), timeout=2.0)
        self.assertGreater(len(ai_module._PENDING_CLOSE_TASKS), 0)
        close_gate.set()
        await asyncio.sleep(0.05)
        self.assertEqual(len(ai_module._PENDING_CLOSE_TASKS), 0)

    def test_audit_fix5_aya_news_strips_duplicate_npc_prefix_and_resolves_loc_ids(self):
        char = {
            "character_id": "r3-aya-clean",
            "status": {"current_scene": "博丽神社", "is_dead": False},
            "time": {"current_day": 1, "current_hour": 12.0},
            "npc_simulation": {
                "events": [
                    {
                        "npc_name": "封兽鵺",
                        "location": "命莲寺",
                        "activity": "封兽鵺：处理自己的日常计划",
                    },
                    {
                        "npc_name": "庭渡久侘歌",
                        "location": "loc_market",
                        "activity": "庭渡久侘歌：处理自己的日常计划",
                    },
                ],
            },
        }
        ensure_incident_state(char)
        edition = ensure_aya_news_edition(char, force=True)
        self.assertIsNotNone(edition)
        self.assertIn("封兽鵺在命莲寺处理自己的日常计划", edition["briefs"])
        self.assertIn("庭渡久侘歌在虹龙洞集市处理自己的日常计划", edition["briefs"])
        for brief in edition["briefs"]:
            self.assertNotIn("loc_", brief)
            self.assertNotIn("封兽鵺：", brief)
            self.assertNotIn("庭渡久侘歌：", brief)

        # Unknown loc_* ID must degrade to clean Chinese fallback, never raw ID
        char["npc_simulation"]["events"] = [
            {"npc_name": "射命丸文", "location": "loc_nonexistent_999", "activity": "射命丸文:四处取材"}
        ]
        edition2 = ensure_aya_news_edition(char, force=True)
        self.assertIn("射命丸文在幻想乡各地四处取材", edition2["briefs"])
        self.assertTrue(all("loc_" not in b for b in edition2["briefs"]))

    async def test_audit_adv1_streaming_buffers_leading_whitespace_before_fallback(self):
        # 1. Async native streaming path
        service = AIService.__new__(AIService)
        service._initialized = True
        service._client_lock = threading.RLock()
        service._async_clients = {}
        service._api_key = "sk-stream-test"
        service._has_key = True
        service._base_url = "https://api.deepseek.com"
        service._available_models = ["deepseek-chat", "deepseek-reasoner"]
        service._model = "deepseek-chat"

        async def ws_only_stream():
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="   "))], usage=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="\n\n"))], usage=None)

        async def real_stream():
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=" "))], usage=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='{"description":"ok"}'))], usage=None)

        call_count = 0

        class FakeAsyncCompletions:
            async def create(self, **kwargs):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    return ws_only_stream()
                return real_stream()

        fake_async_client = SimpleNamespace(
            chat=SimpleNamespace(completions=FakeAsyncCompletions()),
            close=AsyncMock(),
        )
        emitted = []
        with (
            patch.dict(os.environ, {"TOUHOU_AI_MAX_ATTEMPTS": "1"}),
            patch.object(service, "_get_async_client", return_value=(fake_async_client, False)),
        ):
            text, _usage, error, runtime = await service._acall_native_capture(
                "测试",
                on_chunk=emitted.append,
            )
        self.assertEqual(error, {})
        self.assertEqual(text, ' {"description":"ok"}')
        # Zero whitespace leaked from attempt 1; attempt 2 flushed its own single leading space + token
        self.assertEqual("".join(emitted), ' {"description":"ok"}')
        self.assertEqual(runtime["used_model"], "deepseek-reasoner")

        # 2. Sync stream() path
        sync_calls = 0

        class FakeSyncCompletions:
            def create(self, **kwargs):
                nonlocal sync_calls
                sync_calls += 1
                if sync_calls == 1:
                    return iter([
                        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="  \t"))], usage=None),
                    ])
                return iter([
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=" "))], usage=None),
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="有效回应"))], usage=None),
                ])

        service.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeSyncCompletions()))
        with patch.dict(os.environ, {"TOUHOU_AI_MAX_ATTEMPTS": "1"}):
            chunks = list(service.stream("测试"))
        self.assertEqual("".join(chunks), " 有效回应")

    def test_audit_adv2_build_messages_accounts_for_system_prompt_budget(self):
        sys_prompt = "规则前缀" * 600  # 2400 chars
        user_prompt = "动态记录行\n" * 1500  # 9000 chars
        with patch.dict(os.environ, {"TOUHOU_MAX_PROMPT_CHARS": "8000"}):
            messages, diag = _build_messages(user_prompt, system_prompt=sys_prompt)
        self.assertEqual(len(messages), 2)
        self.assertTrue(diag["compressed"])
        self.assertEqual(diag["system_prompt_chars"], len(sys_prompt))
        self.assertEqual(diag["total_prompt_chars"], len(sys_prompt) + diag["prompt_chars"])
        self.assertLessEqual(diag["total_prompt_chars"], 8000)

    async def test_audit_adv4_collaborative_host_resolution_generates_aya_news(self):
        with tempfile.TemporaryDirectory() as root:
            db_path = Path(root) / "adv4.db"
            char = {
                "character_id": "r3-adv4-collab",
                "profile": {"name": "测试旅人"},
                "status": {"current_scene": "博丽神社", "is_dead": False, "health": 100},
                "time": {"current_day": 1, "current_hour": 14.0, "chapter_time_remaining": 72},
                "player_state": {"灵力": 80, "体力": 90, "疲劳": 10, "受伤": 0},
                "inventory_state": {"items": [], "currency": 100, "equipped": []},
                "relationships_map": {"博丽灵梦": {"level": "友好", "affinity": 60}},
                "conversation_history": [],
                "unlocked_locations": {"博丽神社": {"status": "entered"}},
                "agent_state": default_agent_state(),
            }
            ensure_incident_state(char)
            tasks = {
                "active_tasks": [{
                    "id": "main_touhou_rift_01",
                    "name": "调查结界裂隙",
                    "description": "修复博丽神社结界裂隙",
                    "priority": 10,
                }],
                "completed_tasks": [],
            }
            records = {
                "npc_reimu": {
                    "id": "npc_reimu",
                    "name": "博丽灵梦",
                    "profile": {
                        "identity": "博丽神社巫女",
                        "species": "人类",
                        "ability": "在空中飞翔程度的能力",
                        "speech_style": "慵懒直率",
                        "faction": "博丽神社",
                    },
                }
            }
            turn = TurnInput(
                character_id="r3-adv4-collab",
                kind="environment",
                scene="博丽神社",
                player_name="测试旅人",
                action_text="与灵梦联手完成博丽大结界裂隙封印",
                scene_npcs=[records["npc_reimu"]],
                turn_id="adv4-host-res",
            )
            ctx = TurnContext(turn=turn, character=char, tasks=tasks, base_character_revision=0, base_tasks_revision=0)

            async def fake_generate(prompt, temperature):
                if "独立的人物" in prompt:
                    return json.dumps({
                        "commands": [{"kind": "speak", "text": "封印成了，这下终于能松口气。", "target_id": "@player"}]
                    }, ensure_ascii=False)
                return json.dumps({
                    "description": "在众人的配合下，大结界裂隙彻底合拢。",
                    "cited_event_ids": [],
                    "task_updates": [{
                        "action": "complete",
                        "task_id": "main_touhou_rift_01",
                        "info": "异变彻底平息",
                    }],
                    "new_location": None,
                    "open_event": None,
                }, ensure_ascii=False)

            with patch.object(turn_workflow, "CHECKPOINT_PATH", db_path):
                runtime = NPCRuntime("adv4-collab", AgentLimits(max_tokens=500000, max_requests=10), path=db_path, generate=fake_generate)
                try:
                    result, _candidate = await agent_scheduler.run_agent_turn(
                        ctx,
                        runtime=runtime,
                        records=records,
                        present_ids=["npc_reimu"],
                        world_entries=[],
                        persist=False,
                    )
                finally:
                    await turn_workflow.close_workflow_runtime(db_path)

            self.assertIn("incident_resolution", result)
            self.assertIn("new_aya_news", result)
            self.assertTrue(result["new_aya_news"]["headline"].startswith("【号外】"))
            self.assertTrue(result["new_aya_news"]["trigger_key"].startswith("resolved:"))


if __name__ == "__main__":
    unittest.main()
