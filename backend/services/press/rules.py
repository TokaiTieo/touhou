"""Save-local case progression. Only the server can certify a proof and print it."""

from copy import deepcopy

from backend.services.press import sky
from backend.services.press.editions import ISSUES, LETTER

DAMAGED = "这叠校样缺页了，请保留原存档并检查备份。"
NUMBERS = {key: i for i, key in enumerate(ISSUES)}
PAPER = (
    "印刷机停下了。街头还有人等着下一张号外，可这次轮到他们把各自的明天写给你看。"
    "第一份稿子只写了六个字：「请你明天再来。」"
)
PRIVATE = (
    "十二枚铅字在掌心暖起来。门缝外传来十二下轻轻的敲门声。"
    "你把报纸折成信封，给每个一直等着自己开口的人，留了一张空白的信纸。"
)
SHARED = (
    "街上有人读报，屋里有人拆信。门在两拨人中间开着。"
    "印刷机吐出一张空白的纸，这次，上面连『明天』两个字都还没印。"
)


def initial():
    return {"version": 1, "active": None, "archive": []}


def _choice(value):
    return type(value) is int and value in (0, 1)


def _valid(page, printed):
    if (not isinstance(page, dict) or not isinstance(page.get("key"), str) or page["key"] not in ISSUES
            or not _choice(page.get("route")) or type(page.get("cycle")) is not int or page["cycle"] < 1
            or not isinstance(page.get("interview"), str) or len(page["interview"]) > 256
            or page["interview"] != page["interview"].strip()):
        return False
    if printed:
        return bool(page["interview"]) and _choice(page.get("decision")) and sky.valid_photos(page)
    return (
        "photos" not in page and "decision" not in page
        and type(page.get("inspected")) is bool and type(page.get("proved")) is bool
        and (not page["proved"] or (page["inspected"] and bool(page["interview"])))
    )


def _plate(page):
    return page["key"], page["route"], page["decision"]


def validate(state):
    if (not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1
            or not isinstance(state.get("archive"), list) or len(state["archive"]) > len(ISSUES) * 4
            or "active" not in state or (state["active"] is not None and not _valid(state["active"], False))):
        raise ValueError(DAMAGED)
    archive = state["archive"]
    if (not all(_valid(p, True) for p in archive) or len({_plate(p) for p in archive}) != len(archive)
            or len({(p["cycle"], p["key"]) for p in archive}) != len(archive)):
        raise ValueError(DAMAGED)


def read(character):
    life = character.get("life_state")
    if not isinstance(life, dict) or "press" not in life:
        return initial()
    validate(life["press"])
    return life["press"]


def active(state, key, cycle):
    page = state["active"]
    if page and page["key"] == key and page["cycle"] == cycle:
        return page
    return None


def stage(page):
    if not page:
        return "choose"
    if page["proved"]:
        return "decide"
    return "prove" if page["interview"] and page["inspected"] else "gather"


def colophon(archive):
    # One movable type per chapter. A new cycle can give it a different reading.
    latest = {p["key"]: p["decision"] for p in archive}
    line = "".join(LETTER[i] if key in latest else "□" for key, i in NUMBERS.items())
    closing = ""
    if len(latest) == len(ISSUES):
        private = sum(latest.values())
        closing = SHARED if private * 2 == len(latest) else PRIVATE if private * 2 > len(latest) else PAPER
    return {"count": len(latest), "line": line, "closing": closing}


def advance(old, *, key, cycle, command, here, present, pick=None, order=None):
    validate(old)
    if key not in ISSUES or type(cycle) is not int or cycle < 1:
        raise ValueError("这期报纸还没有校样。")
    if any(p["cycle"] == cycle and p["key"] == key for p in old["archive"]):
        raise ValueError("这期勘误已发出。")
    if (command in ("follow", "issue") and not _choice(pick)) or (command not in ("follow", "issue") and pick is not None):
        raise ValueError("请在本期的两个选项里选一个。")
    if command != "prove" and order is not None:
        raise ValueError("只有校样可以调整字条。")

    issue = ISSUES[key]
    state = deepcopy(old)
    page = active(state, key, cycle)
    step = stage(page)
    if command == "follow":
        if page and (page["interview"] or page["inspected"] or page["route"] == pick):
            raise ValueError("已经选好了采访路线。取得第一份材料之后，另一条留到下个周目。")
        page = state["active"] = {
            "key": key, "cycle": cycle, "route": pick, "interview": "", "inspected": False, "proved": False,
        }
        lead = issue.leads[pick]
        detail = f"接下「{lead.title}」，到{lead.place}看实物，再向{lead.witness}求证。两件事可以调换顺序。"
    elif not page:
        raise ValueError("请先接下一条采访路线。")
    else:
        lead = issue.leads[page["route"]]
        if command == "inspect":
            if here != lead.place or page["inspected"]:
                raise ValueError(f"只能在{lead.place}取一次物证。")
            page["inspected"] = True
            detail = f"{here} · {lead.trace}"
        elif command == "interview":
            if lead.witness not in present or page["interview"]:
                raise ValueError(f"请当面采访{lead.witness}，同一问题只问一次。")
            page["interview"] = here
            detail = f"在{here}遇到{lead.witness}。「{lead.quote}」"
        elif command == "prove" and step == "prove":
            if (not isinstance(order, list) or not all(type(n) is int for n in order)
                    or tuple(order) != lead.answer):
                raise ValueError("还有一处对不上。回头对一对物证和原话吧。")
            page["proved"] = True
            detail = lead.finding
        elif command == "issue" and step == "decide":
            decision = issue.decisions[pick]
            printed = {k: page[k] for k in ("key", "cycle", "route", "interview")}
            printed["decision"] = pick
            # Keep all distinct results, replacing only the same plate on NG+.
            # A reprint updates the interview, never the previously developed negatives.
            earlier = next((p for p in state["archive"] if _plate(p) == _plate(printed)), None)
            if earlier and "photos" in earlier:
                printed["photos"] = earlier["photos"]
            state["archive"] = [p for p in state["archive"] if p is not earlier] + [printed]
            state["active"] = None
            detail = f"{decision.label}。{decision.ending}"
        else:
            raise ValueError("先取到物证、听到证言，再校对和付印。")
    validate(state)
    return state, detail
