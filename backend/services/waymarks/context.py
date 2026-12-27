"""Current public scenery for dynamic prompts. Private replies stay in individual memories."""

from backend.services.waymarks import ledger, marks, relay, tables
from backend.services.waymarks.folding import MODES


def local_facts(character):
    """Never infer presence from a planned visit or read unchosen dialogue."""
    here = (character.get("status") or {}).get("current_scene") or "博丽神社"
    place = marks.places(character).get(here)
    details = [f"{here}现有「{place.view.title}」"] if place else []
    try:
        book = ledger.read(character)
    except ValueError:
        book = {}
    if place and place.pair:
        details.append("路口的双面路牌已立好，来去两面都能认路")
    nearby = []
    for ref, rec in book.items():
        mark = ledger.KNOWN[ref]
        road = ledger.route(mark, rec["pick"])
        if "relay" in rec:
            sign = relay.arrow(ref, rec)
            if here in (sign["start"], sign["end"]):
                caption = (f"{sign['guest']}的顺风签让普通路从{sign['start']}往{sign['end']}省一刻钟，"
                           "反方向仍按原路程")
                arrow = rec["relay"]
                nearby.append((arrow.get("arrived", arrow["at"]), caption))
        if "table" in rec:
            seat = tables.sign(ref, rec)
            if here == seat["scene"] and seat["opened"]:
                caption = f"旅人替{road.guest}在{here}摆下「{seat['name']}」，茶席已经开张"
                nearby.append((rec["table"]["opened"], caption))
        if "stall" in rec:
            partner = ledger.KNOWN[rec["stall"]["partner"]]
            if here in (mark.scene, partner.scene):
                other = ledger.route(partner, book[partner.id]["pick"])
                caption = f"{road.guest}和{other.guest}约好在{mark.scene}与{partner.scene}轮流合摊"
                if "stamp" in rec["stall"]:
                    caption += "，旅人已收合印"
                nearby.append((rec["stall"].get("stamp", rec["stall"]["at"]), caption))
        if "link" in rec and here in (mark.scene, road.destination):
            hours = MODES[rec["link"]["mode"]]
            line = f"「{road.title}」已通，{mark.scene}往返{road.destination}需{hours['minutes']}分钟"
            if "first" in rec:
                line += "。" + road.news
            nearby.append((rec.get("first", rec["link"])["at"], line))
    if nearby:
        details.append(max(nearby, key=lambda entry: entry[0])[1])
    elif place:
        details.append(place.view.detail)
    return "风物志 · " + "。".join(details) if details else ""
