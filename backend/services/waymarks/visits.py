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
    return assignments(book)


def assignments(book):
    leaders = ledger.teams(book)
    return {ledger.route(ledger.KNOWN[ref], rec["pick"]).guest: (ref, book, leaders.get(ref))
            for ref, rec in book.items() if "first" in rec}


def on_shift(rec, now):
    if "first" not in rec or now // 24 <= rec["first"]["at"] // 24:
        return False
    hours = MODES[rec["link"]["mode"]]
    return hours["start"] <= now % 24 < hours["end"]


def post(character, name, now, shifts=None):
    assignments = duties(character) if shifts is None else shifts
    if name not in assignments:
        return "", False
    ref, book, leader = assignments[name]
    host = ledger.host(book, leader, int(now // 24) + 1) if leader else None
    key = host or ref
    privacy = (character.get("relationship_boundaries") or {}).get(name) or {}
    if on_shift(book[key], now) and now > safe_float(privacy.get("cooldown_until_hour"), -1):
        return ledger.KNOWN[key].scene, bool(host)
    return "", False


def destination(character, name, now, shifts=None):
    return post(character, name, now, shifts)[0]


def _shift(book, key, day, now):
    hours = MODES[book[key]["link"]["mode"]]
    return {"day": day, "scene": ledger.KNOWN[key].scene, "start": hours["start"], "end": hours["end"],
            "active": day == int(now // 24) + 1 and on_shift(book[key], now)}


def plan(character, book, ref, leader=None, *, after_today=False):
    """Current or next shift. A commitment can still prevent a particular visit."""
    now = absolute_hour(character)
    day = max(int(book[ref]["first"]["at"] // 24) + 2, int(now // 24) + (2 if after_today else 1))
    if leader:
        day = max(day, int(book[leader]["stall"]["at"] // 24) + 2)
    key = ledger.host(book, leader, day) if leader else ref
    if (day - 1) * 24 + MODES[book[key]["link"]["mode"]]["end"] <= now:
        day += 1
        key = ledger.host(book, leader, day) if leader else ref
    return _shift(book, key, day, now)


def tomorrow(book, leader, shift):
    day = shift["day"] + 1
    return _shift(book, ledger.host(book, leader, day), day, -1)
