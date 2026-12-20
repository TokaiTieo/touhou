"""A save-specific songbook. Replies stay hidden until a confirmed meeting."""

from backend.services.soundwalk import game
from backend.services.soundwalk.score import FIELDS, FINALES, PROLOGUE, RULES, TITLE, VOICES
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.world_economy_service import _scene_present_npc_names


def read_state(character):
    state = (character.get("life_state") or {}).get("soundwalk", game.initial())
    game.validate(state)
    return state


def blocked(character):
    if (character.get("status") or {}).get("is_dead"):
        return "请先救护休养或回溯，再来采音。"
    if (character.get("active_duel") or {}).get("status") == "active":
        return "符卡对决中。等这一场结束，乐句还在这里。"
    return ""


def current(character):
    return (character.get("status") or {}).get("current_scene") or "博丽神社"


def _summary(state):
    key = state["pending"]["voice"] if state["pending"] else ""
    destination = VOICES[key].destination if key else state["origin"] if game.premiere(state) else ""
    return {
        "count": len(state["score"]), "total": len(state["takes"]), "destination": destination,
        "waiting": [VOICES[k].name for k in state["takes"] if k not in state["met"]],
        "returning": bool(destination and not key),
    }


def summary(character):
    try:
        return _summary(read_state(character))
    except ValueError:
        # A damaged optional book must not lock the original travel map.
        return {"count": 0, "total": 0, "destination": "", "waiting": [], "invalid": True}


def context_line(character):
    try:
        state = read_state(character)
    except ValueError:
        return ""
    if not state["score"] and not state["pending"]:
        return ""
    info = _summary(state)
    line = f"采音帖《{TITLE}》已录{info['count']}区，实地听见{info['total']}段回声"
    if info["destination"]:
        line += f"，下一处线索在{info['destination']}"
    if state["met"]:
        line += "，过去曾当面谈起回声的人有" + "、".join(VOICES[k].name for k in state["met"])
    return line + "。录音不等于见过本人，过去相遇不代表目前在场。"


def _choice(key):
    v = VOICES[key]
    return {"id": key, "title": v.title, "invitation": v.invitation, "name": v.name,
            "destination": v.destination, "brisk": key in game.BRISK}


def _field(name):
    field = FIELDS[name]
    rule = RULES[field.district]
    return {
        "name": name, "title": field.title, "line": field.line, "notes": field.notes,
        "rule": field.district, "lesson": rule.title, "instruction": rule.instruction,
        "options": [_choice(k) for k in rule.voices],
    }


def view(character):
    state = read_state(character)
    scene, info = current(character), _summary(state)
    cast = _scene_present_npc_names(character, scene) if info["waiting"] else set()
    takes = {}
    for key, source in state["takes"].items():
        v = VOICES[key]
        takes[key] = {
            **_choice(key), "source": source, "field_title": FIELDS[source].title,
            "district": FIELDS[source].district, "trace": v.trace,
            "tune": game.melody(key, source), "nearby": v.name in cast and key not in state["met"],
            "reply": v.meeting if key in state["met"] else "",
        }

    pending = state["pending"]
    progress = []
    for district, rule in RULES.items():
        heard = [k for k in rule.voices if k in takes]
        progress.append({
            "district": district, "label": rule.title.split(" · ")[0], "keys": heard,
            "sites": [site for site, field in FIELDS.items() if field.district == district],
        })
    return {
        **info, "title": TITLE, "prologue": PROLOGUE, "origin": state["origin"], "current": scene,
        "day": get_current_day(character), "hour": get_current_hour(character),
        "epoch": str(character.get("timeline_epoch") or ""), "revision": character.get("state_revision", 0),
        "blocked": blocked(character), "local": _field(scene) if scene in FIELDS else None,
        "pending": {**_choice(pending["voice"]), "source": pending["source"]} if pending else None,
        "progress": progress, "takes": takes, "score": state["score"].copy(),
        "shows": [{"id": k, "title": FINALES[k][0], "cast": keys.copy(),
                   "text": VOICES[keys[0]].refrain + FINALES[k][1]} for k, keys in state["shows"].items()],
    }
