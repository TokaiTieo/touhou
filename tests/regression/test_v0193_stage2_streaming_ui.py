"""Regression tests for v0.19.3 Stage 2:
- Collaborative & Retrieval full streaming output (incremental as_completed agent_event + token streaming)
- Stream capability fallback detection & caching when a provider rejects stream=True
- Abort / cancellation safety leaving zero half-committed save state
- v0.19.3 release metadata consistency while keeping save_schema=14 and content_schema=8 unchanged
"""

import asyncio
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def _auth_headers() -> dict:
    from backend.security import SESSION_TOKEN, TOKEN_HEADER

    return {TOKEN_HEADER: SESSION_TOKEN}


def _npc_fixture(count: int = 2) -> dict:
    return {
        f"npc_stage2_{i}": {
            "id": f"npc_stage2_{i}",
            "name": f"同行者{i}",
            "profile": {"identity": "幻想乡访客"},
        }
        for i in range(count)
    }


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class TestStreamCapabilityFallback(unittest.TestCase):
    def setUp(self):
        from backend.services.ai_provider_service import clear_capability_fallbacks

        clear_capability_fallbacks()

    def tearDown(self):
        from backend.services.ai_provider_service import clear_capability_fallbacks

        clear_capability_fallbacks()

    def test_detect_unsupported_stream_capability(self):
        from backend.services.ai_provider_service import detect_unsupported_capability

        class FakeStreamError(Exception):
            status_code = 400

        err = FakeStreamError("Unsupported parameter: 'stream' is not supported by this model")
        self.assertEqual(
            detect_unsupported_capability(err, {"model": "o1-preview", "stream": True}),
            "stream",
        )
        self.assertIsNone(
            detect_unsupported_capability(err, {"model": "o1-preview", "stream": False}),
        )

    def test_sync_stream_falls_back_to_non_stream_and_caches_capability(self):
        from backend.services.ai_provider_service import is_capability_unsupported
        from backend.services.ai_service import AIService

        service = AIService()
        service.set_provider("http://127.0.0.1:11434/v1", ["nostream-model"], "nostream-model")

        calls = []

        class StreamUnsupportedError(Exception):
            status_code = 400

        class FakeCompletions:
            def create(self, **kwargs):
                calls.append(kwargs)
                if kwargs.get("stream"):
                    raise StreamUnsupportedError("Unsupported parameter: 'stream' is not supported")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"description":"回退非流式正文"}'))],
                    usage=SimpleNamespace(
                        prompt_tokens=100,
                        completion_tokens=20,
                        total_tokens=120,
                        prompt_tokens_details=SimpleNamespace(cached_tokens=80),
                    ),
                )

        fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
        with (
            mock.patch("backend.services.ai_service.E2E_MOCK_AI", False),
            mock.patch.object(service, "_current_client", return_value=fake_client),
        ):
            chunks_first = list(service.stream("测试提示", 0.5))
            self.assertEqual("".join(chunks_first), '{"description":"回退非流式正文"}')
            self.assertTrue(is_capability_unsupported("http://127.0.0.1:11434/v1", "nostream-model", "stream"))
            self.assertEqual(service.last_usage.get("cached_tokens"), 80)

            calls_before = len(calls)
            chunks_second = list(service.stream("第二次测试", 0.5))
            self.assertEqual("".join(chunks_second), '{"description":"回退非流式正文"}')
            # Second call should skip stream=True directly thanks to cached capability
            self.assertEqual(len(calls) - calls_before, 1)
            self.assertFalse(calls[-1].get("stream", False))

    def test_async_native_stream_falls_back_to_non_stream_and_emits_chunk(self):
        from backend.services.ai_provider_service import is_capability_unsupported
        from backend.services.ai_service import AIService

        service = AIService()
        service.set_provider("http://127.0.0.1:11434/v1", ["async-nostream"], "async-nostream")

        class StreamUnsupportedError(Exception):
            status_code = 422

        calls = []

        class FakeAsyncCompletions:
            async def create(self, **kwargs):
                calls.append(kwargs)
                if kwargs.get("stream"):
                    raise StreamUnsupportedError("Invalid parameter: 'stream' is not allowed")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"description":"异步回退正文"}'))],
                    usage=SimpleNamespace(
                        prompt_tokens=60,
                        completion_tokens=15,
                        total_tokens=75,
                        prompt_cache_hit_tokens=45,
                    ),
                )

        fake_async_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeAsyncCompletions()))
        emitted = []

        async def _run():
            with mock.patch.object(service, "_get_async_client", return_value=(fake_async_client, True)):
                return await service._acall_native_capture(
                    "测试异步流式回退",
                    0.5,
                    on_chunk=emitted.append,
                )

        content, usage, error, _runtime = asyncio.run(_run())
        self.assertEqual(error, {})
        self.assertEqual(content, '{"description":"异步回退正文"}')
        self.assertEqual("".join(emitted), '{"description":"异步回退正文"}')
        self.assertEqual(usage.get("cached_tokens"), 45)
        self.assertTrue(is_capability_unsupported("http://127.0.0.1:11434/v1", "async-nostream", "stream"))
        self.assertGreaterEqual(len(calls), 2)
        self.assertFalse(calls[-1].get("stream", False))


class TestCollaborativeAndRetrievalStreaming(unittest.IsolatedAsyncioTestCase):
    async def test_collaborative_emits_incremental_agent_events_as_completed(self):
        from backend.services.agent_contracts import default_agent_state
        from backend.services.agent_scheduler import run_agent_turn
        from backend.services.ai_service import reset_stream_context, set_stream_context
        from backend.services.npc_agent_runtime import NPCRuntime
        from backend.services.turn_models import TurnContext, TurnInput

        records = _npc_fixture(2)
        slow_released = asyncio.Event()
        stream_events: list[tuple[str, dict]] = []

        def on_event(name: str, payload: dict):
            stream_events.append((name, payload))
            if name == "agent_event" and payload.get("event", {}).get("actor_id") == "npc_stage2_0":
                slow_released.set()

        async def fake_generate(prompt: str, temperature: float = 0.65):
            if "同行者0" in prompt and '"commands"' in prompt:
                await asyncio.sleep(0.01)
                return json.dumps({
                    "commands": [{"kind": "speak", "target_id": "@player", "text": "快手先开口。"}]
                }, ensure_ascii=False)
            if "同行者1" in prompt and '"commands"' in prompt:
                await asyncio.wait_for(slow_released.wait(), timeout=2.0)
                return json.dumps({
                    "commands": [{"kind": "speak", "target_id": "@player", "text": "慢手后回应。"}]
                }, ensure_ascii=False)
            payload = json.loads(prompt[prompt.rfind("\n{") + 1:])
            event_ids = [ev["id"] for ev in payload.get("publication", {}).get("npc_decisions", [])]
            return json.dumps({
                "description": "二人相继开口，神社庭院微风拂过。",
                "cited_event_ids": event_ids,
            }, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as tmp:
            runtime = NPCRuntime("stage2-as-completed", path=Path(tmp) / "cp.sqlite", generate=fake_generate, checkpoint=False)
            turn = TurnInput(
                kind="environment",
                character_id="char_stage2",
                turn_id="turn_stage2_fast_slow",
                scene="博丽神社",
                player_name="旅人",
                action_text="向同行者0和同行者1问好",
                scene_npcs=list(records.values()),
            )
            character = {
                "character_id": "char_stage2",
                "profile": {"name": "旅人"},
                "current_location": "博丽神社",
                "time": {"current_day": 1, "current_hour": 9},
                "agent_state": default_agent_state(),
            }
            ctx = TurnContext(turn=turn, character=character, tasks={})
            token = set_stream_context(lambda _chunk: None, threading.Event(), on_event=on_event)
            try:
                result, _candidate = await run_agent_turn(
                    ctx,
                    runtime=runtime,
                    records=records,
                    present_ids=list(records),
                    world_entries=[],
                    persist=False,
                )
            finally:
                reset_stream_context(token)

        self.assertTrue(slow_released.is_set(), "Fast NPC agent_event must emit before slow NPC finishes")
        agent_events = [p["event"]["actor_id"] for n, p in stream_events if n == "agent_event"]
        self.assertEqual(agent_events, ["npc_stage2_0", "npc_stage2_1"])
        status_states = [p.get("state") for n, p in stream_events if n == "status"]
        self.assertIn("npc_deciding", status_states)
        self.assertIn("host_narrating", status_states)
        self.assertLess(status_states.index("npc_deciding"), status_states.index("host_narrating"))
        self.assertEqual(len(result.get("agent_events", [])), 2)

    async def test_collaborative_cancellation_aborts_cleanly_without_commit(self):
        from backend.services.agent_contracts import default_agent_state
        from backend.services.agent_scheduler import run_agent_turn
        from backend.services.npc_agent_runtime import NPCRuntime
        from backend.services.turn_models import TurnContext, TurnInput

        records = _npc_fixture(2)
        started = asyncio.Event()

        async def blocking_generate(prompt: str, temperature: float = 0.65):
            started.set()
            await asyncio.sleep(30)
            return "{}"

        with tempfile.TemporaryDirectory() as tmp:
            runtime = NPCRuntime("stage2-cancel", path=Path(tmp) / "cp.sqlite", generate=blocking_generate, checkpoint=False)
            turn = TurnInput(
                kind="environment",
                character_id="char_cancel",
                turn_id="turn_stage2_cancel",
                scene="博丽神社",
                player_name="旅人",
                action_text="向同行者0和同行者1打招呼",
                scene_npcs=list(records.values()),
            )
            character = {
                "character_id": "char_cancel",
                "profile": {"name": "旅人"},
                "current_location": "博丽神社",
                "time": {"current_day": 1, "current_hour": 9},
                "conversation_history": [],
                "agent_state": default_agent_state(),
            }
            before = copy.deepcopy(character)
            ctx = TurnContext(turn=turn, character=character, tasks={})
            task = asyncio.create_task(
                run_agent_turn(
                    ctx,
                    runtime=runtime,
                    records=records,
                    present_ids=list(records),
                    world_entries=[],
                    persist=False,
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(character["conversation_history"], before["conversation_history"])
            with runtime.ledger.connect() as conn:
                row = conn.execute("SELECT status FROM agent_turns WHERE scope=?", (runtime.ledger.scope,)).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "cancelled")


class TestRetrievalAndCollaborativeSseRoutes(unittest.TestCase):
    def test_retrieval_and_collaborative_stream_sse_tokens_and_phases(self):
        from backend.api import app

        with (
            mock.patch("backend.services.ai_service.E2E_MOCK_AI", True),
            TestClient(app) as client,
        ):
            created = client.post(
                "/api/ghost/create_character",
                headers=_auth_headers(),
                json={
                    "profile": {
                        "name": "流式测试旅人",
                        "age": 20,
                        "gender": "女",
                        "identity": "外来者",
                        "starting_location": "博丽神社",
                    }
                },
            )
            self.assertEqual(created.status_code, 200)
            char_id = created.json()["character_id"]
            try:
                # 1. Retrieval mode streaming over /environment_interact_stream
                mode_res = client.post(
                    "/api/ghost/agent_mode",
                    headers=_auth_headers(),
                    json={"character_id": char_id, "mode": "retrieval"},
                )
                self.assertEqual(mode_res.status_code, 200)
                stream_res = client.post(
                    "/api/ghost/environment_interact_stream",
                    headers=_auth_headers(),
                    json={
                        "character_id": char_id,
                        "chapter_index": 1,
                        "scene": "博丽神社",
                        "player_name": "流式测试旅人",
                        "user_input": {"action": "观察神社鸟居前的落叶", "speech": ""},
                        "history": [],
                        "scene_npcs": [],
                    },
                )
                self.assertEqual(stream_res.status_code, 200)
                events = _parse_sse(stream_res.text)
                names = [name for name, _ in events]
                self.assertIn("token", names, f"Expected streamed token events in retrieval mode, got {names}")
                self.assertIn("result", names)
                status_states = [p.get("state") for n, p in events if n == "status"]
                self.assertIn("retrieving", status_states)
                self.assertIn("generating", status_states)
                result_payload = next(p for n, p in events if n == "result")
                self.assertEqual(result_payload.get("agent_turn", {}).get("mode"), "retrieval")
                streamed_text = "".join(p.get("text", "") for n, p in events if n == "token")
                self.assertTrue(streamed_text.strip())

                # 2. Retrieval mode 1v1 dialogue streaming over /npc_dialogue_stream
                dlg_res = client.post(
                    "/api/ghost/npc_dialogue_stream",
                    headers=_auth_headers(),
                    json={
                        "character_id": char_id,
                        "chapter_index": 1,
                        "scene": "博丽神社",
                        "player_name": "流式测试旅人",
                        "npc_id": "npc_reimu",
                        "npc_name": "博丽灵梦",
                        "user_input": "【动作】轻叩赛钱箱\n【语言】\"今天神社安静吗？\"",
                        "is_greeting": False,
                        "is_continue": False,
                        "history": [],
                        "scene_npcs": [{"id": "npc_reimu", "name": "博丽灵梦"}],
                    },
                )
                self.assertEqual(dlg_res.status_code, 200)
                dlg_events = _parse_sse(dlg_res.text)
                self.assertIn("token", [n for n, _ in dlg_events])
                dlg_result = next(p for n, p in dlg_events if n == "result")
                self.assertEqual(dlg_result.get("agent_turn", {}).get("mode"), "retrieval")

                # 3. Collaborative mode streaming emits agent_event + host tokens
                collab_mode = client.post(
                    "/api/ghost/agent_mode",
                    headers=_auth_headers(),
                    json={"character_id": char_id, "mode": "collaborative"},
                )
                self.assertEqual(collab_mode.status_code, 200)
                collab_res = client.post(
                    "/api/ghost/environment_interact_stream",
                    headers=_auth_headers(),
                    json={
                        "character_id": char_id,
                        "chapter_index": 1,
                        "scene": "博丽神社",
                        "player_name": "流式测试旅人",
                        "user_input": {"action": "向博丽灵梦问好", "speech": "你好"},
                        "history": [],
                        "scene_npcs": [{"id": "npc_reimu", "name": "博丽灵梦"}],
                    },
                )
                self.assertEqual(collab_res.status_code, 200)
                collab_events = _parse_sse(collab_res.text)
                collab_names = [n for n, _ in collab_events]
                self.assertIn("agent_event", collab_names)
                self.assertIn("token", collab_names)
                self.assertIn("result", collab_names)
                self.assertLess(collab_names.index("agent_event"), collab_names.index("result"))
            finally:
                client.delete(f"/api/ghost/character/{char_id}", headers=_auth_headers())


class TestSettingsContractsStage2(unittest.TestCase):
    def test_get_api_key_exposes_origin_mismatch_and_local_keyless_auth_mode(self):
        from backend.api import app
        from backend.services.ai_service import ai_service

        saved_state = (
            ai_service.base_url,
            list(ai_service.available_models),
            ai_service.model,
            ai_service._api_key,
            ai_service._has_key,
            ai_service._key_origin,
        )
        try:
            with TestClient(app) as client:
                # 1. Matching key origin -> origin_mismatch=False, ai_ready=True, auth_mode="api_key"
                ai_service.set_provider("https://api.deepseek.com", ["deepseek-v4-flash"], "deepseek-v4-flash")
                ai_service.set_api_key("sk-stage2-test-key", origin_url="https://api.deepseek.com")
                with mock.patch("backend.routes.settings.load_secret", return_value="sk-stage2-test-key"):
                    res_ok = client.get("/api/ghost/get_api_key", headers=_auth_headers())
                self.assertEqual(res_ok.status_code, 200)
                body_ok = res_ok.json()
                self.assertIn("origin_mismatch", body_ok)
                self.assertFalse(body_ok["origin_mismatch"])
                self.assertTrue(body_ok["ai_ready"])
                self.assertEqual(body_ok["auth_mode"], "api_key")

                # 2. Switch provider URL without rebinding stored key -> origin_mismatch=True, ai_ready=False
                ai_service.set_provider("https://api.openai.com/v1", ["gpt-4o-mini"], "gpt-4o-mini")
                with mock.patch("backend.routes.settings.load_secret", return_value="sk-stage2-test-key"):
                    res_mm = client.get("/api/ghost/get_api_key", headers=_auth_headers())
                self.assertEqual(res_mm.status_code, 200)
                body_mm = res_mm.json()
                self.assertTrue(body_mm["origin_mismatch"])
                self.assertFalse(body_mm["ai_ready"])
                self.assertEqual(body_mm["auth_mode"], "unconfigured")

                # 3. Keyless local provider (no stored key) -> auth_mode="local_keyless", origin_mismatch=False
                ai_service._api_key = ""
                ai_service._has_key = False
                ai_service._key_origin = None
                ai_service.set_provider("http://127.0.0.1:11434/v1", ["qwen2.5:14b"], "qwen2.5:14b")
                with (
                    mock.patch("backend.routes.settings.load_secret", return_value=""),
                    mock.patch("backend.routes.settings.DEEPSEEK_API_KEY", ""),
                ):
                    res_local = client.get("/api/ghost/get_api_key", headers=_auth_headers())
                    res_presets = client.get("/api/ghost/provider/presets", headers=_auth_headers())
                self.assertEqual(res_local.status_code, 200)
                self.assertEqual(res_presets.status_code, 200)
                self.assertEqual(res_local.json()["auth_mode"], "local_keyless")
                self.assertTrue(res_local.json()["ai_ready"])
                self.assertFalse(res_local.json()["origin_mismatch"])
                self.assertEqual(res_presets.json()["auth_mode"], "local_keyless")
                self.assertTrue(res_presets.json()["ai_ready"])
        finally:
            base_url, avail_models, current_model, api_key, has_key, key_origin = saved_state
            ai_service.set_provider(base_url, avail_models, current_model)
            ai_service._api_key = api_key
            ai_service._has_key = has_key
            ai_service._key_origin = key_origin


class TestReleaseMetadataV0193(unittest.TestCase):
    def test_v0193_metadata_consistent_and_schemas_preserved(self):
        version = json.loads((REPO_ROOT / "version.json").read_text(encoding="utf-8"))
        pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((REPO_ROOT / "package-lock.json").read_text(encoding="utf-8"))
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        updatelog = (REPO_ROOT / "updatelog.md").read_text(encoding="utf-8")

        self.assertEqual(version["version"], pkg["version"])
        self.assertEqual(version["display_version"], f"v{version['version']}")
        self.assertEqual(version["save_schema"], 14)
        self.assertEqual(version["content_schema"], 8)
        self.assertEqual(lock["version"], version["version"])
        self.assertEqual(lock["packages"][""]["version"], version["version"])
        self.assertIn(version["display_version"], readme)
        self.assertIn("## v0.19.3", changelog)
        self.assertIn("### v0.19.3", updatelog)


if __name__ == "__main__":
    unittest.main()
