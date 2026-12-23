"""Formatting helpers used to assemble deterministic turn context."""

from pathlib import Path
from typing import Dict, List, Optional

from backend.location_manager import get_location_manager
from backend.services.relationship_policy_service import mature_context_allowed
from backend.services.world_info_service import build_world_info_context
from backend.services.history_context_service import format_history_for_ai  # noqa: F401
from backend.services.npc_attribution_service import format_current_npc_snapshot, npc_label
from backend.services.npc_identity_service import canonical_npc_name, resolve_npc

SAMPLE_LINES_MAX_FOCUS_NPCS = 2
SAMPLE_LINES_MAX_PER_NPC = 2
SAMPLE_LINES_MAX_CHARS_PER_NPC = 96
SAMPLE_LINES_MAX_TOTAL_CHARS = 180


def _clip_sample_lines(
    raw_lines,
    *,
    max_lines: int = SAMPLE_LINES_MAX_PER_NPC,
    max_chars: int = SAMPLE_LINES_MAX_CHARS_PER_NPC,
) -> List[str]:
    if not isinstance(raw_lines, list | tuple):
        return []
    selected: List[str] = []
    used = 0
    for item in raw_lines:
        if len(selected) >= max_lines:
            break
        text = str(item or "").strip()
        if not text:
            continue
        sep = 3 if selected else 0
        available = max_chars - used - sep
        if available < 10:
            break
        if len(text) > available:
            text = text[: available - 1].rstrip("，、； ") + "…"
        selected.append(text)
        used += len(text) + sep
    return selected


def select_focus_sample_lines(
    npcs: List[Dict],
    *,
    focus_names=None,
    max_npcs: int = SAMPLE_LINES_MAX_FOCUS_NPCS,
    max_lines_per_npc: int = SAMPLE_LINES_MAX_PER_NPC,
    max_chars_per_npc: int = SAMPLE_LINES_MAX_CHARS_PER_NPC,
    max_total_chars: int = SAMPLE_LINES_MAX_TOTAL_CHARS,
) -> Dict[str, List[str]]:
    """Select <=2 concise voice-anchor sample lines (<80 tokens/NPC) ONLY for focus NPCs."""
    if not npcs or max_npcs <= 0 or max_lines_per_npc <= 0 or max_total_chars <= 0:
        return {}
    resolved_list = []
    for raw in npcs:
        if not isinstance(raw, dict):
            continue
        npc = resolve_npc(raw.get("id") or raw.get("name")) or raw
        name = canonical_npc_name(npc.get("name") or raw.get("name") or "")
        if not name:
            continue
        raw_profile = raw.get("profile") if isinstance(raw.get("profile"), dict) else {}
        res_profile = npc.get("profile") if isinstance(npc.get("profile"), dict) else {}
        lines = raw_profile.get("sample_lines") or res_profile.get("sample_lines") or []
        resolved_list.append((name, lines))

    if focus_names is not None:
        ordered_focus = []
        for item in focus_names:
            cname = canonical_npc_name(str(item or "").strip())
            if cname and cname not in ordered_focus:
                ordered_focus.append(cname)
        if not ordered_focus:
            return {}
        by_name = {name: lines for name, lines in resolved_list}
        candidates = [(name, by_name[name]) for name in ordered_focus if name in by_name]
    else:
        candidates = resolved_list

    chosen: Dict[str, List[str]] = {}
    total_used = 0
    for name, raw_lines in candidates:
        if len(chosen) >= max_npcs or name in chosen:
            continue
        remaining = max_total_chars - total_used
        if remaining < 12:
            break
        npc_budget = min(max_chars_per_npc, remaining)
        clipped = _clip_sample_lines(raw_lines, max_lines=max_lines_per_npc, max_chars=npc_budget)
        if clipped:
            chosen[name] = clipped
            total_used += sum(len(line) for line in clipped) + max(0, len(clipped) - 1) * 3
    return chosen


def format_player_state_for_ai(character: Dict) -> str:
    player_state = character.get("player_state", {}) or {}
    if not player_state:
        return "未记录"

    lines = [f"- {key}: {value}" for key, value in player_state.items()]
    fatigue = float(player_state.get("疲劳", 0) or 0)
    injury = float(player_state.get("受伤", 0) or 0)
    spell_raw = player_state.get("弹幕熟练度", player_state.get("符卡熟练度", 0))
    spell = float(spell_raw or 0)
    spirit = float(player_state.get("灵力", 50) or 0)
    resonance = float(player_state.get("结界共鸣", 35) or 0)
    pollution = float(player_state.get("异变污染", 5) or 0)
    negotiation = float(player_state.get("交涉熟练度", 0) or 0)
    tips = []
    if fatigue >= 60:
        tips.append("疲劳较高，长距离移动、弹幕回避和精细施法应更容易失误")
    if injury >= 40:
        tips.append("伤势会影响爆发力、持续战斗和危险动作的成功率")
    if spirit < 10 and not character.get("gm_mode"):
        tips.append("灵力接近枯竭，强行展开强力符卡会引发灵力透支")
    if spell >= 80:
        tips.append("弹幕熟练度极高，面对大妖怪或贤者级对手亦能从容周旋分庭抗礼")
    elif spell >= 50:
        tips.append("弹幕熟练度较高，可从容展开自创符卡并稳定运用结界与擦弹技巧")
    elif spell >= 25:
        tips.append("弹幕熟练度渐入佳境，具备与常规幻想乡住民切磋符卡的底气")
    elif spell <= 15:
        tips.append("弹幕熟练度偏低，面对强者时更依赖观察破绽、环境借势、交涉或退让")
    if resonance >= 60:
        tips.append("结界共鸣敏锐，容易察觉结界夹层、隐藏异象与仪式节点")
    if pollution >= 40:
        tips.append("异变污染偏高，可能耳闻异变低语并更容易疲劳，适合前往博丽神社或永远亭净化")
    if negotiation >= 30:
        tips.append("交涉熟练度较高，擅长以礼数、话术与利益交换化解冲突")
    if tips:
        lines.append("叙事裁定参考：" + "；".join(tips))
    return "\n".join(lines)


def get_world_info_context(
    world_path: Path,
    query: str,
    scene: str = "",
    npc_name: str = "",
    limit: int = 6,
) -> Dict:
    return build_world_info_context(
        Path(world_path) / "world_info.json", query, scene, npc_name, limit=limit
    )


def format_locations_for_ai(locations_dir: Path) -> str:
    all_locations = get_location_manager(Path(locations_dir)).get_all_locations()
    regions = []
    scenes = []
    for loc_id, location in all_locations.items():
        if hasattr(location, "name"):
            name = location.name
            location_type = location.type
            parent = location.parent
        else:
            name = location.get("name")
            location_type = location.get("type")
            parent = location.get("parent")
        if location_type == "region":
            regions.append(f"  - {name} ({loc_id})")
        else:
            scenes.append(f"  - {name} ({loc_id})，父级={parent}")
    return "\n".join(
        ["【区域】", *(regions or ["  （暂无区域）"]), "【场景】", *(scenes or ["  （暂无场景）"])]
    )


def format_npcs_for_ai(
    npcs: List[Dict],
    character: Optional[Dict] = None,
    *,
    focus_names=None,
) -> str:
    if not npcs:
        return "（没有其他人在场）"

    focus_samples = select_focus_sample_lines(npcs, focus_names=focus_names)
    lines = []
    for raw_npc in npcs:
        npc = resolve_npc(raw_npc.get("id") or raw_npc.get("name")) or raw_npc
        profile = npc.get("profile", {})
        canon_name = canonical_npc_name(npc.get("name") or raw_npc.get("name") or "")
        lines.append(f"- {npc_label(npc.get('name'), npc.get('id'))}：{profile.get('identity', '普通人')}")
        if character is not None:
            lines.append(format_current_npc_snapshot(character, npc.get('name'), npc.get('id')))
        field_labels = (
            ("species", "种族"),
            ("ability", "能力"),
            ("faction", "势力"),
            ("description", "外貌性格"),
            ("personality", "行为风格"),
            ("background", "背景"),
            ("initial_attitude", "初始态度"),
            ("story_hook", "可触发事件"),
            ("spellcard_style", "符卡倾向"),
            ("speech_style", "口癖语气"),
            ("encounter_tier", "登场层级"),
        )
        for field, label in field_labels:
            if profile.get(field):
                lines.append(f"  {label}：{profile[field]}")
        sample_anchor = focus_samples.get(canon_name)
        if sample_anchor:
            quoted = " / ".join(f"「{line}」" for line in sample_anchor)
            lines.append(f"  示范口吻：{quoted}")
        if (
            profile.get("romance_adult_hook")
            and character
            and mature_context_allowed(character, npc.get("name", ""), profile)
        ):
            lines.append(f"  恋爱/成人互动倾向：{profile['romance_adult_hook']}")
    return "\n".join(lines)
