"""Two explicitly selected journeys. Return common, already-earned travel scenes only.

Card text comes from the game's published writing. Save-specific strings (including
arbitrary dialogue, custom NPCs, names, labels and branch metadata) never enter it.
"""

from collections import defaultdict

from backend.services.turn_service import get_current_day
from backend.services.waymarks import folding, ledger, market, marks, relay, signposts, tables
from backend.services.waymarks.sketches import SKETCHES
from backend.services.waymarks.wares import GOODS


def _panel(ref, title, cause, text):
    return {"id": ref, "title": title, "cause": cause, "text": text}


def _sketch(ref, rec):
    sign = relay.arrow(ref, rec)
    guest = sign["guest"]
    written = SKETCHES[guest]
    line = written.inbound if rec["relay"]["pick"] else written.outbound
    return _panel(ref, f"{sign['start']} → {sign['end']}", guest + "的顺风签 · 普通路省一刻钟", line)


def _roads(pages, book, teams, ref, prefix):
    rec = book[ref]
    road = ledger.route(ledger.KNOWN[ref], rec["pick"])
    pages[prefix + "指路"] = _panel(ref, road.title, road.guest + "想去" + road.destination, road.request)
    if "link" in rec:
        mode = folding.MODES[rec["link"]["mode"]]
        pages[prefix + "铺路"] = _panel(ref, mode["label"], road.title + " · " + road.guest, mode["benefit"])
    if "visit" in rec:
        pages[prefix + "重逢"] = _panel(ref, GOODS[road.guest].token, road.guest + " · " + road.title, road.reunion)
    if "opened" in rec.get("table", {}):
        cup = tables.page(ref, rec)
        pages[prefix + "茶席"] = _panel(ref, cup["name"], road.guest + " · " + cup["scene"], cup["outcome"])
    if "arrived" in rec.get("relay", {}):
        pages["顺风签"] = _sketch(ref, rec)
    if ref in teams:
        leader = teams[ref]
        stall = book[leader]["stall"]
        if "stamp" in stall:
            other = stall["partner"] if leader == ref else leader
            partner = market.guest(book, other)
            speakers, lines = market.dialogue([market.guest(book, key) for key in (leader, stall["partner"])])
            pages[prefix + "合摊"] = _panel(ref, GOODS[partner].token, road.guest + "与" + partner,
                                        lines[speakers.index(road.guest)])


def _sheets(save):
    book = ledger.read(save)
    teams = ledger.teams(book)
    records = defaultdict(list)
    for ref in sorted(book, key=lambda k: (book[k]["at"], k)):
        records[ledger.KNOWN[ref].scene].append(ref)
    result = {}
    for scene, mark in marks.places(save, book).items():
        leaves = {"风物": _panel(mark.id, mark.view.title, mark.source, mark.view.detail)}
        # Align dedications by when the player made them, even if today's edition is different.
        for index, ref in enumerate(records[scene]):
            _roads(leaves, book, teams, ref, f"第{index + 1}路 · " if index else "")
        if mark.pair:
            post = signposts.text(book, mark.key, mark.pair)
            leaves["双面路牌"] = _panel(mark.id, "往返都省力", "与".join(post["guests"]), post["story"])
        result[scene] = leaves
    return result


def compare(ours, theirs):
    left, right = _sheets(ours), _sheets(theirs)
    scenes = []
    for scene in left:
        if scene not in right:
            continue
        leaves = []
        for kind, a in left[scene].items():
            b = right[scene].get(kind)
            if b is None:
                continue
            # A stamp can differ even when both travellers made the same choice.
            changed = any(a[k] != b[k] for k in ("title", "cause", "text"))
            leaves.append({"kind": kind, "changed": changed, "ours": a, "theirs": b})
        scenes.append({"scene": scene, "leaves": leaves})
    return {"revision": ours.get("state_revision", 0), "epoch": str(ours.get("timeline_epoch") or ""),
            "other_day": get_current_day(theirs), "scenes": scenes}
