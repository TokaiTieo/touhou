"""A player can dedicate a route and then find the person who can make it real."""

from datetime import datetime
from uuid import uuid4

from backend.services.incident_waymark_bridge import try_surface_waymark_incident_lead
from backend.services.life_simulation_service import record_experience
from backend.services.offline_memory_keepsakes import record_offline_memory
from backend.services.press.presentation import boundary
from backend.services.relationship_service import apply_relationship_delta
from backend.services.turn_service import absolute_hour
from backend.services.waymarks import folding, ledger, market, marks, relay, signposts, tea, visits, waiting
from backend.services.waymarks.wares import GOODS
from backend.services.npc_schedule_service import WAYMARK_VISIT, scheduled_location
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


def settle(character, *, revision, epoch, key, command, pick=None, folds=None, until=None,
           partner=None, tasks=None):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleMark("途中有了新变化，已为你重查风物志。")
    reason = blocked(character)
    if reason:
        raise ValueError(reason)
    here = (character.get("status") or {}).get("current_scene") or "博丽神社"
    now = absolute_hour(character)
    book = ledger.read(character)
    landscape = marks.places(character, book)
    mark = ledger.index(character, book, landscape).get(key)
    if not mark:
        raise ValueError("还没有见过这处风物。")
    old = book.get(key)
    note = ""
    if command != "join" and folds is not None:
        raise ValueError("还用不上折页图。")
    if command not in ("wait", "sleep", "inn") and until is not None:
        raise ValueError("只有确认等候时才需要填时间。")
    if command != "pair" and partner is not None:
        raise ValueError("只有合摊时才能指定搭档。")
    if command == "tea" and pick is None:
        detail, note = tea.drink(character, tasks, book, landscape, here, key)
        updated = None
    elif command == "relay":
        road = ledger.reverse_drafts(book).get(key)
        if (not road or "relay" in old or type(pick) is not int or pick not in (0, 1)
                or now < old["visit"]):
            raise ValueError("这张草图暂时不能系顺风签。")
        _meet(character, here, road)
        updated, detail = relay.agree(key, old, road.guest, here, pick, now)
        note = _remember(character, mark, road, here, command, detail, 1) + " · 顺风签已系好，跟着箭头走一次普通路吧。"
    elif command == "share":
        updated, detail, cup = tea.invite(character, book, here, key, pick)
        road = ledger.route(mark, old["pick"])
        memory = _remember(character, mark, road, here, command, detail, 1)
        note = memory + " · " + tea.pour(character, tasks, here, cup)
    elif command == "inn" and pick is None:
        detail = waiting.stay(character, tasks, landscape, book, here, key, until)
        updated = None
    elif command in ("wait", "sleep") and pick is None and old:
        if ledger.stage(old) == "open":
            plan = visits.plan(character, book, key)
        elif "stall" in old and "stamp" not in old["stall"]:
            plan = visits.plan(character, book, key, key)
        else:
            plan = tea.shift(character, book, key, ledger.teams(book).get(key))
        if not plan:
            raise ValueError("这里没有待赴的约。")
        detail = waiting.wait(character, tasks, plan, until, sleep=command == "sleep")
        updated = old
    elif command == "pair" and pick is None:
        updated = market.pair(book, key, partner, here, now)
        names = [market.guest(book, x) for x in (key, partner)]
        for name in names:
            if boundary(character, name):
                raise ValueError(name + "想独处一会儿，留到下次再约吧。")
        other = ledger.KNOWN[partner].scene
        detail = (f"你把两块招牌挂到一起。明天，{names[0]}和{names[1]}约好在{here}合摊。"
                  f"后天换到{other}，往后两地轮流开集，跟着当地路口的时辰走。")
    elif command == "stamp" and pick is None and old:
        updated, detail = market.stamp(character, book, key, here, now)
        note = "收下合印。以后两人都出摊时，抵达小集可搭车，不加旅途疲劳。"
    elif command == "choose":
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
    elif command == "visit" and pick is None and ledger.stage(old) == "open":
        road = ledger.route(mark, old["pick"])
        if here != mark.scene or not visits.on_shift(old, now):
            raise ValueError("等下一个值守时段，回到" + mark.scene + "再见。")
        _meet(character, here, road)
        if scheduled_location(road.guest, now % 24, "", character)[1] != WAYMARK_VISIT:
            raise ValueError("她还有别的约定。等她下次在路口值守时再来吧。")
        updated = {**old, "visit": now}
        detail = f"走过「{road.title}」以后，你又在{here}见到了{road.guest}。{road.guest}说：「{road.reunion}」"
        detail += f"\n她把「{GOODS[road.guest].token}」画在路牌上，愿意和异地的朋友一起摆摊。"
        note = _remember(character, mark, road, here, command, detail, 1)
        current = landscape.get(here)
        if current and not current.pair:
            pair = signposts.pairs({**book, key: updated}, now).get(mark.key)
            if pair:
                post = signposts.text({**book, key: updated}, mark.key, pair)
                detail += f"\n〔双面路牌〕{post['story']}"
                note += f"。{here}有了双面路牌，往返都能省力。"
    else:
        raise ValueError("这一页已经走到了别处，请检查当前的行程。")

    if updated is not None:
        character.setdefault("world_state", {})["waybook"] = {**book, key: updated}

    incident_lead = None
    if command == "visit":
        milestone_label = "双面路牌立碑与路口重逢" if "双面路牌" in detail else "路口重逢"
        incident_lead = try_surface_waymark_incident_lead(
            character, scene=here, command=command, milestone_label=milestone_label, ref=key,
        )
    elif command == "stamp":
        partner_ref = (updated or {}).get("stall", {}).get("partner")
        partner_scene = ledger.KNOWN[partner_ref].scene if partner_ref in ledger.KNOWN else ""
        incident_lead = try_surface_waymark_incident_lead(
            character, scene=here, command=command, milestone_label="两地小集收印",
            ref=key, extra_scenes=(partner_scene,) if partner_scene else (),
        )
    elif command == "share":
        road_for_share = ledger.route(mark, old["pick"])
        incident_lead = try_surface_waymark_incident_lead(
            character, scene=here, command=command, milestone_label="路口分茶",
            ref=key, extra_scenes=(road_for_share.destination,),
        )
    elif command == "join":
        road_for_join = ledger.route(mark, old["pick"])
        incident_lead = try_surface_waymark_incident_lead(
            character, scene=mark.scene, command=command, milestone_label=f"铺通「{road_for_join.title}」",
            ref=key, extra_scenes=(road_for_join.destination, here),
        )
    elif command == "tea":
        incident_lead = try_surface_waymark_incident_lead(
            character,
            scene=here,
            command=command,
            milestone_label="茶席歇脚" if "茶席上" in detail else "沿途饮茶",
            ref=key,
        )

    if incident_lead:
        detail += f"\n〔异变风声〕{incident_lead['notice']}"
        lead_summary = f"发现异变线索「{incident_lead['clue_title']}」"
        note = f"{note} · {lead_summary}" if note else lead_summary

    entry = {
        "message_id": uuid4().hex, "role": "system", "speaker": "系统", "scene": here,
        "content": f"〔风物 · {here if command in ('tea', 'inn', 'sleep') else mark.scene}〕{detail}" + ("\n" + note if note else ""),
        "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    result = {"revision": revision + 1, "entry": entry, "note": note, "command": command, "key": key}
    if incident_lead:
        result["incident_lead"] = incident_lead
    return result
