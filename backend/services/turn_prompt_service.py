"""Prompt rendering boundary shared by state-changing turn routes."""

import re
from typing import Any, Dict
from backend.services.history_context_service import format_history_for_ai as format_history  # noqa: F401
from backend.services.npc_attribution_service import ATTRIBUTION_RULES

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def substitute_placeholders(template: str, values: Dict[str, Any]) -> str:
    """Single-pass named placeholder substitution without re-expanding inserted values."""
    mapping = {str(key): str(value) for key, value in values.items()}
    return _PLACEHOLDER_RE.sub(lambda match: mapping.get(match.group(1), match.group(0)), str(template))


def render_prompt(template: str, values: Dict[str, Any], ruling_text: str) -> str:
    # Prompt files contain literal JSON examples. Replace only named
    # placeholders in one pass so user text or example braces are never expanded.
    prompt = substitute_placeholders(template, values)
    from backend.services.action_resolution_service import action_context
    action = action_context(values.get("user_input", ""))
    return f"{ATTRIBUTION_RULES}\n{prompt}\n\n## 后端游戏规则预裁定（必须遵守）\n{ruling_text}\n{action}"
