"""Travel perks are derived from earned pages; reading a map never grants one."""

from copy import deepcopy
from unittest import TestCase

from backend.services.kites.album import TAILS
from backend.services.lantern import story, tale
from backend.services.outings import puzzle
from backend.services.outings.postcards import CARDS
from backend.services.press.editions import ISSUES
from backend.services.press.presentation import view as press_page
from backend.services.soundwalk import game
from backend.services.waymarks import marks
from backend.services.waymarks.places import APPROACHES, EDITION, SITES, TRAIL
from backend.services.world_economy_service import REGION_GROUPS, preview_travel
from tests.unit.test_lantern_story import play


def edition(key, face, cycle=1, route=0):
    return {"key": key, "route": route, "cycle": cycle, "decision": face, "interview": "这里有人。"}


def traveller(*pages):
    return {"life_state": {"press": {"version": 1, "active": None, "archive": list(pages)}},
            "time": {"current_day": 1, "current_hour": 10}, "status": {"current_scene": "雾之湖"}}


class LandscapeTests(TestCase):
    def test_every_site_has_a_distinct_home_and_every_decision_a_distinct_view(self):
        self.assertEqual(set(EDITION), set(ISSUES))
        self.assertEqual({s.scene for s in SITES.values()}, set(REGION_GROUPS))
        self.assertEqual(len(SITES), len(REGION_GROUPS))
        views = [face for site in SITES.values() for face in site.faces]
        self.assertEqual(len({f.title for f in views}), len(views))
        self.assertEqual(len({f.detail for f in views}), len(views))
        for key, issue in ISSUES.items():
            for i, action in enumerate(issue.decisions):
                for route in (0, 1):
                    c = traveller(edition(key, i, route=route))
                    original = deepcopy(c)
                    place = marks.places(c)[EDITION[key].scene]
                    self.assertIn(action.label, place.source)
                    self.assertEqual(place.face, i)
                    self.assertEqual(place.view.direction, ("arrive", "leave")[i])
                    self.assertEqual(original, c)

    def test_import_reordering_ng_plus_and_incomplete_pages(self):
        for key in EDITION:
            a, b = edition(key, 0, 9), edition(key, 1, 2)
            for first, second in ((a, b), (b, a)):
                self.assertEqual(marks.places(traveller(first, second))[EDITION[key].scene].face, 0)
        sample = traveller(edition("touhou_rift", True))
        sample["life_state"].update(soundwalk=[], outings={}, kites={"x": 0}, lantern_trail="bad")
        self.assertFalse(marks.places(sample))
        sample["life_state"]["press"] = traveller(edition("touhou_rift", 0))["life_state"]["press"]
        self.assertEqual(list(marks.places(sample)), ["人间之里"])

    def test_only_already_printed_places_are_revealed_and_old_chapters_keep_their_acceptances(self):
        self.assertFalse(press_page(traveller())["archive"])
        for key, site in EDITION.items():
            c = traveller(edition(key, 1, 3), edition(key, 0, 1))
            untouched = deepcopy(c)
            historical, current = [p["landmark"] for p in press_page(c)["archive"]]
            self.assertEqual(c, untouched)
            self.assertEqual(current["read"], key + ".1")
            self.assertEqual(historical["title"], site.faces[0].title)
            self.assertEqual(historical["active"], site.faces[1].title)
            self.assertEqual(historical["read"], current["id"])
            c["world_state"] = {"waybook": {key + ".0": {"pick": 1, "at": 9}}}
            then, now = [p["landmark"] for p in press_page(c)["archive"]]
            self.assertEqual(then["read"], key + ".0")
            self.assertEqual(then["stage"], "seek")
            self.assertEqual(now["stage"], "choose")
            c["world_state"]["waybook"] = []
            self.assertFalse(any("landmark" in p for p in press_page(c)["archive"]))

    def test_four_approaches_only_when_actually_taken_and_never_overwritten(self):
        for key, sources in APPROACHES.items():
            target = TRAIL[key].scene
            for i, start in enumerate(sources):
                self.assertIn(start, REGION_GROUPS)
                self.assertNotEqual(start, target)
                c = {}
                self.assertIsNone(marks.projected_discovery(c, "未知", target))
                mark = marks.projected_discovery(c, start, target)
                self.assertEqual(c, {})
                self.assertEqual(mark.face, i)
                self.assertEqual(mark, marks.discover(c, start, target))
                self.assertIsNone(marks.discover(c, sources[1-i], target))
                self.assertEqual(marks.places(c)[target], mark)

    def test_arrival_and_departure_do_not_stack_or_reward_standing_still(self):
        to = "人间之里"
        c = traveller(edition("touhou_rift", 0), edition("scarlet_mist_echo", 1))
        c["status"]["current_scene"] = "红魔馆"
        plain = {**c, "life_state": {}}
        same = preview_travel(c, "红魔馆")
        self.assertEqual(same, {"minutes": 0, "fatigue": 0, "pollution": 0})
        start = deepcopy(c)
        road, normal = preview_travel(c, to), preview_travel(plain, to)
        self.assertEqual(road["way_help"], "双向时刻亭")
        self.assertEqual(road["fatigue"], normal["fatigue"] - 1)
        self.assertGreaterEqual(road["fatigue"], 0)
        self.assertEqual(c, start)
        self.assertEqual(road["way_saved"], 1)
        limit = 100 - normal["fatigue"] + 0.5
        self.assertEqual(preview_travel({**c, "player_state": {"疲劳": limit}}, to)["way_saved"], 0.5)
        self.assertNotIn("way_help", preview_travel({**c, "gm_mode": True}, to))
        self.assertNotIn("way_help", preview_travel({**c, "player_state": {"疲劳": 100}}, to))

    def test_first_real_postcard_determines_the_shop_window(self):
        pages = {}
        state = {"version": 1, "pages": pages, "active": None}
        c = {"life_state": {"outings": state}}
        for key, face, hour in (("rain", 0, 35), ("coin", 1, 12)):
            pages[key] = {"origin": "博丽神社", "detour": None, "start": 8, "answer": face,
                          "end": 9, "met": {"scene": "博丽神社", "at": 10}}
            if key == "rain":
                self.assertEqual(marks.places(c), {})
            pages[key]["postcard"] = {"at": hour, "scene": CARDS[key][face].scene,
                                      "moves": puzzle.shortest(puzzle.deal(key, face))}
            self.assertEqual(marks.places(c)["雾雨魔法店"].face, face)

    def test_three_lamp_endings_persist_after_starting_another_run(self):
        for i, ending in enumerate(("home", "name", "relay")):
            steps = list(play(story.initial(), "paper", ("ledger", "bell"), "ledger",
                              "lamp", "letter" if i == 2 else "guided", ending))
            state = steps[-1][2]
            self.assertIn(ending, tale.ENDINGS)
            for step in (state, story.advance(state, "again")[0]):
                self.assertEqual(marks.places({"life_state": {"lantern_trail": step}})["雾之湖"].face, i)

    def test_song_encore_and_two_kite_endings(self):
        from tests.unit.test_soundwalk import SoundwalkTests

        for variant in (0, 1):
            s, here = game.initial(), "博丽神社"
            for v in (variant, 1 - variant):
                for _ in range(5):
                    s, here = SoundwalkTests().trip(s, here, v)
                s, _ = game.advance(s, s["origin"], "perform")
                self.assertEqual(marks.places({"life_state": {"soundwalk": s}})["妖怪之山"].face, variant)
            s, _ = game.advance(s, s["origin"], "perform")
            self.assertEqual(marks.places({"life_state": {"soundwalk": s}})["妖怪之山"].face, 2)

        kites = {}
        c = {"life_state": {"kites": kites}}
        for i, end in enumerate(("duel", "peace")):
            key = next(k for k, (_, outcome, _) in TAILS.items() if outcome == end)
            kites[key] = {"sent": "博丽神社"}
            if not i:
                self.assertFalse(marks.places(c))
            kites[key]["received"] = "魔法之森"
            self.assertEqual(marks.places(c)["神灵庙"].face, 2 * i)
