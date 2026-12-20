"""A walk belongs to one save. Only an in-person choice can finish a page."""

import math
from copy import deepcopy

from backend.services.outings import puzzle
from backend.services.outings.postcards import CARDS
from backend.services.outings.stories import COMPANIONS, WALKS

HOURS = 6
PRINTS = ("pencil", "lamp", "music")
ERROR = "这本同游手帖有缺页，请先保留原档或检查时序。"


def initial():
    return {"version": 1, "active": None, "pages": {}}


def _number(value):
    return type(value) in (int, float) and 0 <= value < 1e12 and math.isfinite(value)


def _name(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 256


def _valid(key, page, finished):
    if not isinstance(key, str) or key not in WALKS or not isinstance(page, dict):
        return False
    if not _number(page.get("start")) or not _name(page.get("origin")) or "detour" not in page:
        return False
    stop = page["detour"]
    if stop is not None and (
        not isinstance(stop, dict) or not _name(stop.get("scene"))
        or stop.get("ink") not in PRINTS or not _number(stop.get("at"))
        or stop["scene"] in (page["origin"], WALKS[key].scene)
        or not page["start"] <= stop["at"] <= page["start"] + HOURS
    ):
        return False
    if not finished:
        return "answer" not in page and "met" not in page and "postcard" not in page
    earliest = stop["at"] if stop else page["start"]
    if (not _number(page.get("end")) or not earliest <= page["end"] <= page["start"] + HOURS
            or type(page.get("answer")) is not int or page["answer"] not in (0, 1)
            or (page["origin"] == WALKS[key].scene and not stop) or "met" not in page):
        return False
    met = page["met"]
    if met is not None and (not isinstance(met, dict) or not _name(met.get("scene"))
                            or not _number(met.get("at")) or met["at"] < page["end"]):
        return False
    return puzzle.valid_record(key, page)


def validate(state):
    if (not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1
            or not isinstance(state.get("pages"), dict) or "active" not in state
            or len(state["pages"]) > len(WALKS)
            or not all(_valid(k, p, True) for k, p in state["pages"].items())):
        raise ValueError(ERROR)
    active = state["active"]
    if active is not None and (not isinstance(active, dict) or not _valid(active.get("key"), active, False)
                               or active["key"] in state["pages"]):
        raise ValueError(ERROR)


def read(character):
    life = character.get("life_state")
    if not isinstance(life, dict) or "outings" not in life:
        return initial()
    state = life["outings"]
    validate(state)
    return state


def landmarks(state):
    return [(key, CARDS[key][page["answer"]]) for key, page in state["pages"].items() if "postcard" in page]


def rest_stop(character, target):
    """At most one rest bonus per destination, including overlapping outcomes."""
    life = character.get("life_state")
    if not isinstance(life, dict) or "outings" not in life:
        return ""
    try:
        found = landmarks(read(character))
    except ValueError:
        return ""
    return next((card.title for _, card in reversed(found) if card.scene == target), "")


def person(key):
    return COMPANIONS[WALKS[key].person]


def current(state, now):
    active = state["active"]
    if active and active["start"] <= now <= active["start"] + HOURS:
        return active
    return None


def follows(character, name, now):
    """Only check the relevant NPC. A malformed optional book never moves anybody."""
    life = character.get("life_state")
    state = life.get("outings") if isinstance(life, dict) else None
    active = state.get("active") if isinstance(state, dict) else None
    key = active.get("key") if isinstance(active, dict) else None
    if not isinstance(key, str) or key not in WALKS or person(key).name != name:
        return False
    try:
        validate(state)
    except ValueError:
        return False
    return current(state, now) is not None


def guest(key, page):
    return WALKS[key].options[page["answer"]]


def can_draw(active, here):
    return not active["detour"] and here not in (active["origin"], WALKS[active["key"]].scene)


def can_finish(active, here):
    return here == WALKS[active["key"]].scene and (here != active["origin"] or bool(active["detour"]))


def advance(saved, *, now, here, present, key, command, answer=None, ink="", inks=("pencil",), unavailable="", swaps=None):
    validate(saved)
    if not _number(now) or not _name(here) or key not in WALKS:
        raise ValueError("请重新翻开同游手帖。")
    if ((command != "answer" and answer is not None) or (command != "draw" and ink)
            or (command != "restore" and swaps)):
        raise ValueError("这一步没有这样的选项。")
    state = deepcopy(saved)
    done = state["pages"].get(key)
    active = current(state, now)
    route, actor = WALKS[key], person(key)
    partner = ""
    if command == "invite":
        if active or done:
            raise ValueError("已有同行人，或者这一页已经写完。")
        if actor.name not in present or unavailable:
            raise ValueError(unavailable or "要当面邀请才行。")
        state["active"] = {"key": key, "start": now, "origin": here, "detour": None}
        text = f"与{actor.name}约好去{route.scene}。{actor.name}说，「{route.proposal}」"
    elif command == "restore":
        text = puzzle.restore(done, key, here, now, swaps)
    elif command == "meet":
        if not done or done["met"] or now < done["end"]:
            raise ValueError("这段后话尚未发生，或已经记下了。")
        choice = guest(key, done)
        if choice.guest not in present:
            raise ValueError(f"在这里没有遇见{choice.guest}。")
        done["met"] = {"at": now, "scene": here}
        partner = choice.guest
        text = f"向{partner}说起{choice.subject}。{partner}答道，「{choice.reply}」"
    elif not active or active["key"] != key:
        raise ValueError("这趟同游已经结束。下次见面还可以重新相邀。")
    elif command == "leave":
        text = f"暂时收起去{route.scene}的计划，下次再与{actor.name}同行。"
        state["active"] = None
    elif actor.name not in present:
        raise ValueError(f"{actor.name}此刻另有安排，请在重逢后再写下这一页。")
    elif command == "draw" and ink in PRINTS and ink in inks and can_draw(active, here):
        active["detour"] = {"scene": here, "at": now, "ink": ink}
        text = f"绕道{here}，{actor.name}给这幅速写添了一句，「{actor.aside[PRINTS.index(ink)]}」"
    elif command == "answer" and type(answer) is int and answer in (0, 1) and can_finish(active, here):
        choice = route.options[answer]
        active.pop("key")
        state["pages"][key] = {**active, "answer": answer, "end": now, "met": None}
        state["active"] = None
        partner = actor.name
        text = f"和{partner}在{here}，你选择了「{choice.label}」。{choice.moment}\n下次遇见{choice.guest}，可以聊聊{choice.subject}。"
    else:
        raise ValueError("此刻还不能这样做，请查看同游手帖。")
    validate(state)
    return state, {"partner": partner, "detail": text}
