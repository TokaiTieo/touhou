"""Spoiler-free field notes, atlas pins and a rack of past editions."""

from backend.services.press import afterglow, rules
from backend.services.press.editions import ISSUES, LETTER, OPENING, TITLE
from backend.services.turn_service import absolute_hour, get_current_day, get_current_hour
from backend.services.waymarks import ledger, marks, signposts
from backend.services.world_economy_service import _scene_present_npc_names
from backend.utils.numbers import safe_float, safe_int


def cycle_of(character):
    return max(1, safe_int((character.get("campaign_state") or {}).get("cycle"), 1))


def scene(character):
    return (character.get("status") or {}).get("current_scene") or "博丽神社"


def blocked(character):
    if (character.get("status") or {}).get("is_dead"):
        return "请先接受救护或回溯存档，校样会替你留着。"
    if (character.get("active_duel") or {}).get("status") == "active":
        return "打完这场符卡对决再来校对吧。"
    return ""


def boundary(character, name):
    info = (character.get("relationship_boundaries") or {}).get(name) or {}
    if safe_float(info.get("cooldown_until_hour"), -1) >= absolute_hour(character):
        return "她想独处一会儿。先去别处走走，稍晚些再来吧。"
    return ""


def photo_calls(character):
    """Only flag an unvisited character once. Other exposures stay in the book."""
    try:
        archive = rules.read(character)["archive"]
    except ValueError:
        return []
    waiting = {}
    for plate in reversed(archive):
        if not plate.get("photos"):
            info = afterglow.invitation(plate)
            waiting.setdefault(info["actor"], info)
    return list(waiting.values())


def summary(character):
    incident = character.get("incident_state") or {}
    key = incident.get("id")
    if incident.get("status") != "active" or key not in ISSUES:
        return None
    try:
        page = rules.active(rules.read(character), key, cycle_of(character))
    except ValueError:
        # Never let a damaged optional journal stop ordinary travel or free actions.
        return None
    if not page:
        return None
    lead = ISSUES[key].leads[page["route"]]
    return {
        "key": key, "step": rules.stage(page), "lead": lead.title,
        "place": "" if page["inspected"] else lead.place,
        "witness": "" if page["interview"] else lead.witness,
    }


def context_line(character):
    info = summary(character)
    if info:
        page = rules.read(character)["active"]
        lead = ISSUES[info["key"]].leads[page["route"]]
        lines = [f"正在采访「{lead.title}」"]
        if page["inspected"]:
            lines.append(f"已在{lead.place}取证：{lead.trace}")
        if page["interview"]:
            lines.append(f"曾在{page['interview']}采访{lead.witness}：{lead.quote}（不代表目前在场）")
        if page["proved"]:
            lines.append(f"已查明：{lead.finding}，如何处理仍由玩家决定")
        return "；".join(lines)
    try:
        archive = rules.read(character)["archive"]
    except ValueError:
        return ""
    if archive:
        page = archive[-1]
        issue = ISSUES[page["key"]]
        return f"上一期勘误「{issue.headline}」已结案，{issue.decisions[page['decision']].ending}"
    return ""


def _printed(record):
    issue = ISSUES[record["key"]]
    lead = issue.leads[record["route"]]
    decision = issue.decisions[record["decision"]]
    pos = rules.NUMBERS[record["key"]]
    return {
        **{k: record[k] for k in ("key", "cycle", "route", "decision", "interview")},
        "photo": afterglow.invitation(record), "number": pos + 1, "letter": LETTER[pos], "headline": issue.headline,
        "lead": lead.title, "witness": lead.witness, "place": lead.place, "trace": lead.trace,
        "quote": lead.quote, "finding": lead.finding, "label": decision.label, "ending": decision.ending,
        "echo": decision.echo,
    }


def _annotate_places(character, archive):
    """Only printed issues have a consequence. Prior jobs stay playable across a reprint."""
    if not archive:
        return
    try:
        accepted = ledger.read(character)
    except ValueError:
        # A damaged optional journal must not lock the main story.
        return
    latest = marks.current_editions(archive)
    paired = signposts.raised(character, accepted)
    for page in archive:
        key = page["key"]
        place = ledger.KNOWN[f"{key}.{page['decision']}"]
        active = ledger.KNOWN[f"{key}.{latest[key]['decision']}"]
        story = place if place.id in accepted else active
        page["landmark"] = {
            **place._replace(pair=paired.get(key, ())).brief(), "active": active.view.title, "read": story.id,
            "stage": ledger.stage(accepted.get(story.id)),
        }


def removed_main(tasks, task_id):
    if not task_id or not tasks:
        return None
    if any(t.get("id") == task_id for field in ("active_tasks", "completed_tasks")
           for t in tasks.get(field, []) if isinstance(t, dict)):
        return None
    return next((t for t in reversed(tasks.get("removed_tasks", [])) if isinstance(t, dict)
                 and t.get("id") == task_id and t.get("removed_reason") == "user_deleted"), None)


def view(character, *, assist=False, tasks=None):
    state = rules.read(character)
    incident = character.get("incident_state") or {}
    key, cycle, here = incident.get("id"), cycle_of(character), scene(character)
    archive = [_printed(p) for p in reversed(state["archive"])]
    _annotate_places(character, archive)
    issued = next((p for p in archive if p["key"] == key and p["cycle"] == cycle), None)
    data = {
        "revision": character.get("state_revision", 0), "epoch": str(character.get("timeline_epoch") or ""),
        "current": here, "day": get_current_day(character), "hour": get_current_hour(character),
        "title": TITLE, "opening": OPENING, "incident": incident.get("title", ""), "key": key, "cycle": cycle,
        "blocked": blocked(character), "summary": summary(character), "colophon": rules.colophon(state["archive"]),
        "archive": archive, "step": "closed",
    }
    if key not in ISSUES:
        return data
    issue = ISSUES[key]
    data.update(number=rules.NUMBERS[key] + 1, headline=issue.headline, news=issue.news)
    if incident.get("status") != "active":
        data.update(
            path_title=incident.get("resolution_path_title"), next_title=incident.get("next_incident_title"),
            final=incident.get("final_chapter"), peace=incident.get("peace_mode"),
            banquet=bool((incident.get("banquet") or {}).get("available")
                         and not (incident.get("banquet") or {}).get("held")),
        )
        if issued:
            data.update(step="printed", printed=issued)
        return data
    deleted = removed_main(tasks, incident.get("completion_task_id"))
    if deleted:
        data.update(step="recover", task=deleted.get("name") or incident["title"])
        return data
    page = rules.active(state, key, cycle)
    data.update(
        step=rules.stage(page),
        leads=[{"title": lead.title, "place": lead.place, "witness": lead.witness} for lead in issue.leads],
    )
    if not page:
        return data
    lead = issue.leads[page["route"]]
    data.update(
        route=page["route"], trace=lead.trace if page["inspected"] else "",
        interview=page["interview"], quote=lead.quote if page["interview"] else "",
        nearby=not page["interview"] and lead.witness in _scene_present_npc_names(character, here),
    )
    if data["step"] == "prove":
        data["puzzle"] = {"kind": issue.kind, "question": lead.question, "pieces": lead.pieces, "hint": lead.hint}
        if assist:
            data["puzzle"]["example"] = list(lead.answer)
    if page["proved"]:
        data.update(finding=lead.finding, decisions=[d.label for d in issue.decisions])
    return data
