"""Only the player's decisions and checked milestones persist. Lookups never mint progress."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks.folding import MODES
from backend.services.waymarks.forks import FORKS
from backend.services.waymarks.marks import Mark, places
from backend.services.waymarks.places import SITES

DAMAGED = "风物志有一页对不上。请保留原档，核对时序或备份。"
CLOCK_BEHIND = "存档时钟早于风物志已记录的时间。请保留原档，核对当前天数/时刻或备份。"
KNOWN = {
    f"{key}.{i}": Mark(key, i, "往日风物")
    for key, site in SITES.items() for i in range(len(site.faces))
}


def _corrupt(ref: str, field: str, reason: str) -> ValueError:
    return ValueError(f"{DAMAGED}（记录 {ref} 字段 {field} 损坏：{reason}）")


def _clock_behind(ref: str, field: str, recorded: float, now: float) -> ValueError:
    return ValueError(
        f"{DAMAGED} {CLOCK_BEHIND}（记录 {ref} 字段 {field}={recorded:g} 晚于当前时钟 {now:g}）"
    )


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


def reverse_drafts(book):
    """Only the first dedication at a site had two guaranteed choices.

    The first road must have had its reunion. A later edition can neither
    claim an extra direction nor displace the original after a reprint.
    """
    first = {}
    for ref, rec in book.items():
        key = KNOWN[ref].key
        pair = (rec["at"], ref)
        if key not in first or pair < first[key]:
            first[key] = pair
    return {ref: route(KNOWN[ref], 1 - book[ref]["pick"])
            for _, ref in first.values() if "visit" in book[ref]}


def _hour(n):
    return type(n) in (float, int) and 0 <= n < 1e12


def _meeting(item, start):
    return (isinstance(item, dict) and set(item) == {"scene", "at"} and _hour(item["at"]) and item["at"] >= start
            and isinstance(item["scene"], str) and 0 < len(item["scene"].strip()) <= 128)


def _record_error(ref, rec):
    allowed = {"pick", "at", "met", "link", "first", "visit", "stall", "table", "relay"}
    if not isinstance(rec, dict):
        return "record", "记录不是对象"
    extra = sorted(set(rec) - allowed)
    if extra:
        return extra[0], "包含未知字段"
    if type(rec.get("pick")) is not int or rec["pick"] not in (0, 1):
        return "pick", "选项索引无效"
    if not _hour(rec.get("at")):
        return "at", "记录时间无效"
    if "visit" in rec and "first" not in rec:
        return "visit", "缺少首次抵达记录 first"
    if "met" not in rec:
        if "link" in rec:
            return "link", "未见面便记录了折路"
        if "first" in rec:
            return "first", "未见面便记录了首次抵达"
        return None
    if not _meeting(rec["met"], rec["at"]):
        return "met", "会面地点或时间无效"
    if "link" not in rec:
        if "first" in rec:
            return "first", "未折路便记录了首次抵达"
        return None
    link = rec["link"]
    if (not isinstance(link, dict) or set(link) != {"mode", "at"}
            or not isinstance(link["mode"], str) or link["mode"] not in MODES
            or not _hour(link["at"]) or link["at"] < rec["met"]["at"]):
        return "link", "折路方式或时间无效"
    if "first" not in rec:
        return None
    mark = KNOWN[ref]
    if (not _meeting(rec["first"], link["at"])
            or rec["first"]["scene"] not in (mark.scene, route(mark, rec["pick"]).destination)):
        return "first", "首次抵达地点或时间无效"
    if "visit" not in rec:
        return None
    visit = rec["visit"]
    hours = MODES[link["mode"]]
    if not (_hour(visit) and visit // 24 > rec["first"]["at"] // 24
            and hours["start"] <= visit % 24 < hours["end"]):
        return "visit", "重逢时段或日期无效"
    return None


def valid_record(ref, rec):
    return _record_error(ref, rec) is None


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
            raise _corrupt(ref, "stall", "合摊结构或字段无效")
        partner = info.get("partner")
        if (not isinstance(partner, str) or partner not in book or KNOWN[ref].scene == KNOWN[partner].scene
                or ref in leaders or partner in leaders):
            raise _corrupt(ref, "stall.partner", "搭档引用无效或重复配对")
        if not _hour(info.get("at")) or any("visit" not in book[k] or book[k]["visit"] > info["at"] for k in (ref, partner)):
            raise _corrupt(ref, "stall.at", "合摊时间早于双方重逢时间或格式无效")
        if "stamp" in info:
            stamp = info["stamp"]
            if not _hour(stamp):
                raise _corrupt(ref, "stall.stamp", "盖印时间无效")
            key = host(book, ref, int(stamp // 24) + 1)
            if not key:
                raise _corrupt(ref, "stall.stamp", "盖印日期早于首个开集日")
            hours = MODES[book[key]["link"]["mode"]]
            if not hours["start"] <= stamp % 24 < hours["end"]:
                raise _corrupt(ref, "stall.stamp", "盖印时刻不在摊位值守时段内")
        leaders[ref] = leaders[partner] = ref
    return leaders


def _tables(book, leaders, now):
    # One shared pot per game day. A later pairing never rewrites the place of a prior cup.
    days = set()
    for ref, rec in book.items():
        if "table" not in rec:
            continue
        info = rec["table"]
        if ("visit" not in rec or not isinstance(info, dict) or not set(info) <= {"at", "scene", "side", "opened"}
                or type(info.get("side")) is not int or info["side"] not in (0, 1)):
            raise _corrupt(ref, "table", "茶席结构或方位无效")
        if not _hour(info.get("at")):
            raise _corrupt(ref, "table.at", "分茶时间无效")
        if info["at"] > now:
            raise _clock_behind(ref, "table.at", info["at"], now)
        if info["at"] < rec["visit"]:
            raise _corrupt(ref, "table.at", "分茶时间早于重逢时间")
        at = info["at"]
        day = int(at // 24) + 1
        if day in days:
            raise _corrupt(ref, "table.at", "同一游戏日存在多笔分茶记录")
        days.add(day)
        leader = leaders.get(ref)
        venue = ref
        if leader:
            stall = book[leader]["stall"]
            if stall["at"] <= at:
                venue = host(book, leader, day)
                if not venue or "stamp" not in stall or stall["stamp"] > at:
                    raise _corrupt(ref, "table.at", "合摊后尚未盖印或不在开集日")
        shift = MODES[book[venue]["link"]["mode"]]
        if info.get("scene") != KNOWN[venue].scene or not shift["start"] <= at % 24 < shift["end"]:
            raise _corrupt(ref, "table.scene", "分茶地点或时刻与值守不符")
        if "opened" in info:
            earliest = round(at + 0.5 + MODES[rec["link"]["mode"]]["minutes"] / 60, 4)
            if not _hour(info["opened"]):
                raise _corrupt(ref, "table.opened", "茶席开张时间无效")
            if info["opened"] > now:
                raise _clock_behind(ref, "table.opened", info["opened"], now)
            if info["opened"] < earliest:
                raise _corrupt(ref, "table.opened", "茶席开张时间早于最早送达时间")


def _relays(book, now):
    arrows = {ref: rec["relay"] for ref, rec in book.items() if "relay" in rec}
    if not arrows:
        return
    authors = reverse_drafts(book)
    for ref, info in arrows.items():
        if (ref not in authors or not isinstance(info, dict)
                or not set(info) <= {"pick", "at", "scene", "arrived"}
                or type(info.get("pick")) is not int or info["pick"] not in (0, 1)):
            raise _corrupt(ref, "relay", "顺风签结构或方向无效")
        if not _meeting({"scene": info.get("scene"), "at": info.get("at")}, book[ref]["visit"]):
            raise _corrupt(ref, "relay.at", "顺风签地点或立签时间无效")
        if info["at"] > now:
            raise _clock_behind(ref, "relay.at", info["at"], now)
        if "arrived" in info:
            if not _hour(info["arrived"]):
                raise _corrupt(ref, "relay.arrived", "顺风签抵达时间无效")
            if info["arrived"] > now:
                raise _clock_behind(ref, "relay.arrived", info["arrived"], now)
            if info["arrived"] <= info["at"]:
                raise _corrupt(ref, "relay.arrived", "顺风签抵达时间不晚于立签时间")


def read(character):
    world = character.get("world_state", {})
    if not isinstance(world, dict):
        raise _corrupt("world_state", "world_state", "不是有效对象")
    book = world.get("waybook", {})
    if not isinstance(book, dict) or len(book) > len(KNOWN):
        raise _corrupt("waybook", "waybook", "记录表类型无效或超出上限")
    seen = set()
    for ref, rec in book.items():
        if ref not in KNOWN:
            raise _corrupt(str(ref), "ref", "未知风物编号")
        err = _record_error(ref, rec)
        if err is not None:
            raise _corrupt(ref, err[0], err[1])
        guest = route(KNOWN[ref], rec["pick"]).guest
        if guest in seen:
            raise _corrupt(ref, "pick", f"托路人 {guest} 重复出现")
        seen.add(guest)
    now = absolute_hour(character)
    _tables(book, teams(book), now)
    _relays(book, now)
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
