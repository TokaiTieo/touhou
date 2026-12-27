"""Compact, deterministic, token-bounded offline-to-AI context bridge.

Summarizes active or completed progress and public scenery for injection into
the dynamic per-turn prompt layer so static KV prefixes remain byte-identical.
Returns an empty string cleanly for legacy V8-V14 saves with no offline progress.
"""

from typing import Any, Dict, List

from backend.utils.runtime_diagnostics import record_suppressed_error


DEFAULT_OFFLINE_CONTEXT_MAX_CHARS = 480
_PER_ITEM_MAX_CHARS = 110


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    if limit <= 1:
        return cleaned[:limit]
    return cleaned[: limit - 1] + "…"


def _press_line(character: Dict[str, Any], life: Dict[str, Any]) -> str:
    raw = life.get("press")
    if not isinstance(raw, dict):
        return ""
    try:
        from backend.services.press import presentation, rules

        info = presentation.summary(character)
        if info:
            details = [f"明日勘误：正在采访「{info['lead']}」"]
            if info.get("place"):
                details.append(f"待赴{info['place']}取证")
            if info.get("witness"):
                details.append(f"待访{info['witness']}")
            return "，".join(details)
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
            return "明日勘误：" + "、".join(parts)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.press", exc)
    return ""


def _lantern_line(character: Dict[str, Any], life: Dict[str, Any]) -> str:
    if not isinstance(life.get("lantern_trail"), dict):
        return ""
    try:
        from backend.services.lantern.presentation import summary

        info = summary(character)
        if not info or info.get("stage") in ("invitation", "invalid"):
            return ""
        parts = [f"借一盏明天：章节「{info.get('chapter', '')}」"]
        if info.get("endings"):
            parts.append(f"已达{int(info['endings'])}结局")
        if info.get("letters"):
            parts.append(f"待拆来信{int(info['letters'])}封")
        elif info.get("scene"):
            parts.append(f"线索在{info['scene']}")
        return "，".join(parts)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.lantern", exc)
    return ""


def _soundwalk_line(character: Dict[str, Any], life: Dict[str, Any]) -> str:
    if not isinstance(life.get("soundwalk"), dict):
        return ""
    try:
        from backend.services.soundwalk.presentation import summary

        info = summary(character)
        if not info or info.get("invalid"):
            return ""
        count = int(info.get("count", 0) or 0)
        total = int(info.get("total", 0) or 0)
        destination = str(info.get("destination") or "").strip()
        if not count and not total and not destination:
            return ""
        parts = [f"窗外有多远：已录{count}区/{total}段回声"]
        if destination:
            parts.append(f"下一线索在{destination}")
        return "，".join(parts)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.soundwalk", exc)
    return ""


def _outings_line(character: Dict[str, Any], life: Dict[str, Any]) -> str:
    if not isinstance(life.get("outings"), dict):
        return ""
    try:
        from backend.services.outings.presentation import summary

        info = summary(character)
        if not info:
            return ""
        parts: List[str] = []
        if info.get("actor") and info.get("destination"):
            parts.append(f"正与{info['actor']}同游前往{info['destination']}")
        count = int(info.get("count", 0) or 0)
        if count:
            parts.append(f"已收录{count}页")
        waiting = [str(name) for name in (info.get("waiting") or []) if name]
        if waiting:
            parts.append("待访" + "、".join(waiting[:2]))
        if not parts:
            return ""
        return "同游手帖：" + "，".join(parts)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.outings", exc)
    return ""


def _kites_line(character: Dict[str, Any], life: Dict[str, Any]) -> str:
    if not isinstance(life.get("kites"), dict):
        return ""
    try:
        from backend.services.kites.album import summary

        info = summary(character)
        if not info:
            return ""
        sent = int(info.get("sent", 0) or 0)
        collected = int(info.get("collected", 0) or 0)
        if not sent and not collected:
            return ""
        parts = [f"纸鸢会：已寄{sent}线、收还{collected}线"]
        waiting = [str(name) for name in (info.get("waiting") or []) if name]
        if waiting:
            parts.append("待交还" + "、".join(waiting[:2]))
        return "，".join(parts)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.kites", exc)
    return ""


def _waymark_line(character, _life):
    try:
        from backend.services.waymarks.context import local_facts

        return local_facts(character)
    except Exception as exc:
        record_suppressed_error("offline_context_bridge.waymarks", exc)
        return ""


def format_offline_context_for_ai(
    character: Dict[str, Any],
    *,
    max_chars: int = DEFAULT_OFFLINE_CONTEXT_MAX_CHARS,
) -> str:
    """Return a deterministic, token-bounded summary of offline subsystem progress."""
    if not isinstance(character, dict):
        return ""
    life = character.get("life_state")
    if not isinstance(life, dict):
        life = {}
    cap = max(0, int(max_chars))
    if cap == 0:
        return ""

    extractors = (
        _press_line,
        _waymark_line,
        _lantern_line,
        _soundwalk_line,
        _outings_line,
        _kites_line,
    )
    lines: List[str] = []
    used = 0
    for fn in extractors:
        item = fn(character, life)
        if not item:
            continue
        bullet = "- " + _clip(item, min(_PER_ITEM_MAX_CHARS, cap))
        sep = 1 if lines else 0
        if used + sep + len(bullet) > cap:
            remaining = cap - used - sep
            if remaining >= 12:
                lines.append(_clip(bullet, remaining))
            break
        lines.append(bullet)
        used += sep + len(bullet)
    return "\n".join(lines)
