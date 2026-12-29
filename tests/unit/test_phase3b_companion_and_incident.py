"""Phase 3B unit tests: CompanionTravelModifier, IncidentTravelModifier,
bidirectional incident-waymarks causality, relevance-scored AI context bridge,
and V8-V14 save backward compatibility.
"""

from __future__ import annotations

import copy
import unittest

from backend.services.companion_service import (
    companion_eligibility,
    dismiss_companion,
    get_active_companion,
    invite_companion,
)
from backend.services.incident_waymark_bridge import (
    active_incident_for_scenes,
    regional_incident_atmosphere,
    try_surface_waymark_incident_lead,
)
from backend.services.npc_schedule_service import COMPANION_TRAVELING, scheduled_location
from backend.services.offline_context_bridge import (
    format_offline_context_for_ai,
    score_offline_context_candidates,
)
from backend.services.save_migrations import migrate_save_schema
from backend.services.turn_prompt_service import SYSTEM_DYNAMIC_DELIMITER, render_prompt_parts
from backend.services.waymarks import ledger, lodging, tea
from backend.services.world_economy_service import (
    _scene_present_npc_names,
    perform_travel,
    preview_travel,
)


def _base_character(
    *,
    scene: str = "博丽神社",
    day: int = 2,
    hour: float = 10.0,
    fatigue: float = 15.0,
    pollution: float = 4.0,
    resonance: float = 40.0,
    gm_mode: bool = False,
):
    return {
        "id": "phase3b_unit",
        "world_id": "world_touhou",
        "save_version": 14,
        "gm_mode": gm_mode,
        "profile": {"name": "异变旅人", "identity": "旅人"},
        "status": {"current_scene": scene, "is_dead": False},
        "time": {"current_day": day, "current_hour": hour, "chapter_time_remaining": 60},
        "player_state": {
            "疲劳": fatigue,
            "异变污染": pollution,
            "结界共鸣": resonance,
            "生存熟练度": 0.0,
            "受伤": 0.0,
        },
        "inventory": {"currency": 200, "items": [], "equipment": {}},
        "relationships": {},
        "relationship_progress": {},
        "relationship_dimensions": {},
        "relationship_boundaries": {},
        "unlocked_locations": {
            "博丽神社": {"status": "entered"},
            "红魔馆": {"status": "entered"},
            "魔法之森": {"status": "entered"},
            "人间之里": {"status": "entered"},
            "雾之湖": {"status": "entered"},
        },
        "incident_state": {},
    }


def _set_bond(char, npc_name: str, *, score: float, stage: str, tier: int, archetype: str = "friendship"):
    char["relationships"][npc_name] = stage
    char["relationship_progress"][npc_name] = {"score": score, "stage": stage, "attitude": stage}
    char["relationship_dimensions"][npc_name] = {
        "npc_name": npc_name,
        "familiarity": score,
        "trust": 12.0,
        "closeness": 12.0,
        "romantic_interest": 80.0 if archetype == "romance" else 10.0,
        "mood": 10.0,
        "shared_events": 6,
        "status": "beloved" if tier == 3 else ("partner" if archetype == "romance" else "best_friend"),
        "bond_archetype": archetype,
        "bond_tier": tier,
    }


def _rift_incident(*, threat: float = 55.0, escalation: int = 1, status: str = "active"):
    return {
        "id": "touhou_rift",
        "title": "结界裂隙异变",
        "status": status,
        "threat_progress": threat,
        "escalation_level": escalation,
        "escalation_beat_fired": escalation >= 2,
        "investigation_progress": 20.0,
        "related_locations": ["博丽神社", "人间之里", "魔法之森"],
        "discovered_clues": [],
    }


class CompanionTravelModifierTests(unittest.TestCase):
    def test_best_friend_1x_vs_beloved_2x_quote_execution_parity_and_non_negative_floors(self):
        # 1x 挚友 vs 2x 挚爱 on night high-danger route (base fatigue 2, base night pollution 2.0)
        friend_char = _base_character(scene="博丽神社", day=2, hour=22.0, resonance=35.0)
        _set_bond(friend_char, "博丽灵梦", score=90.0, stage="挚友", tier=2, archetype="friendship")
        inv_f = invite_companion(friend_char, "博丽灵梦", present_names=["博丽灵梦"])
        self.assertEqual(inv_f["companion"]["multiplier"], 1)

        f_preview = preview_travel(friend_char, "红魔馆")
        f_actual = perform_travel(copy.deepcopy(friend_char), "红魔馆")
        self.assertEqual(f_preview["fatigue"], f_actual["fatigue_delta"])
        self.assertEqual(f_preview["pollution"], f_actual["pollution_delta"])
        self.assertEqual(f_preview["companion"]["multiplier"], 1)
        self.assertEqual(f_preview["companion"]["fatigue_saved"], 1)
        self.assertEqual(f_preview["companion"]["pollution_saved"], 1.0)
        self.assertGreaterEqual(f_preview["fatigue"], 0)
        self.assertGreaterEqual(f_preview["pollution"], 0.0)

        beloved_char = _base_character(scene="博丽神社", day=2, hour=22.0, resonance=35.0)
        _set_bond(beloved_char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        inv_b = invite_companion(beloved_char, "博丽灵梦", present_names=["博丽灵梦"])
        self.assertEqual(inv_b["companion"]["multiplier"], 2)

        b_preview = preview_travel(beloved_char, "红魔馆")
        b_actual = perform_travel(copy.deepcopy(beloved_char), "红魔馆")
        self.assertEqual(b_preview["fatigue"], b_actual["fatigue_delta"])
        self.assertEqual(b_preview["pollution"], b_actual["pollution_delta"])
        self.assertEqual(b_preview["companion"]["multiplier"], 2)
        self.assertEqual(b_preview["companion"]["fatigue_saved"], 2)
        self.assertEqual(b_preview["companion"]["pollution_saved"], 2.0)
        self.assertEqual(b_preview["fatigue"], f_preview["fatigue"] - 1)
        self.assertEqual(b_preview["pollution"], 0.0)

        # Short low-fatigue route verifies non-negative floor (base fatigue 1, 挚爱 -2 -> floor 0)
        short_char = _base_character(scene="博丽神社", day=2, hour=10.0)
        _set_bond(short_char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(short_char, "博丽灵梦", present_names=["博丽灵梦"])
        short_prev = preview_travel(short_char, "人间之里")
        self.assertEqual(short_prev["fatigue"], 0)
        self.assertEqual(short_prev["pollution"], 0.0)

    def test_companion_stays_present_at_destination_and_emits_beloved_home_echo(self):
        char = _base_character(scene="魔法之森", day=2, hour=10.0)
        _set_bond(char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(char, "博丽灵梦", present_names=["博丽灵梦"])

        # Companion follows player via scheduled_location without ghosting at origin
        self.assertEqual(scheduled_location("博丽灵梦", 10, "博丽神社", char), ("魔法之森", COMPANION_TRAVELING))

        # Travel to 博丽神社 (Reimu's home scene) -> triggers exclusive 挚爱 arrival echo
        res = perform_travel(char, "博丽神社")
        self.assertTrue(res["moved"])
        self.assertEqual(scheduled_location("博丽灵梦", 11, "博丽神社", char), ("博丽神社", COMPANION_TRAVELING))
        self.assertIn("博丽灵梦", _scene_present_npc_names(char, "博丽神社"))
        self.assertTrue(res.get("beloved_echo"))
        self.assertIn("博丽灵梦", res["beloved_echo"])
        self.assertIn("挚爱回响", res["travel_note"])
        self.assertEqual(char["travel_companion"]["trips_together"], 1)

    def test_companion_invite_validation_and_dismiss(self):
        char = _base_character(scene="博丽神社")
        # Low bond rejected
        _set_bond(char, "博丽灵梦", score=60.0, stage="熟识", tier=1, archetype="friendship")
        check = companion_eligibility(char, "博丽灵梦", present_names=["博丽灵梦"])
        self.assertFalse(check["eligible"])
        with self.assertRaises(ValueError):
            invite_companion(char, "博丽灵梦", present_names=["博丽灵梦"])

        # High bond but absent from scene rejected
        _set_bond(char, "博丽灵梦", score=92.0, stage="挚友", tier=2, archetype="friendship")
        with self.assertRaises(ValueError):
            invite_companion(char, "博丽灵梦", present_names=["雾雨魔理沙"])

        # Present high bond succeeds and dismiss clears cleanly
        invite_companion(char, "博丽灵梦", present_names=["博丽灵梦"])
        self.assertIsNotNone(get_active_companion(char))
        out = dismiss_companion(char)
        self.assertTrue(out["changed"])
        self.assertIsNone(get_active_companion(char))
        # Idempotent second dismiss
        out2 = dismiss_companion(char)
        self.assertFalse(out2["changed"])

    def test_deleted_custom_npc_immediately_loses_active_companion_and_buffs(self):
        char = _base_character(scene="博丽神社", day=2, hour=22.0, resonance=35.0)
        char["custom_npcs"] = [
            {
                "id": "npc_custom_ghost01",
                "name": "临时幽灵",
                "location_id": "loc_hakurei",
                "location_name": "博丽神社",
                "active": True,
                "dead": False,
            }
        ]
        _set_bond(char, "临时幽灵", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(char, "临时幽灵", present_names=["临时幽灵"])
        self.assertIsNotNone(get_active_companion(char))
        with_comp = preview_travel(char, "红魔馆")
        self.assertEqual(with_comp["companion"]["npc_name"], "临时幽灵")
        self.assertEqual(with_comp["pollution"], 0.0)

        # Delete custom NPC from save while high bond remains in relationship_progress
        char["custom_npcs"] = []
        self.assertIsNone(get_active_companion(char))
        without_comp = preview_travel(char, "红魔馆")
        self.assertNotIn("companion", without_comp)
        self.assertEqual(without_comp["pollution"], 2.0)


class IncidentTravelAndWaymarkCausalityTests(unittest.TestCase):
    def test_incident_hazard_tiers_and_companion_buffering_quote_parity(self):
        # Advisory tier (<40 threat, level 0): 0 pollution, advisory note present
        advisory_char = _base_character(scene="博丽神社", day=2, hour=10.0)
        advisory_char["incident_state"] = _rift_incident(threat=20.0, escalation=0)
        adv_prev = preview_travel(advisory_char, "魔法之森")
        self.assertEqual(adv_prev["pollution"], 0.0)
        self.assertEqual(adv_prev["incident_hazard"]["severity"], "advisory")

        # Elevated tier (threat 55, level 1): +1.0 pollution
        elev_char = _base_character(scene="博丽神社", day=2, hour=10.0)
        elev_char["incident_state"] = _rift_incident(threat=55.0, escalation=1)
        elev_prev = preview_travel(elev_char, "魔法之森")
        elev_act = perform_travel(copy.deepcopy(elev_char), "魔法之森")
        self.assertEqual(elev_prev["pollution"], 1.0)
        self.assertEqual(elev_act["pollution_delta"], 1.0)
        self.assertEqual(elev_prev["incident_hazard"]["severity"], "elevated")

        # Severe tier (threat 80, level 2): +2.0 pollution, buffered by 挚爱 companion (2x -> -2.0 -> 0.0)
        sev_char = _base_character(scene="博丽神社", day=2, hour=10.0)
        sev_char["incident_state"] = _rift_incident(threat=80.0, escalation=2)
        sev_solo = preview_travel(sev_char, "人间之里")
        self.assertEqual(sev_solo["pollution"], 2.0)
        self.assertEqual(sev_solo["incident_hazard"]["severity"], "severe")

        _set_bond(sev_char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(sev_char, "博丽灵梦", present_names=["博丽灵梦"])
        sev_comp_prev = preview_travel(sev_char, "人间之里")
        sev_comp_act = perform_travel(copy.deepcopy(sev_char), "人间之里")
        self.assertEqual(sev_comp_prev["pollution"], 0.0)
        self.assertEqual(sev_comp_act["pollution_delta"], 0.0)
        self.assertIn("博丽灵梦", sev_comp_prev["incident_hazard"]["buffered_by"])

    def test_waymarks_to_incident_lead_bridge_is_idempotent_and_non_spoiler(self):
        char = _base_character(scene="魔法之森")
        char["incident_state"] = _rift_incident(threat=50.0, escalation=1)

        lead1 = try_surface_waymark_incident_lead(
            char,
            scene="魔法之森",
            command="visit",
            milestone_label="风物志重逢",
            ref="moss.0",
        )
        self.assertIsNotNone(lead1)
        self.assertEqual(lead1["clue_id"], "touhou_rift_clue_2")
        self.assertIn("touhou_rift_clue_2", char["incident_state"]["discovered_clues"])
        progress_after_1 = char["incident_state"]["investigation_progress"]
        self.assertGreater(progress_after_1, 20.0)
        self.assertLessEqual(progress_after_1, 92.0)

        # Exact replay returns None and does NOT double-grant progress or duplicate leads
        lead_dup = try_surface_waymark_incident_lead(
            char,
            scene="魔法之森",
            command="visit",
            milestone_label="风物志重逢",
            ref="moss.0",
        )
        self.assertIsNone(lead_dup)
        self.assertEqual(char["incident_state"]["investigation_progress"], progress_after_1)
        self.assertEqual(len(char["incident_state"]["waymark_leads"]), 1)

    def test_tea_and_lodging_companion_and_incident_atmosphere_reactivity(self):
        char = _base_character(scene="魔法之森", day=2, hour=18.0, fatigue=24.0)
        char["incident_state"] = _rift_incident(threat=55.0, escalation=1)
        # Discover a local waymark in world_state so tea & lodging menus open
        forest_mark = next(m for m in ledger.KNOWN.values() if m.scene == "魔法之森")
        char["world_state"] = {
            "waymarks": {"魔法之森": forest_mark.id},
            "waybook": {},
        }
        _set_bond(char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(char, "博丽灵梦", present_names=["博丽灵梦"])

        book = ledger.read(char)
        landscape = {"魔法之森": forest_mark}
        menu = tea.menu(char, book, landscape, "魔法之森")
        self.assertIsNotNone(menu)
        self.assertIn("结界裂隙异变", menu.get("incident_note", ""))
        self.assertIn("同行", menu["cups"][0].get("bond_note", ""))

        bed = lodging.preview(
            char,
            "魔法之森",
            42.0,  # Day 2 18:00
            54.0,  # Day 3 06:00 (covers 22:00-06:00 sleep window)
        )
        self.assertEqual(bed["rate"], 5)  # 3 base + 2x beloved companion
        self.assertIn("同行", bed.get("bond_note", ""))
        self.assertIn("结界裂隙异变", bed.get("incident_note", ""))

        # Resolved incident yields celebratory relief echo
        char["incident_state"]["status"] = "resolved"
        atmo = regional_incident_atmosphere(char, "魔法之森")
        self.assertIsNotNone(atmo)
        self.assertEqual(atmo["status"], "resolved")
        self.assertIn("平息", atmo["note"])
        self.assertIsNone(active_incident_for_scenes(char, "魔法之森"))

    def test_unknown_custom_incident_id_never_borrows_catalog_locations_or_clues(self):
        # Case A: unknown incident without related_locations must NOT inherit touhou_rift locations
        char_a = _base_character(scene="博丽神社", day=2, hour=10.0)
        char_a["incident_state"] = {
            "id": "custom_unknown_incident_999",
            "title": "自定义测试异变",
            "status": "active",
            "threat_progress": 80.0,
            "escalation_level": 2,
            "discovered_clues": [],
        }
        self.assertIsNone(active_incident_for_scenes(char_a, "博丽神社", "魔法之森"))
        self.assertIsNone(regional_incident_atmosphere(char_a, "博丽神社"))
        prev_a = preview_travel(char_a, "魔法之森")
        self.assertNotIn("incident_hazard", prev_a)
        self.assertEqual(prev_a["pollution"], 0.0)

        # Case B: unknown incident with explicit related_locations uses only its own scenes and NEVER injects touhou_rift clues
        char_b = _base_character(scene="魔法之森", day=2, hour=10.0)
        char_b["incident_state"] = {
            "id": "custom_unknown_incident_999",
            "title": "自定义测试异变",
            "status": "active",
            "threat_progress": 80.0,
            "escalation_level": 2,
            "related_locations": ["魔法之森"],
            "discovered_clues": [],
        }
        hazard_b = active_incident_for_scenes(char_b, "魔法之森")
        self.assertIsNotNone(hazard_b)
        self.assertEqual(hazard_b["incident_id"], "custom_unknown_incident_999")
        self.assertIsNone(active_incident_for_scenes(char_b, "博丽神社"))

        lead = try_surface_waymark_incident_lead(
            char_b,
            scene="魔法之森",
            command="visit",
            milestone_label="风物志重逢",
            ref="moss.0",
        )
        self.assertIsNone(lead)
        self.assertEqual(char_b["incident_state"]["discovered_clues"], [])

        # Resolved unknown incident with explicit related_locations still renders relief cleanly without traceback
        char_b["incident_state"]["status"] = "resolved"
        atmo_resolved = regional_incident_atmosphere(char_b, "魔法之森")
        self.assertIsNotNone(atmo_resolved)
        self.assertEqual(atmo_resolved["status"], "resolved")


class RelevanceScoredOfflineContextBridgeTests(unittest.TestCase):
    def test_tier_ordering_budget_determinism_and_static_kv_prefix_preserved(self):
        char = _base_character(scene="魔法之森", day=3, hour=11.0)
        char["incident_state"] = _rift_incident(threat=60.0, escalation=1)
        _set_bond(char, "博丽灵梦", score=98.0, stage="挚爱", tier=3, archetype="romance")
        invite_companion(char, "博丽灵梦", present_names=["博丽灵梦"])
        try_surface_waymark_incident_lead(
            char, scene="魔法之森", command="visit", milestone_label="风物志重逢", ref="moss.0"
        )
        # Add a discovered local waymark and a present NPC with high bond (Tiers 1, 2, 3, 4)
        _set_bond(char, "雾雨魔理沙", score=90.0, stage="挚友", tier=2, archetype="friendship")
        char["world_state"] = {
            "waymarks": {"moss.0": {"at": 24}},
            "lantern": {"done": ["ch1"], "letters": ["l1"]},
        }

        snapshot = copy.deepcopy(char)
        candidates = score_offline_context_candidates(char, present_npcs=["博丽灵梦", "雾雨魔理沙"])
        # Non-mutating
        self.assertEqual(char, snapshot)
        self.assertGreaterEqual(len(candidates), 3)
        # Tier 1 companion must rank strictly first
        self.assertEqual(candidates[0].tier, 1)
        self.assertEqual(candidates[0].key, "companion")
        # Scores strictly non-increasing
        scores = [c.score for c in candidates]
        self.assertEqual(scores, sorted(scores, reverse=True))

        # Bounded budget drops lower-priority fallback first
        tight = format_offline_context_for_ai(char, max_chars=90, present_npcs=["博丽灵梦"])
        self.assertLessEqual(len(tight), 90)
        self.assertIn("博丽灵梦", tight)

        # Bare/legacy save returns empty string
        bare = _base_character(scene="博丽神社")
        bare["incident_state"] = {}
        self.assertEqual(format_offline_context_for_ai(bare), "")

        # Static KV prefix byte-identity check (system_prompt MUST NOT change when offline_context changes)
        tpl = f"静态系统前缀规则{SYSTEM_DYNAMIC_DELIMITER}当前场景：{{scene}}"
        sys_without, user_without = render_prompt_parts(
            tpl,
            {"scene": "博丽神社", "user_input": "环顾四周", "offline_context": ""},
            "允许自由探索",
        )
        sys_with, user_with = render_prompt_parts(
            tpl,
            {
                "scene": "魔法之森",
                "user_input": "环顾四周",
                "offline_context": format_offline_context_for_ai(char, present_npcs=["博丽灵梦"]),
            },
            "允许自由探索",
        )
        self.assertEqual(sys_without, sys_with)
        self.assertIn("博丽灵梦", user_with)
        self.assertNotIn("博丽灵梦", user_without)


class SaveSchemaBackwardCompatibilityTests(unittest.TestCase):
    def test_v8_to_v14_legacy_saves_load_without_travel_companion(self):
        for ver in (8, 10, 12, 13, 14):
            legacy = {
                "id": f"legacy_v{ver}",
                "save_version": ver,
                "world_id": "world_touhou",
                "profile": {"name": f"旧档V{ver}"},
                "status": {"current_scene": "博丽神社", "is_dead": False},
                "time": {"current_day": 1, "current_hour": 8},
                "player_state": {"疲劳": 0, "异变污染": 0, "结界共鸣": 30},
            }
            migrate_save_schema(legacy)
            self.assertEqual(legacy["save_version"], 14)
            self.assertIsNone(get_active_companion(legacy))
            self.assertIsNone(legacy.get("travel_companion"))
            prev = preview_travel(legacy, "人间之里")
            self.assertNotIn("companion", prev)


if __name__ == "__main__":
    unittest.main()
