"""Prompt rendering boundary shared by state-changing turn routes."""

import re
from typing import Any, Dict, Tuple
from backend.services.history_context_service import format_history_for_ai as format_history  # noqa: F401
from backend.services.npc_attribution_service import ATTRIBUTION_RULES

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
SYSTEM_DYNAMIC_DELIMITER = "<!-- DYNAMIC_CONTEXT -->"


def substitute_placeholders(template: str, values: Dict[str, Any]) -> str:
    """Single-pass named placeholder substitution without re-expanding inserted values."""
    mapping = {str(key): str(value) for key, value in values.items()}
    return _PLACEHOLDER_RE.sub(lambda match: mapping.get(match.group(1), match.group(0)), str(template))


def render_prompt_parts(template: str, values: Dict[str, Any], ruling_text: str) -> Tuple[str, str]:
    """Split rendered prompt into (static_system_prompt, dynamic_user_prompt) for KV prefix caching."""
    from backend.services.action_resolution_service import action_context

    action = action_context(values.get("user_input", ""))
    extras = []
    narrative_guidance = str(values.get("narrative_guidance") or "").strip()
    if narrative_guidance:
        extras.append(f"## 叙事风格与防重复指引\n{narrative_guidance}")
    weather_context = str(values.get("weather_context") or "").strip()
    if weather_context:
        extras.append(f"## 当前季节与天象氛围\n{weather_context}")
    offline_context = str(values.get("offline_context") or "").strip()
    if offline_context:
        extras.append(f"## 近期手札与离线见闻（仅作背景衔接）\n{offline_context}")
    extra_block = ("\n\n" + "\n\n".join(extras)) if extras else ""
    tail = f"\n\n## 后端游戏规则预裁定（必须遵守）\n{ruling_text}\n{action}{extra_block}"

    raw_template = str(template or "")
    if SYSTEM_DYNAMIC_DELIMITER in raw_template:
        static_part, dynamic_part = raw_template.split(SYSTEM_DYNAMIC_DELIMITER, 1)
        system_prompt = f"{ATTRIBUTION_RULES}\n{substitute_placeholders(static_part, values).strip()}"
        user_prompt = f"{substitute_placeholders(dynamic_part, values).strip()}{tail}"
        return system_prompt, user_prompt

    prompt = substitute_placeholders(raw_template, values)
    return "", f"{ATTRIBUTION_RULES}\n{prompt}{tail}"


def render_prompt(template: str, values: Dict[str, Any], ruling_text: str) -> str:
    # Prompt files contain literal JSON examples. Replace only named
    # placeholders in one pass so user text or example braces are never expanded.
    system_prompt, user_prompt = render_prompt_parts(template, values, ruling_text)
    if system_prompt:
        return f"{system_prompt}\n\n{user_prompt}"
    return user_prompt
