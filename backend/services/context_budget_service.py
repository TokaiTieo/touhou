"""Allocate prompt context by semantic section with local diagnostics."""

import math
import json
from typing import Dict, Iterable, Tuple


DEFAULT_LIMITS = {
    "world_setting": 7600,
    "player_background": 2600,
    "player_info": 3000,
    "npc_info": 4200,
    "scene_npcs": 3000,
    "history_text": 4200,
    "story_summary": 2200,
    "progression_context": 1800,
    "existing_locations": 2600,
    "current_relationships": 2400,
    "active_tasks": 2600,
    "npc_memories": 3000,
    "consequences": 1800,
    "npc_simulation": 1600,
    "relationship_policy": 2200,
    "rule_context": 1800,
    "offline_context": 480,
}

# Static prefix sections live above SYSTEM_DYNAMIC_DELIMITER and must remain
# byte-identical across turns so provider KV prefix caches hit reliably.
STATIC_PREFIX_SECTIONS = frozenset({"world_setting"})

TAIL_SECTIONS = {"history_text", "npc_memories", "npc_simulation", "consequences"}

# Tiered guaranteed minimums protect dynamic long-play context (persona, promises/summary,
# present NPC memories, recent turns) from being starved by static world_setting/locations.
TIERED_MINIMUMS = {
    "rule_context": 1000,
    "player_info": 1000,
    "story_summary": 1400,
    "npc_memories": 1800,
    "history_text": 2600,
    "current_relationships": 1200,
    "active_tasks": 1000,
    "consequences": 800,
    "npc_simulation": 600,
}


def _truncate(text: str, limit: int, *, tail: bool = False) -> str:
    if len(text) <= limit:
        return text
    marker = "\n…（上下文已按预算截断）\n"
    if limit <= len(marker):
        return text[-limit:] if tail and limit else text[:limit]
    keep = max(0, limit - len(marker))
    if tail:
        return marker + text[-keep:]
    return text[:keep] + marker


PROTECTED_RECORD_MARKERS = ("[保护槽位", "情绪转折保护")


def _truncate_records(text: str, limit: int, *, tail: bool = False) -> str:
    if len(text) <= limit:
        return text
    lines = text.splitlines()
    protected_indices = {
        idx for idx, line in enumerate(lines)
        if any(marker in line for marker in PROTECTED_RECORD_MARKERS)
    }
    selected_map: Dict[int, str] = {}
    used = 0

    # Reserve protected emotional-pivot & active-promise slot lines first so pruning never evicts them.
    for idx in (reversed(sorted(protected_indices)) if tail else sorted(protected_indices)):
        line = lines[idx]
        sep = int(bool(selected_map))
        cost = len(line) + sep
        if used + cost <= limit:
            selected_map[idx] = line
            used += cost
        else:
            available = limit - used - sep
            if available >= 12:
                clipped = line[: available - 1] + "…"
                selected_map[idx] = clipped
                used += len(clipped) + sep

    order = list(range(len(lines) - 1, -1, -1)) if tail else list(range(len(lines)))
    for idx in order:
        if idx in selected_map:
            continue
        line = lines[idx]
        cost = len(line) + bool(selected_map)
        if used + cost > limit:
            try:
                record = json.loads(line)
            except (ValueError, TypeError):
                continue
            if not isinstance(record, dict) or "content" not in record:
                continue
            content = str(record["content"])
            record["content"] = "…（正文按预算截断，归属保留）"
            remaining = limit - used - bool(selected_map) - len(json.dumps(record, ensure_ascii=False))
            if remaining < 1:
                continue
            record["content"] = content[:remaining] + record["content"]
            line = json.dumps(record, ensure_ascii=False)
            while len(line) + used + bool(selected_map) > limit:
                record["content"] = record["content"][:-1]
                line = json.dumps(record, ensure_ascii=False)
            cost = len(line) + bool(selected_map)
        selected_map[idx] = line
        used += cost
    return "\n".join(selected_map[idx] for idx in sorted(selected_map))


def normalize_static_prefix_section(text: object, limit: int = DEFAULT_LIMITS["world_setting"]) -> str:
    """Deterministically cap a static prefix section using only its own fixed limit."""
    raw = str(text or "")
    cap = max(0, int(limit))
    return _truncate(raw, cap, tail=False) if cap else ""


def budget_context_sections(
    sections: Dict[str, object],
    *,
    total_chars: int = 24000,
    limits: Dict[str, int] = None,
    protected: Iterable[str] = (),
) -> Tuple[Dict[str, str], Dict]:
    """Return budgeted text and diagnostics; insertion order defines priority."""
    section_limits = {**DEFAULT_LIMITS, **(limits or {})}
    protected = set(protected)
    normalized = {key: str(value or "") for key, value in sections.items()}
    allocated: Dict[str, str] = {}
    diagnostics = {
        "total_budget_chars": total_chars,
        "original_chars": sum(len(value) for value in normalized.values()),
        "used_chars": 0,
        "estimated_tokens": 0,
        "static_prefix_pinned": False,
        "sections": [],
    }

    # Pin static prefix sections outside dynamic pool competition so per-turn growth
    # in history, memory, or offline context never mutates the KV-cached prefix,
    # and static world lore never starves dynamic tiered minimums under tight budgets.
    static_keys = [key for key in normalized if key in STATIC_PREFIX_SECTIONS]
    dynamic_keys = [key for key in normalized if key not in STATIC_PREFIX_SECTIONS]
    remaining = max(0, total_chars)
    static_used = 0
    for key in static_keys:
        original = normalized[key]
        own_limit = max(0, int(section_limits.get(key, len(original))))
        value = normalize_static_prefix_section(original, own_limit)
        allocated[key] = value
        used = len(value)
        static_used += used
        diagnostics["static_prefix_pinned"] = True
        diagnostics["sections"].append({
            "name": key,
            "original_chars": len(original),
            "used_chars": used,
            "estimated_tokens": math.ceil(used / 2),
            "truncated": used < len(original),
            "priority": "static_prefix",
            "prefix_pinned": True,
        })
    diagnostics["static_prefix_chars"] = static_used

    ordered_keys = list(dynamic_keys)
    ordered_keys.sort(key=lambda key: (key not in protected, dynamic_keys.index(key)))

    # First reserve guaranteed minimums for high-priority dynamic sections (only when non-empty
    # and total_chars is large enough to cover protected sections first).
    reserved_budget: Dict[str, int] = {}
    protected_demand = sum(
        min(len(normalized[k]), max(0, int(section_limits.get(k, len(normalized[k])))))
        for k in ordered_keys
        if k in protected
    )
    free_after_protected = max(0, remaining - protected_demand)
    if free_after_protected > 0:
        tier_candidates = [
            (k, min(len(normalized[k]), max(0, int(section_limits.get(k, len(normalized[k])))), TIERED_MINIMUMS[k]))
            for k in ordered_keys
            if k not in protected and k in TIERED_MINIMUMS and normalized[k]
        ]
        total_tier = sum(need for _, need in tier_candidates)
        if total_tier > 0:
            scale = min(1.0, free_after_protected / total_tier)
            for k, need in tier_candidates:
                reserved_budget[k] = int(need * scale)

    reserved_pool = sum(reserved_budget.values())
    for key in ordered_keys:
        original = normalized[key]
        own_limit = max(0, int(section_limits.get(key, len(original))))
        own_reserve = reserved_budget.pop(key, 0)
        if own_reserve:
            reserved_pool -= own_reserve
        available = max(0, remaining - reserved_pool)
        allowed = min(own_limit, available)
        truncate = _truncate_records if key in {"history_text", "npc_memories"} else _truncate
        value = truncate(original, allowed, tail=key in TAIL_SECTIONS) if allowed else ""
        allocated[key] = value
        used = len(value)
        remaining -= used
        diagnostics["sections"].append({
            "name": key,
            "original_chars": len(original),
            "used_chars": used,
            "estimated_tokens": math.ceil(used / 2),
            "truncated": used < len(original),
            "priority": "protected" if key in protected else ("tiered" if key in TIERED_MINIMUMS else "normal"),
        })
    diagnostics["dynamic_used_chars"] = sum(len(allocated[k]) for k in ordered_keys)
    diagnostics["used_chars"] = sum(len(value) for value in allocated.values())
    diagnostics["estimated_tokens"] = math.ceil(diagnostics["used_chars"] / 2)
    diagnostics["budget_exhausted"] = remaining <= 0
    return allocated, diagnostics
