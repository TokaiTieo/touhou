"""Decisions travel with the original road, even if the local landmark later changes."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger
from backend.services.waymarks.afterwords import LETTERS


def seat(ref, rec, side):
    mark = ledger.KNOWN[ref]
    road = ledger.route(mark, rec["pick"])
    ends = (mark.scene, road.destination)
    return {"id": ref, "guest": road.guest, "title": road.title, "side": side,
            "from": ends[1 - side], "scene": ends[side], "name": ("炉边热茶", "净露凉茶")[side],
            "fatigue": (20, 12)[side], "pollution": (0, 3)[side]}


def sign(ref, rec):
    table = rec["table"]
    return {**seat(ref, rec, table["side"]), "opened": "opened" in table}


def local(book, here):
    for ref, rec in book.items():
        if "opened" in rec.get("table", {}):
            display = sign(ref, rec)
            if display["scene"] == here:
                yield display


def page(ref, rec):
    label = sign(ref, rec)
    note = LETTERS[label["guest"]]
    info = rec["table"]
    result = {**label, "at": info["at"], "met": info["scene"], "offer": note.offer}
    if label["opened"]:
        result.update(served=info["opened"], outcome=note.away if info["side"] else note.home)
    return result


def deliver(character, ref, here):
    """Only called after a verified crossing on this precise road."""
    rec = ledger.read(character)[ref]
    if "table" not in rec or "opened" in rec["table"] or sign(ref, rec)["scene"] != here:
        return None
    rec["table"]["opened"] = absolute_hour(character)
    return page(ref, rec)
