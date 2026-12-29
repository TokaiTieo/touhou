"""Read-only travel planner for the character's own world.

Forecasts use the ordinary schedule, the clock at arrival and confirmed
appointments. Incidents and spontaneous encounters only advance on a trip.
"""

from collections import defaultdict

from backend.services.companion_service import companion_summary
from backend.services.kites.album import summary as kite_summary
from backend.services.lantern.presentation import summary as lantern_summary
from backend.services.outings.presentation import summary as walk_summary
from backend.services.press.presentation import photo_calls, summary as press_summary
from backend.services.npc_schedule_service import (
    COMPANION_TRAVELING,
    WALKING_TOGETHER,
    scheduled_location,
    schedule_snapshot,
)
from backend.services.npc_simulation_service import forecast_runtime
from backend.services.relationship_dynamics_service import life_content
from backend.services.soundwalk.presentation import summary as sound_summary
from backend.services.turn_service import absolute_hour, get_current_day, get_current_hour
from backend.services.waymarks import marks as scenery, travel as roads, market
from backend.services.waymarks.presentation import summary as way_summary
from backend.services.world_economy_service import preview_travel


def _roster(character, registry):
    known = set()
    for source in (registry[0].values(), character.get("custom_npcs") or []):
        for record in source:
            if not isinstance(record, dict):
                continue
            name = record.get("name")
            if not isinstance(name, str) or not name or name in known:
                continue
            known.add(name)
            if record.get("dead") or record.get("active") is False:
                continue
            yield name, record.get("location_name") or record.get("location_id") or ""


def _schedule(character, roster, calendar, day, hour, *, departing=False):
    # Do not pretend an NPC deciding on a future surprise visit is a
    # guaranteed stationary destination for the player to travel to.
    tables = calendar.tables
    projected = {**character, "time": {"current_day": day, "current_hour": hour}}
    if departing:
        projected["npc_runtime"] = forecast_runtime(character, absolute_hour(projected), tables)
        projected["status"] = {**(character.get("status") or {}), "current_scene": None}
    cast = defaultdict(list)
    for name, home in roster:
        scene, note = scheduled_location(name, hour, home, projected, tables=tables, shifts=calendar.shifts)
        if departing and note == WALKING_TOGETHER:
            cast[None].append(name)
        elif departing and note == COMPANION_TRAVELING:
            cast["__companion__"].append(name)
        else:
            cast[scene].append(name)
    return cast


def _meetings(character):
    by_scene = defaultdict(list)
    now = absolute_hour(character, default_hour=8.0)
    for item in (character.get("life_state") or {}).get("appointments", []):
        if not isinstance(item, dict) or item.get("status") != "scheduled":
            continue
        hour = item.get("hour")
        if type(hour) not in (float, int) or not now <= hour + 2 < float("inf"):
            continue
        if not item.get("npc_name") or not item.get("scene"):
            continue
        by_scene[item["scene"]].append({
            "name": item["npc_name"], "day": int(hour // 24) + 1, "hour": hour % 24,
            "remaining": round(hour + 2 - now, 4),
        })
    return by_scene


def _entered(records, item):
    for key in (item["name"], item["id"]):
        visit = records.get(key)
        if isinstance(visit, dict) and (visit.get("status") == "entered" or visit.get("first_visited")):
            return True
    return False


def _back_soon(locations, departures, here, day, hour):
    """Reuse the 30/60-minute forecasts for guests who will arrive here first."""
    missed, reachable = set(), set()
    for place in locations:
        missed.update(place["leaving"])
        reachable.update(place["expected"])
        if "shortcut" in place:
            reachable.update(place["shortcut"]["expected"])
    missed.difference_update(reachable)
    returns = {}
    for (then, at), cast in sorted(departures.items()):
        minutes = round(((then - day) * 24 + at - hour) * 60)
        if minutes in (30, 60):
            for name in cast.get(here, ()):
                if name in missed and name not in returns:
                    returns[name] = {"day": then, "hour": at, "minutes": minutes}
    return returns


def travel_atlas(character, catalog):
    """One registry read and one schedule pass per distinct arrival time."""
    tables = schedule_snapshot()
    roster = list(_roster(character, tables.registry))
    day, hour = get_current_day(character), get_current_hour(character)
    current = (character.get("status") or {}).get("current_scene") or "博丽神社"
    calendar = market.Calendar(character, tables)
    present = _schedule(character, roster, calendar, day, hour)
    by_arrival = {(day, hour): present}
    activities = defaultdict(list)
    for option in life_content()["activities"]:
        if option.get("scene"):
            activities[option["scene"]].append(option["title"])
    meetings = _meetings(character)
    entered = character.get("unlocked_locations") or {}
    marks = scenery.places(character)
    links = roads.routes(character)
    from_here = {(r["b"] if r["a"] == current else r["a"]): r for r in links if current in (r["a"], r["b"])}

    def forecast(scene, via=None):
        estimate = preview_travel(character, scene, marks=marks, waymark=via, calendar=calendar)
        when = (estimate.get("arrival_day", day), estimate.get("arrival_hour", hour))
        if when not in by_arrival:
            by_arrival[when] = _schedule(character, roster, calendar, *when, departing=True)
        expected = list(by_arrival[when].get(scene, []))
        companions = by_arrival[when].get(None, [])
        for partner in by_arrival[when].get("__companion__", []):
            if partner not in expected:
                expected.append(partner)
        appointments = [
            {**event, "late": event["remaining"] * 60 < estimate["minutes"]}
            for event in meetings.get(scene, [])
        ]
        return {
            **estimate, "expected": expected, "leaving": [n for n in present.get(scene, []) if n not in expected],
            "meetings": appointments, **({"together": companions[0]} if companions else {}),
        }

    places = []
    for item in catalog["locations"]:
        scene = item["name"]
        discovery = scenery.projected_discovery(character, current, scene)
        place = {
            **item, **forecast(scene), "visited": scene == current or _entered(entered, item),
            "activities": activities.get(scene, []),
            **({"landmark": marks[scene].sign()} if scene in marks else {}),
            **({"discovery": True} if discovery else {}),
        }
        if scene in from_here:
            link = from_here[scene]
            place["shortcut"] = {**forecast(scene, link["id"]), "link": link}
        places.append(place)
    return {
        "current": current, "day": day, "hour": hour, "regions": catalog["regions"], "locations": places,
        "revision": character.get("state_revision", 0), "epoch": str(character.get("timeline_epoch") or ""),
        "companion": companion_summary(character),
        "waymarks": way_summary(character, marks), "roads": links,
        "back_soon": _back_soon(places, by_arrival, current, day, hour),
        "kites": kite_summary(character),
        "outings": walk_summary(character), "press": press_summary(character), "photo_calls": photo_calls(character),
        "lantern": lantern_summary(character), "soundwalk": sound_summary(character),
        "dead": bool((character.get("status") or {}).get("is_dead")),
        "duel": (character.get("active_duel") or {}).get("status") == "active",
    }
