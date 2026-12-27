"""Small HUD hints and a separately loaded, spoiler-limited field journal."""

from backend.services.press.presentation import boundary
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.waymarks import folding, ledger, marks
from backend.services.waymarks.forks import FORKS
from backend.services.waymarks.journey import blocked
from backend.services.waymarks.places import APPROACHES, TRAIL
from backend.services.world_economy_service import _scene_present_npc_names


def _here(character):
    return (character.get("status") or {}).get("current_scene") or "博丽神社"


def summary(character, landscape=None):
    try:
        book = ledger.read(character)
    except ValueError:
        return None
    landscape = marks.places(character) if landscape is None else landscape
    if not landscape and not book:
        return None
    local = landscape.get(_here(character))
    waiting = []
    fold = ""
    for ref, rec in book.items():
        stage = ledger.stage(rec)
        if stage == "seek":
            waiting.append(ledger.route(ledger.KNOWN[ref], rec["pick"]).guest)
        if stage == "fold" and not fold:
            fold = ref
    return {
        "linked": sum("link" in rec for rec in book.values()),
        "count": len(landscape), "waiting": waiting, "fold": fold,
        "local": {**local.brief(), "step": ledger.stage(book.get(local.id))} if local else None,
    }


def _offer(mark, pick):
    road = ledger.route(mark, pick)
    return {"pick": pick, "guest": road.guest, "destination": road.destination,
            "title": road.title, "request": road.request}


def _row(character, book, mark, people, active):
    rec = book.get(mark.id)
    item = {**mark.sign(), "step": ledger.stage(rec), "current_face": active,
            "question": FORKS[mark.key].question}
    if not rec:
        item["offers"] = [_offer(mark, pick) for pick in ledger.available(mark, book)]
        return item
    road = ledger.route(mark, rec["pick"])
    item["route"] = _offer(mark, rec["pick"])
    item["at"] = rec["at"]
    if "met" in rec:
        item.update(met=rec["met"], answer=road.answer)
        if "link" in rec:
            link = rec["link"]
            item["link"] = {**link, **folding.MODES[link["mode"]]}
            if "first" in rec:
                item.update(first=rec["first"], news=road.news)
        else:
            item["diagram"] = folding.diagram(mark.id, rec["pick"])
    else:
        item.update(present=road.guest in people, unavailable=boundary(character, road.guest))
    return item


def view(character):
    book = ledger.read(character)
    landscape = marks.places(character)
    entries = ledger.index(character, book, landscape)
    here = _here(character)
    seeking = any(ledger.stage(r) == "seek" for r in book.values())
    people = _scene_present_npc_names(character, here) if seeking else set()
    rows = [_row(character, book, m, people, landscape.get(m.scene) == m) for m in entries.values()]
    return {
        "epoch": str(character.get("timeline_epoch") or ""), "revision": character.get("state_revision", 0),
        "day": get_current_day(character), "hour": get_current_hour(character), "current": here,
        "blocked": blocked(character), "rows": rows, "summary": summary(character, landscape),
        "hints": [{"from": list(APPROACHES[k]), "to": t.scene} for k, t in TRAIL.items()
                  if t.scene not in landscape],
    }
