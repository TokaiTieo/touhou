"""Regression and adversarial boundary tests for Round 2 P0 fixes (E-P0-1..5 & G-P0-1..4)."""

import asyncio
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import world_manager
from backend.routes import system as system_route
from backend.services import agent_scheduler
from backend.services.agent_contracts import compact_host_schema, compact_proposal_schema
from backend.services.ai_service import reset_stream_context, set_stream_context
from backend.services.campaign_service import _start_repeat_cycle, enter_peace_mode
from backend.services.game_rules import (
    STAT_SOFT_CAP,
    is_battle_action,
    preview_turn_ruling,
    resolve_turn_rules,
)
from backend.services.incident_service import (
    advance_incident_state,
    build_chronicle_summary,
    hold_incident_banquet,
    load_incident_definitions,
    sync_incident_from_tasks,
)
from backend.services.npc_agent_runtime import NPCRuntime, npc_prompt
from backend.services.npc_content_service import backfill_bundled_npc_fields
from backend.services.progression_service import ensure_inventory_state, perform_inventory_action
from backend.services.relationship_service import (
    get_current_relationships,
    rollback_relationships_to_hour,
    update_relationships,
)
from backend.services.turn_history_service import append_turn_history
from backend.services.turn_models import TurnContext, TurnInput
from backend.services.turn_service import apply_task_updates
from backend.services.world_economy_service import (
    get_world_services_view,
    perform_travel,
    perform_world_service_action,
    recover_from_defeat,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BUNDLED_WORLD = REPO_ROOT / "worlds" / "world_touhou"


def _get_test_client():
    from backend.api import app
    from backend.security import SESSION_TOKEN
    return TestClient(app), {"X-Touhou-Token": SESSION_TOKEN}


class EngineeringP0Tests(unittest.TestCase):
    """Covers E-P0-1, E-P0-2, E-P0-3, E-P0-4, and E-P0-5."""

    def test_ep01_upgrade_sync_backfills_missing_fields_without_overwriting_custom_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            worlds = Path(tmp) / "worlds"
            installed = worlds / "world_touhou"
            (installed / "npcs").mkdir(parents=True)
            (installed / "locations").mkdir(parents=True)

            # Seed an older desktop install with missing Phase 2 NPC metadata + a custom edit
            for rel in ("locations/location_base.json", "timeline.json", "worldview.txt"):
                dst = installed / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((BUNDLED_WORLD / rel).read_bytes())
            bundled_npcs = json.loads((BUNDLED_WORLD / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))
            old_npcs = copy.deepcopy(bundled_npcs)
            reimu = next(n for n in old_npcs["npcs"] if n["name"] == "博丽灵梦")
            reimu["profile"].pop("species", None)
            reimu["profile"]["ability"] = ""
            reimu["profile"]["speech_style"] = "玩家自定义灵梦口癖"
            reimu.pop("avatar_url", None)
            (installed / "npcs" / "npc_index.json").write_text(
                json.dumps(old_npcs, ensure_ascii=False), encoding="utf-8"
            )

            # Seed older events.json missing activity_id on an existing event + custom title
            bundled_events = json.loads((BUNDLED_WORLD / "events.json").read_text(encoding="utf-8-sig"))
            old_events = copy.deepcopy(bundled_events)
            target_ev = next(
                ev for ev in old_events.get("personal_events", [])
                if isinstance(ev, dict) and ev.get("activity_id")
            )
            expected_activity_id = target_ev["activity_id"]
            target_ev.pop("activity_id", None)
            target_ev["title"] = "玩家自定义事件标题"
            (installed / "events.json").write_text(
                json.dumps(old_events, ensure_ascii=False), encoding="utf-8"
            )

            # Seed older life_content.json missing festivals
            old_life = {"npc_traits": {}, "plans": {}, "activities": [], "festivals": []}
            (installed / "life_content.json").write_text(
                json.dumps(old_life, ensure_ascii=False), encoding="utf-8"
            )
            (worlds / "worlds_index.json").write_text("{}", encoding="utf-8")

            world_manager.invalidate_world_sync_cache()
            with patch.object(world_manager, "WORLDS_DIR", worlds):
                world_manager.ensure_worlds_available()

                # Check NPC backfill: missing fields filled, custom speech_style preserved
                upgraded_npcs = json.loads((installed / "npcs" / "npc_index.json").read_text(encoding="utf-8"))
                reimu_after = next(n for n in upgraded_npcs["npcs"] if n["name"] == "博丽灵梦")
                self.assertTrue(reimu_after["profile"].get("species"))
                self.assertTrue(reimu_after["profile"].get("ability"))
                self.assertEqual(reimu_after["profile"]["speech_style"], "玩家自定义灵梦口癖")

                # Check events.json backfill: activity_id backfilled, custom title preserved
                upgraded_events = json.loads((installed / "events.json").read_text(encoding="utf-8"))
                ev_after = next(ev for ev in upgraded_events["personal_events"] if ev.get("id") == target_ev["id"])
                self.assertEqual(ev_after.get("activity_id"), expected_activity_id)
                self.assertEqual(ev_after.get("title"), "玩家自定义事件标题")

                # Check life_content.json merged bundled festivals & activities
                upgraded_life = json.loads((installed / "life_content.json").read_text(encoding="utf-8"))
                self.assertGreater(len(upgraded_life.get("festivals", [])), 0)
                self.assertGreater(len(upgraded_life.get("activities", [])), 0)

                # Once-guard: second call without force skips re-syncing
                with patch.object(world_manager, "_merge_bundled_content") as merge_mock:
                    world_manager.ensure_worlds_available()
                    merge_mock.assert_not_called()
                    # After invalidation, sync runs again
                    world_manager.invalidate_world_sync_cache()
                    world_manager.ensure_worlds_available()
                    self.assertTrue(merge_mock.called)

                # Direct backfill helper is idempotent once fields are present
                self.assertFalse(
                    backfill_bundled_npc_fields(BUNDLED_WORLD, installed, world_manager._atomic_json_write)
                )

    def test_ep02_pydantic_validation_blocks_negative_and_malformed_inputs(self):
        client, headers = _get_test_client()

        # Negative / zero / excessive / non-integer amount -> 422
        for bad_amount in (-1000, 0, 500, "not-a-number"):
            resp = client.post(
                "/api/ghost/world_service_action",
                json={"character_id": "test", "action": "shrine_donate", "amount": bad_amount},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 422, f"Expected 422 for amount={bad_amount}")

        # Invalid action literal -> 422
        resp = client.post(
            "/api/ghost/world_service_action",
            json={"character_id": "test", "action": "infinite_money", "amount": 10},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 422)

        # Invalid incident_command action -> 422
        resp = client.post(
            "/api/ghost/incident_command",
            json={"character_id": "test", "action": "drop_all"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 422)

        # Empty travel target_scene -> 422
        resp = client.post(
            "/api/ghost/travel",
            json={"character_id": "test", "target_scene": "   "},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 422)

        # Non-dict add_npc -> 422
        resp = client.post(
            "/api/ghost/add_npc",
            json={"npc": "not-a-dict"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 422)

        # Invalid recover_defeat destination -> 422
        resp = client.post(
            "/api/ghost/recover_defeat",
            json={"character_id": "test", "destination": "月之都"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 422)

        # Missing character_id on aya_news/read -> 422
        resp = client.post("/api/ghost/aya_news/read", json={}, headers=headers)
        self.assertEqual(resp.status_code, 422)

    def test_ep03_bgm_mount_manifest_removes_untokenized_api_root_and_persists_cards(self):
        client, headers = _get_test_client()

        with tempfile.TemporaryDirectory() as tmp:
            bgm_dir = Path(tmp) / "bgm"
            bgm_dir.mkdir()
            (bgm_dir / "hakurei.ogg").write_bytes(b"OggS-fake-audio")
            (bgm_dir / "secret.txt").write_text("do-not-serve", encoding="utf-8")

            with patch.object(system_route, "DATA_DIR", Path(tmp)):

                # Untokenized GET /api/ must no longer return raw index.html
                api_root = client.get("/api/", headers=headers)
                self.assertEqual(api_root.status_code, 404)

                # Manifest discovers .ogg track and ignores .txt
                manifest = client.get("/api/bgm/manifest", headers=headers)
                self.assertEqual(manifest.status_code, 200)
                tracks = manifest.json().get("tracks", {})
                self.assertEqual(tracks.get("hakurei"), "/bgm/hakurei.ogg")
                self.assertNotIn("secret", tracks)

                # /bgm/ serves audio with Cache-Control
                audio_resp = client.get("/bgm/hakurei.ogg")
                self.assertEqual(audio_resp.status_code, 200)
                self.assertEqual(audio_resp.content, b"OggS-fake-audio")
                self.assertIn("max-age=", audio_resp.headers.get("cache-control", ""))

                # Path traversal & non-audio extension rejected
                self.assertIn(client.get("/bgm/secret.txt").status_code, (400, 404))
                self.assertIn(client.get("/bgm/..%2Fsecret.txt").status_code, (400, 404))

        # Turn history card persistence (spellcard + incident cards)
        character = {
            "character_id": "card-persist-1",
            "timeline_epoch": "ep1",
            "time": {"current_day": 1, "current_hour": 10},
            "conversation_history": [],
        }
        turn = TurnInput(
            kind="npc_dialogue",
            character_id="card-persist-1",
            scene="博丽神社",
            player_name="旅人",
            action_text="展开符卡对决",
            npc_id="npc_reimu",
            npc_name="博丽灵梦",
            record_history=True,
            turn_id="turn-card-1",
        )
        ctx = TurnContext(turn=turn, character=character, tasks={"active_tasks": [], "completed_tasks": []})
        result = {
            "description": "弹幕在神社上空绽放。",
            "spellcard_result": {
                "opponent": "博丽灵梦",
                "spellcard_name": "梦想封印",
                "outcome": "胜利",
                "phase": 3,
                "max_phases": 3,
                "tactic": "final",
                "active_traits": ["稳定展开"],
                "metrics": {"accuracy": 88.5, "graze_count": 12},
            },
            "incident_resolution": {
                "status": "resolved",
                "title": "结界裂隙异变",
                "path_title": "符卡退治",
                "summary": "异变圆满平息",
                "aftermath": "结界恢复平静",
            },
        }
        append_turn_history(ctx, result)
        assistant_msg = next(m for m in character["conversation_history"] if m["role"] == "assistant")
        self.assertEqual(assistant_msg["npc_id"], "npc_reimu")
        self.assertEqual(assistant_msg["cards"]["spellcard"]["spellcard_name"], "梦想封印")
        self.assertEqual(assistant_msg["cards"]["incident"]["title"], "结界裂隙异变")

        # Verify frontend audio manifest check & history card/avatar restoration
        audio_js = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        self.assertIn("/api/bgm/manifest", audio_js)
        session_js = (REPO_ROOT / "js" / "ghost" / "core" / "session.js").read_text(encoding="utf-8")
        self.assertIn("npcAvatarMap", session_js)
        self.assertIn("msg.cards?.spellcard", session_js)
        self.assertIn("msg.cards?.incident", session_js)

    def test_ep04_multiday_relationships_fullwidth_parens_priority_and_delete_history_resurrect(self):
        # 1. Multi-day relationship history ordering (Day 2 hour 6 > Day 1 hour 22)
        char = {
            "character_id": "rel-day-1",
            "time": {"current_day": 1, "current_hour": 22},
            "relationships_history": [],
            "player_state": {},
        }
        update_relationships(char, "博丽灵梦:友好(第一天夜晚帮忙)", current_hour=22)
        char["time"] = {"current_day": 2, "current_hour": 6}
        update_relationships(char, "博丽灵梦:信赖（第二天清晨一起解决异变）", current_hour=6)

        history = char["relationships_history"]
        self.assertEqual(len(history), 2)
        # Day 2 hour 6 (abs=30) must be index 0 (newest), ahead of Day 1 hour 22 (abs=22)
        self.assertEqual(history[0]["day"], 2)
        self.assertEqual(history[0]["hour"], 6)
        self.assertEqual(history[0]["absolute_hour"], 30.0)
        self.assertEqual(history[1]["absolute_hour"], 22.0)
        # Fullwidth parentheses update accepted!
        self.assertIn("第二天清晨一起解决异变", char["relationships_map"]["博丽灵梦"])

        # Rebuilding from history picks Day 2 hour 6, not Day 1 hour 22
        char.pop("relationships_map", None)
        rebuilt = get_current_relationships(char)
        self.assertIn("第二天清晨一起解决异变", rebuilt)

        # Rollback to Day 1 hour 22 restores Day 1 entry cleanly
        rollback_relationships_to_hour(char, 22, target_day=1)
        self.assertEqual(len(char["relationships_history"]), 1)
        self.assertIn("第一天夜晚帮忙", char["relationships_map"]["博丽灵梦"])

        # 2. Malformed LLM priority values do not crash apply_task_updates
        tasks_data = {"active_tasks": [], "completed_tasks": []}
        changed = apply_task_updates(
            tasks_data,
            [
                {"action": "add", "task_id": "t_none", "name": "空优先级", "info": "a", "priority": None},
                {"action": "add", "task_id": "t_str", "name": "文字优先级", "info": "b", "priority": "high"},
                {"action": "add", "task_id": "t_bool", "name": "布尔优先级", "info": "c", "priority": True},
                {"action": "add", "task_id": "t_huge", "name": "超大优先级", "info": "d", "priority": 9999},
                {"action": "update_priority", "task_id": "t_str", "priority": "urgent"},
            ],
        )
        self.assertTrue(changed)
        by_id = {t["id"]: t["priority"] for t in tasks_data["active_tasks"]}
        self.assertEqual(by_id["t_none"], 100)
        self.assertEqual(by_id["t_str"], 100)
        self.assertEqual(by_id["t_bool"], 100)
        self.assertEqual(by_id["t_huge"], 1000)

        # 3. delete_history persists resurrection on backend when deleting death message
        from backend.routes import records as records_route

        dead_char = {
            "character_id": "dead-hist-1",
            "profile": {"name": "旅人"},
            "status": {"current_scene": "博丽神社", "is_dead": True, "death_cause": "重伤倒下", "health": 0},
            "player_state": {"受伤": 100, "疲劳": 40, "灵力": 20},
            "time": {"current_day": 1, "current_hour": 12},
            "conversation_history": [
                {"message_id": "m1", "role": "user", "speaker": "旅人", "content": "前进", "is_dead": False},
                {"message_id": "m2", "role": "assistant", "speaker": "旁白", "content": "倒下", "is_dead": True},
            ],
        }
        tasks_stub = {"active_tasks": [], "completed_tasks": []}

        async def fake_exec(cid, op_id, payload, fn):
            return await fn(dead_char, tasks_stub)

        with patch.object(records_route, "execute_character_command", side_effect=fake_exec):
            req = records_route.DeleteHistoryRequest(character_id="dead-hist-1", from_index=1, message_id="m2")
            res = asyncio.run(records_route.delete_history(req))
        self.assertFalse(res["is_dead"])
        self.assertFalse(dead_char["status"]["is_dead"])
        self.assertIsNone(dead_char["status"]["death_cause"])
        self.assertEqual(dead_char["player_state"]["受伤"], 85)
        self.assertGreater(dead_char["status"]["health"], 0)

        # 4. Frontend nested lock fix & switchScene dialogue cleanup checks
        dialogue_js = (REPO_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        finally_pos = dialogue_js.index("} finally {")
        followup_pos = dialogue_js.index("if (shouldTriggerEnvFollowup")
        self.assertGreater(followup_pos, finally_pos)
        location_js = (REPO_ROOT / "js" / "ghost" / "modules" / "location.js").read_text(encoding="utf-8")
        self.assertIn("state.isInDialogue = false", location_js)

    def test_ep05_compact_system_helper_and_single_call_validate_character(self):
        from backend.routes import character as char_route
        from backend.routes import ghost as ghost_route

        # 1. validate_character rejects junk locally with 0 LLM calls
        with patch.object(char_route, "call_ai_async", new_callable=AsyncMock) as mock_ai:
            for bad in ("", "   ", "a", "啊", "aaaaaa", "哈哈哈", "111111"):
                res = asyncio.run(char_route.validate_character({"user_input": bad}))
                self.assertFalse(res["valid"], f"Expected invalid for {bad!r}")
            mock_ai.assert_not_called()

            # Valid description invokes LLM EXACTLY ONCE
            mock_ai.return_value = json.dumps({
                "suggested_profile": {
                    "name": "雾野青叶",
                    "age": 18,
                    "gender": "女",
                    "identity": "外界误入的绘师",
                    "appearance": "黑发青衣",
                    "personality": "冷静好奇",
                    "background": "随手绘卷踏入博丽神社的外界来客。",
                }
            }, ensure_ascii=False)
            res = asyncio.run(char_route.validate_character({"user_input": "一名携带画卷误入幻想乡的外界绘师"}))
            self.assertTrue(res["valid"])
            self.assertEqual(mock_ai.await_count, 1)
            self.assertEqual(res["suggested_profile"]["name"], "雾野青叶")

        # 2. system_helper retrieves compact top-8 NPCs & top-5 locations (<10k chars vs >100k before)
        captured_prompts = []

        async def fake_helper_ai(prompt, temperature=0.7):
            captured_prompts.append(prompt)
            return json.dumps({"description": "咲夜通常在红魔馆大厅。", "task_generated": False, "task": None}, ensure_ascii=False)

        with patch.object(ghost_route, "call_ai_async", side_effect=fake_helper_ai), \
             patch.object(ghost_route, "load_character", return_value=None), \
             patch.object(ghost_route, "load_tasks", return_value={"active_tasks": []}):
            req = ghost_route.SystemHelperRequest(
                character_id="",
                query="红魔馆的十六夜咲夜擅长什么能力？",
                player_name="旅人",
                player_identity="外界来客",
                current_scene="博丽神社",
            )
            res = asyncio.run(ghost_route.system_helper(req))
        self.assertIn("咲夜", res["description"])
        self.assertEqual(len(captured_prompts), 1)
        prompt = captured_prompts[0]
        self.assertLess(len(prompt), 10000, f"Prompt should be compact, got {len(prompt)} chars")
        self.assertIn("十六夜咲夜", prompt)
        self.assertIn("红魔馆", prompt)


class GameplayP0Tests(unittest.TestCase):
    """Covers G-P0-1, G-P0-2, G-P0-3, and G-P0-4."""

    def test_gp01_incident12_chronicle_ng_plus_reset_peace_mode_and_banquet_location(self):
        definitions = load_incident_definitions()
        self.assertEqual(len(definitions), 12)
        last_def = definitions[-1]

        char = {
            "character_id": "fin-1",
            "profile": {"name": "幻想行者"},
            "status": {"current_scene": "红魔馆"},
            "time": {"current_day": 18, "current_hour": 14, "chapter_time_remaining": 10, "anomaly_state": "active"},
            "player_state": {"灵力": 110, "结界共鸣": 95, "弹幕熟练度": 70, "疲劳": 20, "受伤": 0, "异变污染": 15},
            "inventory_state": {"items": [{"name": "御札", "quantity": 2}], "currency": 80, "equipped": ["御札"]},
            "reputation": {"博丽神社": 30},
            "relationship_progress": {"博丽灵梦": {"score": 78, "stage": "亲密"}},
            "spellcard_mastery": {"梦想封印": {"level": 6, "tier": "精通", "wins": 9}},
            "incident_state": {
                "id": last_def["id"],
                "title": last_def["title"],
                "sequence_index": len(definitions) - 1,
                "completion_task_id": last_def["completion_task_id"],
                "status": "active",
                "escalation_level": 2,
                "escalation_note": "临界危机",
                "route_weights": {"negotiation": 3, "spellcard": 5, "ritual": 1, "investigation": 4},
            },
        }
        tasks = {
            "active_tasks": [],
            "completed_tasks": [{"id": last_def["completion_task_id"], "name": last_def["title"]}],
        }
        result = {}
        inc = sync_incident_from_tasks(char, tasks, result)
        self.assertEqual(inc["status"], "resolved")
        self.assertTrue(inc["final_chapter"])
        self.assertFalse(inc["has_next_incident"])
        self.assertIsInstance(inc.get("chronicle"), dict)
        self.assertEqual(inc["chronicle"]["total_days"], 18)
        self.assertTrue(inc["chronicle"]["top_bonds"])
        self.assertIn("二周目", inc["chronicle"]["summary"])

        # Banquet blocked when away from 博丽神社 unless travel_to_shrine=True
        with self.assertRaises(ValueError):
            hold_incident_banquet(char, tasks, travel_to_shrine=False)
        banquet = hold_incident_banquet(char, tasks, travel_to_shrine=True)
        self.assertFalse(banquet["already_held"])
        self.assertEqual(char["status"]["current_scene"], "博丽神社")
        self.assertTrue(char["incident_state"]["banquet"]["held"])

        # Peaceful mode blocks free-text next incident forcing
        peace = enter_peace_mode(char)
        self.assertTrue(peace["peace_mode"])
        self.assertTrue(char["incident_state"]["peace_mode"])
        adv_res = {}
        advance_incident_state(char, adv_res, "打听新异变传闻", tasks)
        self.assertNotIn("new_incident", adv_res)

        # NG+ Cycle 2 with hard_mode cleanly resets ALL Phase 2 fields while keeping mastery/bonds
        next_def = _start_repeat_cycle(char, tasks, hard_mode=True)
        self.assertEqual(next_def["id"], definitions[0]["id"])
        new_inc = char["incident_state"]
        self.assertEqual(char["campaign_state"]["cycle"], 2)
        self.assertTrue(new_inc["hard_mode"])
        self.assertEqual(new_inc["escalation_level"], 0)
        self.assertEqual(new_inc["escalation_note"], "")
        self.assertEqual(new_inc["route_weights"], {"negotiation": 0, "spellcard": 0, "ritual": 0, "investigation": 0})
        self.assertIsNone(new_inc["banquet"])
        self.assertTrue(new_inc["has_next_incident"])
        self.assertFalse(new_inc["final_chapter"])
        self.assertIsNone(new_inc["chronicle"])
        self.assertFalse(new_inc["peace_mode"])
        self.assertLess(new_inc["base_hours"], float(definitions[0].get("base_hours", 72)))
        # Mastery & bonds preserved (banquet boosted Reimu from 78 to 81)!
        self.assertEqual(char["spellcard_mastery"]["梦想封印"]["level"], 6)
        self.assertEqual(char["relationship_progress"]["博丽灵梦"]["score"], 81.0)
        # Chronicle builder works cleanly standalone
        self.assertEqual(build_chronicle_summary(char)["cycle"], 2)

    def test_gp02_duel_phase2_read_words_enemy_intent_speech_tolerance_and_travel_retreat(self):
        char = {
            "character_id": "duel-p2",
            "status": {"current_scene": "红魔馆"},
            "time": {"current_day": 2, "current_hour": 14, "chapter_time_remaining": 60, "anomaly_state": "active"},
            "player_state": {"灵力": 60, "结界共鸣": 50, "弹幕熟练度": 35, "调查熟练度": 20, "疲劳": 5, "受伤": 0, "异变污染": 5},
            "spellcard_loadout": ["梦想封印", "魔炮·极限火花"],
            "spellcard_history": [],
            "active_duel": None,
        }
        npcs = [{"name": "蕾米莉亚", "profile": {"encounter_tier": "危险"}}]

        # Phase 1: declare duel -> populates enemy_intent telegraph
        res1 = {"time_cost": 0.25}
        resolve_turn_rules(char, res1, "向蕾米莉亚展开对决，宣言符卡「梦想封印」", npcs)
        duel = char["active_duel"]
        self.assertIsNotNone(duel)
        self.assertEqual(duel["phase"], 1)
        intent1 = duel.get("enemy_intent")
        self.assertIsInstance(intent1, dict)
        self.assertIn(intent1["recommended_tactic"], ("graze", "read_pattern", "switch_card"))

        # Pure speech during active duel must NOT force battle
        self.assertFalse(is_battle_action('"等等，蕾米莉亚，先听我说一句"', character=char))
        self.assertFalse(is_battle_action('【语言】我们别打了，先谈谈茶会的事', character=char))
        # Casual social action without battle words must NOT force battle
        self.assertFalse(is_battle_action("向蕾米莉亚道歉并试图聊聊天", character=char))
        # Explicit retreat/yield in speech DOES trigger yield
        self.assertTrue(is_battle_action('"我们停战撤离吧"', character=char))

        # Phase 2: counter enemy_intent -> earns counter bonus
        counter_phrases = {
            "graze": "施展擦弹逼近贴近弹幕",
            "read_pattern": "沉着识破弹道寻找破绽",
            "switch_card": "果断切卡变阵换用魔炮",
        }
        res2 = {"time_cost": 0.25}
        resolve_turn_rules(char, res2, counter_phrases[intent1["recommended_tactic"]], npcs)
        self.assertEqual(char["active_duel"]["phase"], 2)
        self.assertTrue(res2["spellcard_result"]["countered_intent"])
        self.assertGreater(char["active_duel"].get("counter_bonus", 0), 0)

        # At Phase 2 (before finale), DUEL_READ_WORDS ("识破弹道") MUST grant preparation bonus (not 0!)
        char["active_duel"]["observed_pattern"] = False
        char["active_duel"]["enemy_intent"] = {
            "id": "homing_laser",
            "label": "追踪激光阵",
            "recommended_tactic": "read_pattern",
            "recommended_label": "识破弹道",
            "hint": "推荐识破弹道",
        }
        plain_ruling = preview_turn_ruling(char, "直接向蕾米莉亚发动攻击", npcs)
        read_ruling = preview_turn_ruling(char, "识破弹道反制蕾米莉亚", npcs)
        self.assertTrue(read_ruling["observed_pattern"])
        self.assertTrue(read_ruling["countered_intent"])
        self.assertGreater(read_ruling["score_margin"], plain_ruling["score_margin"] + 10)

        # Mid-duel travel with retreat_duel=False raises ValueError; retreat_duel=True disengages cleanly
        with self.assertRaises(ValueError):
            perform_travel(char, "博丽神社", retreat_duel=False)
        tr = perform_travel(char, "博丽神社", tasks_data={"active_tasks": [], "completed_tasks": []}, retreat_duel=True)
        self.assertTrue(tr["duel_retreated"])
        self.assertIsNone(char["active_duel"])
        self.assertEqual(char["status"]["current_scene"], "博丽神社")
        self.assertIn("incident_state", char)

    def test_gp03_economy_exploits_cooldowns_remote_barter_inventory_cap_stat_cap_and_defeat_rescue(self):
        char = {
            "character_id": "eco-p0-3",
            "profile": {"name": "旅人"},
            "status": {"current_scene": "博丽神社", "is_dead": False, "health": 100},
            "time": {"current_day": 7, "current_hour": 10, "chapter_time_remaining": 72, "anomaly_state": "active"},
            "player_state": {"灵力": 155, "结界共鸣": 158, "疲劳": 20, "受伤": 10, "异变污染": 30},
            "inventory_state": {"items": [{"name": "药材", "quantity": 3}], "currency": 100, "equipped": []},
            "reputation": {},
            "life_state": {"npc_resources": {"博丽灵梦": {"御札": 2}, "十六夜咲夜": {"红茶": 2}}},
        }

        # 1. Shrine donate: rejects invalid amounts, enforces 1/day cooldown, caps 灵力/结界共鸣 at 160
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "shrine_donate", amount=-50)
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "shrine_donate", amount=0)
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "shrine_donate", amount=101)

        donate1 = perform_world_service_action(char, "shrine_donate", amount=10)
        self.assertIn("fortune", donate1)
        self.assertLessEqual(char["player_state"]["灵力"], STAT_SOFT_CAP)
        self.assertLessEqual(char["player_state"]["结界共鸣"], STAT_SOFT_CAP)
        self.assertEqual(char["inventory_state"]["currency"], 90)
        # Same-day repeat rejected
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "shrine_donate", amount=10)
        # Next day allowed
        char["time"]["current_day"] = 8
        donate2 = perform_world_service_action(char, "shrine_donate", amount=10)
        self.assertIn("fortune", donate2)

        # Legacy stats above 160 are preserved (never reduced by soft cap)
        char["player_state"]["灵力"] = 220
        res_rest = {"time_cost": 0.5}
        resolve_turn_rules(char, res_rest, "喝茶休息", [])
        self.assertEqual(char["player_state"]["灵力"], 220)

        # 2. Remote NPC barter blocked (十六夜咲夜 is at 红魔馆, not 博丽神社)
        view_shrine = get_world_services_view(char)
        barter_npcs = {b["npc_name"] for b in view_shrine["npc_barters"]}
        self.assertIn("博丽灵梦", barter_npcs)
        self.assertNotIn("十六夜咲夜", barter_npcs)
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "npc_barter", npc_name="十六夜咲夜", item_id="红茶")

        # 3. Festival discount UI fields on day 14 at 人间之里
        char["time"]["current_day"] = 14
        char["status"]["current_scene"] = "人间之里"
        view_village = get_world_services_view(char)
        self.assertTrue(any(item.get("discounted") and item["price"] < item["original_price"] for item in view_village["shop_items"]))

        # 4. Eientei purify arbitrage closed (no free 恢复药, costs herb + 8 copper) & brew works (2 herbs -> 1 恢复药)
        char["status"]["current_scene"] = "永远亭"
        currency_before = char["inventory_state"]["currency"]
        purify = perform_world_service_action(char, "eientei_purify")
        self.assertEqual(char["inventory_state"]["currency"], currency_before - 8)
        self.assertIn("药材", purify["summary"])
        inv_names = [i["name"] for i in char["inventory_state"]["items"]]
        self.assertNotIn("恢复药", inv_names)

        brew = perform_world_service_action(char, "eientei_brew")
        self.assertEqual(brew["item"], "恢复药")
        self.assertTrue(any(i["name"] == "恢复药" and i["quantity"] >= 1 for i in char["inventory_state"]["items"]))

        # 5. Inventory capacity check & non-equippable item guard
        inv_state = ensure_inventory_state(char)
        med = next(i for i in inv_state["items"] if i["name"] == "恢复药")
        self.assertFalse(med["equippable"])
        with self.assertRaises(ValueError):
            perform_inventory_action(char, action="equip", item_name="恢复药")

        inv_state["capacity"] = len(inv_state["items"])
        char["status"]["current_scene"] = "人间之里"
        with self.assertRaises(ValueError):
            perform_world_service_action(char, "buy_item", item_id="village_boots")

        # 6. Touhou defeat rescue loop
        char["status"]["is_dead"] = True
        char["status"]["health"] = 0
        char["player_state"]["受伤"] = 100
        char["player_state"]["疲劳"] = 80
        char["player_state"]["异变污染"] = 55
        char["active_duel"] = {"status": "active", "opponent": "八云紫", "phase": 2}
        char["inventory_state"]["currency"] = 100
        hour_before = char["time"]["current_hour"]
        recovery = recover_from_defeat(char, destination="永远亭")
        self.assertEqual(recovery["destination"], "永远亭")
        self.assertEqual(recovery["fee"], 15)
        self.assertEqual(char["inventory_state"]["currency"], 85)
        self.assertFalse(char["status"]["is_dead"])
        self.assertEqual(char["status"]["current_scene"], "永远亭")
        self.assertEqual(char["player_state"]["受伤"], 35)
        self.assertLessEqual(char["player_state"]["异变污染"], 20)
        self.assertLessEqual(char["player_state"]["疲劳"], 30)
        self.assertIsNone(char["active_duel"])
        self.assertAlmostEqual(char["time"]["current_hour"], (hour_before + 6) % 24)

    def test_gp04_collaborative_compact_schema_sse_events_and_quote_tolerance(self):
        # 1. Compact schemas are dramatically smaller than raw Pydantic JSON schemas
        from backend.services.agent_contracts import HostNarration, proposal_schema
        self.assertLess(len(json.dumps(compact_proposal_schema())), len(json.dumps(proposal_schema())) // 3)
        host_compact = compact_host_schema(["ev_1"])
        self.assertLess(len(json.dumps(host_compact)), len(json.dumps(HostNarration.model_json_schema())))
        self.assertEqual(compact_host_schema([])["properties"]["cited_event_ids"]["maxItems"], 0)

        # 2. Casual unclosed quotes tolerated for single non-private utterance, while private-aside STILL fails closed
        records = {
            "npc_reimu": {"id": "npc_reimu", "name": "博丽灵梦"},
            "npc_marisa": {"id": "npc_marisa", "name": "雾雨魔理沙"},
        }
        casual_turn = TurnInput(
            kind="environment",
            character_id="q-test",
            scene="博丽神社",
            player_name="旅人",
            action_text='向博丽灵梦说：“今天神社的风好凉快',
        )
        segments = agent_scheduler.interaction_segments(casual_turn, records)
        self.assertIn("npc_reimu", segments)

        private_ambiguous = TurnInput(
            kind="environment",
            character_id="q-test",
            scene="博丽神社",
            player_name="旅人",
            action_text='向博丽灵梦问好。向雾雨魔理沙私下说“秘密口令',
        )
        with self.assertRaises(ValueError):
            agent_scheduler.interaction_segments(private_ambiguous, records)

        # 3. Collaborative turn emits live SSE status & agent_event notifications
        emitted_events = []
        cancel = threading.Event()
        token = set_stream_context(
            lambda _chunk: None,
            cancel,
            on_event=lambda name, payload: emitted_events.append((name, payload)),
        )
        try:
            async def fake_generate(prompt, temperature=0.65):
                if prompt.startswith("你是东方异变录中独立的人物"):
                    return json.dumps({
                        "commands": [{"kind": "speak", "target_id": "@player", "text": "欢迎来到博丽神社。"}]
                    }, ensure_ascii=False)
                return json.dumps({
                    "description": "博丽神社的檐下微风拂过。",
                    "cited_event_ids": [],
                }, ensure_ascii=False)

            with tempfile.TemporaryDirectory() as tmp:
                character = {
                    "character_id": "collab-sse-1",
                    "timeline_epoch": "ep1",
                    "profile": {"name": "旅人"},
                    "status": {"current_scene": "博丽神社"},
                    "time": {"current_day": 1, "current_hour": 10},
                    "player_state": {"灵力": 50},
                    "agent_state": {"mode": "collaborative"},
                }
                turn = TurnInput(
                    kind="environment",
                    character_id="collab-sse-1",
                    scene="博丽神社",
                    player_name="旅人",
                    action_text="向博丽灵梦打招呼",
                    turn_id="turn-sse-1",
                )
                ctx = TurnContext(turn=turn, character=character, tasks={"active_tasks": [], "completed_tasks": []})
                runtime = NPCRuntime("test-sse-scope", path=Path(tmp) / "ledger.sqlite", generate=fake_generate, checkpoint=False)
                # Ensure npc_prompt uses compact schema
                p = npc_prompt(
                    agent_scheduler.Reader(save_id="s", epoch="e", npc_id="npc_reimu", task_id="t"),
                    {},
                    "你好",
                    ["@player"],
                    10,
                )
                self.assertIn('"kinds"', p)
                asyncio.run(
                    agent_scheduler.run_agent_turn(
                        ctx,
                        runtime=runtime,
                        records={"npc_reimu": {"id": "npc_reimu", "name": "博丽灵梦", "location_name": "博丽神社", "profile": {}}},
                        present_ids=["npc_reimu"],
                        world_entries=[],
                        persist=False,
                    )
                )
        finally:
            reset_stream_context(token)

        event_names = [name for name, _ in emitted_events]
        self.assertIn("status", event_names)
        self.assertIn("agent_event", event_names)
        status_messages = [payload.get("message", "") for name, payload in emitted_events if name == "status"]
        self.assertTrue(any("博丽灵梦" in msg for msg in status_messages))
        self.assertTrue(any("主持人" in msg for msg in status_messages))


if __name__ == "__main__":
    unittest.main()
