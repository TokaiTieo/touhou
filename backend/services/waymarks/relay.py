"""The unchosen author can lend one direction a quarter of an hour."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger
from backend.services.waymarks.sketches import SKETCHES

MINUTES = 15


def arrow(ref, rec):
    mark = ledger.KNOWN[ref]
    other = ledger.route(mark, 1 - rec["pick"])
    start, end = mark.scene, other.destination
    permit = rec["relay"]
    if permit["pick"]:
        start, end = end, start
    return {"id": ref, "guest": other.guest, "start": start, "end": end, "minutes": MINUTES,
            "used": "arrived" in permit}


def signs(book):
    return [arrow(ref, rec) for ref, rec in book.items() if "relay" in rec]


def _story(ref, rec):
    lines = SKETCHES[arrow(ref, rec)["guest"]]
    return lines.inbound if rec["relay"]["pick"] else lines.outbound


def page(ref, rec, other, people, reason):
    name = other.guest
    draft = {"guest": name, "wish": other.request, "destination": other.destination}
    if "relay" in rec:
        permit = rec["relay"]
        draft.update(arrow=arrow(ref, rec), scene=permit["scene"], at=permit["at"])
        if "arrived" in permit:
            draft.update(arrival=_story(ref, rec), arrived=permit["arrived"])
    else:
        draft.update(present=not reason and name in people, unavailable=reason)
        if not draft["present"]:
            return draft
    draft["question"] = SKETCHES[name].question
    return draft


def agree(ref, rec, guest, here, pick, now):
    updated = {**rec, "relay": {"at": now, "scene": here, "pick": pick}}
    sign = arrow(ref, updated)
    text = (f"你在{here}翻开另一张草图。{guest}说：「{SKETCHES[guest].question}」"
            f"\n你们给普通路系上顺风签。往后从{sign['start']}到{sign['end']}能省一刻钟，反向照旧。")
    return updated, text

def routes(book):
    return {(a["start"], a["end"]): a for a in signs(book)}


def between(character, origin, target, calendar=None):
    if calendar is not None:
        return calendar.arrows.get((origin, target))
    try:
        return routes(ledger.read(character)).get((origin, target))
    except ValueError:
        # A damaged optional journal must not strand a traveller.
        return None


def arrive(character, sign):
    """The forecast contains no outcome. Commit and reveal it only on the first ride."""
    ref = sign["id"]
    rec = ledger.read(character)[ref]
    permit = rec["relay"]
    if "arrived" in permit:
        return ""
    permit["arrived"] = absolute_hour(character)
    return _story(ref, rec)
