"""A shared site earns a return path only from two different real reunions."""

from copy import deepcopy
from unittest import TestCase

from backend.services.waymarks import ledger, marks, presentation
from backend.services.waymarks.places import EDITION
from backend.services.world_economy_service import preview_travel
from tests.unit.test_waymark_markets import ready
from tests.unit.test_waymarks import edition, traveller


def two_turns(key):
    char = traveller(edition(key, 0), edition(key, 1, 2))
    char["time"].update(current_day=2, current_hour=17)
    char["world_state"] = {"waybook": {
        key + ".0": ready(ledger.KNOWN[key + ".0"], 0, "wind"),
        key + ".1": ready(ledger.KNOWN[key + ".1"], 0, "shade"),
    }}
    return char


class SignpostTests(TestCase):
    def test_both_routes_shown_only_after_two_visits_to_the_same_place(self):
        endings = set()
        for key, site in EDITION.items():
            char = two_turns(key)
            before = deepcopy(char)
            active = marks.places(char)[site.scene]
            self.assertEqual(active.brief()["direction"], "both")
            self.assertEqual(marks.way_help({site.scene: active}, "别处", site.scene), site.faces[1].title)
            self.assertEqual(marks.way_help({site.scene: active}, site.scene, "别处"), site.faces[1].title)
            current, old = presentation.view(char)["rows"]
            self.assertEqual(current["post"], old["post"])
            self.assertCountEqual(current["post"]["guests"], [current["route"]["guest"], old["route"]["guest"]])
            endings.add(current["post"]["story"])
            self.assertEqual(char, before)
            char["time"]["current_hour"] = 15
            self.assertEqual(marks.places(char)[site.scene].brief()["direction"], "leave")
            char["time"]["current_hour"] = 17
            del char["world_state"]["waybook"][key + ".1"]["visit"]
            self.assertEqual(marks.places(char)[site.scene].brief()["direction"], "leave")
            self.assertFalse(any("post" in row for row in presentation.view(char)["rows"]))
        self.assertEqual(len(endings), 12)

    def test_maximum_one_point_even_when_both_ends_are_two_way_and_bad_books_do_not_pay(self):
        key = "touhou_rift"
        char = two_turns(key)
        other = two_turns("scarlet_mist_echo")
        char["world_state"]["waybook"].update(other["world_state"]["waybook"])
        char["life_state"]["press"]["archive"].extend(other["life_state"]["press"]["archive"])
        char["status"]["current_scene"] = "红魔馆"
        plain = {**char, "world_state": {}, "life_state": {}}
        forecast = preview_travel(char, "人间之里")
        self.assertEqual(forecast["way_help"], "纸门灯")
        self.assertEqual(forecast["fatigue"], preview_travel(plain, "人间之里")["fatigue"] - 1)
        self.assertEqual(forecast["way_saved"], 1)
        char["world_state"]["waybook"][key + ".1"]["visit"] = "bad"
        self.assertEqual(marks.places(char)["人间之里"].brief()["direction"], "leave")
        self.assertEqual(preview_travel(char, "人间之里")["way_help"], "无扣长窗")

    def test_three_lantern_pages_keep_the_first_two_tokens_regardless_of_read_order(self):
        from backend.services.lantern import story
        from tests.unit.test_lantern_story import play

        char = traveller()
        state = story.initial()
        for end in ("name", "home", "relay"):
            crossing = "letter" if end == "relay" else "guided"
            state = list(play(state, "paper", ("ledger", "bell"), "ledger", "lamp", crossing, end))[-1][2]
            state = story.advance(state, "again")[0]
        char["life_state"]["lantern_trail"] = state
        char["time"].update(current_day=3, current_hour=10)
        book = {r: ready(ledger.KNOWN[r], 0, mode) for r, mode in
                (("lamp.2", "wind"), ("lamp.0", "shade"), ("lamp.1", "wind"))}
        book["lamp.2"]["visit"] = 56
        char["world_state"] = {"waybook": book}
        post = presentation.view(char)["rows"][0]["post"]
        self.assertEqual(post["guests"], [ledger.route(ledger.KNOWN[r], 0).guest for r in ("lamp.1", "lamp.0")])
        char["world_state"]["waybook"] = dict(reversed(book.items()))
        self.assertEqual(presentation.view(char)["rows"][0]["post"], post)
