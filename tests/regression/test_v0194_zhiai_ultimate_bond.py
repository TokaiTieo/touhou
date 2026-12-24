"""Unmocked regression tests for the v0.19.4 ultimate '挚爱' bond tier and 1x/2x gameplay bonuses.

Covers:
1. Unlock rule (partner_vow_96):
   - Unconfirmed score=100 stays '挚友' (1x); high score never auto-confirms romance.
   - 'lover' at >=96 cannot skip straight to 'vow'.
   - 'partner' at score=95 cannot propose 'vow'.
   - Confirmed 'partner' (and legacy confirmed '道侣') at score>=96 can propose & accept 'vow'
     (via API/respond_relationship AND explicit respond_from_text) -> stage='挚爱', status='beloved',
     bond_archetype='romance', bond_tier=3, multiplier=2.
   - Graceful step-down when score drops below 96 or romance boundary closes.
2. Exact 1x ('挚友' / >=88 confirmed romance) vs 2x ('挚爱') numeric gameplay buffs across all 4 hooks
   (without abusive double-stacking with legacy bond_archetype tracks):
   - Duel ally assist: priority, mid-phase margin (+6 vs +12 over 4.0 -> 10.0 vs 16.0),
     finale bonus (+8.0 vs +16.0), mid-phase fatigue (2 vs 1 vs 3 baseline), defeat injury (0),
     assist count (1 vs 2) & backward-compatible ally_assist_used.
   - Rest fatigue recovery (-18 baseline, -25 for 1x, -32 for 2x).
   - Barrier resonance recovery (+3 for 1x, +6 for 2x, non-gm_mode).
   - Incident investigation synergy (+4% for 1x, +8% for 2x, preserving turn cap).
3. Narrative prompt framing, static KV prefix invariance (prefix_cache_hit_rate == 1.0),
   codex milestone idempotency ('top_bond:挚爱'), life_view/records vow flow, and V8-V14 save compatibility.
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.character_view_service import character_state
from backend.services.codex_service import sync_character_to_codex
from backend.services.game_rules import (
    _eligible_assist_ally,
    _resolve_eligible_assist_ally,
    preview_turn_ruling,
    resolve_turn_rules,
)
from backend.services.incident_service import advance_incident_state, ensure_incident_state
from backend.services.kites import combat as kite_combat
from backend.services.life_simulation_service import life_view
from backend.services.relationship_dynamics_service import (
    adjust_relationship_dimensions,
    can_propose_vow,
    get_bond_summary,
    initiate_vow_proposal,
    propose_relationship,
    relationship_context,
    relationship_dimensions,
    respond_from_text,
    respond_relationship,
    set_bond_archetype,
)
from backend.services.relationship_policy_service import (
    observe_relationship_boundaries,
    relationship_update_policy,
)
from backend.services.relationship_service import (
    apply_relationship_delta,
    beloved_score_floor,
    bond_tier_multiplier,
    ensure_relationship_progress,
    high_bond_payoff,
    is_beloved_locked,
    resolve_bond_bonuses,
    update_relationships,
)
from backend.services.save_migrations import migrate_save_schema
from backend.services.turn_resolution_service import apply_turn_resolution
from backend.world_manager import ensure_character_fields


def _make_character(char_id: str = "test_zhiai_01", *, scene: str = "博丽神社", day: int = 3, hour: float = 12.0) -> dict:
    char = {
        "character_id": char_id,
        "profile": {"name": "旅人", "identity": "外来者"},
        "status": {"current_scene": scene, "is_dead": False},
        "time": {"current_day": day, "current_hour": hour, "chapter_time_remaining": 72},
        "player_state": {
            "灵力": 60,
            "结界共鸣": 35,
            "弹幕熟练度": 20,
            "调查熟练度": 0,
            "交涉熟练度": 0,
            "生存熟练度": 0,
            "疲劳": 50,
            "受伤": 0,
            "异变污染": 5,
        },
        "spellcard_loadout": ["灵符「梦想封印」", "恋符「极限火花」"],
        "relationships_map": {},
        "relationship_progress": {},
        "relationship_dimensions": {},
        "relationship_boundaries": {},
        "relationship_proposals": [],
        "relationships_history": [],
        "gm_mode": False,
    }
    return ensure_character_fields(char)


def _set_bond_state(
    char: dict,
    npc_name: str,
    *,
    score: float,
    status: str = "unconfirmed",
    stage: str | None = None,
    archetype: str = "",
    tier: int = 0,
    romance_boundary: str = "",
) -> None:
    dims = relationship_dimensions(char, npc_name)
    dims["familiarity"] = score
    dims["trust"] = max(dims.get("trust", 0), 10)
    dims["closeness"] = max(dims.get("closeness", 0), 10)
    dims["shared_events"] = max(dims.get("shared_events", 0), 5)
    dims["mood"] = 10
    dims["status"] = status
    if archetype:
        dims["bond_archetype"] = archetype
    if tier:
        dims["bond_tier"] = tier
    resolved_stage = stage or ("挚爱" if status == "beloved" else "伴侣" if status == "partner" else "恋人" if status == "lover" else "挚友" if score >= 88 else "亲密")
    char.setdefault("relationships_map", {})[npc_name] = f"{resolved_stage}(测试设定)"
    char.setdefault("relationship_progress", {})[npc_name] = {
        "score": float(score),
        "stage": resolved_stage,
        "attitude": f"{resolved_stage}(测试设定)",
    }
    if romance_boundary:
        char.setdefault("relationship_boundaries", {})[npc_name] = {"romance": romance_boundary}
    ensure_relationship_progress(char)


class TestZhiaiUnlockRule(unittest.TestCase):
    def test_unconfirmed_score_100_stays_zhiyou_and_1x(self):
        char = _make_character("zhiai_unconfirmed")
        _set_bond_state(char, "博丽灵梦", score=100, status="unconfirmed", stage="挚友")
        # Even if an AI update tries to write "挚爱" without confirmed vow, it must clamp to "挚友"
        update_relationships(char, "博丽灵梦:挚爱(想跳过确认)", 12.0)
        progress = ensure_relationship_progress(char)["博丽灵梦"]
        self.assertEqual(progress["stage"], "挚友")
        self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 1)
        ok, reason = can_propose_vow(char, "博丽灵梦")
        self.assertFalse(ok)
        self.assertIn("伴侣", reason)

    def test_lover_cannot_skip_to_vow_and_partner_below_96_cannot_vow(self):
        char = _make_character("zhiai_gates")
        _set_bond_state(char, "雾雨魔理沙", score=98, status="lover", stage="恋人", archetype="romance", tier=2)
        ok_lover, reason_lover = can_propose_vow(char, "雾雨魔理沙")
        self.assertFalse(ok_lover)
        self.assertIn("伴侣", reason_lover)
        self.assertEqual(bond_tier_multiplier(char, "雾雨魔理沙"), 1)

        _set_bond_state(char, "博丽灵梦", score=95, status="partner", stage="伴侣", archetype="romance", tier=2)
        ok_95, reason_95 = can_propose_vow(char, "博丽灵梦")
        self.assertFalse(ok_95)
        self.assertIn("96", reason_95)
        self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 1)

    def test_partner_at_96_propose_and_accept_vow_promotes_to_beloved_2x(self):
        char = _make_character("zhiai_partner_vow")
        _set_bond_state(char, "博丽灵梦", score=96, status="partner", stage="伴侣", archetype="romance", tier=2)

        ok, reason = can_propose_vow(char, "博丽灵梦")
        self.assertTrue(ok, reason)

        # life_view exposes vow candidate before proposal
        lv = life_view(char)
        self.assertTrue(any(c["npc_name"] == "博丽灵梦" for c in lv["vow_candidates"]))

        proposal = initiate_vow_proposal(char, "博丽灵梦")
        self.assertEqual(proposal["kind"], "vow")
        self.assertEqual(proposal["title"], "终极誓约")
        self.assertEqual(proposal["status"], "pending")

        # Pending vow blocks duplicate proposals and is exposed in bond summary
        ok_dup, _ = can_propose_vow(char, "博丽灵梦")
        self.assertFalse(ok_dup)
        summary_pending = get_bond_summary(char, "博丽灵梦")
        self.assertEqual(summary_pending["pending_vow_id"], proposal["id"])

        respond_relationship(char, proposal["id"], "accept")

        dims = relationship_dimensions(char, "博丽灵梦")
        self.assertEqual(dims["status"], "beloved")
        self.assertEqual(dims["bond_archetype"], "romance")
        self.assertEqual(dims["bond_tier"], 3)

        prog = ensure_relationship_progress(char)["博丽灵梦"]
        self.assertEqual(prog["stage"], "挚爱")
        self.assertTrue(prog["high_bond_unlocked"])
        self.assertEqual(prog["high_bond_badge"], "此生挚爱")
        self.assertEqual(prog["high_bond_tier"], "ultimate")
        self.assertEqual(prog["high_bond_multiplier"], 2)
        self.assertTrue(char["relationships_map"]["博丽灵梦"].startswith("挚爱("))
        self.assertGreaterEqual(len(char.get("relationships_history") or []), 1)

        # Multiplier & bond summary
        self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 2)
        summary = get_bond_summary(char, "博丽灵梦")
        self.assertEqual(summary["stage"], "挚爱")
        self.assertEqual(summary["bond_tier"], 3)
        self.assertEqual(summary["title"], "此生挚爱")
        self.assertEqual(summary["bond_multiplier"], 2)
        self.assertEqual(summary["bond_tier_label"], "ultimate")
        self.assertIn("2x", summary["bond_bonus_summary"])

        # set_bond_archetype preserves tier=3 for beloved >=96
        reapplied = set_bond_archetype(char, "博丽灵梦", "romance")
        self.assertEqual(reapplied["bond_tier"], 3)
        self.assertEqual(reapplied["title"], "此生挚爱")

        # Subsequent propose_relationship on beloved only issues invitation, never vow/deepen
        dims["last_proposal_hour"] = -999
        next_prop = propose_relationship(char, ["博丽灵梦"])
        self.assertIsNotNone(next_prop)
        self.assertEqual(next_prop["kind"], "invitation")

    def test_legacy_daolv_auto_propose_and_text_acceptance(self):
        char = _make_character("zhiai_daolv_text")
        _set_bond_state(char, "帕秋莉", score=97, status="legacy_confirmed", stage="道侣", archetype="romance", tier=2)
        relationship_dimensions(char, "帕秋莉")["last_proposal_hour"] = -999

        prop = propose_relationship(char, ["帕秋莉"])
        self.assertIsNotNone(prop)
        self.assertEqual(prop["kind"], "vow")

        responded = respond_from_text(char, "我愿意与你许下终极誓约，结为挚爱", "帕秋莉")
        self.assertIsNotNone(responded)
        self.assertEqual(responded["status"], "accepted")
        self.assertEqual(relationship_dimensions(char, "帕秋莉")["status"], "beloved")
        self.assertEqual(bond_tier_multiplier(char, "帕秋莉"), 2)

    def test_graceful_step_down_on_score_drop_or_closed_romance(self):
        char = _make_character("zhiai_downgrade")
        _set_bond_state(char, "十六夜咲夜", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        self.assertEqual(bond_tier_multiplier(char, "十六夜咲夜"), 2)
        self.assertTrue(is_beloved_locked(char, "十六夜咲夜"))

        # Active 挚爱 locks affinity against negative deltas (score stays 98, delta == 0, stage stays 挚爱)
        blocked = apply_relationship_delta(char, "十六夜咲夜", -6, "产生误会")
        self.assertEqual(blocked["delta"], 0.0)
        self.assertEqual(blocked["score"], 98.0)
        self.assertEqual(blocked["stage"], "挚爱")
        self.assertTrue(blocked["affinity_locked"])
        prog = ensure_relationship_progress(char)["十六夜咲夜"]
        self.assertEqual(prog["score"], 98.0)
        self.assertEqual(prog["stage"], "挚爱")
        self.assertEqual(bond_tier_multiplier(char, "十六夜咲夜"), 2)

        # Positive delta still applies and ratchets up the no-decay floor (98 -> 100)
        raised = apply_relationship_delta(char, "十六夜咲夜", 5, "重归于好")
        self.assertEqual(raised["score"], 100.0)
        self.assertEqual(raised["delta"], 2.0)
        self.assertEqual(bond_tier_multiplier(char, "十六夜咲夜"), 2)

        # Close romance boundary -> exits 挚爱, steps down to non-romance '挚友' (1x), rewrites stale 挚爱 prefix, and restores decay
        char["relationship_boundaries"]["十六夜咲夜"] = {"romance": "closed"}
        prog_closed = ensure_relationship_progress(char)["十六夜咲夜"]
        self.assertEqual(prog_closed["stage"], "挚友")
        self.assertTrue(prog_closed["attitude"].startswith("挚友"))
        self.assertTrue(char["relationships_map"]["十六夜咲夜"].startswith("挚友"))
        self.assertFalse(is_beloved_locked(char, "十六夜咲夜"))
        self.assertEqual(bond_tier_multiplier(char, "十六夜咲夜"), 1)
        bonuses = resolve_bond_bonuses(char, "十六夜咲夜")
        self.assertEqual(bonuses["multiplier"], 1)
        self.assertEqual(bonuses["duel_assist_limit"], 1)
        self.assertFalse(bonuses["affinity_locked"])

        after_drop = apply_relationship_delta(char, "十六夜咲夜", -10, "解除誓约后的疏离")
        self.assertEqual(after_drop["score"], 90.0)
        self.assertEqual(after_drop["delta"], -10.0)

    def test_p1_raw_llm_zhiai_cannot_bypass_vow_for_non_romance_lover_or_partner(self):
        # Case 1A: Non-romance tracks (confidant, danmaku_rival, faction_ally) at score >= 96
        for track, npc_name in (
            ("confidant", "雾雨魔理沙"),
            ("danmaku_rival", "琪露诺"),
            ("faction_ally", "射命丸文"),
        ):
            char = _make_character(f"p1_{track}")
            _set_bond_state(char, npc_name, score=96, status="unconfirmed", stage="挚友")
            set_bond_archetype(char, npc_name, track)
            update_relationships(
                char,
                f"{npc_name}:挚爱(一起看星星)",
                12,
                interaction_text="我喜欢和你一起喝茶",
            )
            self.assertEqual(relationship_dimensions(char, npc_name)["status"], track)
            self.assertEqual(ensure_relationship_progress(char)[npc_name]["stage"], "挚友")
            self.assertTrue(char["relationships_map"][npc_name].startswith("挚友("))
            self.assertFalse(char["relationships_map"][npc_name].startswith("挚爱"))
            self.assertEqual(bond_tier_multiplier(char, npc_name), 1)

            # Raw LLM "恋人(...)" is also clamped for non-romance tracks
            update_relationships(
                char,
                f"{npc_name}:恋人(月下告白)",
                13,
                interaction_text="我喜欢你",
            )
            self.assertTrue(char["relationships_map"][npc_name].startswith("挚友("))
            self.assertEqual(bond_tier_multiplier(char, npc_name), 1)

        # Case 1B: Confirmed partner at score >= 96 WITHOUT vow (normal & GM without confirmation_override)
        for gm_flag in (False, True):
            char_p = _make_character(f"p1_partner_gm_{int(gm_flag)}")
            char_p["gm_mode"] = gm_flag
            _set_bond_state(char_p, "博丽灵梦", score=96, status="partner", stage="伴侣", archetype="romance", tier=2)
            update_relationships(
                char_p,
                "博丽灵梦:挚爱(永远在一起)",
                12,
                interaction_text="我喜欢你",
            )
            self.assertEqual(relationship_dimensions(char_p, "博丽灵梦")["status"], "partner")
            self.assertEqual(ensure_relationship_progress(char_p)["博丽灵梦"]["stage"], "伴侣")
            self.assertTrue(char_p["relationships_map"]["博丽灵梦"].startswith("伴侣("))
            self.assertFalse(char_p["relationships_map"]["博丽灵梦"].startswith("挚爱"))
            self.assertEqual(bond_tier_multiplier(char_p, "博丽灵梦"), 1)

        # Case 1C: Confirmed lover at score >= 96 WITHOUT partner/vow
        char_l = _make_character("p1_lover")
        _set_bond_state(char_l, "十六夜咲夜", score=96, status="lover", stage="恋人", archetype="romance", tier=2)
        update_relationships(
            char_l,
            "十六夜咲夜:挚爱(誓言)",
            12,
            interaction_text="我喜欢你",
        )
        self.assertEqual(relationship_dimensions(char_l, "十六夜咲夜")["status"], "lover")
        self.assertEqual(ensure_relationship_progress(char_l)["十六夜咲夜"]["stage"], "恋人")
        self.assertTrue(char_l["relationships_map"]["十六夜咲夜"].startswith("恋人("))
        self.assertFalse(char_l["relationships_map"]["十六夜咲夜"].startswith("挚爱"))
        self.assertEqual(bond_tier_multiplier(char_l, "十六夜咲夜"), 1)

    def test_p2_friendship_closure_and_score_drop_sync_stale_zhiai_attitude(self):
        # Case 2A: beloved accepts routine invitation -> chooses "friendship" ("保持朋友")
        char_f = _make_character("p2_friendship")
        _set_bond_state(char_f, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        relationship_dimensions(char_f, "博丽灵梦")["last_proposal_hour"] = -999
        prop = propose_relationship(char_f, ["博丽灵梦"])
        self.assertIsNotNone(prop)
        self.assertEqual(prop["kind"], "invitation")

        respond_relationship(char_f, prop["id"], "friendship")
        prog_f = char_f["relationship_progress"]["博丽灵梦"]
        self.assertEqual(prog_f["stage"], "挚友")
        self.assertTrue(prog_f["attitude"].startswith("挚友("))
        self.assertTrue(char_f["relationships_map"]["博丽灵梦"].startswith("挚友("))
        self.assertFalse(char_f["relationships_map"]["博丽灵梦"].startswith("挚爱"))
        self.assertEqual(bond_tier_multiplier(char_f, "博丽灵梦"), 1)

        # Case 2B: beloved save whose score dropped to 90 (< 96) heals stale 挚爱 prefix on ensure_relationship_progress
        char_d = _make_character("p2_score_drop")
        _set_bond_state(char_d, "雾雨魔理沙", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        char_d["relationship_progress"]["雾雨魔理沙"]["score"] = 90.0
        char_d["relationship_dimensions"]["雾雨魔理沙"]["familiarity"] = 90.0
        prog_d = ensure_relationship_progress(char_d)["雾雨魔理沙"]
        self.assertEqual(prog_d["stage"], "伴侣")
        self.assertTrue(prog_d["attitude"].startswith("伴侣("))
        self.assertTrue(char_d["relationships_map"]["雾雨魔理沙"].startswith("伴侣("))
        self.assertEqual(bond_tier_multiplier(char_d, "雾雨魔理沙"), 1)

    def test_p3_codex_top_bond_zhiai_recorded_when_entering_from_above_88(self):
        import tempfile
        from pathlib import Path
        from backend import world_manager
        from backend.services.codex_service import load_codex

        orig_worlds_dir = world_manager.WORLDS_DIR
        with tempfile.TemporaryDirectory() as tmp_dir:
            world_manager.WORLDS_DIR = Path(tmp_dir)
            try:
                # Path 1: GM confirmation_override promoting 92 -> 96+ "挚爱" via update_relationships
                char_gm = _make_character("p3_gm_override")
                char_gm["gm_mode"] = True
                _set_bond_state(char_gm, "博丽灵梦", score=92, status="partner", stage="伴侣", archetype="romance", tier=2)
                update_relationships(
                    char_gm,
                    "博丽灵梦:挚爱(制作人直通誓约)",
                    12,
                    confirmation_override=True,
                )
                codex_1 = load_codex()
                self.assertIn("top_bond:挚爱", codex_1.get("bond_milestones", {}).get("博丽灵梦", []))
                # Re-running must stay idempotent
                update_relationships(
                    char_gm,
                    "博丽灵梦:挚爱(再次确认誓约)",
                    13,
                    confirmation_override=True,
                )
                codex_1b = load_codex()
                self.assertEqual(codex_1b["bond_milestones"]["博丽灵梦"].count("top_bond:挚爱"), 1)

                # Path 2: beloved NPC recovering from score 92 -> 97 via apply_relationship_delta
                char_rec = _make_character("p3_delta_recover")
                _set_bond_state(char_rec, "十六夜咲夜", score=92, status="beloved", stage="伴侣", archetype="romance", tier=3)
                apply_relationship_delta(char_rec, "十六夜咲夜", 5, "重温终极誓约")
                codex_2 = load_codex()
                self.assertIn("top_bond:挚爱", codex_2.get("bond_milestones", {}).get("十六夜咲夜", []))
                apply_relationship_delta(char_rec, "十六夜咲夜", 1, "持续相守")
                codex_2b = load_codex()
                self.assertEqual(codex_2b["bond_milestones"]["十六夜咲夜"].count("top_bond:挚爱"), 1)
            finally:
                world_manager.WORLDS_DIR = orig_worlds_dir


class TestZhiai1x2xGameplayBonuses(unittest.TestCase):
    def test_duel_ally_assist_1x_vs_2x_exact_numbers_and_priority(self):
        # 1. Priority: when both 1x '挚友' and 2x '挚爱' are present, '挚爱' is prioritized
        char_prio = _make_character("zhiai_duel_prio")
        _set_bond_state(char_prio, "雾雨魔理沙", score=92, status="unconfirmed", stage="挚友")
        _set_bond_state(char_prio, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        scene_npcs = [
            {"name": "蕾米莉亚·斯卡蕾特", "profile": {"encounter_tier": "危险"}},
            {"name": "雾雨魔理沙", "profile": {}},
            {"name": "博丽灵梦", "profile": {}},
        ]
        resolved = _resolve_eligible_assist_ally(char_prio, scene_npcs, "蕾米莉亚·斯卡蕾特")
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["name"], "博丽灵梦")
        self.assertEqual(resolved["multiplier"], 2)
        self.assertEqual(_eligible_assist_ally(char_prio, scene_npcs, "蕾米莉亚·斯卡蕾特"), "博丽灵梦")

        # 2. Exact 1x ('挚友') duel mechanics
        char_1x = _make_character("zhiai_duel_1x")
        _set_bond_state(char_1x, "雾雨魔理沙", score=90, status="unconfirmed", stage="挚友")
        npcs_1x = [
            {"name": "琪露诺", "profile": {"encounter_tier": "普通"}},
            {"name": "雾雨魔理沙", "profile": {}},
        ]
        # Phase 1: declare
        res_p1 = {"time_cost": 0.25}
        resolve_turn_rules(char_1x, res_p1, "起手宣言「梦想封印」与琪露诺展开对决", npcs_1x, npc_name="琪露诺")
        self.assertEqual(char_1x["active_duel"]["eligible_ally"], "雾雨魔理沙")
        self.assertEqual(char_1x["active_duel"]["ally_assist_limit"], 1)
        self.assertEqual(char_1x["active_duel"]["ally_assist_count"], 0)
        self.assertEqual(res_p1["spellcard_result"]["cost"]["疲劳"], 3)  # baseline

        # Phase 2: 1x ally assist -> margin 10.0 (+6 over 4.0), fatigue 2 (-1 vs 3), used=True after 1 use
        ruling_1x_mid = preview_turn_ruling(char_1x, "请求雾雨魔理沙盟友援护", npcs_1x, npc_name="琪露诺")
        self.assertEqual(ruling_1x_mid["score_margin"], 10.0)
        self.assertEqual(ruling_1x_mid["assist_fatigue_cost"], 2)
        self.assertEqual(ruling_1x_mid["ally_assist_count"], 1)
        self.assertEqual(ruling_1x_mid["ally_assist_limit"], 1)
        self.assertTrue(ruling_1x_mid["ally_assist_used"])
        res_p2 = {"time_cost": 0.25}
        resolve_turn_rules(char_1x, res_p2, "请求雾雨魔理沙盟友援护", npcs_1x, npc_name="琪露诺", preview=ruling_1x_mid)
        self.assertEqual(res_p2["spellcard_result"]["cost"]["疲劳"], 2)
        self.assertTrue(char_1x["active_duel"]["ally_assist_used"])
        self.assertIsNone(char_1x["active_duel"]["eligible_ally"])

        # 3. Exact 2x ('挚爱') duel mechanics: 2 assists per duel!
        char_2x = _make_character("zhiai_duel_2x")
        _set_bond_state(char_2x, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        npcs_2x = [
            {"name": "琪露诺", "profile": {"encounter_tier": "普通"}},
            {"name": "博丽灵梦", "profile": {}},
        ]
        # Phase 1: declare
        res_2x_p1 = {"time_cost": 0.25}
        ruling_2x_p1 = preview_turn_ruling(char_2x, "起手宣言「梦想封印」与琪露诺展开对决", npcs_2x, npc_name="琪露诺")
        resolve_turn_rules(char_2x, res_2x_p1, "起手宣言「梦想封印」与琪露诺展开对决", npcs_2x, npc_name="琪露诺", preview=ruling_2x_p1)
        self.assertEqual(char_2x["active_duel"]["ally_assist_limit"], 2)
        self.assertEqual(char_2x["active_duel"]["eligible_ally_multiplier"], 2)

        # Kite combat tactics expose 2/2 挚爱援护
        kite_tactics = kite_combat.tactics(char_2x, npcs_2x)
        assist_tactic = next(t for t in kite_tactics if t["id"] == "ally_assist")
        self.assertIn("2/2", assist_tactic["label"])

        # Phase 2: 1st 2x assist
        ruling_2x_p2 = preview_turn_ruling(char_2x, "请求博丽灵梦盟友援护", npcs_2x, npc_name="琪露诺")
        self.assertEqual(ruling_2x_p2["score_margin"], 16.0)
        self.assertEqual(ruling_2x_p2["assist_fatigue_cost"], 1)
        self.assertEqual(ruling_2x_p2["ally_assist_count"], 1)
        self.assertEqual(ruling_2x_p2["ally_assist_limit"], 2)
        self.assertFalse(ruling_2x_p2["ally_assist_used"])
        self.assertEqual(ruling_2x_p2["eligible_ally"], "博丽灵梦")
        res_2x_p2 = {"time_cost": 0.25}
        resolve_turn_rules(char_2x, res_2x_p2, "请求博丽灵梦盟友援护", npcs_2x, npc_name="琪露诺", preview=ruling_2x_p2)
        self.assertEqual(res_2x_p2["spellcard_result"]["cost"]["疲劳"], 1)
        self.assertFalse(char_2x["active_duel"]["ally_assist_used"])
        self.assertEqual(char_2x["active_duel"]["ally_assist_count"], 1)
        self.assertEqual(char_2x["active_duel"]["eligible_ally"], "博丽灵梦")

        # Kite tactics now show 1/2 remaining!
        kite_tactics_2 = kite_combat.tactics(char_2x, npcs_2x)
        assist_tactic_2 = next(t for t in kite_tactics_2 if t["id"] == "ally_assist")
        self.assertIn("1/2", assist_tactic_2["label"])

        # Phase 3 (finale): 2nd 2x assist allowed, uses +16.0 finale bonus and exhausts 2/2
        ruling_2x_p3 = preview_turn_ruling(char_2x, "请求博丽灵梦盟友援护", npcs_2x, npc_name="琪露诺")
        self.assertFalse(ruling_2x_p3["duel_continues"])
        self.assertEqual(ruling_2x_p3["assist_ally"], "博丽灵梦")
        self.assertEqual(ruling_2x_p3["assist_ally_multiplier"], 2)
        self.assertEqual(ruling_2x_p3["ally_assist_count"], 2)
        self.assertEqual(ruling_2x_p3["ally_assist_limit"], 2)
        self.assertTrue(ruling_2x_p3["ally_assist_used"])

        # 4. Exact finale bonus delta: compare 0x vs 1x (+8.0) vs 2x (+16.0) on identical duel state
        base_duel = {
            "status": "active",
            "opponent": "琪露诺",
            "spellcard_name": "灵符「梦想封印」",
            "phase": 2,
            "max_phases": 3,
            "observed_pattern": False,
            "graze_stacks": 0,
            "switch_count": 0,
            "adaptation_reset": True,  # isolate finale tactic bonus from adaptation reset
            "ally_assist_used": False,
            "ally_assist_count": 0,
            "tactics_used": ["declare", "graze"],
        }
        c0 = _make_character("finale_cmp")
        c0["active_duel"] = copy.deepcopy(base_duel)
        c1 = copy.deepcopy(c0)
        _set_bond_state(c1, "雾雨魔理沙", score=90, status="unconfirmed", stage="挚友")
        c2 = copy.deepcopy(c0)
        _set_bond_state(c2, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)

        r0 = preview_turn_ruling(c0, "请求协助盟友援护", [{"name": "琪露诺", "profile": {"encounter_tier": "普通"}}], npc_name="琪露诺")
        r1 = preview_turn_ruling(c1, "请求协助盟友援护", [{"name": "琪露诺", "profile": {"encounter_tier": "普通"}}, {"name": "雾雨魔理沙", "profile": {}}], npc_name="琪露诺")
        r2 = preview_turn_ruling(c2, "请求协助盟友援护", [{"name": "琪露诺", "profile": {"encounter_tier": "普通"}}, {"name": "博丽灵梦", "profile": {}}], npc_name="琪露诺")
        self.assertAlmostEqual(r1["score_margin"] - r0["score_margin"], 8.0, places=1)
        self.assertAlmostEqual(r2["score_margin"] - r0["score_margin"], 16.0, places=1)

        # 5. Defeat injury is 0 when assisted (both 1x and 2x)
        c_defeat = _make_character("zhiai_defeat_injury")
        c_defeat["player_state"]["灵力"] = 5
        c_defeat["player_state"]["弹幕熟练度"] = 0
        c_defeat["player_state"]["疲劳"] = 80
        _set_bond_state(c_defeat, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        c_defeat["active_duel"] = copy.deepcopy(base_duel)
        c_defeat["active_duel"]["opponent"] = "八云紫"
        boss_npcs = [{"name": "八云紫", "profile": {"encounter_tier": "贤者"}}, {"name": "博丽灵梦", "profile": {}}]
        r_def = preview_turn_ruling(c_defeat, "请求博丽灵梦盟友援护", boss_npcs, npc_name="八云紫")
        res_def = {"time_cost": 0.25}
        resolve_turn_rules(c_defeat, res_def, "请求博丽灵梦盟友援护", boss_npcs, npc_name="八云紫", preview=r_def)
        self.assertEqual(res_def["spellcard_result"]["cost"]["受伤"], 0)
        self.assertEqual(c_defeat["player_state"]["受伤"], 0)

    def test_rest_fatigue_and_barrier_resonance_exact_0x_1x_2x_no_double_stack(self):
        # Baseline (0x)
        c0 = _make_character("rest_0x")
        c0["player_state"]["疲劳"] = 60
        c0["player_state"]["结界共鸣"] = 30
        res0 = {"time_cost": 1}
        resolve_turn_rules(c0, res0, "在神社廊下休息片刻", scene_npcs=[])
        self.assertEqual(c0["player_state"]["疲劳"], 42)  # -18
        self.assertEqual(c0["player_state"]["结界共鸣"], 30)  # +0

        # 1x ('挚友' + confidant + romance track must NOT double-stack!)
        c1 = _make_character("rest_1x")
        c1["player_state"]["疲劳"] = 60
        c1["player_state"]["结界共鸣"] = 30
        _set_bond_state(c1, "雾雨魔理沙", score=92, status="partner", stage="伴侣", archetype="confidant", tier=2)
        res1 = {"time_cost": 1}
        resolve_turn_rules(c1, res1, "在神社廊下休息片刻", scene_npcs=[{"name": "雾雨魔理沙"}])
        self.assertEqual(c1["player_state"]["疲劳"], 35)  # -25 (-7 extra)
        self.assertEqual(c1["player_state"]["结界共鸣"], 33)  # +3

        # 2x ('挚爱')
        c2 = _make_character("rest_2x")
        c2["player_state"]["疲劳"] = 60
        c2["player_state"]["结界共鸣"] = 30
        _set_bond_state(c2, "博丽灵梦", score=99, status="beloved", stage="挚爱", archetype="romance", tier=3)
        res2 = {"time_cost": 1}
        resolve_turn_rules(c2, res2, "在神社廊下休息片刻", scene_npcs=[{"name": "博丽灵梦"}])
        self.assertEqual(c2["player_state"]["疲劳"], 28)  # -32 (-14 extra = exact 2x of -7)
        self.assertEqual(c2["player_state"]["结界共鸣"], 36)  # +6 (exact 2x of +3)

    def test_incident_investigation_exact_0x_1x_2x_no_double_stack(self):
        tasks = {"active_tasks": [], "completed_tasks": [], "removed_tasks": []}

        # Baseline (0x)
        c0 = _make_character("inv_0x")
        ensure_incident_state(c0, tasks)
        res0 = {"time_cost": 0.5}
        advance_incident_state(c0, res0, "仔细调查异变线索", tasks, scene_npcs=[])
        self.assertEqual(c0["incident_state"]["investigation_progress"], 6)

        # 1x ('挚友' present, even combined with faction_ally -> +4%, no double-stack!)
        c1 = _make_character("inv_1x")
        ensure_incident_state(c1, tasks)
        _set_bond_state(c1, "雾雨魔理沙", score=90, status="unconfirmed", stage="挚友", archetype="faction_ally", tier=2)
        res1 = {"time_cost": 0.5}
        advance_incident_state(c1, res1, "仔细调查异变线索", tasks, scene_npcs=[{"name": "雾雨魔理沙"}])
        self.assertEqual(c1["incident_state"]["investigation_progress"], 10)  # 6 + 4

        # 2x ('挚爱' present -> +8%, exact 2x of +4%, no double-stack with faction_ally!)
        c2 = _make_character("inv_2x")
        ensure_incident_state(c2, tasks)
        _set_bond_state(c2, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        _set_bond_state(c2, "雾雨魔理沙", score=60, status="faction_ally", stage="友善", archetype="faction_ally", tier=1)
        res2 = {"time_cost": 0.5}
        advance_incident_state(c2, res2, "仔细调查异变线索", tasks, scene_npcs=[{"name": "博丽灵梦"}])
        self.assertEqual(c2["incident_state"]["investigation_progress"], 14)  # 6 + 8

        # Via apply_turn_resolution end-to-end: presence-aware!
        c3 = _make_character("inv_turn_res")
        ensure_incident_state(c3, tasks)
        _set_bond_state(c3, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        res3 = {"time_cost": 0.5, "description": "调查红雾"}
        apply_turn_resolution(c3, res3, "在神社周边调查红雾线索", "博丽神社", tasks, scene_npcs=[{"name": "博丽灵梦"}])
        self.assertEqual(c3["incident_state"]["investigation_progress"], 14)


class TestZhiaiPromptCodexAndMigrations(unittest.TestCase):
    def test_dynamic_prompt_framing_codex_idempotency_and_payoff(self):
        char = _make_character("zhiai_prompt_codex")
        _set_bond_state(char, "博丽灵梦", score=99, status="beloved", stage="挚爱", archetype="romance", tier=3)

        payoff = high_bond_payoff("挚爱", 99, status="beloved")
        self.assertTrue(payoff["unlocked"])
        self.assertEqual(payoff["tier"], "ultimate")
        self.assertEqual(payoff["multiplier"], 2)
        self.assertTrue(payoff["affinity_locked"])
        self.assertEqual(payoff["badge"], "此生挚爱")
        self.assertIn("好感锁定不降", payoff["note"])

        summary = get_bond_summary(char, "博丽灵梦")
        self.assertTrue(summary["affinity_locked"])
        self.assertIn("好感锁定不降", summary["bond_bonus_summary"])

        ctx = relationship_context(char, ["博丽灵梦"])
        self.assertIn("【究极羁绊·挚爱（此生挚爱·双倍羁绊·好感锁定不降）】", ctx)

        # Codex milestone idempotency
        codex = sync_character_to_codex(char)
        reimu_milestones = codex["bond_milestones"].get("博丽灵梦", [])
        self.assertIn("top_bond:挚爱", reimu_milestones)
        codex2 = sync_character_to_codex(char)
        self.assertEqual(codex2["bond_milestones"]["博丽灵梦"].count("top_bond:挚爱"), 1)

    def test_v8_to_v14_legacy_zhiai_save_migration_and_view(self):
        # Legacy V12 save carrying "挚爱" in relationships_map
        legacy_v12 = {
            "character_id": "legacy_v12_zhiai",
            "save_version": 12,
            "profile": {"name": "旧档旅人", "identity": "外来者"},
            "status": {"current_scene": "博丽神社", "is_dead": False},
            "time": {"current_day": 5, "current_hour": 14},
            "relationships_map": {
                "博丽灵梦": "挚爱(旧档相守)",
                "雾雨魔理沙": "挚友(莫逆之交)",
                "帕秋莉": "道侣(同修)",
            },
            "relationship_progress": {
                "博丽灵梦": {"score": 98, "stage": "挚爱", "attitude": "挚爱(旧档相守)"},
                "雾雨魔理沙": {"score": 90, "stage": "挚友", "attitude": "挚友(莫逆之交)"},
                "帕秋莉": {"score": 96, "stage": "道侣", "attitude": "道侣(同修)"},
            },
        }
        changed = migrate_save_schema(legacy_v12)
        self.assertTrue(changed)
        migrated = ensure_character_fields(legacy_v12)
        self.assertEqual(migrated["save_version"], 14)
        self.assertEqual(migrated["relationship_dimensions"]["博丽灵梦"]["status"], "beloved")
        self.assertEqual(migrated["relationship_dimensions"]["博丽灵梦"]["bond_tier"], 3)
        self.assertEqual(migrated["relationship_dimensions"]["帕秋莉"]["status"], "legacy_confirmed")

        progress = ensure_relationship_progress(migrated)
        self.assertEqual(progress["博丽灵梦"]["stage"], "挚爱")
        self.assertEqual(progress["博丽灵梦"]["high_bond_badge"], "此生挚爱")
        self.assertEqual(bond_tier_multiplier(migrated, "博丽灵梦"), 2)
        self.assertEqual(bond_tier_multiplier(migrated, "雾雨魔理沙"), 1)
        self.assertEqual(bond_tier_multiplier(migrated, "帕秋莉"), 1)

        # Character view preserves 挚爱 and respects relationship_boundaries
        view = character_state(migrated)
        self.assertEqual(view["relationship_progress"]["博丽灵梦"]["stage"], "挚爱")
        self.assertEqual(view["relationship_progress"]["博丽灵梦"]["high_bond_multiplier"], 2)
        self.assertTrue(view["relationship_progress"]["博丽灵梦"]["high_bond_affinity_locked"])


class TestZhiaiNoDecayRule(unittest.TestCase):
    def test_negative_delta_and_legacy_zhiai_never_decay(self):
        # Active beloved NPC at 97
        char = _make_character("nodecay_delta")
        _set_bond_state(char, "博丽灵梦", score=97, status="beloved", stage="挚爱", archetype="romance", tier=3)
        res = apply_relationship_delta(char, "博丽灵梦", -25, "巨大误会")
        self.assertEqual(res["score"], 97.0)
        self.assertEqual(res["delta"], 0.0)
        self.assertEqual(res["stage"], "挚爱")
        self.assertTrue(res["affinity_locked"])
        self.assertEqual(char["relationship_progress"]["博丽灵梦"]["pacing_reason"], "beloved_affinity_locked")
        self.assertEqual(char["relationship_dimensions"]["博丽灵梦"]["familiarity"], 97.0)
        self.assertTrue(char["relationships_map"]["博丽灵梦"].startswith("挚爱("))
        self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 2)

        # Normalized legacy V12 "挚爱" save also locks affinity against decay
        legacy = {
            "character_id": "nodecay_legacy_v12",
            "save_version": 12,
            "profile": {"name": "旧档旅人", "identity": "外来者"},
            "status": {"current_scene": "博丽神社", "is_dead": False},
            "time": {"current_day": 4, "current_hour": 10},
            "relationships_map": {"雾雨魔理沙": "挚爱(旧档誓约)"},
            "relationship_progress": {
                "雾雨魔理沙": {"score": 96, "stage": "挚爱", "attitude": "挚爱(旧档誓约)"},
            },
        }
        migrate_save_schema(legacy)
        ensure_character_fields(legacy)
        res_legacy = apply_relationship_delta(legacy, "雾雨魔理沙", -15, "争吵")
        self.assertEqual(res_legacy["score"], 96.0)
        self.assertEqual(res_legacy["delta"], 0.0)
        self.assertEqual(res_legacy["stage"], "挚爱")
        self.assertTrue(res_legacy["affinity_locked"])
        self.assertEqual(bond_tier_multiplier(legacy, "雾雨魔理沙"), 2)

    def test_hostile_and_lower_stage_llm_updates_preserve_zhiai_and_report_zero_delta(self):
        char = _make_character("nodecay_llm")
        _set_bond_state(char, "博丽灵梦", score=97, status="beloved", stage="挚爱", archetype="romance", tier=3)

        # Incidental refusal phrasing in normal chat must not silently close active 挚爱 romance
        observe_relationship_boundaries(char, "博丽灵梦", "停下，不要在别人面前谈恋爱的事")
        self.assertNotEqual(char["relationship_boundaries"]["博丽灵梦"].get("romance"), "closed")
        self.assertTrue(is_beloved_locked(char, "博丽灵梦"))

        # Declining a routine invitation sets cooldown + refusal signal, but must not drop 挚爱 score
        relationship_dimensions(char, "博丽灵梦")["last_proposal_hour"] = -999
        inv = propose_relationship(char, ["博丽灵梦"])
        self.assertIsNotNone(inv)
        respond_relationship(char, inv["id"], "decline")
        pol = relationship_update_policy(char, "博丽灵梦", 97.0, 20.0, "不要靠近我，停下")
        self.assertEqual(pol["score"], 97.0)
        self.assertEqual(pol["reason"], "beloved_affinity_locked")

        for raw_update in (
            "博丽灵梦:冷淡(闹了点小别扭)",
            "博丽灵梦:厌恶(一时气话)",
            "博丽灵梦:仇恨(剧烈争吵)",
            "博丽灵梦:挚友(想退回朋友)",
            "博丽灵梦:恋人(略微降温)",
        ):
            accepted = update_relationships(char, raw_update, 14, interaction_text="产生争执")
            self.assertEqual(accepted["博丽灵梦"]["score"], 97.0)
            self.assertEqual(accepted["博丽灵梦"]["delta"], 0.0)
            self.assertEqual(accepted["博丽灵梦"]["stage"], "挚爱")
            self.assertTrue(accepted["博丽灵梦"]["affinity_locked"])
            self.assertEqual(accepted["博丽灵梦"]["pacing_reason"], "beloved_affinity_locked")
            self.assertEqual(relationship_dimensions(char, "博丽灵梦")["status"], "beloved")
            self.assertEqual(relationship_dimensions(char, "博丽灵梦")["familiarity"], 97.0)
            self.assertTrue(char["relationships_map"]["博丽灵梦"].startswith("挚爱("))
            self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 2)

        # Even GM update_relationships downward respects no-decay lock while active 挚爱
        char["gm_mode"] = True
        gm_res = update_relationships(char, "博丽灵梦:冷淡(测试降分)", 15, confirmation_override=True)
        self.assertEqual(gm_res["博丽灵梦"]["score"], 97.0)
        self.assertEqual(gm_res["博丽灵梦"]["delta"], 0.0)
        self.assertEqual(gm_res["博丽灵梦"]["stage"], "挚爱")

    def test_negative_dimension_deltas_clamped_for_zhiai(self):
        char = _make_character("nodecay_dims")
        _set_bond_state(char, "十六夜咲夜", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        dims = relationship_dimensions(char, "十六夜咲夜")
        dims["trust"] = 40.0
        dims["closeness"] = 45.0
        dims["romantic_interest"] = 90.0

        out = adjust_relationship_dimensions(
            char,
            "十六夜咲夜",
            {"familiarity": -15, "trust": -10, "closeness": -8, "romantic_interest": -20},
        )
        self.assertTrue(out["affinity_locked"])
        self.assertEqual(out["deltas"]["familiarity"], 0.0)
        self.assertEqual(out["deltas"]["trust"], 0.0)
        self.assertEqual(out["deltas"]["closeness"], 0.0)
        self.assertEqual(out["deltas"]["romantic_interest"], 0.0)
        self.assertEqual(dims["familiarity"], 98.0)
        self.assertEqual(char["relationship_progress"]["十六夜咲夜"]["score"], 98.0)
        self.assertEqual(char["relationship_progress"]["十六夜咲夜"]["stage"], "挚爱")

        # Direct low familiarity tampering is also healed back to locked floor on ensure_relationship_progress
        dims["familiarity"] = 80.0
        prog = ensure_relationship_progress(char)["十六夜咲夜"]
        self.assertEqual(prog["score"], 98.0)
        self.assertEqual(dims["familiarity"], 98.0)
        self.assertEqual(prog["stage"], "挚爱")

    def test_positive_floor_ratchets_up_96_to_98_to_100(self):
        char = _make_character("nodecay_ratchet")
        _set_bond_state(char, "博丽灵梦", score=96, status="beloved", stage="挚爱", archetype="romance", tier=3)
        self.assertEqual(beloved_score_floor(char, "博丽灵梦"), 96.0)

        # Positive increase 96 -> 98 raises floor to 98
        up1 = apply_relationship_delta(char, "博丽灵梦", 2, "共赏神社夜樱")
        self.assertEqual(up1["score"], 98.0)
        self.assertEqual(up1["delta"], 2.0)
        self.assertEqual(beloved_score_floor(char, "博丽灵梦"), 98.0)

        # Drop attempt from 98 -> 97 is blocked at 98 (delta == 0)
        blocked1 = apply_relationship_delta(char, "博丽灵梦", -1, "拌嘴")
        self.assertEqual(blocked1["score"], 98.0)
        self.assertEqual(blocked1["delta"], 0.0)

        # LLM "挚爱(...)" (nominal score 96) also cannot drag 98 back down to 96
        llm_keep = update_relationships(char, "博丽灵梦:挚爱(清晨一同泡茶)", 14)
        self.assertEqual(llm_keep["博丽灵梦"]["score"], 98.0)
        self.assertEqual(llm_keep["博丽灵梦"]["delta"], 0.0)
        self.assertEqual(llm_keep["博丽灵梦"]["attitude"], "挚爱(清晨一同泡茶)")

        # Further increase 98 -> 100 caps cleanly at 100 and locks floor at 100
        up2 = apply_relationship_delta(char, "博丽灵梦", 5, "携手守望幻想乡")
        self.assertEqual(up2["score"], 100.0)
        self.assertEqual(up2["delta"], 2.0)
        self.assertEqual(beloved_score_floor(char, "博丽灵梦"), 100.0)

        blocked2 = apply_relationship_delta(char, "博丽灵梦", -30, "严重分歧")
        self.assertEqual(blocked2["score"], 100.0)
        self.assertEqual(blocked2["delta"], 0.0)

    def test_other_tiers_still_allow_normal_affinity_decay(self):
        cases = (
            ("雾雨魔理沙", 92, "unconfirmed", "挚友", ""),
            ("帕秋莉", 92, "lover", "恋人", "romance"),
            ("十六夜咲夜", 95, "partner", "伴侣", "romance"),
        )
        for npc_name, start_score, status, stage, archetype in cases:
            char = _make_character(f"decay_{status}")
            _set_bond_state(
                char,
                npc_name,
                score=start_score,
                status=status,
                stage=stage,
                archetype=archetype,
                tier=2 if archetype else 0,
            )
            self.assertFalse(is_beloved_locked(char, npc_name))

            res = apply_relationship_delta(char, npc_name, -8, "误会产生隔阂")
            self.assertEqual(res["score"], float(start_score - 8))
            self.assertEqual(res["delta"], -8.0)
            self.assertFalse(res["affinity_locked"])

            llm_drop = update_relationships(char, f"{npc_name}:冷淡(继续冷战)", 15)
            self.assertLess(llm_drop[npc_name]["score"], float(start_score - 8))
            self.assertLess(llm_drop[npc_name]["delta"], 0.0)

            dim_before = relationship_dimensions(char, npc_name)["familiarity"]
            dim_out = adjust_relationship_dimensions(char, npc_name, {"familiarity": -5})
            self.assertFalse(dim_out["affinity_locked"])
            self.assertLess(relationship_dimensions(char, npc_name)["familiarity"], dim_before)

    def test_explicit_friendship_breakup_exits_zhiai_and_restores_normal_decay(self):
        char = _make_character("nodecay_breakup")
        _set_bond_state(char, "博丽灵梦", score=98, status="beloved", stage="挚爱", archetype="romance", tier=3)
        relationship_dimensions(char, "博丽灵梦")["last_proposal_hour"] = -999
        prop = propose_relationship(char, ["博丽灵梦"])
        self.assertIsNotNone(prop)

        respond_relationship(char, prop["id"], "friendship")
        self.assertFalse(is_beloved_locked(char, "博丽灵梦"))
        self.assertEqual(char["relationship_boundaries"]["博丽灵梦"]["romance"], "closed")
        self.assertEqual(char["relationship_progress"]["博丽灵梦"]["stage"], "挚友")
        self.assertTrue(char["relationships_map"]["博丽灵梦"].startswith("挚友("))
        self.assertFalse(get_bond_summary(char, "博丽灵梦")["affinity_locked"])
        self.assertEqual(bond_tier_multiplier(char, "博丽灵梦"), 1)

        # Normal decay is restored immediately after breakup
        drop_delta = apply_relationship_delta(char, "博丽灵梦", -12, "退回普通朋友后的疏远")
        self.assertEqual(drop_delta["score"], 86.0)
        self.assertEqual(drop_delta["delta"], -12.0)
        self.assertFalse(drop_delta["affinity_locked"])

        drop_llm = update_relationships(char, "博丽灵梦:冷淡(渐行渐远)", 20)
        self.assertLess(drop_llm["博丽灵梦"]["score"], 86.0)
        self.assertLess(drop_llm["博丽灵梦"]["delta"], 0.0)


if __name__ == "__main__":
    unittest.main()
