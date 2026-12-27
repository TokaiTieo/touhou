"""A player can dedicate a route and then find the person who can make it real."""

from datetime import datetime
from uuid import uuid4

from backend.services.life_simulation_service import record_experience
from backend.services.offline_memory_keepsakes import record_offline_memory
from backend.services.press.presentation import boundary
from backend.services.relationship_service import apply_relationship_delta
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import folding, ledger
from backend.services.world_economy_service import _scene_present_npc_names


class StaleMark(ValueError):
    pass


def blocked(character):
    if (character.get("status") or {}).get("is_dead"):
        return "先接受救护吧。路牌会一直在这里。"
    if (character.get("active_duel") or {}).get("status") == "active":
        return "请先结束眼前的符卡对决。"
    return ""


def _meet(character, here, road):
    if road.guest not in _scene_present_npc_names(character, here):
        raise ValueError("请先找到" + road.guest + "，当面商量这件事。")
    reason = boundary(character, road.guest)
    if reason:
        raise ValueError(reason)


def _remember(character, mark, road, here, command, conversation, gain):
    identity = f"wayside:{mark.id}:{command}"
    change = apply_relationship_delta(character, road.guest, gain, "风物志 · " + road.title)
    record_experience(character, identity, road.title, [road.guest], here, conversation)
    record_offline_memory(
        character, npc_name=road.guest, source_event_id="offline:" + identity,
        summary=f"在{here}与旅人聊到{mark.scene}的「{mark.view.title}」。{conversation}",
        subsystem="waymarks", tags=["风物志", mark.scene, road.title, road.destination],
    )
    return f"{road.guest} · 好感 {change['delta']:+g}" if change["delta"] else "留下共同经历"


def settle(character, *, revision, epoch, key, command, pick=None, folds=None):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleMark("途中有了新变化，已为你重查风物志。")
    reason = blocked(character)
    if reason:
        raise ValueError(reason)
    here = (character.get("status") or {}).get("current_scene") or "博丽神社"
    now = absolute_hour(character)
    book = ledger.read(character)
    mark = ledger.index(character, book).get(key)
    if not mark:
        raise ValueError("还没有见过这处风物。")
    old = book.get(key)
    note = ""
    if command != "join" and folds is not None:
        raise ValueError("还用不上折页图。")
    if command == "choose":
        if here != mark.scene:
            raise ValueError("请先到" + mark.scene + "看一看。")
        if type(pick) is not int or pick not in ledger.available(mark, book):
            raise ValueError("这面路牌已有去处，或没有这项提议。")
        road = ledger.route(mark, pick)
        updated = {"at": now, "pick": pick}
        detail = f"你在「{mark.view.title}」旁钉下木条，想{road.request}。带着草图去找{road.guest}吧。"
    elif command == "meet" and pick is None and ledger.stage(old) == "seek":
        if now < old["at"]:
            raise ValueError(ledger.DAMAGED)
        road = ledger.route(mark, old["pick"])
        _meet(character, here, road)
        updated = {**old, "met": {"at": now, "scene": here}}
        detail = f"你把「{road.title}」的草图递给{road.guest}。{road.guest}说：「{road.answer}」"
        note = _remember(character, mark, road, here, command, detail, 2)
    elif command == "join" and pick is None and ledger.stage(old) == "fold":
        if now < old["met"]["at"]:
            raise ValueError(ledger.DAMAGED)
        road = ledger.route(mark, old["pick"])
        mode = folding.trace(folding.diagram(key, old["pick"]), folds)
        option = folding.MODES[mode]
        updated = {**old, "link": {"mode": mode, "at": now}}
        detail = (f"「{road.title}」两端的墨迹接上了。{mark.scene}与{road.destination}之间开了条{option['label']}。"
                  f"到任意一端，打开行旅图就能走。{option['benefit']}。")
    else:
        raise ValueError("这一页已经走到了别处，请检查当前的行程。")

    character.setdefault("world_state", {})["waybook"] = {**book, key: updated}
    entry = {
        "message_id": uuid4().hex, "role": "system", "speaker": "系统", "scene": here,
        "content": f"〔风物 · {mark.scene}〕{detail}" + ("\n" + note if note else ""),
        "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "note": note, "command": command, "key": key}
