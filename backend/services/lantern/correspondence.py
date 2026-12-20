"""Optional correspondence, kept alongside the journey in the character save."""

from backend.services.lantern import tale
from backend.services.lantern.crossing import crossing_board, trace_crossing
from backend.services.lantern.letters import LETTERS

SIDES = ("left", "right")
ROLES = {"guide": "同行", "lead": "追访", "other": "未追的线索"}
STAGES = ("letter", "reply")
CHAPTERS = ("来信", "赴约")


def deliver(state):
    """Keep the provenance of the first letter, even across a different ending."""
    post = state.setdefault("post", {})
    lead = state["witness"]
    other = next(clue for clue in state["clues"] if clue != lead)
    added = 0
    for role, key in (("guide", state["guide"]), ("lead", lead), ("other", other)):
        if key in post:
            continue
        post[key] = {
            "role": role, "guide": state["guide"], "ending": state["ending"], "vow": state["vow"],
            "run": state["run"], "seen": [], "best": [], "pickup": [],
        }
        added += 1
    return added


def board(key, envelope):
    # A letter follows its original expedition. Replaying another route must
    # not silently alter the ability or flip the recorded path.
    return crossing_board(LETTERS[key].chart, envelope["guide"], mirrored=envelope["vow"] == "lamp")


def _valid_entry(key, mail, state):
    if not isinstance(mail, dict):
        return False
    if not all(isinstance(mail.get(k), str) for k in ("role", "guide", "ending", "vow")):
        return False
    role, guide, seen = mail["role"], mail["guide"], mail.get("seen")
    if (role not in ROLES or guide not in state["guides"] or mail["ending"] not in state["keepsakes"]
            or mail["vow"] not in tale.VOWS or type(mail.get("run")) is not int or not 1 <= mail["run"] <= state["run"]
            or not isinstance(seen, list) or len(seen) > 2 or not all(item in SIDES for item in seen)
            or len(set(seen)) != len(seen)):
        return False
    if role == "guide":
        if key != guide:
            return False
    elif f"{guide}.{key}" not in state["discoveries"] or (role == "lead" and key not in state["witnesses"]):
        return False

    best, pickup = mail.get("best"), mail.get("pickup")
    if not isinstance(best, list) or not isinstance(pickup, list):
        return False
    if not best:
        return not pickup
    if not seen:
        return False
    chart = board(key, mail)
    result = trace_crossing(chart, best)
    if not result.finished or (result.letter and not pickup):
        return False
    if pickup:
        special = trace_crossing(chart, pickup)
        return special.finished and special.letter and len(best) <= len(pickup)
    return True


def validate(state):
    post = state.get("post", {})
    if (not isinstance(post, dict) or not post.keys() <= LETTERS.keys()
            or not all(_valid_entry(key, entry, state) for key, entry in post.items())):
        raise ValueError("灯册中的信件或夜航记录不完整")
    key, side = state.get("letter", ""), state.get("reply", "")
    if (not isinstance(key, str) or not isinstance(side, str)
            or (key and key not in post)
            or (not state["visited"] and any(m["run"] == state["run"] for m in post.values()))
            or (side and (not key or side not in post[key]["seen"]))):
        raise ValueError("来信和回信未能对应")


def destination(state):
    letter = LETTERS[state["letter"]]
    return getattr(letter, state["reply"]).scene if state.get("reply") else letter.scene


def invitations(state):
    result = []
    for key, mail in state.get("post", {}).items():
        item = LETTERS[key]
        result.append({
            "id": f"letter.{key}", "label": item.title, "scene": item.scene, "speaker": item.sender,
            "note": ROLES[mail["role"]], "seen": len(mail["seen"]),
        })
    return result


def choices(state):
    options = []
    if not state.get("reply"):
        letter = LETTERS[state["letter"]]
        mail = state["post"][state["letter"]]
        for side, x, y in (("left", 29, 44), ("right", 69, 67)):
            reply = getattr(letter, side)
            options.append({
                "id": side, "label": reply.label, "note": reply.trail, "scene": reply.scene,
                "speaker": reply.name if side in mail["seen"] else "", "x": x, "y": y,
            })
    options.append({"id": "fold", "label": "收好信，返回灯路", "scene": "", "note": "留在当前地点"})
    return options


def respond(state, choice, effect):
    if choice.startswith("letter."):
        key = choice.split(".")[1]
        state.update(letter=key, reply="")
        effect["detail"] = f"拆开了{LETTERS[key].sender}的来信。"
    elif choice == "fold":
        state.update(letter="", reply="")
        effect.update(stationary=True, detail="你把信沿着旧折痕收回灯册，留在了原地。")
    else:
        key = state["letter"]
        mail = state["post"][key]
        state["reply"] = choice
        reply = getattr(LETTERS[key], choice)
        effect.update(title=reply.title, detail=reply.memory)
        if choice not in mail["seen"]:
            mail["seen"].append(choice)
            effect.update(bond=reply.name, amount=2, experience=f"return:{key}:{choice}")


def grade(key, mail):
    best = len(mail["best"]) - 1 if mail["best"] else 0
    pickup = len(mail["pickup"]) - 1 if mail["pickup"] else 0
    stars = int(best > 0) + int(0 < best <= LETTERS[key].express) + int(pickup > 0)
    return {"best": best, "pickup": pickup, "stars": stars, "express": LETTERS[key].express}


def stamp(state, key, path):
    mail = state.get("post", {}).get(key)
    if not mail or not mail["seen"]:
        raise ValueError("先循信赴约，才能翻到背面的灯图")
    result = trace_crossing(board(key, mail), path)
    if not result.finished:
        raise ValueError("请先点亮三盏灯，再抵达渡口")
    better = not mail["best"] or len(path) < len(mail["best"])
    recovered = result.letter and (not mail["pickup"] or len(path) < len(mail["pickup"]))
    if not (better or recovered):
        raise ValueError("灯册已经记下这条水路的更好成绩，试试另一条路线吧")
    if better:
        mail["best"] = list(path)
    if recovered:
        mail["pickup"] = list(path)
    marks = grade(key, mail)
    return {
        "title": f"夜航 · {board(key, mail)['title']}",
        "detail": f"点亮三盏灯，走了 {len(path) - 1} 步。" + ("从水里捞起了信的背面。" if result.letter else ""),
        "stationary": True, "currency": 0, "bond": "", "amount": 0, "keepsake": "",
        "note": f"夜航印记 {marks['stars']} / 3",
    }
