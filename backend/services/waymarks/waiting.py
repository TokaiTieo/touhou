"""A seated wait uses the same world ticks as walking, with stops for prior plans."""

from backend.services.outings import rules as outings
from backend.services.turn_service import absolute_hour, format_time_cost, get_chapter_time_remaining
from backend.services.world_economy_service import wait_step


def preview(character, shift):
    here = (character.get("status") or {}).get("current_scene") or "博丽神社"
    if shift["active"] or shift["scene"] != here:
        return None
    now = absolute_hour(character)
    opening = (shift["day"] - 1) * 24 + shift["start"]
    if not now < opening <= now + 40:
        return None
    until, stop = opening, ""
    life = character.get("life_state") or {}
    for date in life.get("appointments") or []:
        if not isinstance(date, dict) or date.get("status") not in ("scheduled", "proposed"):
            continue
        when = date.get("hour")
        if type(when) not in (int, float) or when + 2 < now:
            continue
        local = date.get("scene") == here
        limit = when if local else when - 1
        if limit <= until:
            who = date.get("npc_name") or "熟人"
            if limit <= now:
                return {"blocked": f"你和{who}的约定就在眼前。先在行旅图里确认行程吧。"}
            until = limit
            stop = f"先等到{who}的约定时间" if local else f"为去{date.get('scene')}见{who}预留一小时"
    try:
        outing = outings.current(outings.read(character), now)
        if outing and until > outing["start"] + outings.HOURS:
            return {"blocked": "等这么久会错过同行。先走完眼前这一程吧。"}
    except ValueError:
        return {"blocked": "同行记录暂时读不出来。为保留约定，先别长等。"}
    remaining = None
    if (character.get("time") or {}).get("anomaly_state") != "waiting":
        remaining = get_chapter_time_remaining(character)
    return {"until": until, "minutes": round((until - now) * 60), "day": int(until // 24) + 1,
            "hour": round(until % 24, 4), "remaining": remaining, "stop": stop}


def wait(character, tasks, shift, until):
    plan = preview(character, shift)
    if not plan or plan.get("blocked") or plan["until"] != until:
        raise ValueError("等候计划已经变了。请重新看看地点、时间和约定。")
    now = absolute_hour(character)
    time_left = round(until - now, 4)
    if not 0 < time_left <= 40:
        raise ValueError("没有可以等候的时段。")
    events = []
    # Stop at each half hour or the actual opening, whichever is sooner.
    # Nothing is saved until the journal transaction succeeds in full.
    while time_left > 0:
        tick = min(time_left, 0.5)
        escalation, met = wait_step(character, tasks, tick)
        time_left = round(time_left - tick, 4)
        if met:
            events.append("如约见到" + "、".join(met) + "。")
        if escalation:
            events.append(escalation["note"])
        if events:
            break
    elapsed = round(absolute_hour(character) - now, 4)
    note = "在路口等了" + format_time_cost(elapsed) + "。"
    if not events and plan["stop"]:
        events.append(plan["stop"] + "。")
    if time_left:
        events.append("行程暂歇。要继续等候，由你决定。")
    return note + "".join(events)
