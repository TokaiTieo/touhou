"""Only the player's decisions and checked milestones persist. Lookups never mint progress."""

from backend.services.waymarks.folding import MODES
from backend.services.waymarks.forks import FORKS
from backend.services.waymarks.marks import Mark, places
from backend.services.waymarks.places import SITES

DAMAGED = "风物志有一页对不上。请保留原档，核对时序或备份。"
KNOWN = {
    f"{key}.{i}": Mark(key, i, "往日风物")
    for key, site in SITES.items() for i in range(len(site.faces))
}


def route(mark, pick):
    # The first offer grows from this particular face of the site. The
    # second is a neighbour whose plan works in either version of the story.
    return FORKS[mark.key].paths[-1 if pick == 1 else mark.face]


def available(mark, book):
    if mark.id in book:
        return ()
    return (0,) if any(
        rec["pick"] == 1 and KNOWN[ref].key == mark.key for ref, rec in book.items()
    ) else (0, 1)


def _hour(n):
    return type(n) in (float, int) and 0 <= n < 1e12


def _meeting(item, start):
    return (isinstance(item, dict) and set(item) == {"scene", "at"} and _hour(item["at"]) and item["at"] >= start
            and isinstance(item["scene"], str) and 0 < len(item["scene"].strip()) <= 128)


def valid_record(ref, rec):
    if (not isinstance(rec, dict) or not set(rec) <= {"pick", "at", "met", "link", "first", "visit", "stall"}
            or type(rec.get("pick")) is not int or rec["pick"] not in (0, 1) or not _hour(rec.get("at"))):
        return False
    if "visit" in rec and "first" not in rec:
        return False
    if "met" not in rec:
        return "link" not in rec and "first" not in rec
    if not _meeting(rec["met"], rec["at"]):
        return False
    if "link" not in rec:
        return "first" not in rec
    link = rec["link"]
    if (not isinstance(link, dict) or set(link) != {"mode", "at"}
            or not isinstance(link["mode"], str) or link["mode"] not in MODES
            or not _hour(link["at"]) or link["at"] < rec["met"]["at"]):
        return False
    if "first" not in rec:
        return True
    mark = KNOWN[ref]
    if (not _meeting(rec["first"], link["at"])
            or rec["first"]["scene"] not in (mark.scene, route(mark, rec["pick"]).destination)):
        return False
    if "visit" not in rec:
        return True
    visit = rec["visit"]
    hours = MODES[link["mode"]]
    return (_hour(visit) and visit // 24 > rec["first"]["at"] // 24
            and hours["start"] <= visit % 24 < hours["end"])


def host(book, leader, day):
    """The first market starts tomorrow. The following day the other road hosts it."""
    stall = book[leader]["stall"]
    turn = day - (int(stall["at"] // 24) + 2)
    if turn < 0:
        return None
    return stall["partner"] if turn % 2 else leader


def teams(book):
    """Validate one invitation per participant, after all roads are known valid."""
    leaders = {}
    for ref, rec in book.items():
        if "stall" not in rec:
            continue
        info = rec["stall"]
        if not isinstance(info, dict) or not set(info) <= {"partner", "at", "stamp"}:
            raise ValueError(DAMAGED)
        partner = info.get("partner")
        if (not isinstance(partner, str) or partner not in book or KNOWN[ref].scene == KNOWN[partner].scene
                or ref in leaders or partner in leaders or not _hour(info.get("at"))
                or any("visit" not in book[k] or book[k]["visit"] > info["at"] for k in (ref, partner))):
            raise ValueError(DAMAGED)
        if "stamp" in info:
            stamp = info["stamp"]
            if not _hour(stamp):
                raise ValueError(DAMAGED)
            key = host(book, ref, int(stamp // 24) + 1)
            if not key:
                raise ValueError(DAMAGED)
            hours = MODES[book[key]["link"]["mode"]]
            if not hours["start"] <= stamp % 24 < hours["end"]:
                raise ValueError(DAMAGED)
        leaders[ref] = leaders[partner] = ref
    return leaders


def read(character):
    world = character.get("world_state", {})
    if not isinstance(world, dict):
        raise ValueError(DAMAGED)
    book = world.get("waybook", {})
    if not isinstance(book, dict) or len(book) > len(KNOWN):
        raise ValueError(DAMAGED)
    seen = set()
    for ref, rec in book.items():
        if ref not in KNOWN or not valid_record(ref, rec):
            raise ValueError(DAMAGED)
        guest = route(KNOWN[ref], rec["pick"]).guest
        if guest in seen:
            raise ValueError(DAMAGED)
        seen.add(guest)
    teams(book)
    return book


def index(character, book, landscape=None):
    """A later chapter can change the scenery but cannot take an accepted errand away."""
    current = places(character) if landscape is None else landscape
    result = {m.id: m for m in current.values()}
    for ref in book:
        result.setdefault(ref, KNOWN[ref])
    return result


def stage(rec):
    if not rec:
        return "choose"
    if "met" not in rec:
        return "seek"
    if "visit" in rec:
        return "kept"
    if "first" in rec:
        return "open"
    return "ride" if "link" in rec else "fold"
