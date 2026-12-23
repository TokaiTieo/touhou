"""Settle an expedition choice inside the standard character command transaction."""

import uuid
from datetime import datetime

from backend.services.lantern import presentation, story, tale
from backend.services.life_simulation_service import ensure_life_state, record_experience
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.relationship_service import apply_relationship_delta
from backend.services.turn_service import format_time_cost
from backend.services.world_economy_service import adjust_currency, perform_travel


class OutdatedPage(ValueError):
    pass


def _follow_page(character, page, choice, path):
    """Resolve only a choice visible at the player's actual location."""
    state = presentation.read_state(character)
    if page["away"] and choice != "fold" and not choice.startswith(("night.", "letter.")):
        if choice != "return" or path:
            raise ValueError(f"请先回到{page['target']}")
        return {**state, "revision": state["revision"] + 1}, {
            "title": "重拾灯路", "detail": f"沿着折痕回到了{page['target']}。", "currency": 0,
            "bond": "", "amount": 0, "keepsake": "",
        }
    return story.advance(state, choice, path)


def settle(character, tasks, *, revision, save_revision, current, epoch, choice, path):
    page = presentation.view(character)
    if (page["revision"], page["current"], page["epoch"]) != (revision, current, epoch):
        raise OutdatedPage("这页手记已经翻过，已为你重新读取进度。")
    if page["blocked"]:
        raise ValueError(page["blocked"])
    if page["save_revision"] != save_revision:
        raise OutdatedPage("旅途或时间已有变化，请核对最新的灯路与路费。")

    state, effect = _follow_page(character, page, choice, path)
    target = current if effect.get('stationary') else story.destination(state)
    travel = {}
    if target != current:
        travel = perform_travel(character, target, tasks_data=tasks, retreat_duel=False)
    ensure_life_state(character)["lantern_trail"] = state

    notes = []
    if travel:
        notes.append(f"{target} · {format_time_cost(travel['time_cost'])}")
        if travel.get("rest_stop"):
            notes.append("歇脚 · " + travel["rest_stop"])
        if travel.get("met"):
            notes.append("如约相见 · " + "、".join(travel["met"]))
        if travel["fatigue_delta"]:
            notes.append(f"疲劳 {travel['fatigue_delta']:+g}")
        if travel.get("pollution_delta"):
            notes.append(f"异变污染 {travel['pollution_delta']:+g}")
    if effect["currency"]:
        adjust_currency(character, effect["currency"])
        notes.append(f"新结局 · 铜钱 +{effect['currency']}")
    if choice in ("cross", "guided") and state.get("guide") in tale.GUIDES:
        guide_name = tale.GUIDES[state["guide"]].name
        record_offline_memory(
            character,
            npc_name=guide_name,
            source_event_id=f"offline:lantern:crossing:{state['guide']}:{state.get('passage') or choice}",
            summary=f"《{tale.TITLE}》雾湖渡口：与{guide_name}共提纸灯渡过雾湖（{effect['title']}），{effect['detail']}",
            subsystem="lantern",
            tags=["借一盏明天", "灯路", "渡口", "同行"],
            importance=7,
        )
    if effect["bond"]:
        name = effect["bond"]
        change = apply_relationship_delta(character, name, effect["amount"], f"灯路·{effect['title']}")
        identity = effect.get("experience") or name
        record_experience(character, f"lantern:{identity}", tale.TITLE, [name], target, effect["detail"])
        event_key = (
            effect["experience"]
            if effect.get("experience")
            else (f"ending:{state['guide']}:{state['ending']}" if state.get("ending") and choice == state.get("ending")
                  else f"witness:{state.get('witness') or choice}:{name}")
        )
        record_offline_memory(
            character,
            npc_name=name,
            source_event_id=f"offline:lantern:{event_key}",
            summary=f"《{tale.TITLE}》· {effect['title']}：在{target}与{name}同行相会，{effect['detail']}",
            subsystem="lantern",
            tags=["借一盏明天", "灯路", "来信" if str(event_key).startswith("return:") else "同行", effect["title"]],
            importance=8,
        )
        notes.append(f"{name} · 好感 {change['delta']:+g}" if change["delta"] else f"与{name}留下共同经历")
    if effect.get("note"):
        notes.append(effect["note"])
    if effect["keepsake"]:
        ending_key = state.get("ending") or choice
        guide_name = tale.GUIDES[state["guide"]].name if state.get("guide") in tale.GUIDES else ""
        award_offline_keepsake(
            character,
            keepsake_id=f"keepsake:lantern:{ending_key}",
            name=effect["keepsake"],
            description=f"走过《{tale.TITLE}》灯路留下的纪念信物：{effect['detail']}",
            subsystem="lantern",
            npc_name=guide_name,
            tags=["借一盏明天", "灯路", "纪念"],
        )
        notes.append("收藏 · " + effect["keepsake"])

    content = f"〔灯路 · {effect['title']}〕{effect['detail']}"
    if notes:
        content += "\n" + "　".join(notes)
    if travel.get("danger_note"):
        content += "\n" + travel["danger_note"]
    entry = {
        "message_id": uuid.uuid4().hex, "role": "system", "speaker": "系统", "content": content,
        "scene": target, "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    # Receipts stay small even on long saves. The endpoint re-reads the current
    # projection after commit rather than replaying a stale character snapshot.
    return {"entry": entry, "notes": notes, "revision": state["revision"], "save_revision": save_revision + 1}
