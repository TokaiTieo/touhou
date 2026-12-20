"""Small deterministic state machine for the lantern expedition. No file or model access."""

from copy import deepcopy

from backend.services.lantern import correspondence, tale
from backend.services.lantern.crossing import ADVANCED, INTRO, crossing_board, trace_crossing

NODES = ("invitation", "search", "lead", "promise", "crossing", "choice", "ending", "afterword")
CHAPTERS = ("拾灯", "寻迹", "追访", "约定", "渡雾", "抉择", "归处", "回访")


def initial():
    return {
        "version": 1, "revision": 0, "run": 1, "guide": "", "clues": [], "witness": "",
        "vow": "", "passage": "", "ending": "", "visited": False,
        "guides": [], "witnesses": [], "endings": [], "discoveries": [], "keepsakes": [],
    }


def _valid_set(values, permitted):
    return (isinstance(values, list) and len(values) <= len(permitted)
            and all(isinstance(v, str) and v in permitted for v in values) and len(set(values)) == len(values))


def validate(state):
    """Refuse inconsistent imports without erasing evidence or minting rewards."""
    if not isinstance(state, dict) or state.get("version") != 1:
        raise ValueError("这份灯路手记的版本无法识别，请保留原档")
    if not initial().keys() <= state.keys():
        raise ValueError("灯路手记缺页，请从时序恢复先前的记录")
    guide, clues, witness = state["guide"], state["clues"], state["witness"]
    vow, passage, ending = state["vow"], state["passage"], state["ending"]
    if (any(type(state[k]) is not int for k in ("revision", "run"))
            or state["revision"] < 0 or state["run"] < 1 or type(state["visited"]) is not bool
            or not all(isinstance(v, str) for v in (guide, witness, vow, passage, ending))
            or (guide and guide not in tale.GUIDES)
            or not _valid_set(clues, tale.TRACES.get(guide, {})) or len(clues) > 2
            or (witness and (len(clues) != 2 or witness not in clues))
            or (vow and (not witness or vow not in tale.VOWS))
            or (passage and (not vow or passage not in ("guided", "lit", "letter")))
            or (ending and (not passage or ending not in tale.ENDINGS))
            or (ending == "relay" and passage != "letter") or (state["visited"] and not ending)):
        raise ValueError("灯路手记的前后记录不一致，请保留原档并检查时序")
    if (not _valid_set(state["guides"], tale.GUIDES) or not _valid_set(state["witnesses"], tale.WITNESSES)
            or not _valid_set(state["endings"], tale.ENDINGS) or not _valid_set(state["keepsakes"], state["endings"])
            or not _valid_set(state["discoveries"], [f"{g}.{c}" for g in tale.GUIDES for c in tale.TRACES[g]])
            or (witness and witness not in state["witnesses"])
            or (ending and (ending not in state["endings"] or guide not in state["guides"]))
            or (state["visited"] and ending not in state["keepsakes"])):
        raise ValueError("灯路藏品与经历不一致，未重新发放奖励")
    correspondence.validate(state)


def stage(state):
    # A detour does not replace the main story or decide its next choice.
    if state.get("letter"):
        return "reply" if state.get("reply") else "letter"
    if not state["guide"]:
        return "invitation"
    if len(state["clues"]) < 2:
        return "search"
    if not state["witness"]:
        return "lead"
    if not state["vow"]:
        return "promise"
    if not state["passage"]:
        return "crossing"
    if not state["ending"]:
        return "choice"
    return "afterword" if state["visited"] else "ending"


def chapters(node):
    if node in correspondence.STAGES:
        return correspondence.CHAPTERS, correspondence.STAGES.index(node)
    return CHAPTERS, NODES.index(node)


def destination(state):
    node = stage(state)
    if node == "invitation":
        return tale.SHRINE
    if node in ("search", "lead"):
        return tale.GUIDES[state["guide"]].scene
    if node == "promise":
        return tale.WITNESSES[state["witness"]].scene
    if node in correspondence.STAGES:
        return correspondence.destination(state)
    if node == "afterword":
        return tale.ENDINGS[state["ending"]].scene
    return tale.LAKE


def chart(state):
    position = list(tale.WITNESSES).index(state["witness"])
    if state["run"] > 1:
        position = INTRO + (position + state["run"] - 2) % (ADVANCED - INTRO)
    return crossing_board(position, state["guide"], mirrored=(state["run"] % 4 in (0, 3)))


def _choice(key, label, note="", scene="", speaker="", **extra):
    return {"id": key, "label": label, "note": note, "scene": scene, "speaker": speaker, **extra}


def choices(state):
    node = stage(state)
    if node == "invitation":
        return [_choice(key, item.invitation, item.quote, item.scene, item.name,
                        talent=item.talent, ability=item.ability) for key, item in tale.GUIDES.items()]
    if node == "search":
        return [_choice(key, item.label, x=item.x, y=item.y) for key, item in tale.TRACES[state["guide"]].items()
                if key not in state["clues"]]
    if node == "lead":
        return [_choice(key, tale.WITNESSES[key].lead, tale.TRACES[state["guide"]][key].reply,
                        tale.WITNESSES[key].scene, tale.WITNESSES[key].name) for key in state["clues"]]
    if node == "promise":
        witness = tale.WITNESSES[state["witness"]]
        return [_choice("voice", witness.voice, "先听阿澄的心愿", tale.LAKE),
                _choice("lamp", witness.lamp, "先听灯里的声音", tale.LAKE)]
    if node == "crossing":
        return [_choice("cross", "提灯登岸"), _choice("guided", "请同伴带路", "直接过湖，不拾信页")]
    if node == "choice":
        return [_choice(key, item.label, item.hint) for key, item in tale.ENDINGS.items()
                if key != "relay" or state["passage"] == "letter"]
    if node == "ending":
        ending = tale.ENDINGS[state["ending"]]
        return [_choice("visit", ending.next_title, ending.next_line, ending.scene)]
    if node in correspondence.STAGES:
        return correspondence.choices(state)
    replay = _choice("again", "再走一次灯路", "保留藏品、来信和当前时间，重新选择同行者", tale.SHRINE)
    return [*correspondence.invitations(state), replay]


def _collect(state, field, key):
    if key in state[field]:
        return False
    state[field].append(key)
    return True


def advance(state, choice, path=None):
    """Validate before transition. Only new stamps trigger economic/bond effects."""
    validate(state)
    current = stage(state)
    if choice.startswith("night."):
        new = deepcopy(state)
        effect = correspondence.stamp(new, choice.removeprefix("night."), path or [])
        new["revision"] += 1
        validate(new)
        return new, effect
    if choice.startswith("letter.") and not state.get("letter"):
        available = correspondence.invitations(state)
    else:
        available = choices(state)
    option = next((item for item in available if item["id"] == choice), None)
    if option is None:
        raise ValueError("这一步不属于当前灯路，请重新查看手记")
    if path and choice != "cross":
        raise ValueError("只有提灯渡雾可以提交路线")
    new = deepcopy(state)
    effect = {"title": option["label"], "detail": "", "currency": 0, "bond": "", "amount": 0, "keepsake": ""}
    if current in correspondence.STAGES or choice.startswith("letter."):
        correspondence.respond(new, choice, effect)
    elif current == "invitation":
        new["guide"] = choice
        effect["detail"] = tale.GUIDES[choice].quote
    elif current == "search":
        new["clues"].append(choice)
        _collect(new, "discoveries", f"{new['guide']}.{choice}")
        effect["detail"] = tale.TRACES[new["guide"]][choice].discovery
    elif current == "lead":
        new["witness"] = choice
        witness = tale.WITNESSES[choice]
        effect.update(title=witness.caption, detail=witness.finding)
        if _collect(new, "witnesses", choice):
            effect.update(bond=witness.name, amount=2)
    elif current == "promise":
        new["vow"] = choice
        effect["detail"] = tale.VOWS[choice]
    elif current == "crossing":
        if choice == "cross":
            crossing = trace_crossing(chart(state), path or [])
            if not crossing.finished:
                raise ValueError("灯还没有抵达渡口")
            new["passage"] = "letter" if crossing.letter else "lit"
            effect["detail"] = "捞起一页旧约。" if crossing.letter else "点亮了全部引路灯。"
        else:
            new["passage"] = "guided"
            effect["detail"] = tale.GUIDES[new["guide"]].help
    elif current == "choice":
        new["ending"] = choice
        ending = tale.ENDINGS[choice]
        effect.update(title=ending.title, detail=ending.lines[-1])
        if _collect(new, "guides", new["guide"]):
            effect.update(bond=tale.GUIDES[new["guide"]].name, amount=4)
        if _collect(new, "endings", choice):
            effect["currency"] = 30
    elif current == "ending":
        new["visited"] = True
        ending = tale.ENDINGS[state["ending"]]
        effect.update(title=ending.next_title, detail=ending.callback)
        if _collect(new, "keepsakes", state["ending"]):
            effect["keepsake"] = ending.keepsake
        added = correspondence.deliver(new)
        if added:
            effect["note"] = f"收到 {added} 封来信"
    else:
        new.update(run=new["run"] + 1, guide="", clues=[], witness="", vow="", passage="", ending="", visited=False)
        effect["detail"] = "你在另一段可能的明天里，再次拾起那盏灯。"
    new["revision"] += 1
    validate(new)
    return new, effect
