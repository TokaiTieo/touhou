"""Optional offline main quest. Reuse the active task, chapter and reward machinery."""

import uuid
from datetime import datetime

from backend.services.campaign_service import finalize_incident_history, publish_incident_clear
from backend.services.incident_service import (
    sync_incident_clues_from_press,
    sync_incident_from_tasks,
    sync_investigation_stage,
)
from backend.services.life_simulation_service import ensure_life_state, record_experience, sync_completed_events
from backend.services.offline_memory_keepsakes import award_offline_keepsake, record_offline_memory
from backend.services.onboarding_service import advance_onboarding
from backend.services.press import presentation, rules
from backend.services.press.editions import ISSUES
from backend.services.turn_service import apply_task_updates
from backend.services.world_economy_service import _scene_present_npc_names
from backend.utils.numbers import safe_float, safe_int


class StaleEdition(ValueError):
    pass


def _resolve(character, tasks, incident, state):
    page = state["archive"][-1]
    issue = ISSUES[page["key"]]
    lead, decision = issue.leads[page["route"]], issue.decisions[page["decision"]]
    task = {
        "action": "complete", "task_id": incident["completion_task_id"],
        "info": f"《明日勘误》· {lead.title}。{lead.finding}{decision.ending}",
    }
    if not apply_task_updates(tasks, [task], "press"):
        raise StaleEdition("主线任务已变动，请重新查阅线索。")
    result = {}
    resolved = sync_incident_from_tasks(character, tasks, result, resolution_path=decision.path)
    if resolved.get("status") != "resolved" or resolved.get("resolution_path") != decision.path:
        raise StaleEdition("这期异变已换版，请重新查看记录。")
    sync_completed_events(character, tasks)
    # The profile codex counts clears. Do not change it before the save bundle commits.
    finalize_incident_history(character, result, publish=False)
    changes = [f"{name} {value:+g}" for name, value in result.get("player_state_delta", {}).items()]
    if result.get("incident_resolution", {}).get("reputation"):
        changes.append("博丽神社声望 +5")
    return " · ".join([resolved["resolution_path_title"], *changes])


def after_commit(character):
    publish_incident_clear(character["incident_state"])


def settle(character, *, tasks, revision, epoch, key, command, pick=None, order=None):
    if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
        raise StaleEdition("存档已有变化，请看最新一版。")
    reason = presentation.blocked(character)
    if reason:
        raise ValueError(reason)
    # Retire migration markers and check for intervening free actions before touching a case.
    incident = sync_incident_from_tasks(character, tasks)
    if (incident.get("id") != key or key not in ISSUES or incident.get("status") != "active"
            or incident.get("rewards_claimed") or incident.get("peace_mode")):
        raise StaleEdition("这一章已经结束或没有对应的校样。")
    task_id = incident.get("completion_task_id")
    if command == "recover":
        deleted = presentation.removed_main(tasks, task_id)
        if not deleted or pick is not None or order is not None:
            raise ValueError("当前没有可找回的主线。")
        tasks["removed_tasks"].remove(deleted)
        deleted.pop("removed_at", None)
        deleted.pop("removed_reason", None)
        tasks.setdefault("active_tasks", []).append(deleted)
        tasks["active_tasks"].sort(key=lambda t: safe_int(t.get("priority"), 100))
        return _receipt(character, revision, key, command, presentation.scene(character),
                        f"已找回本章主线「{deleted.get('name') or incident['title']}」。")
    if not task_id or not any(t.get("id") == task_id for t in tasks.get("active_tasks", [])):
        raise StaleEdition("没有找到这期的主线任务，请先核对存档和线索。")
    here, cycle = presentation.scene(character), presentation.cycle_of(character)
    present = _scene_present_npc_names(character, here) if command == "interview" else set()
    state, detail = rules.advance(
        rules.read(character), key=key, cycle=cycle, command=command, here=here,
        present=present, pick=pick, order=order,
    )
    note = ""
    page = state["active"]
    if command == "interview":
        lead = ISSUES[key].leads[page["route"]]
        name = lead.witness
        reason = presentation.boundary(character, name)
        if reason:
            raise ValueError(reason)
        record_experience(character, f"press:{cycle}:{key}", ISSUES[key].headline, [name], here, detail)
        record_offline_memory(
            character,
            npc_name=name,
            source_event_id=f"offline:press:interview:{cycle}:{key}:{page['route']}",
            summary=f"《明日勘误》采访「{ISSUES[key].headline} · {lead.title}」：玩家在{here}向{name}当面取证，{detail}",
            subsystem="press",
            tags=["明日勘误", "采访", "线索", ISSUES[key].headline],
            importance=7,
        )
    ensure_life_state(character)["press"] = state
    advance_onboarding(character, "incident")
    if command == "issue":
        sync_incident_clues_from_press(character, incident, None)
        note = _resolve(character, tasks, incident, state)
        published = state["archive"][-1]
        issue = ISSUES[published["key"]]
        lead = issue.leads[published["route"]]
        decision = issue.decisions[published["decision"]]
        record_offline_memory(
            character,
            npc_name=lead.witness,
            source_event_id=f"offline:press:issue:{cycle}:{published['key']}:{published['route']}:{published['decision']}",
            summary=f"《明日勘误》正式刊印「{issue.headline} · {lead.title}」：{decision.ending}（由{lead.witness}作证核实）",
            subsystem="press",
            tags=["明日勘误", "特刊", "异变", issue.headline],
            importance=8,
        )
        award_offline_keepsake(
            character,
            keepsake_id="keepsake:press:edition",
            name="《明日勘误》铅字特刊",
            description=f"亲手校样付印的《明日勘误》纪念特刊，留存着「{issue.headline}」的真相与铅印墨香。",
            subsystem="press",
            npc_name=lead.witness,
            tags=["明日勘误", "特刊", "书籍"],
        )
    elif page:
        # Floors keep any stronger progress already achieved through free actions.
        sync_incident_clues_from_press(character, incident, page)
        facts = int(page["inspected"]) + bool(page["interview"])
        progress = 85 if page["proved"] else (0, 25, 55)[facts]
        incident["investigation_progress"] = max(safe_float(incident.get("investigation_progress")), progress)
        sync_investigation_stage(incident)

    return _receipt(character, revision, key, command, here, detail, note)


def _receipt(character, revision, key, command, here, detail, note=""):
    entry = {
        "message_id": uuid.uuid4().hex, "role": "system", "speaker": "系统",
        "content": f"〔勘误 · {ISSUES[key].headline}〕{detail}" + ("\n" + note if note else ""),
        "scene": here, "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(entry)
    return {"revision": revision + 1, "entry": entry, "note": note, "command": command, "key": key}
