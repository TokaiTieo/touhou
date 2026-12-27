"""Exact shift boundaries, no cloned actors or double-booking."""

import unittest
from unittest.mock import patch

from backend.services import npc_schedule_service as schedule
from backend.services.npc_simulation_service import simulate_offscreen_npcs
from backend.services.outings import rules
from backend.services.waymarks import visits
from tests.unit.test_travel_arrivals import traveller

GUEST = "博丽灵梦"
SHRINE = "博丽神社"
SITE = "step.0"
CAST = [{"id": "npc_reimu", "name": GUEST, "location_name": SHRINE}]


def open_road():
    c = traveller(10)
    c["time"]["current_day"] = 2
    c["world_state"] = {"waybook": {SITE: {
        "pick": 0, "at": 6, "met": {"scene": SHRINE, "at": 6},
        "link": {"mode": "wind", "at": 7}, "first": {"scene": SHRINE, "at": 8},
    }}}
    return c


class ShiftRules(unittest.TestCase):
    def test_hours_and_invalid_records(self):
        c = open_road()
        for absolute in (7, 8, 9, 31.75, 36, 42):
            self.assertFalse(visits.destination(c, GUEST, absolute))
        for absolute in (32, 35.75, 56, 59.75, 80):
            self.assertEqual(visits.destination(c, GUEST, absolute), SHRINE)
        record = c["world_state"]["waybook"][SITE]
        for value in (True, 11, 26, 36, 44, -1, "34"):
            record["visit"] = value
            self.assertFalse(visits.destination(c, GUEST, 34))
        record["visit"] = 33
        self.assertEqual(visits.destination(c, GUEST, 34), SHRINE)
        c["world_state"]["waybook"]["unknown"] = {}
        self.assertFalse(visits.destination(c, GUEST, 34))

    def test_prior_commitments_and_six_hour_simulation(self):
        c = open_road()

        def where():
            return schedule.scheduled_location(GUEST, c["time"]["current_hour"], SHRINE, c)

        self.assertEqual(where(), (SHRINE, schedule.WAYMARK_VISIT))
        c["life_state"]["outings"] = rules.advance(
            rules.initial(), key="coin", present={GUEST}, command="invite", here=SHRINE, now=34)[0]
        c["status"]["current_scene"] = "雾之湖"
        self.assertEqual(where(), ("雾之湖", schedule.WALKING_TOGETHER))
        c["agent_state"] = {"events": [{"status": "accepted", "actor_id": "npc_reimu",
                                      "scene": "红魔馆", "hour": 34, "kind": "invite"}]}
        self.assertEqual(where(), ("红魔馆", schedule.TRAVELLING_TO_MEET))
        c = open_road()
        c["world_state"]["waybook"][SITE]["link"]["mode"] = "shade"
        c["time"]["current_hour"] = 18
        self.assertEqual(where(), (SHRINE, schedule.WAYMARK_VISIT))
        self.assertFalse(simulate_offscreen_npcs(c, 0.5, npcs=CAST))
        c["time"].update(current_day=3, current_hour=0)
        self.assertTrue(simulate_offscreen_npcs(c, 0.5, npcs=CAST))

    def test_local_person_without_default_schedule_still_gets_the_post_label(self):
        c = open_road()
        actor = {"id": "npc_test", "name": "矢田寺成美", "location_name": "魔法之森"}
        rec = c["world_state"]["waybook"].pop(SITE)
        rec["first"]["scene"] = "魔法之森"
        c["world_state"]["waybook"]["moss.0"] = rec
        tables = schedule.schedule_snapshot()._replace(schedules={})
        with patch.object(schedule, "schedule_snapshot", return_value=tables):
            people = schedule.place_scheduled_npcs([actor], "魔法之森", 10, [actor], c)
        self.assertEqual([(p["name"], p.get("schedule_status")) for p in people],
                         [(actor["name"], schedule.WAYMARK_VISIT)])
        self.assertFalse(schedule.place_scheduled_npcs([actor], "人间之里", 10, [actor], c))
