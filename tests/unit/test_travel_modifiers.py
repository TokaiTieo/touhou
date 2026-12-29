"""Unit tests for the composable travel modifier pipeline and world_economy_service parity."""

from __future__ import annotations

import copy
import unittest

from backend.services.travel_modifiers import (
    DEFAULT_TRAVEL_PIPELINE,
    TravelArrivalContext,
    TravelCostContext,
    TravelModifier,
    TravelModifierPipeline,
    TravelQuoteContext,
    build_default_travel_pipeline,
)
from backend.services.world_economy_service import (
    perform_travel,
    preview_travel,
    travel_hours,
)


def _sample_character(
    *,
    scene: str = "博丽神社",
    day: int = 1,
    hour: float = 10.0,
    fatigue: float = 10.0,
    resonance: float = 35.0,
    gm_mode: bool = False,
):
    return {
        "id": "travel_mod_test",
        "world_id": "world_touhou",
        "gm_mode": gm_mode,
        "profile": {"name": "行旅旅人"},
        "status": {"current_scene": scene, "is_dead": False},
        "time": {"day": day, "current_hour": hour},
        "player_state": {
            "疲劳": fatigue,
            "异变污染": 0.0,
            "结界共鸣": resonance,
            "生存熟练度": 0.0,
            "受伤": 0.0,
        },
        "inventory": {"currency": 100, "items": [], "equipment": {}},
        "relationships": {},
        "unlocked_locations": {scene: {"status": "entered"}},
    }


class TravelModifierPipelineTests(unittest.TestCase):
    def test_default_pipeline_phase_ordering_is_deterministic(self):
        pipeline = build_default_travel_pipeline()
        self.assertEqual(
            [m.name for m in pipeline.modifiers_for("quote")][:2],
            ["waymark_shortcut", "waymark_relay"],
        )
        self.assertEqual(
            [m.name for m in pipeline.modifiers_for("cost")][:7],
            [
                "night_hazard",
                "incident_hazard",
                "waymark_shortcut",
                "waymark_market_lift",
                "outing_rest_stop",
                "waymark_way_help",
                "companion_travel",
            ],
        )
        self.assertEqual(
            [m.name for m in pipeline.modifiers_for("arrive")][:9],
            [
                "waymark_market_lift",
                "outing_rest_stop",
                "festival_banner",
                "waymark_shortcut",
                "waymark_relay",
                "waymark_scenery",
                "waymark_way_help",
                "companion_travel",
                "incident_hazard",
            ],
        )

    def test_registration_replacement_unregistration_and_isolation(self):
        trace = []

        class First(TravelModifier):
            name = "alpha"
            priority = 20

            def on_quote(self, ctx: TravelQuoteContext) -> None:
                trace.append("alpha_v1")

        class Second(TravelModifier):
            name = "beta"
            priority = 10

            def on_quote(self, ctx: TravelQuoteContext) -> None:
                trace.append("beta")

        class FirstReplacement(TravelModifier):
            name = "alpha"
            priority = 20

            def on_quote(self, ctx: TravelQuoteContext) -> None:
                trace.append("alpha_v2")

        base = TravelModifierPipeline([First(), Second()])
        extended = base.with_modifiers(FirstReplacement())

        # Base pipeline remains isolated and untouched
        ctx = TravelQuoteContext(
            character=_sample_character(),
            origin="博丽神社",
            target="人间之里",
            base_hours=0.5,
            hours=0.5,
        )
        base.run_quote(ctx)
        self.assertEqual(trace, ["beta", "alpha_v1"])

        trace.clear()
        extended.run_quote(ctx)
        self.assertEqual(trace, ["beta", "alpha_v2"])

        removed = extended.unregister("beta")
        self.assertIsNotNone(removed)
        self.assertEqual(extended.names, ["alpha"])
        self.assertEqual(base.names, ["alpha", "beta"])

    def test_custom_companion_and_incident_modifiers_compose_in_preview_and_perform(self):
        class CompanionTravelModifier(TravelModifier):
            name = "companion_in_party"
            quote_priority = 30
            cost_priority = 50
            arrive_priority = 70

            def on_quote(self, ctx: TravelQuoteContext) -> None:
                if ctx.hours >= 0.5:
                    ctx.hours = round(ctx.hours - 0.25, 4)
                    ctx.metadata["companion"] = "雾雨魔理沙"

            def on_cost(self, ctx: TravelCostContext) -> None:
                if ctx.fatigue_cost > 0:
                    ctx.fatigue_cost = max(0, ctx.fatigue_cost - 1)
                ctx.impact["companion_help"] = ctx.metadata.get("companion", "同行伙伴")
                ctx.preview_keys.add("companion_help")

            def on_arrive(self, ctx: TravelArrivalContext) -> None:
                name = ctx.impact.get("companion_help")
                if name:
                    ctx.append_line(f"〔同行〕{name}一路照应，脚程轻快了不少。")

        class IncidentWeatherModifier(TravelModifier):
            name = "incident_route_pressure"
            cost_priority = 45
            arrive_priority = 75

            def on_cost(self, ctx: TravelCostContext) -> None:
                if not ctx.pollution_shielded and not ctx.character.get("gm_mode"):
                    ctx.pollution_cost += 1.0
                    ctx.impact["incident_pressure"] = "红雾弥漫"
                    ctx.preview_keys.add("incident_pressure")

            def on_arrive(self, ctx: TravelArrivalContext) -> None:
                if ctx.impact.get("incident_pressure"):
                    ctx.append_line("〔异变路况〕红雾弥漫，沿途灵气稍显滞涩。")

        custom_pipeline = DEFAULT_TRAVEL_PIPELINE.with_modifiers(
            CompanionTravelModifier(),
            IncidentWeatherModifier(),
        )
        # Global default pipeline must remain unaffected
        self.assertNotIn("companion_in_party", DEFAULT_TRAVEL_PIPELINE.names)
        self.assertNotIn("incident_route_pressure", DEFAULT_TRAVEL_PIPELINE.names)

        char = _sample_character(scene="博丽神社", day=1, hour=10.0, fatigue=12.0)
        base_preview = preview_travel(char, "红魔馆")
        custom_preview = preview_travel(char, "红魔馆", pipeline=custom_pipeline)

        self.assertEqual(custom_preview["minutes"], base_preview["minutes"] - 15)
        self.assertEqual(custom_preview["fatigue"], max(0, base_preview["fatigue"] - 1))
        self.assertEqual(custom_preview["pollution"], base_preview["pollution"] + 1.0)
        self.assertEqual(custom_preview["companion_help"], "雾雨魔理沙")
        self.assertEqual(custom_preview["incident_pressure"], "红雾弥漫")

        # Preview must not mutate save, and perform_travel must match preview 100%
        self.assertEqual(char["status"]["current_scene"], "博丽神社")
        self.assertEqual(char["player_state"]["疲劳"], 12.0)

        actual = perform_travel(char, "红魔馆", pipeline=custom_pipeline)
        self.assertTrue(actual["moved"])
        self.assertEqual(round(actual["time_cost"] * 60), custom_preview["minutes"])
        self.assertEqual(actual["fatigue_delta"], custom_preview["fatigue"])
        self.assertEqual(actual["pollution_delta"], custom_preview["pollution"])
        self.assertEqual(actual["companion_help"], "雾雨魔理沙")
        self.assertEqual(actual["incident_pressure"], "红雾弥漫")
        self.assertIn("〔同行〕雾雨魔理沙一路照应", actual["travel_note"])
        self.assertIn("〔异变路况〕红雾弥漫", actual["travel_note"])

    def test_night_hazard_and_shade_shelter_parity(self):
        # Low resonance night travel to high-danger scene adds +2 pollution
        low_res = _sample_character(scene="博丽神社", day=1, hour=22.0, resonance=35.0)
        preview = preview_travel(low_res, "红魔馆")
        actual = perform_travel(copy.deepcopy(low_res), "红魔馆")
        self.assertEqual(preview["pollution"], 2.0)
        self.assertEqual(actual["pollution_delta"], 2.0)
        self.assertIn("异变污染微增", actual["danger_note"])

        # High resonance (>=60) shields night pollution
        high_res = _sample_character(scene="博丽神社", day=1, hour=22.0, resonance=65.0)
        actual_high = perform_travel(high_res, "红魔馆")
        self.assertEqual(actual_high["pollution_delta"], 0.0)
        self.assertIn("结界共鸣护住了心神", actual_high["danger_note"])

        # Sheltered waymark overrides night danger even in GM mode
        gm_char = _sample_character(scene="博丽神社", day=1, hour=22.0, resonance=20.0, gm_mode=True)
        cost_ctx = TravelCostContext(
            character=gm_char,
            origin="博丽神社",
            target="红魔馆",
            time_cost=0.5,
            marks={},
            period="night",
            is_full_moon=False,
            season_weather={"travel_fatigue_mod": 0},
            high_danger=True,
            fatigue_cost=3,
            sheltered=True,
        )
        DEFAULT_TRAVEL_PIPELINE.run_cost(cost_ctx)
        self.assertEqual(cost_ctx.fatigue_cost, 0)
        self.assertEqual(cost_ctx.pollution_cost, 0.0)
        self.assertTrue(cost_ctx.pollution_shielded)
        self.assertEqual(cost_ctx.danger_note, "沿途有遮荫的结界，走夜路没有沾上污染。")

    def test_arrival_note_preserves_exact_legacy_section_order(self):
        char = _sample_character(scene="博丽神社", day=1, hour=10.0)
        impact = {
            "market_lift": "人间之里 · 博丽神社",
            "rest_stop": "竹林茶寮",
            "way_help": "无扣长窗",
            "way_saved": 1,
        }
        arrival_ctx = TravelArrivalContext(
            character=char,
            origin="博丽神社",
            target="人间之里",
            time_cost=travel_hours("博丽神社", "人间之里"),
            waymark=None,
            link=None,
            relay=None,
            marks={},
            impact=impact,
            festival={"scene": "人间之里", "title": "例大祭"},
        )
        DEFAULT_TRAVEL_PIPELINE.run_arrival(arrival_ctx)
        rendered = arrival_ctx.render_note(
            "〔足迹〕行至人间之里（耗时30分钟 · 白昼）",
            retreat_note="你主动撤离并脱离了与对手的符卡对决。",
            met=["雾雨魔理沙"],
        )
        lines = rendered.splitlines()
        self.assertEqual(lines[0], "你主动撤离并脱离了与对手的符卡对决。")
        self.assertEqual(lines[1], "〔足迹〕行至人间之里（耗时30分钟 · 白昼）")
        self.assertIn("〔赶集车〕", lines[2])
        self.assertTrue(lines[3].startswith("〔歇脚〕又见「竹林茶寮」。 · 今日恰逢「例大祭」"))
        self.assertIn("〔顺路〕无扣长窗替你省下 1 点旅途疲劳。", rendered)
        self.assertEqual(lines[-1], "〔如约相见〕雾雨魔理沙")

    def test_invalid_waymark_raises_even_when_origin_equals_target(self):
        char = _sample_character(scene="博丽神社")
        with self.assertRaisesRegex(ValueError, "这段路没有连接眼前的出发地与目的地"):
            perform_travel(char, "博丽神社", waymark="nonexistent.link")


if __name__ == "__main__":
    unittest.main()
