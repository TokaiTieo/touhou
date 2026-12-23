"""Stage A2 regression tests: 94/94 npc_traits & sample_lines, >=42 personal_events,
selective low-token dynamic sample_lines injection with static KV prefix invariance,
12-incident structured 3-clue arcs synced with press, idempotent 80% escalation_beat,
V8-V14 save backward compatibility, and stdlib content validation gates.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services.agent_context_service import EvidenceContext, catalogue
from backend.services.agent_contracts import Reader
from backend.services.content_validation_service import validate_world_content
from backend.services.context_budget_service import (
    STATIC_PREFIX_SECTIONS,
    budget_context_sections,
)
from backend.services.incident_service import (
    advance_incident_state,
    discover_incident_clue,
    ensure_incident_state,
    format_incident_context_for_ai,
    load_incident_definitions,
    start_next_incident,
    sync_incident_clues_from_press,
)
from backend.services.item_effects import ITEMS
from backend.services.npc_content_service import _apply_bundled_npc_backfill
from backend.services.press.editions import ISSUES
from backend.services.press.journey import settle as press_settle
from backend.services.story_summary_service import format_story_director_for_ai
from backend.services.turn_context_service import (
    format_npcs_for_ai,
    select_focus_sample_lines,
)
from backend.services.world_economy_service import WEATHER_META, get_season_and_weather
from backend import world_manager

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_ROOT = REPO_ROOT / "worlds" / "world_touhou"


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class StageA2ContentCoverageTests(unittest.TestCase):
    def setUp(self):
        self.npc_doc = _load_json(WORLD_ROOT / "npcs" / "npc_index.json")
        self.npcs = self.npc_doc["npcs"]
        self.npc_names = {n["name"] for n in self.npcs}
        self.life = _load_json(WORLD_ROOT / "life_content.json")
        self.events = _load_json(WORLD_ROOT / "events.json")
        self.locations = {loc["name"] for loc in _load_json(WORLD_ROOT / "locations" / "location_base.json")["locations"]}
        self.incidents = _load_json(WORLD_ROOT / "incidents.json")["incidents"]

    def test_npc_traits_100_percent_roster_coverage_and_valid_tags(self):
        traits = self.life["npc_traits"]
        self.assertEqual(len(self.npc_names), 94)
        self.assertEqual(self.npc_names - set(traits), set())
        reachable_tags = {tag for entry in ITEMS.values() for tag in (entry.get("tags") or ())} | {"粗劣"}
        for name in sorted(self.npc_names):
            entry = traits[name]
            self.assertIn(entry.get("style"), ("主动", "含蓄", "直率"), f"Invalid style for {name}")
            self.assertIn(entry.get("need"), reachable_tags, f"Unreachable need tag for {name}")
            self.assertTrue(entry.get("likes"), f"Empty likes for {name}")
            self.assertIsInstance(entry.get("dislikes"), list, f"Invalid dislikes for {name}")
            for tag in entry["likes"] + entry["dislikes"]:
                self.assertIn(tag, reachable_tags, f"Unreachable tag {tag} for {name}")

    def test_sample_lines_100_percent_roster_coverage_and_backfill(self):
        self.assertEqual(len(self.npcs), 94)
        for npc in self.npcs:
            lines = (npc.get("profile") or {}).get("sample_lines")
            self.assertIsInstance(lines, list, f"Missing sample_lines for {npc['name']}")
            self.assertGreaterEqual(len(lines), 2, f"Need >=2 sample_lines for {npc['name']}")
            for line in lines:
                self.assertIsInstance(line, str)
                text = line.strip()
                self.assertTrue(text, f"Blank sample_line for {npc['name']}")
                self.assertLessEqual(len(text), 60, f"Overlong sample_line for {npc['name']}")

        # Existing saves without sample_lines get backfilled cleanly on load
        reimu = copy.deepcopy(next(n for n in self.npcs if n["name"] == "博丽灵梦"))
        reimu["profile"].pop("sample_lines", None)
        changed = _apply_bundled_npc_backfill({"npcs": [reimu]}, {"npcs": self.npcs})
        self.assertTrue(changed)
        self.assertGreaterEqual(len(reimu["profile"].get("sample_lines") or []), 2)

    def test_personal_events_cover_at_least_42_npcs_and_priority_factions(self):
        pe = self.events["personal_events"]
        covered_npcs = {ev["npc"] for ev in pe if ev.get("npc") in self.npc_names}
        self.assertGreaterEqual(len(covered_npcs), 42)
        priority_roster = {
            # 地狱
            "赫卡提亚·拉碧斯拉祖利", "克劳恩皮丝", "日白残无", "豫母都日狭美", "天火人血枪",
            # 魔法之森三妖精
            "桑尼·米尔克", "露娜·切云德", "斯塔·萨菲娅",
            # 月兔
            "清兰", "铃瑚",
            # 依神姐妹
            "依神女苑", "依神紫苑",
            # 三途河畔
            "戎璎花", "牛崎润美",
            # 灵长园
            "埴安神袿姬", "杖刀偶磨弓",
            # 草根妖怪
            "今泉影狼", "赤蛮奇",
        }
        self.assertEqual(priority_roster - covered_npcs, set())

        activity_ids = {a["id"] for a in self.life["activities"]}
        for ev in pe:
            self.assertIn(ev["npc"], self.npc_names)
            scenes = ev.get("scenes") or ([ev["scene"]] if ev.get("scene") else [])
            self.assertTrue(scenes, f"Personal event missing scene: {ev.get('id')}")
            for sc in scenes:
                self.assertIn(sc, self.locations)
            for req_act in ev.get("required_activities") or []:
                self.assertIn(req_act, activity_ids)

    def test_incidents_have_3_structured_clues_and_80_percent_escalation_beat(self):
        self.assertEqual(len(self.incidents), 12)
        seen_clue_ids = set()
        for inc in self.incidents:
            clues = inc.get("clues") or []
            self.assertGreaterEqual(len(clues), 3, f"Incident {inc['id']} has <3 clues")
            for clue in clues:
                self.assertNotIn(clue["id"], seen_clue_ids)
                seen_clue_ids.add(clue["id"])
                self.assertIn(clue["scene"], self.locations)
                self.assertIn(clue["npc"], self.npc_names)
                self.assertTrue(clue["title"].strip())
                self.assertTrue(clue["summary"].strip())
            beat = inc.get("escalation_beat")
            self.assertIsInstance(beat, dict, f"Missing escalation_beat for {inc['id']}")
            self.assertEqual(beat.get("threshold"), 80)
            self.assertIn(beat.get("weather"), WEATHER_META)
            self.assertIn(beat.get("sender"), self.npc_names)
            self.assertTrue(beat.get("atmosphere", "").strip())
            self.assertTrue(beat.get("letter_title", "").strip())
            self.assertTrue(beat.get("letter_body", "").strip())


class StageA2SelectiveVoiceInjectionAndKVTests(unittest.TestCase):
    def setUp(self):
        self.npcs = _load_json(WORLD_ROOT / "npcs" / "npc_index.json")["npcs"]
        self.by_name = {n["name"]: n for n in self.npcs}

    def test_selective_sample_lines_caps_and_focus_filtering(self):
        scene_npcs = [
            self.by_name["博丽灵梦"],
            self.by_name["雾雨魔理沙"],
            self.by_name["十六夜咲夜"],
            self.by_name["魂魄妖梦"],
        ]
        # Only 1 focus NPC -> only that NPC gets sample_lines, <=2 lines, <80 tokens (~<=96 chars)
        selected = select_focus_sample_lines(scene_npcs, focus_names=["博丽灵梦"])
        self.assertEqual(list(selected.keys()), ["博丽灵梦"])
        self.assertLessEqual(len(selected["博丽灵梦"]), 2)
        self.assertLessEqual(sum(len(s) for s in selected["博丽灵梦"]), 96)

        # Formatted prompt block includes voice anchor ONLY for focus NPC, never for bystanders
        rendered_one = format_npcs_for_ai(scene_npcs, focus_names=["博丽灵梦"])
        self.assertEqual(rendered_one.count("示范口吻："), 1)
        self.assertIn("博丽灵梦", rendered_one)

        # Multi-NPC focus list capped at <=2 focus NPCs total & <=180 chars total
        selected_many = select_focus_sample_lines(
            scene_npcs,
            focus_names=["博丽灵梦", "雾雨魔理沙", "十六夜咲夜", "魂魄妖梦"],
        )
        self.assertLessEqual(len(selected_many), 2)
        total_chars = sum(len(s) for lines in selected_many.values() for s in lines)
        self.assertLessEqual(total_chars, 180)
        for lines in selected_many.values():
            self.assertLessEqual(len(lines), 2)
            self.assertLessEqual(sum(len(s) for s in lines), 96)

        # Explicit empty focus_names (bystander block in 1v1 dialogue) injects zero sample lines
        rendered_none = format_npcs_for_ai(scene_npcs, focus_names=())
        self.assertNotIn("示范口吻：", rendered_none)

    def test_collaborative_context_caps_self_sample_lines_and_omits_bystander_lines(self):
        character = {
            "character_id": "test_a2",
            "timeline_epoch": "epoch-a2",
            "name": "测试旅人",
            "location": "博丽神社",
            "relationships": {"博丽灵梦": 40},
            "world_time": {"day": 1, "period": "午后"},
        }
        records = catalogue(character)
        reimu_id = next(k for k, v in records.items() if v["name"] == "博丽灵梦")
        marisa_id = next(k for k, v in records.items() if v["name"] == "雾雨魔理沙")
        view = EvidenceContext(
            Reader(npc_id=reimu_id, save_id="test_a2", epoch="epoch-a2", task_id="turn-1"),
            character,
            {"active_tasks": []},
            "博丽神社",
            records=records,
            present_ids=[reimu_id, marisa_id],
        )
        self_rows = view.get_npc_context(reimu_id)
        self.assertEqual(len(self_rows), 1)
        self_lines = self_rows[0]["profile"].get("sample_lines") or []
        self.assertGreaterEqual(len(self_lines), 1)
        self.assertLessEqual(len(self_lines), 2)
        self.assertLessEqual(sum(len(s) for s in self_lines), 96)

        other_rows = view.get_npc_context(marisa_id)
        self.assertEqual(len(other_rows), 1)
        self.assertNotIn("sample_lines", other_rows[0]["profile"])

    def test_static_kv_prefix_stays_byte_identical_across_sample_lines_and_incidents(self):
        reimu = self.by_name["博丽灵梦"]
        marisa = self.by_name["雾雨魔理沙"]
        alloc_a, diag_a = budget_context_sections(
            {
                "world_setting": "STATIC_WORLD_SETTING_V0194",
                "npc_info": format_npcs_for_ai([reimu], focus_names=["博丽灵梦"]),
                "story_director": "常规叙事推进",
            },
            total_chars=4000,
        )
        alloc_b, diag_b = budget_context_sections(
            {
                "world_setting": "STATIC_WORLD_SETTING_V0194",
                "npc_info": format_npcs_for_ai([reimu, marisa], focus_names=["雾雨魔理沙"]),
                "story_director": "异变警报：红雾异变进入高危阶段（82%），博丽灵梦紧急来信。",
            },
            total_chars=4000,
        )
        self.assertEqual(STATIC_PREFIX_SECTIONS, frozenset({"world_setting"}))
        self.assertTrue(diag_a["static_prefix_pinned"])
        self.assertTrue(diag_b["static_prefix_pinned"])
        self.assertEqual(alloc_a["world_setting"], alloc_b["world_setting"])
        self.assertNotIn("示范口吻", alloc_a["world_setting"])
        self.assertNotIn("异变警报", alloc_b["world_setting"])
        self.assertIn("示范口吻", alloc_a["npc_info"])
        self.assertIn("异变警报", alloc_b["story_director"])


class StageA2IncidentCluesPressSyncAndEscalationTests(unittest.TestCase):
    def _make_character(self, scene: str = "博丽神社", current_hour: float = 12.0):
        return {
            "name": "测试调查员",
            "status": {"current_scene": scene},
            "time": {"current_hour": current_hour, "day": 1, "period": "午后"},
            "state_revision": 0,
            "timeline_epoch": "epoch-a2",
            "relationships_map": {"博丽灵梦": "友善(初识)"},
            "open_events": [],
            "world_events": [],
            "npc_memories": {},
            "inventory_state": {"items": []},
        }

    def test_free_play_clue_discovery_and_press_sync_without_duplication(self):
        character = self._make_character()
        inc = ensure_incident_state(character)
        template = next(t for t in load_incident_definitions() if t["id"] == inc["id"])
        clue1 = template["clues"][0]

        # Move to clue1's scene and investigate using its keyword
        character["status"]["current_scene"] = clue1["scene"]
        result = {}
        advance_incident_state(
            character,
            result,
            f"仔细调查{clue1['keywords'][0]}的异样线索",
        )
        self.assertIn(clue1["id"], character["incident_state"]["discovered_clues"])
        self.assertTrue(any(c["id"] == clue1["id"] for c in result.get("incident_clues_discovered") or []))

        # Re-discovering same clue is strictly idempotent
        dup = discover_incident_clue(character, character["incident_state"], clue1["id"], source="free_play")
        self.assertIsNone(dup)
        self.assertEqual(character["incident_state"]["discovered_clues"].count(clue1["id"]), 1)

        # Press milestone sync unlocks corresponding press_milestone clue without duplicating
        press_unlocked = sync_incident_clues_from_press(
            character,
            character["incident_state"],
            {"inspected": True, "interview": "已取证", "proved": False},
        )
        self.assertTrue(press_unlocked)
        self.assertEqual(
            len(character["incident_state"]["discovered_clues"]),
            len(set(character["incident_state"]["discovered_clues"])),
        )
        # Syncing same press milestone twice produces no duplicate
        self.assertEqual(
            sync_incident_clues_from_press(
                character,
                character["incident_state"],
                {"inspected": True, "interview": "已取证", "proved": False},
            ),
            [],
        )

    def test_press_action_journey_syncs_incident_clues_end_to_end(self):
        character = self._make_character()
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}
        inc = ensure_incident_state(character, tasks)
        active_id = inc["id"]
        issue = ISSUES[active_id]
        tasks["active_tasks"].append({"id": inc["completion_task_id"], "name": inc["title"], "priority": 1})

        # Follow route 0, move to its scene, and inspect via press.journey.settle
        press_settle(
            character,
            tasks=tasks,
            revision=0,
            epoch="epoch-a2",
            key=active_id,
            command="follow",
            pick=0,
        )
        lead0 = issue.leads[0]
        character["status"]["current_scene"] = lead0.place
        press_settle(
            character,
            tasks=tasks,
            revision=0,
            epoch="epoch-a2",
            key=active_id,
            command="inspect",
        )
        template = next(t for t in load_incident_definitions() if t["id"] == active_id)
        inspect_clue = next(c["id"] for c in template["clues"] if c.get("press_milestone") == "inspect")
        self.assertIn(inspect_clue, character["incident_state"]["discovered_clues"])
        self.assertGreaterEqual(character["incident_state"]["clues_discovered_count"], 1)

    def test_80_percent_escalation_beat_is_idempotent_sets_weather_letter_and_dynamic_context(self):
        character = self._make_character(scene="人里广场", current_hour=0.0)
        inc = ensure_incident_state(character)
        template = next(t for t in load_incident_definitions() if t["id"] == inc["id"])
        beat_cfg = template["escalation_beat"]
        base_hours = float(inc.get("base_hours") or template.get("base_hours") or 72.0)

        # Below 80% countdown (~60% elapsed -> 40% remaining) -> must not fire
        character["time"]["chapter_time_remaining"] = base_hours * 0.40
        res_low = {}
        advance_incident_state(character, res_low, "在人里广场散步看看天气")
        self.assertFalse(character["incident_state"]["escalation_beat_fired"])
        self.assertNotIn("incident_escalation_beat", res_low)

        # Cross >= 80% countdown (~85% elapsed -> 15% remaining) -> fires exactly once
        character["time"]["chapter_time_remaining"] = base_hours * 0.15
        res_fire = {}
        advance_incident_state(character, res_fire, "继续观察异变天象")
        self.assertTrue(character["incident_state"]["escalation_beat_fired"])
        self.assertIn("incident_escalation_beat", res_fire)
        self.assertEqual(res_fire["incident_escalation_beat"]["sender"], beat_cfg["sender"])
        self.assertEqual(character["incident_state"]["escalation_weather"], beat_cfg["weather"])
        self.assertEqual(character["incident_state"]["escalation_dispatch"]["title"], beat_cfg["letter_title"])

        # Weather reflects escalation anomaly
        weather_info = get_season_and_weather(character)
        self.assertEqual(weather_info["weather"], beat_cfg["weather"])

        # Urgent NPC letter added to open_events once
        letter_events = [
            ev for ev in character["open_events"]
            if isinstance(ev, dict) and ev.get("title") == beat_cfg["letter_title"]
        ]
        self.assertEqual(len(letter_events), 1)

        # Dynamic story director context includes clue & escalation summary
        inc_ctx = format_incident_context_for_ai(character)
        self.assertIn("异变线索进度", inc_ctx)
        self.assertIn(beat_cfg["weather"], inc_ctx)
        self.assertIn(beat_cfg["letter_title"], inc_ctx)
        director_ctx = format_story_director_for_ai(character)
        self.assertIn(beat_cfg["letter_title"], director_ctx)

        # Subsequent turns at >=80% MUST NOT re-fire or duplicate the letter
        character["time"]["chapter_time_remaining"] = base_hours * 0.10
        res_again = {}
        advance_incident_state(character, res_again, "再次观察天象")
        self.assertNotIn("incident_escalation_beat", res_again)
        letter_events_after = [
            ev for ev in character["open_events"]
            if isinstance(ev, dict) and ev.get("title") == beat_cfg["letter_title"]
        ]
        self.assertEqual(len(letter_events_after), 1)

        # Starting the next incident resets escalation & clue state cleanly
        character["incident_state"]["status"] = "resolved"
        next_def = start_next_incident(character, {"active_tasks": [], "completed_tasks": []})
        self.assertIsNotNone(next_def)
        next_inc = character["incident_state"]
        self.assertEqual(next_inc["id"], next_def["id"])
        self.assertFalse(next_inc["escalation_beat_fired"])
        self.assertEqual(next_inc["discovered_clues"], [])
        self.assertEqual(next_inc["escalation_weather"], "")

    def test_pre_a2_legacy_v8_to_v14_save_loads_cleanly(self):
        legacy_save = {
            "name": "旧档访客",
            "status": {"current_scene": "博丽神社"},
            "time": {"current_hour": 24, "day": 2, "period": "傍晚"},
            "incident_state": {
                "id": "scarlet_mist",
                "title": "红雾异变",
                "summary": "红雾遮天",
                "stage": "调查中",
                "investigation_progress": 42,
                "threat_level": 45,
                "status": "active",
                "started_hour": 0,
                "base_hours": 72,
                "related_npcs": ["博丽灵梦", "蕾米莉亚·斯卡雷特"],
                "related_locations": ["博丽神社", "红魔馆"],
            },
        }
        ensured = ensure_incident_state(legacy_save)
        self.assertEqual(ensured["id"], "scarlet_mist")
        self.assertEqual(ensured["discovered_clues"], [])
        self.assertFalse(ensured["escalation_beat_fired"])
        self.assertIsNone(ensured["escalation_dispatch"])
        self.assertEqual(ensured["escalation_weather"], "")
        self.assertEqual(len(ensured["clues"]), 3)

    def test_escalation_beat_preserves_more_than_24_existing_open_events_and_sets_hooks(self):
        character = self._make_character(scene="人里广场", current_hour=0.0)
        character["open_events"] = [
            {
                "id": f"existing_evt_{idx}",
                "title": f"既有事件 {idx}",
                "type": "自由探索",
                "scene": "博丽神社",
                "npc_name": "博丽灵梦",
                "description": f"保留的旧事件记录 {idx}",
                "hooks": [],
                "source": "ai",
            }
            for idx in range(30)
        ]
        inc = ensure_incident_state(character)
        template = next(t for t in load_incident_definitions() if t["id"] == inc["id"])
        beat_cfg = template["escalation_beat"]
        base_hours = float(inc.get("base_hours") or template.get("base_hours") or 72.0)

        character["time"]["chapter_time_remaining"] = base_hours * 0.15
        result = {}
        advance_incident_state(character, result, "观察天象变化")

        self.assertTrue(character["incident_state"]["escalation_beat_fired"])
        self.assertEqual(len(character["open_events"]), 31)
        existing_ids = {ev["id"] for ev in character["open_events"] if isinstance(ev, dict)}
        for idx in range(30):
            self.assertIn(f"existing_evt_{idx}", existing_ids)
        letter_event = next(
            ev for ev in character["open_events"]
            if isinstance(ev, dict) and ev.get("title") == beat_cfg["letter_title"]
        )
        self.assertEqual(letter_event.get("hooks"), [])
        self.assertEqual(letter_event.get("source"), "incident_escalation_beat")

    def test_resolving_turn_at_80_percent_threat_skips_escalation_beat_and_clears_weather(self):
        character = self._make_character(scene="博丽神社", current_hour=0.0)
        inc = ensure_incident_state(character)
        template = next(t for t in load_incident_definitions() if t["id"] == inc["id"])
        beat_cfg = template["escalation_beat"]
        base_hours = float(inc.get("base_hours") or template.get("base_hours") or 72.0)

        # Simulate pre-existing escalation weather and >=80% countdown on the exact turn that completes the main task
        inc["escalation_weather"] = beat_cfg["weather"]
        character["time"]["chapter_time_remaining"] = base_hours * 0.10
        tasks_data = {
            "active_tasks": [],
            "completed_tasks": [{"id": inc["completion_task_id"], "name": inc["title"]}],
        }
        result = {}
        advance_incident_state(character, result, "终结异变根源并恢复结界", tasks_data=tasks_data)

        self.assertEqual(character["incident_state"]["status"], "resolved")
        self.assertFalse(character["incident_state"]["escalation_beat_fired"])
        self.assertEqual(character["incident_state"]["escalation_weather"], "")
        self.assertNotIn("incident_escalation_beat", result)
        self.assertFalse(
            any(
                isinstance(ev, dict) and ev.get("title") == beat_cfg["letter_title"]
                for ev in character["open_events"]
            )
        )

        # Peace mode also suppresses escalation_weather in get_season_and_weather
        peace_char = self._make_character(scene="博丽神社", current_hour=0.0)
        peace_inc = ensure_incident_state(peace_char)
        peace_inc["escalation_weather"] = beat_cfg["weather"]
        peace_inc["peace_mode"] = True
        peace_char["time"]["chapter_time_remaining"] = base_hours * 0.10
        peace_res = {}
        advance_incident_state(peace_char, peace_res, "和平日常漫步")
        self.assertFalse(peace_char["incident_state"]["escalation_beat_fired"])
        self.assertNotIn("incident_escalation_beat", peace_res)
        # Normal seasonal weather (not forced escalation_weather override when peace_mode is active)
        peace_char["incident_state"]["escalation_weather"] = "绯想天异象"
        weather_peace = get_season_and_weather(peace_char)
        self.assertNotEqual(weather_peace["weather"], "绯想天异象")

    def test_press_clue_sync_guards_mismatched_key_and_non_active_incident(self):
        character = self._make_character()
        inc = ensure_incident_state(character)
        definitions = load_incident_definitions()
        other_id = next(d["id"] for d in definitions if d["id"] != inc["id"])

        # Mismatched press_page["key"] must unlock zero clues
        wrong_key_unlocked = sync_incident_clues_from_press(
            character,
            inc,
            {"key": other_id, "inspected": True, "interview": "证词", "proved": True},
        )
        self.assertEqual(wrong_key_unlocked, [])
        self.assertEqual(inc["discovered_clues"], [])

        # Non-active incident must unlock zero clues even with matching key or None
        inc["status"] = "resolved"
        inactive_unlocked = sync_incident_clues_from_press(
            character,
            inc,
            {"key": inc["id"], "inspected": True, "interview": "证词", "proved": True},
        )
        self.assertEqual(inactive_unlocked, [])
        self.assertEqual(sync_incident_clues_from_press(character, inc, None), [])
        self.assertEqual(inc["discovered_clues"], [])


class StageA2ValidationAndProducerContractTests(unittest.TestCase):
    def test_stdlib_validator_passes_live_world_and_catches_regressions(self):
        report = validate_world_content(WORLD_ROOT, check_code_tables=True)
        self.assertTrue(report["valid"], report["errors"])
        self.assertEqual(report["counts"]["npc_traits"], 94)
        self.assertEqual(report["counts"]["npc_sample_lines"], 94)
        self.assertGreaterEqual(report["counts"]["personal_event_npcs"], 42)
        self.assertEqual(report["counts"]["incident_clues"], 36)
        self.assertEqual(report["counts"]["incident_escalation_beats"], 12)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_world = Path(tmpdir) / "world_touhou"
            shutil.copytree(WORLD_ROOT, tmp_world)
            # Break sample_lines + npc_traits + escalation_beat
            npc_path = tmp_world / "npcs" / "npc_index.json"
            npc_doc = _load_json(npc_path)
            npc_doc["npcs"][0]["profile"]["sample_lines"] = ["仅一句"]
            npc_path.write_text(json.dumps(npc_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            life_path = tmp_world / "life_content.json"
            life_doc = _load_json(life_path)
            life_doc["npc_traits"].pop("博丽灵梦", None)
            life_path.write_text(json.dumps(life_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            inc_path = tmp_world / "incidents.json"
            inc_doc = _load_json(inc_path)
            inc_doc["incidents"][0].pop("escalation_beat", None)
            inc_path.write_text(json.dumps(inc_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            bad = validate_world_content(tmp_world, check_code_tables=True)
            self.assertFalse(bad["valid"])
            joined = "\n".join(bad["errors"])
            self.assertIn("npc_index.sample_lines", joined)
            self.assertIn("life_content.npc_traits", joined)
            self.assertIn("missing escalation_beat", joined)

    def test_producer_set_relationship_returns_relationship_progress(self):
        test_id = "stage_a2_producer_rel_test"
        char_path = world_manager.get_characters_dir() / f"{test_id}.json"
        tasks_path = world_manager.get_tasks_path(test_id)
        try:
            world_manager.save_character(
                test_id,
                {
                    "character_id": test_id,
                    "profile": {"name": test_id, "identity": "旅人"},
                    "name": test_id,
                    "gm_mode": True,
                    "status": {"current_scene": "博丽神社"},
                    "relationships_map": {"博丽灵梦": "友善(初识)"},
                    "time": {"current_hour": 12, "day": 1, "period": "午后"},
                },
            )
            world_manager.save_tasks(test_id, {"active_tasks": [], "completed_tasks": []})
            client = TestClient(app, base_url="http://127.0.0.1:8000")
            resp = client.post(
                "/api/ghost/producer_console/set_relationship",
                headers={TOKEN_HEADER: SESSION_TOKEN},
                json={
                    "character_id": test_id,
                    "npc_name": "博丽灵梦",
                    "attitude": "挚友",
                    "reason": "高权限测试",
                },
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = resp.json()
            self.assertEqual(payload.get("status"), "ok")
            self.assertIn("relationship_progress", payload)
            self.assertIn("博丽灵梦", payload["relationship_progress"])
            self.assertEqual(payload["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
        finally:
            for p in (char_path, tasks_path):
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            snap_dir = world_manager.get_character_snapshots_dir(test_id, create=False)
            if snap_dir.exists():
                shutil.rmtree(snap_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
