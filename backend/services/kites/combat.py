"""Explicit tactics for the existing spellcard engine. There is only one live duel."""

from backend.services.game_rules import (
    _active_duel_for,
    _duel_assist_usage,
    _resolve_eligible_assist_ally,
    preview_turn_ruling,
)
from backend.services.kites.stories import INVITES
from backend.services.progression_service import SPELLCARD_TRAITS, spellcard_trait_for
from backend.utils.numbers import safe_int

# Keep player-authored card and character names out of the action parser.
ACTIONS = {
    "read_pattern": ("识破弹道", "锁定破绽，给终符铺路", "识破弹道"),
    "graze": ("擦弹逼近", "贴着弹幕回灵，积攒攻势", "擦弹逼近"),
    "switch_card": ("切卡变阵", "变换弹道，打乱对手适应", "切卡变阵"),
    "ally_assist": ("盟友援护", "请在场盟友助阵，每场一次", "请求盟友援护"),
    "final": ("终符爆裂", "把先前的铺垫化成最后一击", "释放终符决胜"),
    "peace": ("边打边谈", "收起攻势，在半空中握手", "边打边谈"),
    "leave": ("停战撤离", "现在收手，不传纸鸢线", "停战撤离"),
}


def cards(character):
    values = character.get("spellcard_loadout")
    if not isinstance(values, list):
        return []
    result = []
    for value in values[:6]:
        name = str(value or "").strip()
        if not name or len(name) > 160 or any(item["name"] == name for item in result):
            continue
        trait = SPELLCARD_TRAITS.get(spellcard_trait_for(character, name), {})
        result.append({"name": name, "trait": trait.get("label", ""), "hint": trait.get("summary", "")})
    return result


def tactics(character, present):
    duel = _active_duel_for(character) or {}
    keys = ["read_pattern", "graze"]
    ally_info = None
    assist_remaining = 0
    assist_limit = 1
    if duel:
        third = safe_int(duel.get("phase"), 0) >= 2
        if third:
            keys.insert(0, "final")
        keys.append("switch_card")
        ally_info = _resolve_eligible_assist_ally(character, present, duel.get("opponent"))
        count, assist_limit = _duel_assist_usage(duel, ally_info)
        assist_remaining = max(0, assist_limit - count)
        if ally_info and assist_remaining > 0:
            keys.append("ally_assist")
        if third:
            keys.append("peace")
        keys.append("leave")
    items = []
    for key in keys:
        if key == "ally_assist" and ally_info and int(ally_info.get("multiplier") or 0) >= 2:
            items.append({
                "id": key,
                "label": f"挚爱援护 ({assist_remaining}/{assist_limit})",
                "detail": f"请挚爱「{ally_info['name']}」施展双倍援护（剩余 {assist_remaining}/{assist_limit} 次）",
            })
        else:
            items.append({"id": key, "label": ACTIONS[key][0], "detail": ACTIONS[key][1]})
    return items


def prepare(character, present, actor, move, card):
    duel = _active_duel_for(character) or {}
    if duel and actor != duel.get("opponent"):
        raise ValueError("须先结束眼前的对决。")
    if not duel and actor not in INVITES:
        raise ValueError("这位没有参与纸鸢会。")
    if move not in {item["id"] for item in tactics(character, present)}:
        raise ValueError("这一幕暂时用不了这招，请重新看对方的起势。")
    if card:
        equipped = {item["name"] for item in cards(character)}
        if card not in equipped:
            raise ValueError("请从已经装备的符卡中选一张。")
        if duel and (move != "switch_card" or card == duel.get("spellcard_name")):
            raise ValueError("交手中只能用切卡变阵换上另一张符卡。")
    action = ACTIONS[move][2]
    ruling = preview_turn_ruling(character, action, present, actor, selected_card=card)
    expected = "yield" if move in {"peace", "leave"} else move
    if not ruling.get("is_battle") or ruling.get("tactic") != expected or ruling.get("opponent") != actor:
        raise ValueError("这一招未得到符卡规则确认。")
    return action, ruling


def describe(actor, move, ruling):
    invitation = INVITES.get(actor)
    if move == "leave":
        return "你放低手臂，弹幕逐颗熄灭。双方按约收手。"
    if move == "peace":
        return "两列光点越飞越低，在你们之间搭起一道小小的拱门。你们交换了线轴。"
    if not invitation:
        return "弹幕仍在变化。" if ruling["duel_continues"] else "最后一粒光沉下去，对决结束。"
    if not ruling["duel_continues"]:
        return invitation.close
    if ruling["duel_phase"] == 1:
        return invitation.middle
    return "线在半空中绷紧了。下一幕，你们可以分出胜负，也能一起松手。"
