"""Two neighbours can share a table. Market days rotate between their original places."""

from backend.services.life_simulation_service import record_experience
from backend.services.npc_schedule_service import AT_STALL, schedule_snapshot, scheduled_location
from backend.services.offline_memory_keepsakes import record_offline_memory
from backend.services.relationship_service import apply_relationship_delta
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger, relay, visits
from backend.services.waymarks.wares import GOODS
from backend.services.waymarks.streets import DUETS, IMPRESSIONS


def guest(book, ref):
    return ledger.route(ledger.KNOWN[ref], book[ref]["pick"]).guest


def pair(book, key, partner, here, now):
    if (key not in book or partner not in book or "visit" not in book[key] or "visit" not in book[partner]
            or max(book[key]["visit"], book[partner]["visit"]) > now):
        raise ValueError("先与两位照看路口的朋友重逢，再来合摊。")
    if here != ledger.KNOWN[key].scene or here == ledger.KNOWN[partner].scene:
        raise ValueError("要在明天开集的地方，选一位异地的搭档。")
    paired = ledger.teams(book)
    if key in paired or partner in paired:
        raise ValueError("有一位已经约好搭档了。")
    return {**book[key], "stall": {"at": now, "partner": partner}}


def listings(character, book):
    for key, rec in book.items():
        if "stall" not in rec:
            continue
        info = rec["stall"]
        shift = visits.plan(character, book, key, key)
        people = [guest(book, k) for k in (key, info["partner"])]
        yield {"key": key, "guests": people, "shift": shift, "stamped": "stamp" in info}


class Calendar:
    """Per atlas request. Only the roster and commitments are fixed, never tomorrow's attendance."""

    def __init__(self, character, tables=None):
        self.tables = tables
        try:
            self.book = ledger.read(character)
        except ValueError:
            self.book = {}
        self.shifts = visits.assignments(self.book)
        self.arrows = relay.routes(self.book)
        self.stamped = [k for k, r in self.book.items() if "stamp" in r.get("stall", {})]


def together(character, people, scene, *, calendar=None):
    tables = calendar.tables if calendar and calendar.tables else schedule_snapshot()
    now = absolute_hour(character)
    shifts = calendar.shifts if calendar else visits.duties(character)
    for name in people:
        npc = tables.registry[0].get(tables.registry[1].get(name))
        if not npc or npc.get("dead") or npc.get("active") is False:
            return False
        actual = scheduled_location(name, now % 24, "", character, tables=tables, shifts=shifts)
        if actual != (scene, AT_STALL):
            return False
    return True


def pass_at(character, target, *, calendar=None):
    """Check each fare at its actual arrival, including appointments and time off."""
    calendar = calendar or Calendar(character)
    if not calendar.stamped:
        return ""
    now = absolute_hour(character)
    day = int(now // 24) + 1
    book = calendar.book
    for key in calendar.stamped:
        host = ledger.host(book, key, day)
        if not host or ledger.KNOWN[host].scene != target or not visits.on_shift(book[host], now):
            continue
        people = [guest(book, key), guest(book, book[key]["stall"]["partner"])]
        if together(character, people, target, calendar=calendar):
            return "和".join(people)
    return ""


def show(character, book, row, here, present):
    from backend.services.waymarks.waiting import preview

    key, people, shift = row["key"], row["guests"], row["shift"]
    info = book[key]["stall"]
    data = {**row, **info, "tokens": [GOODS[name].token for name in people],
            "next": visits.tomorrow(book, key, shift)}
    if "stamp" in info:
        opened = ledger.host(book, key, int(info["stamp"] // 24) + 1)
        scene = ledger.KNOWN[opened].scene
        speakers, lines = dialogue(people)
        data.update(venue=scene, impression=IMPRESSIONS[scene], speakers=speakers, lines=lines)
    else:
        ready = (here == shift["scene"] and shift["active"] and set(people) <= present
                 and together(character, people, here))
        data.update(ready=ready, wait=preview(character, shift))
    return data


def stamp(character, book, key, here, now):
    rec = book[key]
    info = rec.get("stall")
    if not info or "stamp" in info:
        raise ValueError("找不到还没盖印的小集。")
    venue = ledger.host(book, key, int(now // 24) + 1)
    people = [guest(book, k) for k in (key, info["partner"])]
    if not venue or ledger.KNOWN[venue].scene != here or not together(character, people, here):
        raise ValueError("两位都在摊前时，才能一起盖印。")
    speakers, lines = dialogue(people)
    one, two = [GOODS[name].token for name in people]
    intro = f"{here}的小集开了。「{one}」挨着「{two}」。{IMPRESSIONS[here]}"
    names = "和".join(people)
    text = intro + "\n" + "\n".join(f"{name}「{line}」" for name, line in zip(speakers, lines, strict=True))
    identity = f"wayside:{key}:stamp"
    for name in people:
        apply_relationship_delta(character, name, 1, "风物志 · 两地小集")
        record_offline_memory(
            character, npc_name=name, source_event_id="offline:" + identity,
            summary=f"{names}在{here}合摊，旅人收下第一枚合印。{text}",
            subsystem="waymarks", tags=["风物志", "两地小集", here, one, two],
        )
    record_experience(character, identity, "两地小集", people, here, text)
    return {**rec, "stall": {**info, "stamp": now}}, text


def dialogue(people):
    for pair in (tuple(people), tuple(reversed(people))):
        if pair in DUETS:
            return list(pair), list(DUETS[pair])
    return list(people), [GOODS[n].line for n in people]
