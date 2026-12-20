"""Public, spoiler-limited chapter views. A read never creates a quest."""

from backend.services.lantern import correspondence, story, tale
from backend.services.lantern.letters import FIRST_LINES, LETTERS, RECOLLECTIONS
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.world_economy_service import preview_travel


def read_state(character):
    raw = (character.get("life_state") or {}).get("lantern_trail")
    state = story.initial() if raw is None else raw
    story.validate(state)
    # A finished save written before letters existed gets the same three
    # invitations on read. They persist with the next player command.
    if state["visited"] and "post" not in state:
        state = dict(state)
        correspondence.deliver(state)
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
    chapters, index = story.chapters(node)
    waiting = [LETTERS[key].scene for key, entry in state.get("post", {}).items() if not entry["seen"]]
    return {"chapter": chapters[index], "stage": node,
            "scene": _scene(character) if node == "afterword" else story.destination(state),
            "endings": len(state["endings"]), "letters": len(waiting), "letter_scenes": waiting}


def context_line(character):
    """Only confirmed events. A past meeting does not put an NPC in the current room."""
    info = summary(character)
    if not info or info["stage"] in ("invitation", "invalid"):
        return ""
    state = read_state(character)
    notes = []
    if state["guide"]:
        notes.append(f"与{tale.GUIDES[state['guide']].name}查过一盏会替阿澄答到的纸灯")
    if state["witness"]:
        notes.append(tale.WITNESSES[state["witness"]].finding)
    if state["vow"]:
        notes.append(tale.VOWS[state["vow"]])
    if state["ending"]:
        notes.append(tale.ENDINGS[state["ending"]].lines[1])
    if state.get("letter"):
        notes.append(f"已拆开{LETTERS[state['letter']].sender}的来信。")
    if state.get("reply"):
        notes.append(getattr(LETTERS[state["letter"]], state["reply"]).memory)
    return "已发生的灯路见闻（不代表人物当前在场，不重复结算）：" + " ".join(notes)


def _post_page(state, node):
    key = state["letter"]
    mail, letter = state["post"][key], LETTERS[key]
    if node == "letter":
        return {
            "title": letter.title, "speaker": letter.sender, "quote": letter.question,
            "lines": [FIRST_LINES[mail["role"]].format(sender=letter.sender), RECOLLECTIONS[mail["ending"]], letter.opening],
            "tip": "循一处痕迹赴约。再拆这封信，就可以去另一处看看。",
        }
    reply = getattr(letter, state["reply"])
    return {
        "title": reply.title, "speaker": reply.name, "quote": reply.line,
        "lines": [reply.scene_text, "信纸的背面画着一张水路图。把它举到灯前，水波竟然动了起来。"],
        "tip": "这次赴约已记进灯册。可以试一试纸上的夜航，也可以收好信继续旅行。",
    }


def _album_post(state):
    envelopes = []
    for key, mail in state.get("post", {}).items():
        letter = LETTERS[key]
        item = {
            "id": key, "sender": letter.sender, "title": letter.title, "scene": letter.scene,
            "source": correspondence.ROLES[mail["role"]], "run": mail["run"],
            "encounters": [getattr(letter, side)._asdict() for side in mail["seen"]],
        }
        if mail["seen"]:
            guide = tale.GUIDES[mail["guide"]]
            item.update(
                board=correspondence.board(key, mail), grade=correspondence.grade(key, mail),
                guide=guide.name, talent=guide.talent, ability=guide.ability,
                postscript=letter.postscript if mail["pickup"] else "",
            )
        envelopes.append(item)
    return envelopes


def _chapter(state):
    node = story.stage(state)
    if node == "invitation":
        return {"title": "一盏怕被点名的灯", "lines": tale.OPENING, "quote": tale.REQUEST,
                "tip": "选择同行者。去处、线索和渡湖时的能力会随之改变。"}
    if node in correspondence.STAGES:
        return _post_page(state, node)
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
            "tip": "纪念物已收入灯册。选一封来信去赴约，或带着它重走灯路。"}


def _album(state):
    traces = []
    for key in state["discoveries"]:
        route, clue = key.split(".")
        item = tale.TRACES[route][clue]
        traces.append({"id": key, "scene": tale.GUIDES[route].scene, "label": item.label, "text": item.discovery})
    return {
        "discoveries": traces, "letters": _album_post(state),
        "witnesses": [{"name": tale.WITNESSES[key].name, "text": tale.WITNESSES[key].finding}
                      for key in state["witnesses"]],
        "endings": [{"id": key, "title": tale.ENDINGS[key].title, "lines": tale.ENDINGS[key].lines,
                     "keepsake": tale.ENDINGS[key].keepsake if key in state["keepsakes"] else ""}
                    for key in state["endings"]],
    }


def view(character):
    state = read_state(character)
    node = story.stage(state)
    chapters, index = story.chapters(node)
    current, target = _scene(character), story.destination(state)
    guide = tale.GUIDES.get(state["guide"])
    witness = tale.WITNESSES.get(state["witness"])
    blocked = blocked_reason(character)
    away = target != current and node != "afterword"
    if away:
        page = {"title": f"灯路停在{target}", "lines": ["你把灯图摊开。纸上还留着上回折出的那道印子。"],
                "tip": "回到上次的地点即可继续，也可以稍后再来。"}
        options = [{"id": "return", "scene": target, "label": f"返回{target}", "note": "接着走上次的路"}]
        if node in correspondence.STAGES:
            options.extend(item for item in correspondence.choices(state) if item["id"] == "fold")
    else:
        page = _chapter(state)
        options = story.choices(state)
    album = _album(state)
    costs = {}
    for option in [*options, *album["letters"]]:
        scene = option.get("scene")
        if scene not in costs:
            costs[scene] = preview_travel(character, scene)
        option.update(costs[scene])
    return {
        # Several systems can advance the day while leaving the lamp and scene unchanged.
        "save_revision": character.get("state_revision", 0),
        "revision": state["revision"], "epoch": str(character.get("timeline_epoch") or ""),
        "run": state["run"], "stage": node, "chapter": index + 1,
        "letter": state.get("letter", ""), "chapters": chapters, "current": current, "target": target, "away": away,
        "day": get_current_day(character), "hour": get_current_hour(character),
        "guide": guide._asdict() if guide else None, "witness": witness.name if witness else "",
        "clues": [{"id": key, **tale.TRACES[state["guide"]][key]._asdict()} for key in state["clues"]],
        "vow": tale.VOWS.get(state["vow"], ""), "passage": state["passage"], "ending": state["ending"],
        "album": album, "blocked": blocked, "actions": [] if blocked else options,
        **page,
    }
