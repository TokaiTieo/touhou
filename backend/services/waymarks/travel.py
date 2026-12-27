"""The folded roads remain available after reprinting a different ending."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks import folding, ledger, tables


def card(ref, rec):
    mark = ledger.KNOWN[ref]
    road = ledger.route(mark, rec["pick"])
    mode = rec["link"]["mode"]
    return {"id": ref, "a": mark.scene, "b": road.destination, "title": road.title, "guest": road.guest,
            "mode": mode, "used": "first" in rec, **folding.MODES[mode],
            **({"table": tables.sign(ref, rec)} if "table" in rec else {})}


def routes(character):
    try:
        saved = ledger.read(character)
    except ValueError:
        return []
    now = absolute_hour(character)
    return [card(ref, rec) for ref, rec in saved.items() if "link" in rec and rec["link"]["at"] <= now]


def find(character, ref, start, finish):
    # Resolve direction and type against the selected traveller, never a client-supplied tariff.
    book = ledger.read(character)
    rec = book.get(ref)
    if rec and "link" in rec and rec["link"]["at"] <= absolute_hour(character):
        info = card(ref, rec)
        if {start, finish} == {info["a"], info["b"]}:
            return info
    raise ValueError("这段路没有连接眼前的出发地与目的地。请重新查看行旅图。")


def arrive(character, ref, destination):
    record = ledger.read(character)[ref]
    if "first" in record:
        return ""
    record["first"] = {"at": absolute_hour(character), "scene": destination}
    return ledger.route(ledger.KNOWN[ref], record["pick"]).news
