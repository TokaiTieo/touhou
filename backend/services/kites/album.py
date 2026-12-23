"""The spool is bounded by six senders × two finishes, independent of repeat bouts."""

from backend.services.character_fields_service import adjust_player_stat
from backend.services.kites.stories import BOTH_END, FIRST_END, INVITES
from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory

TAILS = {f"{who}:{ending}": (who, ending, getattr(invite, ending))
         for who, invite in INVITES.items() for ending in ("duel", "peace")}


def read(character):
    saved = (character.get("life_state") or {}).get("kites", {})
    if not isinstance(saved, dict):
        raise ValueError("纸鸢会记录异常，请先核对存档。")
    for key, data in saved.items():
        if (key not in TAILS or not isinstance(data, dict) or not isinstance(data.get("sent"), str)
                or not data["sent"] or not isinstance(data.get("received", ""), str)):
            raise ValueError("有一截线的记录不完整，请先核对存档。")
    return saved


def summary(character):
    try:
        saved = read(character)
    except ValueError:
        return None  # an unavailable book must not prevent loading the rest of a save
    if not saved:
        return None
    waiting = list(dict.fromkeys(TAILS[key][2].guest for key, v in saved.items() if not v.get("received")))
    count = sum(bool(v.get("received")) for v in saved.values())
    return {"waiting": waiting, "collected": count, "sent": len(saved)}


def shelf(saved):
    return [
        {"id": key, "actor": actor, "ending": ending, "title": tail.title, "guest": tail.guest,
         "handoff": tail.handoff, "reply": tail.reply if data.get("received") else "",
         "sent": data["sent"], "received": data.get("received", "")}
        for key, data in saved.items() for actor, ending, tail in (TAILS[key],)
    ]


def epilogues(saved):
    delivered = {key for key, item in saved.items() if item.get("received")}
    result = []
    if {TAILS[key][0] for key in delivered} == INVITES.keys():
        result.append(FIRST_END)
    if len(delivered) == len(TAILS):
        result.append(BOTH_END)
    return result


def send(character, scene, actor, ending):
    key = f"{actor}:{ending}"
    if key not in TAILS or key in read(character):
        return ""
    tail = TAILS[key][2]
    ensure_life_state(character).setdefault("kites", {})[key] = {"sent": scene}
    record_experience(character, f"kites:send:{key}", tail.title, [actor], scene,
                      f"与{actor}在纸鸢会{'谈和' if ending == 'peace' else '过招'}。她说：{tail.handoff}")
    return key


def receive(character, scene, actor, key):
    saved = read(character)
    if key not in saved or TAILS[key][2].guest != actor or saved[key].get("received"):
        raise ValueError("没有要交给她的新线头。旧回信可以在册里重读。")
    _, ending, tail = TAILS[key]
    before = len(epilogues(saved))
    saved[key]["received"] = scene
    if ending == "duel":
        character["duel_preparation"] = {"observed_pattern": True, "turns_left": 2}
        effect = "她在纸上画出一道破绽。获得战前预判，两个普通行动回合内开战生效，不叠加。"
    else:
        change = adjust_player_stat(character, "疲劳", -8)
        effect = f"坐下来理了会儿线。疲劳 {change:+g}。" if change else "两人一起理好了线。你已经休息得很好了。"
    record_experience(character, f"kites:return:{key}", tail.title, [actor], scene, f"交还纸鸢线。{actor}说：{tail.reply}")
    record_offline_memory(
        character,
        npc_name=actor,
        source_event_id=f"offline:kites:deliver:{key}",
        summary=f"《纸鸢会》交还线头《{tail.title}》：在{scene}把线交给{actor}，{actor}回道：「{tail.reply}」",
        subsystem="kites",
        tags=["纸鸢会", "传线", "回信", tail.title],
        importance=7,
    )
    award_offline_keepsake(
        character,
        keepsake_id="keepsake:kites:deliver",
        name="纸鸢会·回信线结",
        description=f"把《{tail.title}》纸鸢线亲手交到{actor}手中后系成纪念的回信线结。",
        subsystem="kites",
        npc_name=actor,
        tags=["纸鸢会", "传线", "纪念"],
    )
    return "\n".join([f"{actor}接过《{tail.title}》。", f"「{tail.reply}」", effect, *epilogues(saved)[before:]])
