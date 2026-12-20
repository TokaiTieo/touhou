"""Small HUD projections and spoiler-free pages for the companion journal."""

from backend.services.npc_identity_service import npc_registry
from backend.services.outings import puzzle, rules
from backend.services.outings.stories import COMPANIONS, WALKS
from backend.services.turn_service import absolute_hour, get_current_day, get_current_hour
from backend.services.world_economy_service import _scene_present_npc_names, preview_travel
from backend.utils.numbers import safe_float

MEDIA = {"pencil": "铅笔速写", "lamp": "借灯描影", "music": "听曲落笔"}
NAMES = frozenset(c.name for c in COMPANIONS.values())


def scene(character):
    return (character.get("status") or {}).get("current_scene") or "博丽神社"


def blocked(character):
    if (character.get("status") or {}).get("is_dead"):
        return "先救护休养或回溯，再来翻开手帖。"
    if (character.get("active_duel") or {}).get("status") == "active":
        return "请先结束符卡对决，同游手帖会替你留着这一页。"
    return ""


def availability(character, name, now, ids):
    boundaries = character.get("relationship_boundaries") or {}
    if safe_float((boundaries.get(name) or {}).get("cooldown_until_hour"), -1) >= now:
        return "她想独处一会儿，改日再约吧。"

    def overlaps(event):
        # The same early arrival and two-hour grace period as scheduled_location.
        when = safe_float(event.get("hour"), -10)
        return when + 2 >= now and when - 1 <= now + rules.HOURS

    for date in (character.get("life_state") or {}).get("appointments", []):
        if (date.get("npc_name") == name and date.get("status") in ("scheduled", "completed")
                and overlaps(date)):
            return "她在这段时间已有约定，等她回来自由活动再约吧。"
    identity = ids.get(name)
    for event in (character.get("agent_state") or {}).get("events", []):
        if (identity and event.get("kind") == "invite" and event.get("status") in ("accepted", "completed")
                and identity in (event.get("actor_id"), event.get("target_id")) and overlaps(event)):
            return "她另有约定，等她赴完约再来吧。"
    return ""


def inks(character):
    from backend.services.lantern.presentation import summary as lamp
    from backend.services.soundwalk.presentation import summary as song

    life = character.get("life_state") or {}
    unlocked = ["pencil"]
    if ("lantern_trail" in life and (lamp(character) or {}).get("endings")
            and life["lantern_trail"].get("keepsakes")):
        unlocked.append("lamp")
    if "soundwalk" in life and song(character)["total"]:
        unlocked.append("music")
    return unlocked


def _remaining(active, now):
    return max(0, round((active["start"] + rules.HOURS - now) * 60))


def summary(character):
    life = character.get("life_state")
    if not isinstance(life, dict) or "outings" not in life:
        return None
    try:
        state = rules.read(character)
    except ValueError:
        return None
    now = absolute_hour(character)
    active = rules.current(state, now)
    pages = state["pages"]
    result = {
        "count": len(pages),
        "waiting": [rules.guest(k, page).guest for k, page in pages.items() if not page["met"]],
    }
    collected = rules.landmarks(state)
    if collected:
        result["stops"] = [{"key": k, "scene": c.scene, "title": c.title} for k, c in collected]
    for key, entry in pages.items():
        if not entry["met"] or entry.get("postcard"):
            continue
        result["pending_cards"] = result.get("pending_cards", 0) + 1
        if puzzle.reveal(entry, key, scene(character))["here"]:
            result.setdefault("cards_here", []).append({"key": key, "guest": rules.guest(key, entry).guest})
    if active:
        key = active["key"]
        result.update(actor=rules.person(key).name, destination=WALKS[key].scene,
                      remaining=_remaining(active, now), can_draw=rules.can_draw(active, scene(character)),
                      can_finish=rules.can_finish(active, scene(character)))
    elif state["active"]:
        result["expired"] = rules.person(state["active"]["key"]).name
    return result


def context_line(character):
    """Old conversations are memories, never evidence that a person is here."""
    info = summary(character)
    if not info:
        return ""
    parts = []
    if info.get("actor"):
        parts.append(f"同游计划：与{info['actor']}去{info['destination']}，余{info['remaining']}分钟，另有约定时以现场为准")
    state = rules.read(character)
    for key, page in list(state["pages"].items())[-3:]:
        answer = rules.guest(key, page)
        line = f"曾和{rules.person(key).name}在{WALKS[key].scene}「{answer.label}」"
        if page["met"]:
            line += f"，后向{answer.guest}聊过{answer.subject}"
        if page.get("postcard"):
            card = puzzle.reveal(page, key, scene(character))
            line += f"，在{card['scene']}留下歇脚地「{card['title']}」"
        parts.append(line)
    if not parts:
        return ""
    return "；".join(parts) + "。过去的同行与谈话不表示人物此刻在场。"


def _drawing(key, stop):
    if not stop:
        return None
    return {**stop, "label": MEDIA[stop["ink"]], "line": rules.person(key).aside[rules.PRINTS.index(stop["ink"])]}


def _page(key, record, present, here):
    route, choice = WALKS[key], rules.guest(key, record)
    return {
        "key": key, "title": route.title, "actor": rules.person(key).name,
        "scene": route.scene, "origin": record["origin"], "end": record["end"],
        "label": choice.label, "moment": choice.moment, "drawing": _drawing(key, record["detour"]),
        "guest": choice.guest, "subject": choice.subject, "nearby": choice.guest in present,
        "met": record["met"], "reply": choice.reply if record["met"] else "",
        "card": puzzle.reveal(record, key, here),
    }


def _outing(character, active, present, now):
    if not active:
        return None
    key = active["key"]
    actor, route = rules.person(key), WALKS[key]
    together = actor.name in present
    here = scene(character)
    ready = together and rules.can_finish(active, here)
    return {
        "key": key, "title": route.title, "actor": actor.name,
        "origin": active["origin"], "scene": route.scene, "proposal": route.proposal,
        "remaining": _remaining(active, now), "together": together,
        "cost": preview_travel(character, route.scene),
        "drawing": _drawing(key, active["detour"]),
        "inks": [{"id": ink, "label": MEDIA[ink]} for ink in inks(character)]
        if together and rules.can_draw(active, here) else [],
        "arrival": route.arrival if ready else "",
        "options": [{"label": opt.label, "guest": opt.guest} for opt in route.options] if ready else [],
    }


def view(character):
    state = rules.read(character)
    now, here = absolute_hour(character), scene(character)
    active = rules.current(state, now)
    present = _scene_present_npc_names(character, here)
    ids = npc_registry()[1]
    people = []
    for identity, actor in COMPANIONS.items():
        nearby = actor.name in present
        routes = [{
            "key": key, "title": walk.title, "scene": walk.scene,
            "proposal": walk.proposal if nearby else "",
            "done": key in state["pages"],
            "minutes": preview_travel(character, walk.scene)["minutes"] if nearby else 0,
        } for key, walk in WALKS.items() if walk.person == identity]
        people.append({
            "name": actor.name, "question": actor.question if nearby else "", "routes": routes,
            "nearby": nearby, "busy": availability(character, actor.name, now, ids) if nearby else "",
        })
    expired = state["active"] if not active else None
    return {
        "day": get_current_day(character), "hour": get_current_hour(character),
        "epoch": str(character.get("timeline_epoch") or ""), "revision": character.get("state_revision", 0),
        "current": here, "blocked": blocked(character), "hours": rules.HOURS,
        "people": people, "total": len(WALKS), "summary": summary(character),
        "active": _outing(character, active, present, now),
        "expired": rules.person(expired["key"]).name if expired else "",
        "pages": [_page(k, page, present, here) for k, page in reversed(state["pages"].items())],
    }
