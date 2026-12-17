"""Regression tests for Round 5 Stage 1 (U1–U5).

Covers:
- U1: Battle-intent false-trigger gating (non-duel tactics & non-combat mentions vs real duels).
- U2: Falsy-zero clock (`00:00`), countdown (`0.0`), resonance (`0`), and importance (`0`) fixes.
- U3: CSS component ownership + Windows Python 3.13 `secret_store` compatibility.
- U4: Compact `'调查异变'` suggestion pill with full `incidentTitle` tooltip/action.
- U5: Consolidated clock, derived player status sync, currency, and number primitives + V8-V14 compatibility.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.services.character_fields_service import (
    adjust_player_stat,
    ensure_character_fields,
    sync_derived_player_status,
)
from backend.services.game_rules import is_battle_action, preview_turn_ruling
from backend.services.incident_service import advance_incident_state, sync_incident_from_tasks
from backend.services.life_simulation_service import apply_activity
from backend.services.memory_maintenance_service import maintain_memories
from backend.services.relationship_dynamics_service import absolute_hour as rel_absolute_hour
from backend.services.turn_service import (
    absolute_hour,
    advance_character_clock,
    apply_time_progression,
    get_chapter_time_remaining,
    get_current_day,
    get_current_hour,
)
from backend.services.world_economy_service import (
    _advance_character_time,
    adjust_currency,
    get_world_services_view,
    perform_travel,
)
from backend.utils import secret_store
from backend.utils.numbers import clamp, safe_float, safe_int

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_character(**overrides):
    base = {
        "character_id": "test_r5_u1_u5",
        "name": "测试旅人",
        "status": {"current_scene": "博丽神社", "health": 100, "is_dead": False},
        "time": {
            "current_day": 1,
            "current_hour": 8,
            "chapter_time_remaining": 72,
            "anomaly_state": "active",
            "energy_state": "精力充沛",
        },
        "player_state": {
            "灵力": 80,
            "疲劳": 10,
            "受伤": 0,
            "异变污染": 0,
            "结界共鸣": 40,
            "弹幕熟练度": 10,
            "生存熟练度": 10,
            "社交熟练度": 10,
            "洞察熟练度": 10,
        },
        "inventory_state": {"currency": 100, "capacity": 30, "items": []},
        "active_duel": None,
        "gm_mode": False,
    }
    base.update(overrides)
    return base


class TestU1BattleIntentGating(unittest.TestCase):
    def test_non_combat_tactical_words_and_mentions_do_not_trigger_battle(self):
        char = _make_character(active_duel=None)
        npcs = [{"name": "雾雨魔理沙", "location_id": "博丽神社"}]
        non_combat_actions = (
            "识破对方的小把戏",
            "从拥挤的摊位人群中撤离",
            "和雾雨魔理沙猜拳认输",
            "笑着提议休战喝茶休息",
            "向魔理沙讨论上次战斗的经过",
            "去摊位买符卡纪念品带回去收藏",
            "挑战大胃王料理比赛",
            "欣赏满天像弹幕一样飘落的樱花",
            "仔细观察木门寻找破绽看是不是松动了",
            "换卡整理桌面上的收集卡片",
            "向博丽灵梦请求援护帮忙搬箱子",
            "停手和谈并坐下吃团子",
            "最后一击把钉子敲进木板",
            "在茶馆里和魔理沙讨论符卡对决的历史",
            "和魔理沙聊起昨天的符卡战",
            "写下关于弹幕对决的笔记",
            "阅读书架上关于符卡的书",
        )
        for action in non_combat_actions:
            with self.subTest(action=action):
                self.assertFalse(is_battle_action(action, character=char))
                ruling = preview_turn_ruling(char, action, npcs, "雾雨魔理沙")
                self.assertFalse(ruling["is_battle"])
                self.assertNotEqual(ruling.get("tactic"), "yield")

    def test_real_duel_starts_still_trigger_battle(self):
        char = _make_character(active_duel=None)
        npcs = [{"name": "雾雨魔理沙", "location_id": "博丽神社"}]
        combat_starts = (
            "向雾雨魔理沙展开对决",
            "对雾雨魔理沙起手宣言符卡",
            "向雾雨魔理沙发起符卡战",
            "对博丽灵梦发起攻击",
            "向雾雨魔理沙识破弹道寻找破绽",
            "向雾雨魔理沙发起符卡挑战",
            "和魔理沙聊完天后展开符卡对决",
        )
        for action in combat_starts:
            with self.subTest(action=action):
                self.assertTrue(is_battle_action(action, character=char))
                ruling = preview_turn_ruling(char, action, npcs, "雾雨魔理沙")
                self.assertTrue(ruling["is_battle"])

    def test_in_duel_tactics_work_when_active_duel_is_present(self):
        active_duel = {
            "status": "active",
            "opponent": "雾雨魔理沙",
            "phase": 1,
            "player_score": 0,
            "opponent_score": 0,
            "momentum": 0,
        }
        char = _make_character(active_duel=active_duel)
        npcs = [{"name": "雾雨魔理沙", "location_id": "博丽神社"}]

        cases = (
            ("擦弹逼近对方弹幕", "graze"),
            ("识破对方弹道规律", "read_pattern"),
            ("切卡变阵换一张符卡", "switch_card"),
            ("展开终符决胜", "final"),
            ("宣言认输并停手撤离", "yield"),
            ("请求盟友援护", "ally_assist"),
        )
        for action, expected_tactic in cases:
            with self.subTest(action=action):
                self.assertTrue(is_battle_action(action, character=char))
                ruling = preview_turn_ruling(char, action, npcs, "雾雨魔理沙")
                self.assertTrue(ruling["is_battle"])
                self.assertEqual(ruling["tactic"], expected_tactic)
                if expected_tactic == "yield":
                    self.assertEqual(ruling["outcome"], "停战撤离")


class TestU2FalsyZeroFixes(unittest.TestCase):
    def test_midnight_clock_advances_from_zero_without_jumping_to_eight(self):
        char = _make_character()
        char["time"]["current_hour"] = 0
        char["time"]["chapter_time_remaining"] = 0.5

        day, hour = _advance_character_time(char, 0.5)
        self.assertEqual(day, 1)
        self.assertEqual(hour, 0.5)
        self.assertEqual(char["time"]["current_hour"], 0.5)
        self.assertEqual(char["time"]["chapter_time_remaining"], 0.0)

        # Second advance when remaining == 0.0 must stay 0.0, never reset to 72
        day2, hour2 = _advance_character_time(char, 0.5)
        self.assertEqual(day2, 1)
        self.assertEqual(hour2, 1.0)
        self.assertEqual(char["time"]["chapter_time_remaining"], 0.0)

    def test_turn_service_apply_time_progression_midnight_and_zero_remaining(self):
        char = _make_character()
        char["time"]["current_hour"] = 0
        char["time"]["chapter_time_remaining"] = 0
        result = {"time_cost": 0.5}

        apply_time_progression(char, result)
        self.assertEqual(char["time"]["current_hour"], 0.5)
        self.assertEqual(char["time"]["chapter_time_remaining"], 0.0)

    def test_same_scene_travel_and_world_services_preserve_midnight_zero(self):
        char = _make_character()
        char["time"]["current_hour"] = 0

        travel = perform_travel(char, "博丽神社")
        self.assertFalse(travel["moved"])
        self.assertEqual(travel["period"], "night")

        view = get_world_services_view(char)
        self.assertEqual(view["scene"], "博丽神社")

    def test_travel_to_night_danger_scene_respects_zero_barrier_resonance(self):
        char = _make_character()
        char["time"]["current_hour"] = 23.0
        char["player_state"]["结界共鸣"] = 0

        res = perform_travel(char, "红魔馆")
        self.assertTrue(res["moved"])
        self.assertEqual(res["period"], "night")
        self.assertEqual(res["pollution_delta"], 2)

    def test_memory_maintenance_preserves_zero_importance(self):
        char = _make_character(
            npc_memories={
                "博丽灵梦": [
                    {
                        "id": "m1",
                        "summary": "在神社门前扫落叶",
                        "importance": 0,
                        "used_count": 0,
                        "knowledge_type": "direct",
                    },
                    {
                        "id": "m2",
                        "summary": "在神社门前扫落叶",
                        "importance": 0,
                        "used_count": 0,
                        "knowledge_type": "direct",
                    },
                ]
            }
        )
        summary = maintain_memories(char, force=True)
        self.assertEqual(summary["duplicates_removed"], 1)
        self.assertEqual(char["npc_memories"]["博丽灵梦"][0]["importance"], 0)

    def test_relationship_absolute_hour_preserves_midnight_and_defaults_none(self):
        char_zero = _make_character()
        char_zero["time"]["current_hour"] = 0
        self.assertEqual(rel_absolute_hour(char_zero), 0.0)

        char_none = _make_character()
        char_none["time"]["current_hour"] = None
        self.assertEqual(rel_absolute_hour(char_none), 8.0)


class TestU3CssAndWindowsCompat(unittest.TestCase):
    def test_css_ownership_rules_moved_out_of_vue_game_css(self):
        vue_game = (REPO_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        toolbar = (REPO_ROOT / "css" / "components" / "toolbar.css").read_text(encoding="utf-8")
        title = (REPO_ROOT / "css" / "components" / "title-screen.css").read_text(encoding="utf-8")

        self.assertNotIn(".th-toolbar-menu-wrap", vue_game)
        self.assertNotIn(".th-toolbar-dropdown", vue_game)
        self.assertNotIn(".character-card-progress", vue_game)

        self.assertIn(".th-toolbar-dropdown", toolbar)
        self.assertIn(".th-toolbar-actions .th-toolbar-dropdown button", toolbar)
        self.assertIn("width: 100%", toolbar)
        self.assertIn("border-radius: 6px", toolbar)
        self.assertIn(".character-card-progress", title)

    def test_secret_store_handles_simulated_windows_and_missing_fchmod(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "win_secret.dat"
            # Simulate Windows (`os.name == 'nt'`) without mutating global os.name read by pathlib
            win_os = mock.MagicMock(wraps=os)
            win_os.name = "nt"
            win_os.fchmod = mock.MagicMock()
            win_os.chmod = mock.MagicMock()
            with mock.patch.object(secret_store, "os", win_os), \
                 mock.patch.object(secret_store, "protect_secret", side_effect=lambda v, scope_path=None: v.encode("utf-8")), \
                 mock.patch.object(secret_store, "unprotect_secret", side_effect=lambda b, scope_path=None: b.decode("utf-8")):
                secret_store.save_secret(target, "sk-win-test")
                self.assertEqual(secret_store.load_secret(target), "sk-win-test")
            win_os.fchmod.assert_not_called()
            win_os.chmod.assert_not_called()

            # Simulate POSIX environment where os.fchmod/os.chmod are absent (safe on both Linux & Windows)
            class _NoChmodOs:
                name = "posix"

                def __getattr__(self, attr):
                    if attr in ("fchmod", "chmod"):
                        raise AttributeError(attr)
                    return getattr(os, attr)

            target2 = Path(tmp) / "no_fchmod_secret.dat"
            with mock.patch.object(secret_store, "os", _NoChmodOs()):
                secret_store.save_secret(target2, "sk-no-fchmod")
                self.assertEqual(secret_store.load_secret(target2), "sk-no-fchmod")


class TestU4SuggestionPill(unittest.TestCase):
    def test_compact_incident_pill_with_full_tooltip_and_action(self):
        src = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")
        self.assertIn("label: '调查异变'", src)
        self.assertIn("title: `调查「${incidentTitle}」`", src)
        self.assertIn(':title="item.title || item.action"', src)
        self.assertNotIn("label: `调查${incidentTitle.slice(0, 6)}`", src)


class TestU5ConsolidationAndSaveCompat(unittest.TestCase):
    def test_number_primitives_handle_zero_none_bool_and_non_finite(self):
        self.assertEqual(safe_float(0, 8.0), 0.0)
        self.assertEqual(safe_float(0.0, 8.0), 0.0)
        self.assertEqual(safe_float(None, 8.0), 8.0)
        self.assertEqual(safe_float(True, 8.0), 8.0)
        self.assertEqual(safe_float(float("nan"), 8.0), 8.0)
        self.assertEqual(safe_float(float("inf"), 8.0), 8.0)
        self.assertEqual(safe_int(0, 5), 0)
        self.assertEqual(safe_int(None, 5), 5)
        self.assertEqual(safe_int("7", 5), 7)
        self.assertEqual(clamp(150, 0, 100), 100.0)
        self.assertEqual(clamp(-10, 0, 100), 0.0)
        self.assertEqual(clamp(0, 0, 100), 0.0)
        self.assertEqual(clamp(None, 0, 100), 0.0)
        self.assertEqual(clamp(None, -10, 100), -10.0)
        self.assertEqual(clamp("50", 0, 100), 50.0)
        self.assertEqual(clamp("not_a_number", 0, 100), 0.0)
        self.assertEqual(clamp(float("nan"), 0, 100), 0.0)
        self.assertEqual(clamp(float("inf"), 0, 100), 0.0)
        self.assertEqual(clamp(True, 0, 100), 0.0)

    def test_incident_service_handles_none_missing_string_and_nan_progress(self):
        for inv_val, threat_val in (
            (None, None),
            ("25", "10"),
            ("corrupt", "bad"),
            (float("nan"), float("nan")),
        ):
            with self.subTest(inv=inv_val, threat=threat_val):
                char = _make_character(
                    time={"current_day": 1, "current_hour": 8, "chapter_time_remaining": None},
                    incident_state={
                        "version": 1,
                        "id": "scarlet_mist",
                        "title": "红雾异变",
                        "status": "active",
                        "investigation_progress": inv_val,
                        "threat_progress": threat_val,
                        "escalation_level": 0,
                    },
                )
                synced = sync_incident_from_tasks(char, {"completed_tasks": []})
                self.assertGreaterEqual(synced["investigation_progress"], 0.0)
                self.assertLessEqual(synced["investigation_progress"], 100.0)

                advanced = advance_incident_state(char, {"time_cost": 0.5}, "观察四周线索", {})
                self.assertGreaterEqual(advanced["investigation_progress"], 0.0)
                self.assertLessEqual(advanced["investigation_progress"], 100.0)
                self.assertGreaterEqual(advanced["threat_progress"], 0.0)
                self.assertLessEqual(advanced["threat_progress"], 100.0)

        # Missing progress keys entirely (partial legacy save)
        char_missing = _make_character(
            incident_state={
                "version": 1,
                "id": "scarlet_mist",
                "title": "红雾异变",
                "status": "active",
            }
        )
        synced_missing = sync_incident_from_tasks(char_missing, {"completed_tasks": []})
        self.assertEqual(synced_missing["investigation_progress"], 0.0)
        advanced_missing = advance_incident_state(char_missing, {"time_cost": 0.5}, "观察四周", {})
        self.assertGreaterEqual(advanced_missing["threat_progress"], 0.0)

    def test_unified_clock_and_status_sync_and_currency(self):
        char = _make_character()
        char["time"]["current_day"] = 2
        char["time"]["current_hour"] = 0
        self.assertEqual(get_current_day(char), 2)
        self.assertEqual(get_current_hour(char), 0.0)
        self.assertEqual(get_chapter_time_remaining(char), 72.0)
        self.assertEqual(absolute_hour(char), 24.0)

        advance_character_clock(char, 1.5)
        self.assertEqual(char["time"]["current_hour"], 1.5)
        self.assertEqual(char["time"]["chapter_time_remaining"], 70.5)

        adjust_player_stat(char, "疲劳", 70, high=100)
        self.assertEqual(char["player_state"]["疲劳"], 80)
        self.assertEqual(char["time"]["energy_state"], "疲惫不堪")

        adjust_player_stat(char, "受伤", 40, high=100)
        self.assertEqual(char["status"]["health"], 60)

        char["player_state"]["疲劳"] = 10
        char["player_state"]["受伤"] = 0
        sync_derived_player_status(char)
        self.assertEqual(char["time"]["energy_state"], "精力充沛")
        self.assertEqual(char["status"]["health"], 100)

        self.assertEqual(adjust_currency(char, -35.5), 64.5)
        self.assertEqual(adjust_currency(char, -500), 0.0)
        self.assertEqual(adjust_currency(char, 25), 25.0)

    def test_life_activity_syncs_energy_state_and_currency(self):
        char = _make_character()
        char["player_state"]["疲劳"] = 86
        char["time"]["energy_state"] = "疲惫不堪"
        char["inventory_state"]["currency"] = 50
        result = {}

        activity = apply_activity(char, result, "在博丽神社进行神社帮工", "博丽神社", [], "turn_r5_life_1")
        self.assertIsNotNone(activity)
        self.assertGreaterEqual(char["player_state"]["疲劳"], 90)
        self.assertEqual(char["time"]["energy_state"], "灵力枯竭")
        self.assertGreater(char["inventory_state"]["currency"], 50)

    def test_v8_to_v14_save_compatibility_with_zero_clock(self):
        legacy = {
            "character_id": "legacy_v8",
            "name": "旧档测试",
            "time": {"current_day": 1, "current_hour": 0, "chapter_time_remaining": 0},
            "status": {"current_scene": "博丽神社", "health": 88},
            "player_state": {"疲劳": 65},
        }
        ensure_character_fields(legacy)
        self.assertEqual(legacy["time"]["current_hour"], 0)
        self.assertEqual(legacy["time"]["chapter_time_remaining"], 0)
        self.assertEqual(legacy["time"]["energy_state"], "感到疲倦")
        self.assertEqual(legacy["status"]["health"], 88)


if __name__ == "__main__":
    unittest.main()
