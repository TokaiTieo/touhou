"""Footfall puzzles, field recordings and arrangements. No clock, I/O or client rewards."""

from copy import deepcopy

from backend.services.soundwalk.score import FIELDS, FINALES, RULES, VOICES

DISTRICT = {key: district for district, rule in RULES.items() for key in rule.voices}
BRISK = {rule.voices[0] for rule in RULES.values()}


def initial():
    return {"version": 1, "origin": "", "pending": None, "takes": {}, "score": [], "met": [], "shows": {}}


def answer(source):
    field = FIELDS[source]
    phrase = field.notes
    if field.district == "water":
        phrase = phrase[::-1]
    elif field.district == "ridge":
        phrase = "".join(n for i, n in enumerate(phrase) if not i or n != phrase[i - 1])
    elif field.district == "leaves":
        phrase = phrase[::2]
    elif field.district == "beyond":
        phrase = phrase.translate(str.maketrans("12345", "54321"))
    return phrase


def melody(key, source):
    return answer(source) + VOICES[key].cadence


def mood(keys):
    return "out" if sum(key in BRISK for key in keys) >= 3 else "in"


def premiere(state):
    """An arrangement can open each ending once. Ten echoes have an encore."""
    if state["pending"] or len(state["score"]) < len(RULES):
        return ""
    shows = state["shows"]
    if len(shows) == 2 and len(state["takes"]) == len(VOICES):
        return "ten"
    kind = mood(state["score"])
    return kind if kind not in shows else ""


def _pair(source, voice):
    return (isinstance(source, str) and source in FIELDS and isinstance(voice, str)
            and FIELDS[source].district == DISTRICT.get(voice))


def _unique(items, takes):
    return (isinstance(items, list) and len(items) <= len(takes)
            and all(isinstance(k, str) and k in takes for k in items) and len(set(items)) == len(items))


def validate(state):
    invalid = "采音帖的地点与曲谱不一致，请保留原档并检查时序。"
    if (not isinstance(state, dict) or type(state.get("version")) is not int
            or state["version"] != 1 or not initial().keys() <= state.keys()):
        raise ValueError("无法识别这份采音帖，请保留原档。")
    takes, pending, score = state["takes"], state["pending"], state["score"]
    shows, origin = state["shows"], state["origin"]
    if (not isinstance(takes, dict) or len(takes) > len(VOICES)
            or not all(_pair(s, v) for v, s in takes.items())
            or not _unique(state["met"], takes) or not _unique(score, takes)
            or not isinstance(shows, dict) or not shows.keys() <= FINALES.keys()):
        raise ValueError(invalid)
    if pending is not None and (not isinstance(pending, dict) or not _pair(pending.get("source"), pending.get("voice"))
                                or pending["voice"] in takes):
        raise ValueError(invalid)
    districts = [DISTRICT[k] for k in score]
    if (len(set(districts)) != len(score) or set(districts) != {DISTRICT[k] for k in takes}
            or (not score and origin != "") or (score and (
                not isinstance(origin, str) or origin not in takes.values() or FIELDS[origin].district != districts[0]
            ))):
        raise ValueError(invalid)
    for kind, cast in shows.items():
        if (not _unique(cast, takes) or len(cast) != len(RULES)
                or [DISTRICT[k] for k in cast] != districts
                or (kind != "ten" and kind != mood(cast))
                or (kind == "ten" and (len(shows) != 3 or len(takes) != len(VOICES)))):
            raise ValueError(invalid)


def _put(state, voice):
    score = state["score"]
    for i, previous in enumerate(score):
        if DISTRICT[previous] == DISTRICT[voice]:
            score[i] = voice
            return
    score.append(voice)


def _show(state, scene):
    kind = premiere(state)
    if not kind or scene != state["origin"]:
        raise ValueError("请收齐五区的乐句，带着新编曲回到最初采音的地方。")
    state["shows"][kind] = state["score"].copy()
    title, text = FINALES[kind]
    return title, VOICES[state["score"][0]].refrain + text


def advance(saved, scene, command, voice="", notes="", present=()):
    """Only the server-confirmed cast can turn a found object into a shared memory."""
    validate(saved)
    state = deepcopy(saved)
    pending, takes = state["pending"], state["takes"]
    if (voice and voice not in VOICES) or (command != "listen" and notes):
        raise ValueError("这段曲谱与当前动作不符。")
    partner = ""
    if command == "listen" and voice:
        if pending or not _pair(scene, voice) or voice in takes:
            raise ValueError("这段回声已经录过，或不在此地。")
        if answer(scene) != notes:
            raise ValueError("旋律还没有对上。可以再听一次，或展开音谱。")
        state["pending"] = {"source": scene, "voice": voice}
        track = VOICES[voice]
        title = FIELDS[scene].title
        detail = f"在{scene}听见「{title}」，决定去{track.destination}寻找「{track.title}」。"
    elif command == "release" and not voice and pending:
        state["pending"] = None
        title = detail = ""
    elif command == "collect" and not voice and pending:
        key, source = pending["voice"], pending["source"]
        track = VOICES[key]
        if scene != track.destination:
            raise ValueError("还没走到回声所在的地方。")
        if not takes:
            state["origin"] = source
        takes[key] = source
        _put(state, key)
        state["pending"] = None
        title, detail = track.title, track.trace
    elif command == "meet" and voice in takes and voice not in state["met"]:
        track = VOICES[voice]
        if track.name not in present:
            raise ValueError("本人此刻不在这里。回声会一直留着，等相遇时再说吧。")
        state["met"].append(voice)
        partner, title = track.name, "当面问起 · " + track.title
        detail = f"你放了一段采来的声音。{partner}说：“{track.meeting}”"
    elif command == "switch" and voice in takes and voice not in state["score"]:
        _put(state, voice)
        title = detail = ""
    elif command == "perform" and not voice:
        title, detail = _show(state, scene)
    else:
        raise ValueError("这一页已经翻过，或还没有这样的回声。")
    validate(state)
    return state, {"partner": partner, "title": title, "detail": detail}
