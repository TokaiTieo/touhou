"""The same lead and same save can grow two different places, without a silent write."""

from tests.integration.traveller import ATLAS, RouteAPICase
from backend import world_manager as storage


class LivingMapTests(RouteAPICase):
    def books(self):
        from tests.integration.test_choice_points import ChoicePointTests
        from tests.integration.test_press_api import PressAPITests

        books = (PressAPITests(), ChoicePointTests())
        for book in books:
            book.client, book.headers, book.cid = self.client, self.headers, self.cid
        return books

    def test_same_letter_different_village_after_chapter_change(self):
        press, saves = self.books()
        press.prove(0)
        marker = saves.post("create", saves.point("落印前"))["snapshot"]["snapshot_id"]
        before = self.cid
        routes = []
        for i, name in enumerate(("双向时刻亭", "纸门灯")):
            with self.subTest(i=i):
                if i:
                    self.cid = press.cid = saves.post("restore", {
                        "character_id": before, "snapshot_id": marker, "branch": True, "branch_name": "私信",
                        "operation_id": "private-village",
                    })["character_id"]
                press.act("issue", pick=i)
                press.incident("start_next")
                self.assertEqual(self.read(ATLAS)["current"], "人间之里")
                outgoing = self.trip("雾之湖")["travel"]
                plan = self.read(ATLAS)
                place = next(p for p in plan["locations"] if p["name"] == "人间之里")
                self.assertEqual(place["landmark"]["title"], name)
                self.assertEqual(place["landmark"]["direction"], ("arrive", "leave")[i])
                incoming = self.trip("人间之里")["travel"]
                self.assertIn(name, incoming["travel_note"])
                self.assertEqual(place["fatigue"], incoming["fatigue_delta"])
                self.assertEqual(place.get("way_help"), incoming.get("way_help"))
                routes.append([bool(x.get("way_help")) for x in (outgoing, incoming)])
                path = storage.get_characters_dir() / f"{self.cid}.json"
                saved = path.read_bytes()
                self.reopen()
                self.assertEqual(self.read(ATLAS)["current"], "人间之里")
                self.assertTrue(saved == path.read_bytes())
        self.assertEqual(routes, [[False, True], [True, False]])
        self.cid = before
        village = next(p for p in self.read(ATLAS)["locations"] if p["name"] == "人间之里")
        self.assertEqual(village["landmark"]["title"], "双向时刻亭")

    def test_first_approach_survives_a_return_from_the_other_direction(self):
        forest = "魔法之森"

        def plan():
            return next(p for p in self.read(ATLAS)["locations"] if p["name"] == forest)

        first = plan()
        self.assertTrue(first["discovery"])
        self.assertNotIn("landmark", first)
        self.assertNotIn("first_paths", self.load().get("world_state", {}))
        actual = self.trip(forest)["travel"]
        self.assertEqual(first["fatigue"], actual["fatigue_delta"])
        self.assertIn("纸签林", actual["travel_note"])
        self.assertNotIn("way_help", actual)
        self.trip("雾雨魔法店")
        again = plan()
        self.assertNotIn("discovery", again)
        self.assertEqual(again["landmark"]["title"], "纸签林")
        self.assertEqual(self.trip(forest)["travel"]["way_help"], "纸签林")
        self.reopen()
        self.assertEqual(plan()["landmark"]["title"], "纸签林")
