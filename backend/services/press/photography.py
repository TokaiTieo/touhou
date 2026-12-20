"""Face-to-face afterwords. Watching an old plate never requires a second trip."""

from backend.services.life_simulation_service import record_experience
from backend.services.press import afterglow, presentation, rules, sky
from backend.services.press.journey import StaleEdition, _receipt
from backend.services.world_economy_service import _scene_present_npc_names


def _find(character, plate_id):
    archive = rules.read(character)["archive"]
    plate = next((p for p in archive if afterglow.identity(p) == plate_id), None)
    if not plate:
        raise ValueError("未找到这份过刊，请先查看合订本。")
    return plate


def _meeting(character, actor):
    here = presentation.scene(character)
    present = actor in _scene_present_npc_names(character, here)
    reason = presentation.blocked(character) or presentation.boundary(character, actor)
    return here, present, reason


def view(character, plate_id):
    plate = _find(character, plate_id)
    info = afterglow.invitation(plate)
    letter = afterglow.LETTERS[info["actor"]]
    here, present, reason = _meeting(character, info["actor"])
    title, rows = sky.chart(plate["key"], plate["route"], plate["decision"])
    photos = []
    for style, shot in plate.get("photos", {}).items():
        photos.append({
            "style": style, "path": shot["path"], "scene": shot["scene"],
            "caught": sky.walk(rows, shot["path"]), "story": getattr(letter, style),
        })
    return {
        **info, "current": here, "blocked": reason, "nearby": present,
        "revision": character.get("state_revision", 0), "epoch": str(character.get("timeline_epoch") or ""),
        "private": bool(plate["decision"]), "number": rules.NUMBERS[plate["key"]] + 1,
        "request": letter.private if plate["decision"] else letter.public,
        "score": title, "rows": rows, "photos": photos,
    }


def settle(character, *, revision, epoch, plate_id, path):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleEdition("时间或地点已有变化，请重新核对这份相约。")
    plate = _find(character, plate_id)
    actor = afterglow.responder(plate)
    here, present, reason = _meeting(character, actor)
    if reason or not present:
        raise ValueError(reason or f"要与{actor}当面合拍。可以用行旅图找她。")
    style, caught = sky.develop(plate, path)
    saved = plate.setdefault("photos", {})
    if style in saved:
        raise ValueError("相册中已经有了这张留影。请保留原片，试试另一种光。")
    saved[style] = {"path": path, "scene": here}
    letter = afterglow.LETTERS[actor]
    detail = f"与{actor}在{here}合拍《{letter.title}》· {sky.STYLE[style]}。{getattr(letter, style)}"
    record_experience(character, f"sky:{plate_id}:{style}", letter.title, [actor], here, detail, bond=len(saved) == 1)
    receipt = _receipt(character, revision, plate["key"], "expose", here, detail)
    receipt.update(style=style, caught=caught)
    return receipt
