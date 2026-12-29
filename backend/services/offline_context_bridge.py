"""Relevance-scored, deterministic, token-bounded offline-to-AI dynamic context bridge.

Scores and prioritizes candidate dynamic context entries by live scene relevance:
  1. Active traveling companion & shared road/tea history
  2. Present scene NPCs' shared waymarks / high bonds / active outings
  3. Current location's active incident + offline-surfaced leads + regional waymarks
  4. General recent offline milestones as fallback

Injected strictly into the dynamic per-turn prompt layer so static KV prefixes
remain byte-identical. Never mutates ``character``, and returns an empty string
cleanly for legacy V8-V14 saves with no offline progress or active companion.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set

from backend.utils.runtime_diagnostics import record_suppressed_error


DEFAULT_OFFLINE_CONTEXT_MAX_CHARS = 480
_PER_ITEM_MAX_CHARS = 120


@dataclass(frozen=True)
class ContextCandidate:
    """One scored dynamic context entry with deterministic tie-breaking metadata."""

    key: str
    score: int
    tier: int
    text: str


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    if limit <= 1:
        return cleaned[:limit]
    return cleaned[: limit - 1] + "…"


def _current_scene(character: Dict[str, Any]) -> str:
    status = character.get("status")
    if isinstance(status, dict):
        scene = str(status.get("current_scene") or "").strip()
        if scene:
            return scene
    return "博丽神社"


def _resolve_present_npcs(character: Dict[str, Any], here: str, present_npcs: Optional[Sequence[str]] = None) -> Set[str]:
    if present_npcs is not None:
        return {str(name).strip() for name in present_npcs if str(name or "").strip()}
    try:
        from backend.services.world_economy_service import _scene_present_npc_names

        return set(_scene_present_npc_names(character, here))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.present_npcs", exc)
        return set()


def _companion_candidate(character: Dict[str, Any], here: str) -> Optional[ContextCandidate]:
    try:
        from backend.services.companion_service import companion_waymark_links, get_active_companion

        comp = get_active_companion(character)
        if not comp:
            return None
        name = comp["npc_name"]
        stage = comp["stage"]
        mult = comp["multiplier"]
        trips = comp["trips_together"]
        parts = [f"结伴同行：正与{name}（{stage} · {mult}x）结伴在{here}"]
        if trips:
            parts.append(f"已共行{trips}程")
        wm = companion_waymark_links(character, name)
        if wm["roads"]:
            parts.append("共铺" + "、".join(f"「{r}」" for r in wm["roads"][:2]))
        if wm["tables"]:
            parts.append("共设茶席" + "、".join(wm["tables"][:1]))
        elif len(comp["shared_scenes"]) > 1:
            recent = [s for s in comp["shared_scenes"][-3:] if s != here]
            if recent:
                parts.append("曾同游" + "、".join(recent[:2]))
        score = 120 if mult >= 2 else 110
        return ContextCandidate(key="companion", score=score, tier=1, text="，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.companion", exc)
        return None


def _present_npc_bond_waymark_candidate(
    character: Dict[str, Any],
    here: str,
    present: Set[str],
    active_companion_name: str,
) -> Optional[ContextCandidate]:
    """Tier 2: Highlight present scene NPCs who share waymarks or high bonds with the player."""
    if not present:
        return None
    try:
        from backend.services.relationship_service import resolve_bond_bonuses
        from backend.services.waymarks import ledger

        try:
            book = ledger.read(character)
        except Exception:
            book = {}

        shared_roads_by_npc: Dict[str, List[str]] = {}
        for ref, rec in book.items():
            if not isinstance(rec, dict) or "link" not in rec:
                continue
            mark = ledger.KNOWN.get(ref)
            if not mark:
                continue
            road = ledger.route(mark, rec["pick"])
            if road.guest in present:
                shared_roads_by_npc.setdefault(road.guest, []).append(road.title)

        highlights: List[tuple[int, str, str]] = []
        for npc in sorted(present):
            if npc == active_companion_name:
                continue
            bond = resolve_bond_bonuses(character, npc)
            mult = int(bond.get("multiplier") or 0)
            roads = shared_roads_by_npc.get(npc) or []
            if not roads and mult < 1:
                continue
            bits: List[str] = []
            if mult >= 1:
                bits.append(f"{bond['stage']}羁绊")
            if roads:
                bits.append("共修「" + roads[0] + "」")
            rank = mult * 20 + (15 if roads else 0)
            highlights.append((rank, npc, f"{npc}（{'、'.join(bits)}）"))

        if not highlights:
            return None
        highlights.sort(key=lambda item: (-item[0], item[1]))
        top_text = "、".join(item[2] for item in highlights[:2])
        best_rank = highlights[0][0]
        return ContextCandidate(
            key="present_npcs",
            score=85 + min(14, best_rank // 4),
            tier=2,
            text=f"在场旧缘：{here}此刻在场有{top_text}",
        )
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.present_bonds", exc)
        return None


def _incident_waymark_candidate(
    character: Dict[str, Any],
    here: str,
    *,
    has_other_offline: bool,
) -> Optional[ContextCandidate]:
    """Tier 3: Current location's active incident + offline-surfaced Waymarks leads."""
    try:
        from backend.services.incident_waymark_bridge import active_incident_for_scenes

        incident = character.get("incident_state")
        if not isinstance(incident, dict) or incident.get("status") != "active" or incident.get("peace_mode"):
            return None

        leads = [
            item for item in (incident.get("waymark_leads") or [])
            if isinstance(item, dict) and item.get("clue_title")
        ]
        regional = active_incident_for_scenes(character, here)
        if not leads and not (regional and has_other_offline):
            return None

        parts: List[str] = []
        score = 68
        if regional:
            sev_label = {"severe": "危急波及", "elevated": "余波扩散", "advisory": "风声波及"}.get(
                regional["severity"], "波及"
            )
            parts.append(f"异变风物：{here}正受「{regional['title']}」{sev_label}")
            score += 8 if regional["severity"] in ("elevated", "severe") else 4
        if leads:
            local_leads = [
                item for item in leads
                if item.get("surfaced_scene") == here or item.get("clue_scene") == here
            ]
            chosen = local_leads[-2:] if local_leads else leads[-2:]
            titles = "、".join(f"「{item['clue_title']}」" for item in chosen)
            prefix = "沿途已得线索" if parts else f"异变风物：「{chosen[-1].get('incident_title', '当前异变')}」沿途线索"
            parts.append(f"{prefix}{titles}")
            score += 6 if local_leads else 2

        return ContextCandidate(key="incident_waymark", score=score, tier=3, text="，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.incident_waymark", exc)
        return None


def _press_candidate(character: Dict[str, Any], life: Dict[str, Any], here: str, present: Set[str]) -> Optional[ContextCandidate]:
    raw = life.get("press")
    if not isinstance(raw, dict):
        return None
    try:
        from backend.services.press import presentation, rules

        info = presentation.summary(character)
        if info:
            details = [f"明日勘误：正在采访「{info['lead']}」"]
            score = 45
            tier = 4
            if info.get("place"):
                details.append(f"待赴{info['place']}取证")
                if info["place"] == here:
                    score = max(score, 74)
                    tier = min(tier, 3)
            if info.get("witness"):
                details.append(f"待访{info['witness']}")
                if info["witness"] in present:
                    score = max(score, 88)
                    tier = min(tier, 2)
            return ContextCandidate(key="press", score=score, tier=tier, text="，".join(details))
        state = rules.read(character)
        archive = state.get("archive") or []
        photo_count = sum(
            len(plate.get("photos") or ())
            for plate in archive
            if isinstance(plate, dict)
        )
        if archive or photo_count:
            parts = []
            if archive:
                parts.append(f"已刊印{len(archive)}期")
            if photo_count:
                parts.append(f"留影{photo_count}帧")
            return ContextCandidate(key="press", score=30, tier=4, text="明日勘误：" + "、".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.press", exc)
    return None


def _lantern_candidate(character: Dict[str, Any], life: Dict[str, Any], here: str) -> Optional[ContextCandidate]:
    if not isinstance(life.get("lantern_trail"), dict):
        return None
    try:
        from backend.services.lantern.presentation import summary

        info = summary(character)
        if not info or info.get("stage") in ("invitation", "invalid"):
            return None
        parts = [f"借一盏明天：章节「{info.get('chapter', '')}」"]
        if info.get("endings"):
            parts.append(f"已达{int(info['endings'])}结局")
        score = 38
        tier = 4
        if info.get("letters"):
            parts.append(f"待拆来信{int(info['letters'])}封")
            if here in (info.get("letter_scenes") or ()):
                score = 70
                tier = 3
        elif info.get("scene"):
            parts.append(f"线索在{info['scene']}")
            if info["scene"] == here:
                score = 70
                tier = 3
        return ContextCandidate(key="lantern", score=score, tier=tier, text="，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.lantern", exc)
    return None


def _soundwalk_candidate(character: Dict[str, Any], life: Dict[str, Any], here: str) -> Optional[ContextCandidate]:
    if not isinstance(life.get("soundwalk"), dict):
        return None
    try:
        from backend.services.soundwalk.presentation import summary

        info = summary(character)
        if not info or info.get("invalid"):
            return None
        count = int(info.get("count", 0) or 0)
        total = int(info.get("total", 0) or 0)
        destination = str(info.get("destination") or "").strip()
        if not count and not total and not destination:
            return None
        parts = [f"窗外有多远：已录{count}区/{total}段回声"]
        score = 34
        tier = 4
        if destination:
            parts.append(f"下一线索在{destination}")
            if destination == here:
                score = 68
                tier = 3
        return ContextCandidate(key="soundwalk", score=score, tier=tier, text="，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.soundwalk", exc)
    return None


def _outings_candidate(character: Dict[str, Any], life: Dict[str, Any], here: str, present: Set[str]) -> Optional[ContextCandidate]:
    if not isinstance(life.get("outings"), dict):
        return None
    try:
        from backend.services.outings.presentation import summary

        info = summary(character)
        if not info:
            return None
        parts: List[str] = []
        score = 36
        tier = 4
        if info.get("actor") and info.get("destination"):
            parts.append(f"正与{info['actor']}同游前往{info['destination']}")
            score = 92 if (info["actor"] in present or info["destination"] == here) else 64
            tier = 2 if info["actor"] in present else 3
        count = int(info.get("count", 0) or 0)
        if count:
            parts.append(f"已收录{count}页")
        waiting = [str(name) for name in (info.get("waiting") or []) if name]
        if waiting:
            parts.append("待访" + "、".join(waiting[:2]))
            if any(name in present for name in waiting):
                score = max(score, 84)
                tier = min(tier, 2)
        if not parts:
            return None
        return ContextCandidate(key="outings", score=score, tier=tier, text="同游手帖：" + "，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.outings", exc)
    return None


def _kites_candidate(character: Dict[str, Any], life: Dict[str, Any], present: Set[str]) -> Optional[ContextCandidate]:
    if not isinstance(life.get("kites"), dict):
        return None
    try:
        from backend.services.kites.album import summary

        info = summary(character)
        if not info:
            return None
        sent = int(info.get("sent", 0) or 0)
        collected = int(info.get("collected", 0) or 0)
        if not sent and not collected:
            return None
        parts = [f"纸鸢会：已寄{sent}线、收还{collected}线"]
        score = 32
        tier = 4
        waiting = [str(name) for name in (info.get("waiting") or []) if name]
        if waiting:
            parts.append("待交还" + "、".join(waiting[:2]))
            if any(name in present for name in waiting):
                score = 82
                tier = 2
        return ContextCandidate(key="kites", score=score, tier=tier, text="，".join(parts))
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.kites", exc)
    return None


def _waymark_candidate(character: Dict[str, Any]) -> Optional[ContextCandidate]:
    try:
        from backend.services.waymarks.context import local_facts

        text = local_facts(character)
        if not text:
            return None
        return ContextCandidate(key="waymarks", score=72, tier=3, text=text)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.waymarks", exc)
        return None


def score_offline_context_candidates(
    character: Dict[str, Any],
    *,
    present_npcs: Optional[Sequence[str]] = None,
) -> List[ContextCandidate]:
    """Build and deterministically rank dynamic offline context candidates by live scene relevance."""
    if not isinstance(character, dict):
        return []
    life = character.get("life_state")
    if not isinstance(life, dict):
        life = {}
    here = _current_scene(character)

    # Fast-path: legacy or brand-new saves with no offline subsystems, companion, or waymark leads
    # should avoid any schedule/roster lookups and return empty cleanly.
    world_state = character.get("world_state") if isinstance(character.get("world_state"), dict) else {}
    incident = character.get("incident_state") if isinstance(character.get("incident_state"), dict) else {}
    has_any_signal = bool(
        character.get("travel_companion")
        or world_state.get("waybook")
        or world_state.get("way_tea")
        or incident.get("waymark_leads")
        or any(
            isinstance(life.get(k), dict)
            for k in ("press", "lantern_trail", "soundwalk", "outings", "kites")
        )
    )
    if not has_any_signal:
        # Still check whether waymarks marks exist from completed editions/stories without waybook.
        wm = _waymark_candidate(character)
        if not wm:
            return []
        present = _resolve_present_npcs(character, here, present_npcs)
        candidates: List[ContextCandidate] = [wm]
        inc_cand = _incident_waymark_candidate(character, here, has_other_offline=True)
        if inc_cand:
            candidates.append(inc_cand)
        present_cand = _present_npc_bond_waymark_candidate(character, here, present, "")
        if present_cand:
            candidates.append(present_cand)
        candidates.sort(key=lambda item: (-item.score, item.tier, item.key))
        return candidates

    present = _resolve_present_npcs(character, here, present_npcs)
    candidates = []

    comp_cand = _companion_candidate(character, here)
    active_comp_name = ""
    if comp_cand:
        candidates.append(comp_cand)
        from backend.services.companion_service import get_active_companion

        active = get_active_companion(character)
        active_comp_name = active["npc_name"] if active else ""

    for cand in (
        _present_npc_bond_waymark_candidate(character, here, present, active_comp_name),
        _waymark_candidate(character),
        _press_candidate(character, life, here, present),
        _lantern_candidate(character, life, here),
        _soundwalk_candidate(character, life, here),
        _outings_candidate(character, life, here, present),
        _kites_candidate(character, life, present),
    ):
        if cand is not None:
            candidates.append(cand)

    inc_cand = _incident_waymark_candidate(
        character, here, has_other_offline=bool(candidates),
    )
    if inc_cand is not None:
        candidates.append(inc_cand)

    candidates.sort(key=lambda item: (-item.score, item.tier, item.key))
    return candidates


def format_offline_context_for_ai(
    character: Dict[str, Any],
    *,
    max_chars: int = DEFAULT_OFFLINE_CONTEXT_MAX_CHARS,
    present_npcs: Optional[Sequence[str]] = None,
) -> str:
    """Return a relevance-scored, deterministic, token-bounded summary of offline context."""
    if not isinstance(character, dict):
        return ""
    cap = max(0, int(max_chars))
    if cap == 0:
        return ""

    candidates = score_offline_context_candidates(character, present_npcs=present_npcs)
    if not candidates:
        return ""

    lines: List[str] = []
    used = 0
    seen_texts: Set[str] = set()
    for cand in candidates:
        if not cand.text or cand.text in seen_texts:
            continue
        seen_texts.add(cand.text)
        bullet = "- " + _clip(cand.text, min(_PER_ITEM_MAX_CHARS, cap))
        sep = 1 if lines else 0
        if used + sep + len(bullet) > cap:
            remaining = cap - used - sep
            if remaining >= 12:
                lines.append(_clip(bullet, remaining))
            break
        lines.append(bullet)
        used += sep + len(bullet)
    return "\n".join(lines)
