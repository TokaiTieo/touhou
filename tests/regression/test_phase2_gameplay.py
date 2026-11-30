"""Regression tests for Phase 2 gameplay, prompts, mechanics, UX, and V8-V14 save compatibility."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services.game_rules import (
    _spellcard_name,
    preview_turn_ruling,
    resolve_turn_rules,
)
from backend.services.incident_service import (
    MAIN_INCIDENT_ID,
    advance_incident_state,
    apply_resolution_path,
    ensure_incident_state,
    hold_incident_banquet,
    start_next_incident,
    sync_incident_from_tasks,
)
from backend.services.life_simulation_service import (
    advance_calendar,
    apply_activity,
    complete_linked_events,
    create_appointment,
    ensure_life_state,
    life_context,
    life_view,
    register_event,
)
from backend.services.relationship_service import update_relationships
from backend.services.turn_context_service import format_player_state_for_ai
from backend.services.turn_models import TurnInput
from backend.services.turn_orchestrator import TurnOrchestrator
from backend.services.world_economy_service import (
    ensure_aya_news_edition,
    get_origin_presets,
    get_world_services_view,
    perform_travel,
    perform_world_service_action,
)
import backend.world_manager as wm


ROOT = Path(__file__).resolve().parents[2]


class Phase2PromptAndStateSyncTests(unittest.TestCase):
    def test_all_six_prompts_are_free_of_cross_world_remnants(self):
        forbidden = ("哈利波特", "霍格沃茨", "筑基", "元婴", "魂环", "斗罗", "手枪", "步枪", "酒馆老板")
        prompt_files = sorted((ROOT / "prompts").glob("*.txt"))
        self.assertGreaterEqual(len(prompt_files), 6)
        for path in prompt_files:
            text = path.read_text(encoding="utf-8")
            for bad in forbidden:
                self.assertNotIn(bad, text, f"{path.name} still contains cross-world term: {bad}")

    def test_turn_context_reads_danmaku_skill_and_legacy_spellcard_alias(self):
        modern = {"player_state": {"弹幕熟练度": 85, "灵力": 8, "结界共鸣": 70, "异变污染": 45, "交涉熟练度": 55}}
        text_modern = format_player_state_for_ai(modern)
        self.assertIn("弹幕熟练度", text_modern)
        self.assertIn("弹幕熟练度极高", text_modern)
        self.assertIn("灵力", text_modern)
        self.assertIn("异变污染", text_modern)

        legacy = {"player_state": {"符卡熟练度": 55}}
        text_legacy = format_player_state_for_ai(legacy)
        self.assertIn("弹幕熟练度较高", text_legacy)

    def test_turn_orchestrator_preserves_legitimate_llm_relationship_reason(self):
        character = {}
        turn = TurnInput(
            kind="npc_dialogue",
            character_id="c1",
            scene="博丽神社",
            player_name="旅人",
            action_text="我帮博丽灵梦清扫了鸟居下的落叶并送上热茶",
            npc_name="博丽灵梦",
        )
        result = {"relationship_update": "博丽灵梦:友好(帮忙清扫神社并送上热茶)"}
        TurnOrchestrator._apply_relationship(character, result, turn)
        self.assertIn("帮忙清扫神社并送上热茶", character["relationships_map"]["博丽灵梦"])

    def test_life_activity_preserves_llm_description_and_uses_generic_missing_material_note(self):
        character = {
            "character_id": "act-1",
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 9},
            "inventory_state": {"items": [], "currency": 0},
            "player_state": {"疲劳": 0},
        }
        result = {"description": "你挥动竹扫帚将参道清扫一新，灵梦笑着递来一杯热茶。"}
        apply_activity(character, result, "神社帮工", "博丽神社", [], turn_id="t1")
        self.assertIn("竹扫帚", result["description"])
        self.assertIn("完成神社帮工", result.get("activity_summary", ""))

        # Missing material message should be generic (not hardcoded '食材不足')
        from backend.services.life_simulation_service import activity_preview
        preview = activity_preview(character, "制作便当", "人间之里")
        self.assertFalse(preview["available"])
        self.assertIn("缺少所需素材", preview["reason"])

    def test_all_94_npcs_are_enriched_with_core_touhou_fields(self):
        data = json.loads((ROOT / "worlds/world_touhou/npcs/npc_index.json").read_text(encoding="utf-8-sig"))
        npcs = data["npcs"]
        self.assertEqual(len(npcs), 94)
        for npc in npcs:
            profile = npc.get("profile") or {}
            for field in ("species", "ability", "faction", "spellcard_style", "speech_style"):
                self.assertTrue(
                    str(profile.get(field) or "").strip(),
                    f"NPC {npc.get('name')} missing {field}",
                )


class Phase2SpellcardDuelAndMasteryTests(unittest.TestCase):
    def _char(self):
        return {
            "character_id": "duelist-1",
            "gm_mode": False,
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 10},
            "player_state": {
                "灵力": 60, "结界共鸣": 40, "弹幕熟练度": 35,
                "调查熟练度": 20, "交涉熟练度": 10, "生存熟练度": 10,
                "疲劳": 5, "受伤": 0, "异变污染": 5,
            },
            "spellcard_loadout": ["灵符「梦想封印」", "恋符「极限火花」"],
            "spellcard_mastery": {},
            "spellcard_history": [],
            "opponent_adaptation": {},
        }

    def test_fuzzy_spellcard_matching_against_loadout(self):
        char = self._char()
        self.assertEqual(_spellcard_name("我展开梦想封印迎敌", None, char), "灵符「梦想封印」")
        self.assertEqual(_spellcard_name("咏唱「星屑幻想」进行压制", None, char), "星屑幻想")

    def test_multi_phase_duel_observation_graze_switch_and_finale(self):
        char = self._char()
        npcs = [{"name": "雾雨魔理沙", "profile": {"encounter_tier": "危险"}}]
        # Pre-seed high opponent adaptation to verify switch-card resets it
        char["opponent_adaptation"]["雾雨魔理沙"] = {"battles": 6, "player_wins": 3, "adaptation_bonus": 9.0}

        # Phase 1: 识破弹道 -> enters active_duel with observed_pattern=True
        r1 = {"description": "观察魔理沙弹幕", "time_cost": 0.5}
        resolve_turn_rules(char, r1, "向雾雨魔理沙识破弹道寻找破绽", npcs)
        self.assertEqual(r1["spellcard_result"]["outcome"], "对决进行中")
        self.assertIsNotNone(char["active_duel"])
        self.assertTrue(char["active_duel"]["observed_pattern"])
        self.assertEqual(char["active_duel"]["phase"], 1)

        # Phase 2: 擦弹逼近 -> stacks graze and recovers spirit
        spirit_before = char["player_state"]["灵力"]
        r2 = {"description": "擦弹贴近", "time_cost": 0.5}
        resolve_turn_rules(char, r2, "擦弹逼近雾雨魔理沙的星弹", npcs)
        self.assertEqual(char["active_duel"]["phase"], 2)
        self.assertEqual(char["active_duel"]["graze_stacks"], 1)
        self.assertGreater(char["player_state"]["灵力"], spirit_before)

        # Phase 3: 终符决胜 -> resolves duel, clears active_duel, carries observed_pattern & graze_stacks
        r3 = {"description": "终符爆发", "time_cost": 0.5}
        resolve_turn_rules(char, r3, "释放终符「极限火花」决胜", npcs)
        self.assertNotEqual(r3["spellcard_result"]["outcome"], "对决进行中")
        self.assertIsNone(char["active_duel"])
        self.assertTrue(r3["spellcard_result"]["metrics"]["observed_pattern"])
        self.assertEqual(r3["spellcard_result"]["metrics"]["graze_stacks"], 1)

    def test_graceful_yield_causes_zero_injury_and_awards_negotiation(self):
        char = self._char()
        r1 = {"description": "起手", "time_cost": 0.5}
        resolve_turn_rules(char, r1, "向博丽灵梦起手宣言展开对决", [{"name": "博丽灵梦", "profile": {"encounter_tier": "高危"}}])
        self.assertIsNotNone(char["active_duel"])

        r2 = {"description": "和谈", "time_cost": 0.5}
        resolve_turn_rules(char, r2, "边打边谈请求休战", [{"name": "博丽灵梦", "profile": {"encounter_tier": "高危"}}])
        self.assertEqual(r2["spellcard_result"]["outcome"], "边打边谈")
        self.assertEqual(char["player_state"]["受伤"], 0)
        self.assertIsNone(char["active_duel"])

    def test_all_four_mastery_traits_and_spirit_overdraft(self):
        char = self._char()
        boss = [{"name": "八云紫", "profile": {"encounter_tier": "贤者"}}]
        # Level 1 vs Level 12 mastery
        char["spellcard_mastery"]["灵符「梦想封印」"] = {"level": 1}
        low = preview_turn_ruling(char, "使用梦想封印向八云紫发起符卡挑战", boss)
        char["spellcard_mastery"]["灵符「梦想封印」"] = {"level": 12}
        high = preview_turn_ruling(char, "使用梦想封印向八云紫发起符卡挑战", boss)
        self.assertEqual(high["active_traits"], ["稳定展开", "灵力节制", "强敌适应", "幻想收束"])
        self.assertGreater(high["score_margin"], low["score_margin"] + 25)

        # Low spirit triggers overdraft when mastery < 12
        char["spellcard_mastery"]["灵符「梦想封印」"] = {"level": 1}
        char["player_state"]["灵力"] = 5
        overdraft = preview_turn_ruling(char, "使用梦想封印向八云紫发起符卡挑战", boss)
        self.assertTrue(overdraft["overdraft"])


class Phase2IncidentEconomyAndLegacySaveTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.headers = {TOKEN_HEADER: SESSION_TOKEN}

    def test_incident_uses_base_hours_escalates_and_runs_banquet_to_next_chapter(self):
        char = {
            "character_id": "inc-1",
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 8, "chapter_time_remaining": 15, "anomaly_state": "active"},
            "player_state": {"灵力": 50, "结界共鸣": 35, "弹幕熟练度": 10, "异变污染": 5, "疲劳": 40},
            "reputation": {},
            "inventory_state": {"items": [], "currency": 0},
        }
        ensure_incident_state(char).pop("_migration_pending", None)
        res = {"time_cost": 5, "task_updates": [], "player_state_delta": {}}
        advance_incident_state(char, res, "调查结界裂隙", {"completed_tasks": []})
        # 72 - 10 = 62 -> threat >= 86% -> escalation level 1!
        self.assertGreaterEqual(char["incident_state"]["escalation_level"], 1)
        self.assertGreater(char["player_state"]["异变污染"], 5)

        # Resolve incident
        tasks = {"active_tasks": [], "completed_tasks": [{"id": MAIN_INCIDENT_ID}]}
        res2 = {"player_state_delta": {}}
        sync_incident_from_tasks(char, tasks, res2)
        apply_resolution_path(char, res2, "以结界仪式净化裂隙")
        self.assertEqual(char["incident_state"]["status"], "resolved")
        self.assertTrue(char["incident_state"]["banquet"]["available"])

        # Hold banquet
        banquet = hold_incident_banquet(char, tasks)
        self.assertFalse(banquet["already_held"])
        self.assertTrue(char["incident_state"]["banquet"]["held"])
        self.assertLess(char["player_state"]["疲劳"], 40)

        # Start chapter 2 (scarlet_mist_echo) which has base_hours > 72
        nxt = start_next_incident(char, tasks)
        self.assertIsNotNone(nxt)
        self.assertEqual(char["incident_state"]["id"], nxt["id"])
        self.assertEqual(char["incident_state"]["base_hours"], max(24.0, float(nxt.get("base_hours", 72))))

    def test_dead_stats_economy_travel_festivals_and_aya_news(self):
        char = {
            "character_id": "eco-1",
            "profile": {"name": "旅人阿晴"},
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 7, "current_hour": 10, "chapter_time_remaining": 72, "anomaly_state": "active"},
            "player_state": {"灵力": 40, "结界共鸣": 35, "弹幕熟练度": 10, "交涉熟练度": 50, "生存熟练度": 40, "疲劳": 20, "受伤": 10, "异变污染": 30},
            "inventory_state": {"items": [], "currency": 50, "equipped": []},
            "reputation": {},
        }
        # Day 7 is Shrine Tea Party festival!
        view = get_world_services_view(char)
        self.assertIsNotNone(view["active_festival"])
        self.assertEqual(view["active_festival"]["title"], "神社茶会")
        self.assertIn("神社茶会", life_context(char, "博丽神社"))

        # Shrine donation purifies pollution and boosts resonance
        donate = perform_world_service_action(char, "shrine_donate", amount=10)
        self.assertIn("fortune", donate)
        self.assertLess(char["player_state"]["异变污染"], 30)
        self.assertGreater(char["player_state"]["结界共鸣"], 35)

        # NPC barter from npc_resources (in-scene with Reimu at Hakurei Shrine)
        ensure_life_state(char)["npc_resources"] = {"博丽灵梦": {"御札": 2}}
        barter = perform_world_service_action(char, "npc_barter", npc_name="博丽灵梦", item_id="御札")
        self.assertEqual(barter["item"], "御札")

        # Travel to Human Village and buy boots
        tr = perform_travel(char, "人间之里")
        self.assertTrue(tr["moved"])
        self.assertEqual(char["status"]["current_scene"], "人间之里")
        buy = perform_world_service_action(char, "buy_item", item_id="village_boots")
        self.assertEqual(buy["item"], "轻便木屐")

        # Negotiation boosts relationship gain and lowers appointment threshold
        update_relationships(char, "雾雨魔理沙:友善(共同探索)", current_hour=10)
        score = char["relationship_progress"]["雾雨魔理沙"]["score"]
        self.assertGreater(score, 0)
        create_appointment(char, "雾雨魔理沙", day=8, hour=14, scene="人间之里")
        # With 交涉熟练度=50, required_familiarity drops from 30 to 15!
        char.setdefault("relationship_dimensions", {}).setdefault("雾雨魔理沙", {})["familiarity"] = 18
        char["time"]["current_day"] = 8
        char["time"]["current_hour"] = 13
        advance_calendar(char, "人间之里", [])
        self.assertEqual(ensure_life_state(char)["appointments"][-1]["status"], "scheduled")

        # Aya News publishes edition
        edition = ensure_aya_news_edition(char, force=True)
        self.assertIsNotNone(edition)
        self.assertIn("headline", edition)

    def test_multi_stage_event_linked_activity_completes_stage_one(self):
        char = {
            "character_id": "ev-1",
            "status": {"current_scene": "博丽神社"},
            "time": {"current_day": 1, "current_hour": 10},
            "inventory_state": {"items": [], "currency": 0},
            "player_state": {"疲劳": 0},
        }
        register_event(char, {
            "id": "pe_reimu_1",
            "title": "神社清扫与结界维护",
            "scene": "博丽神社",
            "npc_name": "博丽灵梦",
            "chain": "reimu",
            "stage": 1,
            "activity_id": "shrine_work",
        })
        ensure_life_state(char)["events"]["pe_reimu_1"]["status"] = "participating"
        complete_linked_events(char, {"id": "shrine_work"}, ["博丽灵梦"], "博丽神社")
        self.assertEqual(ensure_life_state(char)["events"]["pe_reimu_1"]["status"], "completed")

    def test_five_origin_presets_api_and_character_creation(self):
        presets = get_origin_presets()
        self.assertGreaterEqual(len(presets), 7)
        res = self.client.get("/api/ghost/origin_presets", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["presets"]), len(presets))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds):
                created = self.client.post(
                    "/api/ghost/create_character",
                    headers=self.headers,
                    json={
                        "profile": {
                            "name": "早苗同门",
                            "age": 19,
                            "identity": "守矢见习祝官",
                            "origin_preset": "moriya_acolyte",
                        }
                    },
                )
                self.assertEqual(created.status_code, 200)
                body = created.json()
                self.assertEqual(body["starting_location"], "守矢神社")
                loaded = wm.load_character(body["character_id"])
                self.assertEqual(loaded["save_version"], 14)
                self.assertGreaterEqual(loaded["player_state"]["结界共鸣"], 55)
                self.assertGreaterEqual(len(loaded.get("aya_news", [])), 1)

    def test_legacy_v8_and_v14_saves_load_run_save_and_reload_cleanly(self):
        """Strict save-file backward compatibility: V8 and V14 saves must stay schema 14 and work end-to-end."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_worlds = Path(tmp) / "worlds"
            tmp_worlds.mkdir(parents=True, exist_ok=True)
            with patch.object(wm, "WORLDS_DIR", tmp_worlds):
                chars_dir = wm.get_characters_dir()
                # Legacy V8 save using old '符卡熟练度' key and missing Phase 2 fields
                v8_id = "legacy-v8-save-001"
                v8_payload = {
                    "character_id": v8_id,
                    "save_version": 8,
                    "world_id": "world_touhou",
                    "profile": {"name": "旧档旅人V8", "age": 21, "identity": "旅人", "custom_legacy_tag": "keep-me"},
                    "status": {"is_dead": False, "health": 100, "current_scene": "博丽神社"},
                    "time": {"current_day": 2, "current_hour": 11, "chapter_time_remaining": 50},
                    "player_state": {"灵力": 55, "符卡熟练度": 42, "疲劳": 10, "受伤": 0},
                    "relationships": {},
                    "relationships_map": {"博丽灵梦": "相识(旧存档结缘)"},
                    "conversation_history": [{"speaker": "旁白", "content": "旧日记忆", "scene": "博丽神社"}],
                }
                (chars_dir / f"{v8_id}.json").write_text(json.dumps(v8_payload, ensure_ascii=False), encoding="utf-8")

                # Legacy V14 save missing new Phase 2 optional fields
                v14_id = "legacy-v14-save-001"
                v14_payload = {
                    "character_id": v14_id,
                    "save_version": 14,
                    "world_id": "world_touhou",
                    "profile": {"name": "旧档旅人V14", "age": 22, "identity": "魔法使"},
                    "status": {"is_dead": False, "health": 100, "current_scene": "人间之里"},
                    "time": {"current_day": 4, "current_hour": 15, "chapter_time_remaining": 30},
                    "player_state": {"灵力": 60, "弹幕熟练度": 30, "疲劳": 15, "受伤": 0},
                    "conversation_history": [],
                }
                (chars_dir / f"{v14_id}.json").write_text(json.dumps(v14_payload, ensure_ascii=False), encoding="utf-8")

                for cid, expected_skill in ((v8_id, 42), (v14_id, 30)):
                    loaded = wm.load_character(cid)
                    self.assertIsNotNone(loaded)
                    self.assertEqual(loaded["save_version"], 14)
                    self.assertEqual(loaded["player_state"]["弹幕熟练度"], expected_skill)
                    self.assertIn("active_duel", loaded)
                    self.assertIsInstance(loaded["aya_news"], list)

                    # Run travel API + world services API + reload
                    tr = self.client.post(
                        "/api/ghost/travel",
                        headers=self.headers,
                        json={"character_id": cid, "target_scene": "雾之湖"},
                    )
                    self.assertEqual(tr.status_code, 200)
                    self.assertEqual(tr.json()["travel"]["to_scene"], "雾之湖")

                    ws = self.client.get(f"/api/ghost/world_services?character_id={cid}", headers=self.headers)
                    self.assertEqual(ws.status_code, 200)

                    reloaded = wm.load_character(cid)
                    self.assertEqual(reloaded["save_version"], 14)
                    self.assertEqual(reloaded["status"]["current_scene"], "雾之湖")
                    if cid == v8_id:
                        self.assertEqual(reloaded["profile"]["custom_legacy_tag"], "keep-me")
                        self.assertIn("博丽灵梦", reloaded["relationships_map"])

                # Verify life_view works on migrated save
                lv = life_view(wm.load_character(v8_id))
                self.assertIn("currency", lv)
                self.assertIn("is_full_moon", lv)


if __name__ == "__main__":
    unittest.main()
