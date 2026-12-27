"""Revisits follow the local clock. Only directions the player has walked can move a guest."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger
from backend.services.waymarks.folding import MODES
from backend.utils.numbers import safe_float


def duties(character):
    """Build once per roster pass, never cache a save in the shared world tables."""
    if not character or not (character.get("world_state") or {}):
        return {}
    try:
        book = ledger.read(character)
    except ValueError:
        return {}
    return {ledger.route(ledger.KNOWN[ref], rec["pick"]).guest: (ref, book)
            for ref, rec in book.items() if "first" in rec}


def on_shift(rec, now):
    if "first" not in rec or now // 24 <= rec["first"]["at"] // 24:
        return False
    hours = MODES[rec["link"]["mode"]]
    return hours["start"] <= now % 24 < hours["end"]


def destination(character, name, now, shifts=None):
    assignments = duties(character) if shifts is None else shifts
    if name not in assignments:
        return ""
    ref, book = assignments[name]
    privacy = (character.get("relationship_boundaries") or {}).get(name) or {}
    if on_shift(book[ref], now) and now > safe_float(privacy.get("cooldown_until_hour"), -1):
        return ledger.KNOWN[ref].scene
    return ""


def plan(character, book, ref):
    """Current or next shift. A commitment can still prevent a particular visit."""
    rec = book[ref]
    now = absolute_hour(character)
    hours = MODES[rec["link"]["mode"]]
    first_day = int(rec["first"]["at"] // 24) + 2
    day = max(first_day, int(now // 24) + 1 + int(now % 24 >= hours["end"]))
    return {"day": day, "scene": ledger.KNOWN[ref].scene, "start": hours["start"], "end": hours["end"],
            "active": on_shift(rec, now)}
