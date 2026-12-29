"""Composable travel modifier pipeline for route quoting, direct costs, and arrival hooks.

Built-in modifiers encapsulate waymarks, outings, and festival travel behaviors.
Future systems (e.g., companion-in-party modifiers and active-incident route/weather
modifiers) register cleanly against the same quote/cost/arrival contexts without
adding conditional branches inside ``world_economy_service``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from backend.services.companion_service import get_active_companion, record_companion_arrival
from backend.services.incident_waymark_bridge import active_incident_for_scenes
from backend.services.outings.rules import rest_stop
from backend.services.waymarks import marks as scenery, relay, tables, travel as roads
from backend.services.waymarks.market import pass_at
from backend.utils.numbers import safe_float


@dataclass
class TravelQuoteContext:
    """Mutable context passed through quote-phase travel modifiers."""

    character: Dict[str, Any]
    origin: str
    target: str
    base_hours: float
    hours: float
    waymark: Optional[str] = None
    calendar: Any = None
    link: Optional[Dict[str, Any]] = None
    relay: Optional[Dict[str, Any]] = None
    sheltered: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TravelCostContext:
    """Mutable context passed through direct-cost travel modifiers (shared by preview & perform)."""

    character: Dict[str, Any]
    origin: str
    target: str
    time_cost: float
    marks: Dict[str, Any]
    period: str
    is_full_moon: bool
    season_weather: Dict[str, Any]
    high_danger: bool
    fatigue_cost: float
    pollution_cost: float = 0.0
    pollution_shielded: bool = False
    danger_note: str = ""
    sheltered: bool = False
    calendar: Any = None
    link: Optional[Dict[str, Any]] = None
    relay: Optional[Dict[str, Any]] = None
    impact: Dict[str, Any] = field(default_factory=dict)
    preview_keys: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TravelArrivalContext:
    """Mutable context passed through post-arrival travel hooks and note assembly."""

    character: Dict[str, Any]
    origin: str
    target: str
    time_cost: float
    waymark: Optional[str]
    link: Optional[Dict[str, Any]]
    relay: Optional[Dict[str, Any]]
    marks: Dict[str, Any]
    impact: Dict[str, Any]
    festival: Optional[Dict[str, Any]] = None
    note_parts: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def append_line(self, line: str) -> None:
        if line:
            self.note_parts.append(f"\n{line}")

    def append_inline(self, suffix: str) -> None:
        if suffix:
            self.note_parts.append(suffix)

    def render_note(
        self,
        header: str,
        *,
        retreat_note: str = "",
        met: Sequence[str] = (),
    ) -> str:
        note = header + "".join(self.note_parts)
        if retreat_note:
            note = f"{retreat_note}\n{note}"
        if met:
            note += "\n〔如约相见〕" + "、".join(met)
        return note


class TravelModifier:
    """Base hook for composable travel modifiers.

    Subclasses override any subset of ``on_quote``, ``on_cost``, and ``on_arrive``.
    Phase-specific priorities default to ``priority`` so modifiers can cleanly slot
    into exact quote, cost, and arrival-note ordering.
    """

    name: str = "travel_modifier"
    priority: int = 100
    quote_priority: Optional[int] = None
    cost_priority: Optional[int] = None
    arrive_priority: Optional[int] = None

    def phase_priority(self, phase: str) -> int:
        override = getattr(self, f"{phase}_priority", None)
        return self.priority if override is None else int(override)

    def on_quote(self, ctx: TravelQuoteContext) -> None:
        return None

    def on_cost(self, ctx: TravelCostContext) -> None:
        return None

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        return None


class TravelModifierPipeline:
    """Ordered, composable registry of travel modifiers."""

    def __init__(self, modifiers: Iterable[TravelModifier] = ()) -> None:
        self._entries: List[Tuple[int, TravelModifier]] = []
        self._seq = 0
        for modifier in modifiers:
            self.register(modifier)

    def register(self, modifier: TravelModifier) -> TravelModifier:
        """Register or replace a modifier by unique ``name``."""
        self.unregister(modifier.name)
        self._seq += 1
        self._entries.append((self._seq, modifier))
        return modifier

    def unregister(self, name: str) -> Optional[TravelModifier]:
        """Remove a modifier by ``name`` and return it if present."""
        for idx, (_, modifier) in enumerate(self._entries):
            if modifier.name == name:
                self._entries.pop(idx)
                return modifier
        return None

    def clone(self) -> TravelModifierPipeline:
        """Create an isolated shallow copy of this pipeline with identical modifier order."""
        return TravelModifierPipeline(modifier for _, modifier in self._entries)

    def with_modifiers(self, *extra: TravelModifier) -> TravelModifierPipeline:
        """Return a new pipeline containing current modifiers plus ``extra``."""
        copied = self.clone()
        for modifier in extra:
            copied.register(modifier)
        return copied

    def modifiers_for(self, phase: str) -> List[TravelModifier]:
        """Return modifiers sorted deterministically for ``phase`` ('quote', 'cost', or 'arrive')."""
        ordered = sorted(
            self._entries,
            key=lambda item: (item[1].phase_priority(phase), item[0], item[1].name),
        )
        return [modifier for _, modifier in ordered]

    @property
    def names(self) -> List[str]:
        return [modifier.name for _, modifier in self._entries]

    def run_quote(self, ctx: TravelQuoteContext) -> TravelQuoteContext:
        for modifier in self.modifiers_for("quote"):
            modifier.on_quote(ctx)
        return ctx

    def run_cost(self, ctx: TravelCostContext) -> TravelCostContext:
        for modifier in self.modifiers_for("cost"):
            modifier.on_cost(ctx)
        return ctx

    def run_arrival(self, ctx: TravelArrivalContext) -> TravelArrivalContext:
        for modifier in self.modifiers_for("arrive"):
            modifier.on_arrive(ctx)
        return ctx


def resolve_travel_marks(
    character: Dict[str, Any],
    marks: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Resolve waymark scenery marks once per trip or preview."""
    return scenery.places(character) if marks is None else marks


class NightHazardModifier(TravelModifier):
    """Applies baseline night high-danger pollution and full-moon atmosphere notes."""

    name = "night_hazard"
    cost_priority = 5

    def on_cost(self, ctx: TravelCostContext) -> None:
        state = ctx.character.get("player_state") or {}
        if ctx.period == "night" and ctx.high_danger and not ctx.character.get("gm_mode"):
            if safe_float(state.get("结界共鸣"), 35.0) < 60:
                ctx.pollution_cost = 2.0
                ctx.danger_note = f"夜色深沉，{ctx.target}一带妖气翻涌，异变污染微增。"
            else:
                ctx.danger_note = f"夜色深沉，{ctx.target}一带妖气翻涌，但你的结界共鸣护住了心神。"
        elif ctx.is_full_moon and ctx.period == "night":
            ctx.danger_note = "今夜恰逢满月，月华洒落林间，妖怪与灵气格外活跃。"


class IncidentTravelModifier(TravelModifier):
    """Applies active unresolved/escalated regional incident route pressure and advisories."""

    name = "incident_hazard"
    cost_priority = 8
    arrive_priority = 70

    def on_cost(self, ctx: TravelCostContext) -> None:
        hazard = active_incident_for_scenes(ctx.character, ctx.origin, ctx.target)
        if not hazard:
            return
        ctx.impact["incident_hazard"] = dict(hazard)
        ctx.preview_keys.add("incident_hazard")
        added = safe_float(hazard.get("pollution_added"), 0.0)
        if added > 0:
            ctx.pollution_cost = round(ctx.pollution_cost + added, 2)
            ctx.danger_note = (
                f"{ctx.danger_note} {hazard['note']}".strip()
                if ctx.danger_note
                else str(hazard["note"])
            )

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        hazard = ctx.impact.get("incident_hazard")
        if not isinstance(hazard, dict):
            return
        if hazard.get("buffered_by"):
            ctx.append_line(
                f"〔异变余波〕「{hazard['title']}」波及此路，但{hazard['buffered_by']}替你缓解了异变侵扰。"
            )
        elif hazard.get("severity") in ("elevated", "severe"):
            ctx.append_line(f"〔异变余波〕{hazard['note']}")


class WaymarkShortcutModifier(TravelModifier):
    """Handles waymark shortcut routes, shade shelter, first crossings, and roadside tea tables."""

    name = "waymark_shortcut"
    quote_priority = 10
    cost_priority = 10
    arrive_priority = 30

    def on_quote(self, ctx: TravelQuoteContext) -> None:
        if ctx.waymark is not None:
            ctx.link = roads.find(ctx.character, ctx.waymark, ctx.origin, ctx.target)
        if ctx.link:
            ctx.hours = ctx.link["minutes"] / 60
            ctx.sheltered = bool(ctx.link.get("mode") == "shade")

    def on_cost(self, ctx: TravelCostContext) -> None:
        if not ctx.sheltered:
            return
        ctx.fatigue_cost = 0
        incident_hazard = ctx.impact.get("incident_hazard")
        has_incident_pollution = (
            isinstance(incident_hazard, dict)
            and safe_float(incident_hazard.get("pollution_added"), 0.0) > 0
        )
        if ctx.period == "night" and ctx.high_danger:
            ctx.pollution_cost = 0.0
            ctx.pollution_shielded = True
            if has_incident_pollution:
                incident_hazard["buffered_by"] = "荫下路遮荫结界"
                ctx.danger_note = "沿途有遮荫的结界，走夜路与异变余波都没有沾上污染。"
            else:
                ctx.danger_note = "沿途有遮荫的结界，走夜路没有沾上污染。"
        elif has_incident_pollution and ctx.pollution_cost > 0:
            ctx.pollution_cost = 0.0
            ctx.pollution_shielded = True
            incident_hazard["buffered_by"] = "荫下路遮荫结界"
            ctx.danger_note = "沿途有荫下路的遮荫结界，替你挡下了异变污染。"

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        if not ctx.link:
            return
        news = roads.arrive(ctx.character, ctx.waymark, ctx.target)
        ctx.impact["via"] = ctx.link
        ctx.append_line(f"〔{ctx.link['label']}〕途经「{ctx.link['title']}」。")
        if news:
            ctx.append_line(f"〔第一趟〕{news}")
            ctx.impact["first_crossing"] = news
        elif ctx.link.get("table") and not ctx.link["table"]["opened"]:
            delivered = tables.deliver(ctx.character, ctx.waymark, ctx.target)
            if delivered:
                ctx.impact["tea_opened"] = delivered
                ctx.append_line(
                    f"〔茶席开张〕你替{delivered['guest']}在{ctx.target}摆好「{delivered['name']}」。"
                    f"{delivered['outcome']}"
                )


class WaymarkRelayModifier(TravelModifier):
    """Applies one-way tailwind relay signs to ordinary routes and resolves arrival sketch notes."""

    name = "waymark_relay"
    quote_priority = 20
    arrive_priority = 40

    def on_quote(self, ctx: TravelQuoteContext) -> None:
        if ctx.link or not ctx.hours:
            return
        arrow = relay.between(ctx.character, ctx.origin, ctx.target, ctx.calendar)
        if arrow:
            ctx.relay = arrow
            ctx.hours = ctx.hours - arrow["minutes"] / 60

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        if not ctx.relay:
            return
        ctx.impact["relay"] = ctx.relay
        ctx.append_line(
            f"〔顺风签〕{ctx.relay['guest']}的箭头朝着{ctx.target}。这一程快了一刻钟。"
        )
        story = relay.arrive(ctx.character, ctx.relay)
        if story:
            ctx.impact["relay_story"] = story
            ctx.append_line("〔草图背面〕" + story)


class WaymarkMarketLiftModifier(TravelModifier):
    """Waives travel fatigue when holding a valid two-town fair pass for the destination."""

    name = "waymark_market_lift"
    cost_priority = 20
    arrive_priority = 10

    def on_cost(self, ctx: TravelCostContext) -> None:
        if not ctx.fatigue_cost or ctx.sheltered:
            return
        lift = pass_at(ctx.character, ctx.target, calendar=ctx.calendar)
        if lift:
            ctx.fatigue_cost = 0
            ctx.impact["market_lift"] = lift
            ctx.preview_keys.add("market_lift")
            incident_hazard = ctx.impact.get("incident_hazard")
            if (
                isinstance(incident_hazard, dict)
                and safe_float(incident_hazard.get("pollution_added"), 0.0) > 0
                and ctx.pollution_cost > 0
            ):
                saved = round(min(ctx.pollution_cost, 1.0), 2)
                ctx.pollution_cost = round(max(0.0, ctx.pollution_cost - saved), 2)
                incident_hazard["buffered_by"] = f"赶集车（{lift}）"
                ctx.impact["market_pollution_saved"] = saved

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        lift = ctx.impact.get("market_lift")
        if lift:
            ctx.append_line(f"〔赶集车〕凭{lift}的合印搭了一程，没添旅途疲劳。")


class OutingRestStopModifier(TravelModifier):
    """Applies the -1 fatigue discount and arrival note for remembered outing rest stops."""

    name = "outing_rest_stop"
    cost_priority = 30
    arrive_priority = 20

    def on_cost(self, ctx: TravelCostContext) -> None:
        if ctx.sheltered or ctx.impact.get("market_lift"):
            return
        stop = rest_stop(ctx.character, ctx.target)
        if stop:
            ctx.fatigue_cost = max(0, ctx.fatigue_cost - 1)
            ctx.impact["rest_stop"] = stop
            ctx.preview_keys.add("rest_stop")

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        stop = ctx.impact.get("rest_stop")
        if stop:
            ctx.append_line(f"〔歇脚〕又见「{stop}」。")


class FestivalBannerModifier(TravelModifier):
    """Appends the active local festival suffix to the arrival header/rest block."""

    name = "festival_banner"
    arrive_priority = 25

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        if ctx.festival and ctx.festival.get("scene") == ctx.target:
            ctx.append_inline(f" · 今日恰逢「{ctx.festival['title']}」")


class WaymarkSceneryModifier(TravelModifier):
    """Discovers new waymark scenery on ordinary routes or recalls existing scenery impressions."""

    name = "waymark_scenery"
    arrive_priority = 50

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        opened = None if ctx.link else scenery.discover(ctx.character, ctx.origin, ctx.target)
        if opened:
            ctx.append_line(f"〔新风物〕{opened.view.title}。{opened.view.detail}")
        elif ctx.target in ctx.marks:
            place = ctx.marks[ctx.target]
            ctx.append_line(f"〔风物〕{place.view.title}。{place.view.detail}")


class WaymarkWayHelpModifier(TravelModifier):
    """Applies capped -1 travel fatigue relief from signpost way-helpers and records the note."""

    name = "waymark_way_help"
    cost_priority = 40
    arrive_priority = 60

    def on_cost(self, ctx: TravelCostContext) -> None:
        if not ctx.fatigue_cost:
            return
        help_at = scenery.way_help(ctx.marks, ctx.origin, ctx.target)
        if not help_at:
            return
        # Only claim savings the player can actually see, including the fatigue cap.
        state = ctx.character.get("player_state") or {}
        room = max(0, 100 - safe_float(state.get("疲劳"), 0))
        saved = round(min(room, ctx.fatigue_cost) - min(room, ctx.fatigue_cost - 1), 2)
        ctx.fatigue_cost -= 1
        if saved:
            ctx.impact["way_help"] = help_at
            ctx.impact["way_saved"] = saved
            ctx.preview_keys.update(("way_help", "way_saved"))

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        if ctx.impact.get("way_help"):
            ctx.append_line(
                f"〔顺路〕{ctx.impact['way_help']}替你省下 {ctx.impact['way_saved']:g} 点旅途疲劳。"
            )


class CompanionTravelModifier(TravelModifier):
    """Applies active 挚友(1x)/挚爱(2x) companion travel protection and arrival echoes."""

    name = "companion_travel"
    cost_priority = 45
    arrive_priority = 65

    def on_cost(self, ctx: TravelCostContext) -> None:
        comp = get_active_companion(ctx.character)
        if not comp:
            return
        mult = int(comp["multiplier"])
        state = ctx.character.get("player_state") or {}

        fat_room = max(0.0, 100.0 - safe_float(state.get("疲劳"), 0.0))
        fat_cut = min(ctx.fatigue_cost, mult) if ctx.fatigue_cost > 0 else 0
        fat_saved = (
            round(min(fat_room, ctx.fatigue_cost) - min(fat_room, ctx.fatigue_cost - fat_cut), 2)
            if fat_cut > 0
            else 0.0
        )
        ctx.fatigue_cost = max(0, ctx.fatigue_cost - fat_cut)

        pol_room = max(0.0, 100.0 - safe_float(state.get("异变污染"), 0.0))
        pol_cut = min(ctx.pollution_cost, float(mult)) if ctx.pollution_cost > 0 else 0.0
        pol_saved = (
            round(min(pol_room, ctx.pollution_cost) - min(pol_room, ctx.pollution_cost - pol_cut), 2)
            if pol_cut > 0
            else 0.0
        )
        ctx.pollution_cost = round(max(0.0, ctx.pollution_cost - pol_cut), 2)

        incident_hazard = ctx.impact.get("incident_hazard")
        if (
            pol_cut > 0
            and isinstance(incident_hazard, dict)
            and safe_float(incident_hazard.get("pollution_added"), 0.0) > 0
        ):
            existing_buf = str(incident_hazard.get("buffered_by") or "").strip()
            comp_buf = f"同行的{comp['npc_name']}（{comp['stage']} {mult}x）"
            incident_hazard["buffered_by"] = f"{existing_buf}与{comp_buf}" if existing_buf else comp_buf

        if pol_cut > 0 and ctx.pollution_cost == 0.0:
            ctx.pollution_shielded = True
            ctx.danger_note = f"{comp['npc_name']}（{comp['stage']}）在身侧护持，替你挡下了沿途异变污染。"

        note_parts = []
        if fat_saved > 0:
            note_parts.append(f"疲劳 −{fat_saved:g}")
        if pol_saved > 0:
            note_parts.append(f"污染 −{pol_saved:g}")
        effect_label = "、".join(note_parts) if note_parts else "并肩同行护持"
        ctx.impact["companion"] = {
            "npc_name": comp["npc_name"],
            "stage": comp["stage"],
            "tier": comp["tier"],
            "multiplier": mult,
            "fatigue_saved": fat_saved,
            "pollution_saved": pol_saved,
            "note": f"{comp['npc_name']}（{comp['stage']} · {mult}x 同行）：{effect_label}",
        }
        ctx.preview_keys.add("companion")

    def on_arrive(self, ctx: TravelArrivalContext) -> None:
        arrival = record_companion_arrival(ctx.character, ctx.target, link=ctx.link)
        if not arrival:
            return
        comp_impact = ctx.impact.get("companion") if isinstance(ctx.impact.get("companion"), dict) else {}
        saved_parts = []
        if safe_float(comp_impact.get("fatigue_saved"), 0.0) > 0:
            saved_parts.append(f"省下 {comp_impact['fatigue_saved']:g} 点疲劳")
        if safe_float(comp_impact.get("pollution_saved"), 0.0) > 0:
            saved_parts.append(f"挡下 {comp_impact['pollution_saved']:g} 点污染")
        suffix = "，" + "、".join(saved_parts) if saved_parts else ""
        ctx.append_line(
            f"〔结伴同行〕与{arrival['npc_name']}（{arrival['stage']}）并肩抵达{ctx.target}{suffix}。"
        )
        if arrival.get("beloved_echo"):
            ctx.impact["beloved_echo"] = arrival["beloved_echo"]
            ctx.append_line(f"〔挚爱回响〕{arrival['beloved_echo']}")


def build_default_travel_pipeline() -> TravelModifierPipeline:
    """Construct the canonical ordered travel modifier pipeline."""
    return TravelModifierPipeline(
        (
            NightHazardModifier(),
            IncidentTravelModifier(),
            WaymarkShortcutModifier(),
            WaymarkRelayModifier(),
            WaymarkMarketLiftModifier(),
            OutingRestStopModifier(),
            FestivalBannerModifier(),
            WaymarkSceneryModifier(),
            WaymarkWayHelpModifier(),
            CompanionTravelModifier(),
        )
    )


DEFAULT_TRAVEL_PIPELINE = build_default_travel_pipeline()


def get_default_travel_pipeline() -> TravelModifierPipeline:
    return DEFAULT_TRAVEL_PIPELINE


def register_travel_modifier(modifier: TravelModifier) -> TravelModifier:
    return DEFAULT_TRAVEL_PIPELINE.register(modifier)


def unregister_travel_modifier(name: str) -> Optional[TravelModifier]:
    return DEFAULT_TRAVEL_PIPELINE.unregister(name)
