"""Stable postcard layouts. Store only a validated completion, never an image or move log."""

from backend.services.outings.postcards import CARDS

# Cell labels 1..9 read left to right. Layouts stay stable across process restarts.
LAYOUTS = {
    "coin": ("163458297", "478159263"),
    "rain": ("743692815", "194263587"),
    "petals": ("489561327", "897231654"),
    "shadow": ("382469571", "423658179"),
    "ripple": ("863254791", "623958147"),
    "minute": ("243986715", "732186594"),
    "quiet": ("723698451", "925841673"),
    "ladle": ("978153426", "824751369"),
    "nap": ("189653724", "162854379"),
    "snow": ("325879146", "145837296"),
    "wind": ("437586291", "652793184"),
    "desk": ("458769312", "528476931"),
}
HOME = list(range(1, 10))
MAX_MOVES = 64


def deal(key, answer):
    return [int(c) for c in LAYOUTS[key][answer]]


def shortest(tiles):
    """One arbitrary exchange removes at most one link from a nontrivial cycle."""
    order = tiles.copy()
    moves = 0
    for i, wanted in enumerate(HOME):
        if order[i] != wanted:
            j = order.index(wanted)
            order[i], order[j] = order[j], order[i]
            moves += 1
    return moves


def valid_record(key, page):
    if "postcard" not in page:
        return True
    record = page["postcard"]
    if (not page.get("met") or not isinstance(record, dict)
            or type(record.get("at")) not in (int, float) or not page["met"]["at"] <= record["at"] < 1e12
            or type(record.get("moves")) is not int or record.get("scene") != CARDS[key][page["answer"]].scene):
        return False
    minimum = shortest(deal(key, page["answer"]))
    return minimum <= record["moves"] <= MAX_MOVES and (record["moves"] - minimum) % 2 == 0


def restore(page, key, here, now, swaps):
    if not page or not page["met"] or "postcard" in page or now < page["met"]["at"]:
        raise ValueError("请先听完后话，已经拼好的寄景会一直留在手帖里。")
    card = CARDS[key][page["answer"]]
    if here != card.scene:
        raise ValueError("眼前的风景还对不上这张寄景。")
    if not isinstance(swaps, list) or not swaps or len(swaps) % 2 or len(swaps) > MAX_MOVES * 2:
        raise ValueError("调换记录不完整，请重新核对。")
    tiles = deal(key, page["answer"])
    for a, b in zip(swaps[::2], swaps[1::2], strict=True):
        if type(a) is not int or type(b) is not int or a == b or not (0 <= a < 9 and 0 <= b < 9):
            raise ValueError("请选择两块不同的拼片。")
        if tiles == HOME:
            raise ValueError("拼好后不能再调换。")
        tiles[a], tiles[b] = tiles[b], tiles[a]
    if tiles != HOME:
        raise ValueError("还有拼片没归位。可以翻看角标，或请人帮忙。")
    page["postcard"] = {"at": now, "moves": len(swaps) // 2, "scene": here}
    return f"在{here}拼好寄景「{card.title}」。{card.ending}\n这里多了一处歇脚地。往后来时，赶路少费一分力气。"


def reveal(page, key, here):
    if not page.get("met"):
        return None
    answer = page["answer"]
    card = CARDS[key][answer]
    done = page.get("postcard")
    result = {"scene": card.scene, "clue": card.clue, "nudge": card.nudge, "here": card.scene == here}
    if done:
        result.update(title=card.title, ending=card.ending, at=done["at"], moves=done["moves"])
    elif result["here"]:
        layout = deal(key, answer)
        result.update(tiles=layout, shortest=shortest(layout), limit=MAX_MOVES)
    return result
