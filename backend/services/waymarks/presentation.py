"""Small HUD hints and a separately loaded, spoiler-limited field journal."""

from backend.services.companion_service import companion_summary
from backend.services.incident_waymark_bridge import regional_incident_atmosphere
from backend.services.press.presentation import boundary
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.waymarks import folding, ledger, market, marks, relay, signposts, tables, tea, visits, waiting, woodcuts
from backend.services.waymarks.wares import GOODS
from backend.services.npc_schedule_service import WAYMARK_VISIT, scheduled_location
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
    landscape = marks.places(character, book) if landscape is None else landscape
    if not landscape and not book:
        return None
    local = landscape.get(_here(character))
    waiting = []
    returning = []
    fold = ""
    for ref, rec in book.items():
        stage = ledger.stage(rec)
        if stage == "seek":
            waiting.append(ledger.route(ledger.KNOWN[ref], rec["pick"]).guest)
        if stage == "fold" and not fold:
            fold = ref
        if stage == "open":
            returning.append({"id": ref, "guest": ledger.route(ledger.KNOWN[ref], rec["pick"]).guest,
                              **visits.plan(character, book, ref)})
    teams = ledger.teams(book)
    singles = {ledger.KNOWN[k].scene for k, r in book.items() if "visit" in r and k not in teams}
    return {
        "markets": list(market.listings(character, book)), "pairable": len(singles) >= 2,
        "linked": sum("link" in rec for rec in book.values()),
        "tables": [tables.sign(k, r) for k, r in book.items() if "table" in r],
        "drafts": [{"id": k, "guest": r.guest} for k, r in ledger.reverse_drafts(book).items()
                   if "relay" not in book[k]],
        "arrows": relay.signs(book),
        "count": len(landscape), "waiting": waiting, "fold": fold,
        "returning": returning, "visited": sum("visit" in rec for rec in book.values()),
        "local": {**local.brief(), "step": ledger.stage(book.get(local.id))} if local else None,
    }


def _offer(mark, pick):
    road = ledger.route(mark, pick)
    return {"pick": pick, "guest": road.guest, "destination": road.destination,
            "title": road.title, "request": road.request}


def _row(character, book, mark, people, active, leader):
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
                plan = visits.plan(character, book, mark.id, leader)
                item.update(first=rec["first"], news=road.news, shift=plan)
                if "visit" in rec:
                    item.update(visit=rec["visit"], reunion=road.reunion, token=GOODS[road.guest].token,
                                paired=leader, unavailable=boundary(character, road.guest))
                    if "table" in rec:
                        item["table"] = tables.page(mark.id, rec)
                    else:
                        tea_shift = tea.shift(character, book, mark.id, leader)
                        if tea_shift:
                            item.update(tea_shift=tea_shift, wait=waiting.preview(character, tea_shift))
                else:
                    item["wait"] = waiting.preview(character, plan)
                    busy = boundary(character, road.guest)
                    duty = False
                    if not busy and plan["active"]:
                        _, status = scheduled_location(road.guest, get_current_hour(character), "", character)
                        duty = status == WAYMARK_VISIT
                        if not duty:
                            busy = "这会儿她有别的约定，稍晚些再来。"
                    item.update(present=duty and _here(character) == plan["scene"] and road.guest in people,
                                unavailable=busy)
        else:
            item["diagram"] = folding.diagram(mark.id, rec["pick"])
    else:
        item.update(present=road.guest in people, unavailable=boundary(character, road.guest))
    return item


def view(character):
    book = ledger.read(character)
    landscape = marks.places(character, book)
    entries = ledger.index(character, book, landscape)
    here = _here(character)
    compact = summary(character, landscape)
    listings = compact["markets"] if compact else []
    authors = ledger.reverse_drafts(book)
    seeking = ((compact and compact["drafts"]) or any(ledger.stage(r) in ("seek", "open") for r in book.values())
               or any(not r["stamped"] and r["shift"]["active"] for r in listings))
    people = _scene_present_npc_names(character, here) if seeking else set()
    teams = ledger.teams(book)
    rows = [_row(character, book, m, people, landscape.get(m.scene) == m, teams.get(m.id)) for m in entries.values()]
    for row in rows:
        ref = row["id"]
        if ref in authors:
            other = authors[ref]
            row["draft"] = relay.page(ref, book[ref], other, people, boundary(character, other.guest))
        place = landscape.get(row["scene"])
        if place and place.pair:
            row["post"] = signposts.text(book, place.key, place.pair)
    return {
        "epoch": str(character.get("timeline_epoch") or ""), "revision": character.get("state_revision", 0),
        "day": get_current_day(character), "hour": get_current_hour(character), "current": here,
        "begin": (character.get("profile") or {}).get("opening_story") == "waymarks" and not landscape and not book,
        "blocked": blocked(character), "rows": rows, "summary": compact,
        "companion": companion_summary(character),
        "incident_atmosphere": regional_incident_atmosphere(character, here),
        "album": woodcuts.pages(landscape, woodcuts.past(character, landscape, book)),
        "tea": tea.menu(character, book, landscape, here), "night": waiting.night(character, landscape, book, here),
        "markets": [market.show(character, book, r, here, people) for r in listings],
        "hints": [{"from": list(APPROACHES[k]), "to": t.scene} for k, t in TRAIL.items()
                  if t.scene not in landscape],
    }
