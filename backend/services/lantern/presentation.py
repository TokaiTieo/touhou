"""Public, spoiler-limited chapter views. A read never creates a quest."""

from backend.services.lantern import story, tale
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.world_economy_service import travel_hours


def read_state(character):
    raw = (character.get("life_state") or {}).get("lantern_trail")
    state = story.initial() if raw is None else raw
    story.validate(state)
    return state


def _scene(character):
    return str((character.get("status") or {}).get("current_scene") or tale.SHRINE)


def blocked_reason(character):
    if (character.get("status") or {}).get("is_dead"):
        return "请先救护休养或回溯时序，再提灯出发。"
    if (character.get("active_duel") or {}).get("status") == "active":
        return "符卡对决仍在进行。先回到场上结束对决，手记会留在这一页。"
    return ""


def summary(character):
    if "lantern_trail" not in (character.get("life_state") or {}):
        return None
    try:
        state = read_state(character)
    except ValueError:
        return {"chapter": "手记缺页", "stage": "invalid", "scene": "", "endings": 0}
    node = story.stage(state)
    return {"chapter": story.CHAPTERS[story.NODES.index(node)], "stage": node,
            "scene": story.destination(state), "endings": len(state["endings"])}


def context_line(character):
    """Only confirmed events. A past meeting does not put an NPC in the current room."""
    info = summary(character)
    if not info or info["stage"] in ("invitation", "invalid"):
        return ""
    state = read_state(character)
    notes = [f"与{tale.GUIDES[state['guide']].name}查过一盏会替阿澄答到的纸灯"]
    if state["witness"]:
        notes.append(tale.WITNESSES[state["witness"]].finding)
    if state["vow"]:
        notes.append(tale.VOWS[state["vow"]])
    if state["ending"]:
        notes.append(tale.ENDINGS[state["ending"]].lines[1])
    return "已发生的灯路见闻（不代表人物当前在场，不重复结算）：" + " ".join(notes)


def _chapter(state):
    node = story.stage(state)
    if node == "invitation":
        return {"title": "一盏怕被点名的灯", "lines": tale.OPENING, "quote": tale.REQUEST,
                "tip": "选择同行者。去处、线索和渡湖时的能力会随之改变。"}
    guide = tale.GUIDES[state["guide"]]
    if node in ("search", "lead"):
        found = state["clues"]
        last = tale.TRACES[state["guide"]][found[-1]] if found else None
        if node == "lead":
            tip = "选一条线索追下去。另一条会随你到湖边。"
        else:
            tip = "再查一处就要动身了。未选的地方可以下次再来。" if found else "灯上只有两面空白。从景物里选两处调查。"
        return {"title": guide.title if not last else last.label, "lines": [last.discovery if last else guide.arrival],
                "quote": last.reply if last else "", "speaker": guide.name if last else "", "tip": tip}
    person = tale.WITNESSES[state["witness"]]
    if node == "promise":
        return {"title": person.caption, "lines": [person.arrival], "quote": person.quote, "speaker": person.name,
                "tip": "带一句承诺去雾之湖。先听谁说话，取决于你的回答。"}
    if node == "crossing":
        return {"title": "雾里有两个人影", "lines": [person.parting, *tale.CROSSING],
                "quote": guide.crossing, "speaker": guide.name,
                "tip": "点亮所有灯，再走到渡口。信页可以不捡，带上它会多一种选择。",
                "board": story.chart(state)}
    if node == "choice":
        other = next(key for key in state["clues"] if key != state["witness"])
        arrival = {
            "guided": guide.help,
            "lit": "灯火连成一线。你踏上栈桥时，雾里最后一朵火也亮了。",
            "letter": "你把捞起的旧约贴近灯火。水渍底下，一行更早的字显了出来。",
        }
        return {"title": "该由谁来应声", "lines": [arrival[state["passage"]], tale.ECHOES[other], *tale.AT_PIER[state["vow"]]],
                "quote": tale.SCRAP if state["passage"] == "letter" else "",
                "tip": "这是今晚最后的决定。故事结束后，还能回访。"}
    ending = tale.ENDINGS[state["ending"]]
    if node == "ending":
        return {"title": ending.title, "lines": ending.lines,
                "quote": tale.RESPONSES[state["guide"], state["ending"]], "speaker": guide.name,
                "tip": "这段结局已收进灯册。回访可以取回一件纪念物。"}
    return {"title": ending.next_title, "lines": [ending.callback],
            "quote": "「下次见面，让我带你去看新船。」——阿澄" if state["vow"] == "voice"
                     else "「我学会了第三句话。晚安。」——小灯",
            "tip": "纪念物已收入灯册。可以留在这里自由探索，也可以去看另一种明天。"}


def _album(state):
    traces = []
    for key in state["discoveries"]:
        route, clue = key.split(".")
        item = tale.TRACES[route][clue]
        traces.append({"id": key, "scene": tale.GUIDES[route].scene, "label": item.label, "text": item.discovery})
    return {
        "discoveries": traces,
        "witnesses": [{"name": tale.WITNESSES[key].name, "text": tale.WITNESSES[key].finding}
                      for key in state["witnesses"]],
        "endings": [{"id": key, "title": tale.ENDINGS[key].title, "lines": tale.ENDINGS[key].lines,
                     "keepsake": tale.ENDINGS[key].keepsake if key in state["keepsakes"] else ""}
                    for key in state["endings"]],
    }


def view(character):
    state = read_state(character)
    node = story.stage(state)
    current, target = _scene(character), story.destination(state)
    guide = tale.GUIDES.get(state["guide"])
    witness = tale.WITNESSES.get(state["witness"])
    blocked = blocked_reason(character)
    away = target != current and node != "afterword"
    if away:
        page = {"title": f"灯路停在{target}", "lines": ["你把灯图摊开。纸上还留着上回折出的那道印子。"],
                "tip": "回到上次的地点即可继续，也可以稍后再来。"}
        options = [{"id": "return", "scene": target, "label": f"返回{target}", "note": "接着走上次的路"}]
    else:
        page = _chapter(state)
        options = story.choices(state)
    for option in options:
        scene = option.get("scene")
        option["minutes"] = round(60 * travel_hours(current, scene)) if scene else 0
    return {
        "revision": state["revision"], "epoch": str(character.get("timeline_epoch") or ""),
        "run": state["run"], "stage": node, "chapter": story.NODES.index(node) + 1,
        "chapters": story.CHAPTERS, "current": current, "target": target, "away": away,
        "day": get_current_day(character), "hour": get_current_hour(character),
        "guide": guide._asdict() if guide else None, "witness": witness.name if witness else "",
        "clues": [{"id": key, **tale.TRACES[state["guide"]][key]._asdict()} for key in state["clues"]],
        "vow": tale.VOWS.get(state["vow"], ""), "passage": state["passage"], "ending": state["ending"],
        "album": _album(state), "blocked": blocked, "actions": [] if blocked else options,
        **page,
    }
