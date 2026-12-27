"""Only compare choices actually made in both records. No other timeline is loaded into play."""

import json
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.waymarks.sketches import SKETCHES
from tests.integration.test_waymark_market import FairCase
from tests.integration.test_waymark_visits import FOREST, KEY


URL = "/api/ghost/waymarks/parallel"
SHOP = "雾雨魔法店"


class CompareJourneys(FairCase):
    def query(self, other, expected=200):
        url = {"character_id": self.cid, "other_id": other}
        response = self.client.get(URL, headers=self.headers, params=url)
        self.assertEqual(response.status_code, expected, response.text[:160])
        return response.json()

    def point(self):
        from tests.integration.test_choice_points import ChoicePointTests

        saves = ChoicePointTests()
        saves.client, saves.headers, saves.cid = self.client, self.headers, self.cid
        anchor = saves.post("create", saves.point("这句名字不能出现在画片里"))["snapshot"]["snapshot_id"]

        def restore():
            self.cid = saves.post("restore", {"character_id": saves.cid, "snapshot_id": anchor,
                "branch": True, "operation_id": "compare-evenings", "branch_name": "别放进风景里"})["character_id"]
            return saves.cid

        return restore

    def test_shared_sights_different_entrances_no_unchosen_person_no_writes(self):
        branch = self.point()
        self.trip(FOREST)
        self.act(KEY, "choose", pick=0)
        self.trip("博丽神社")
        original = branch()
        self.assertFalse(self.query(original)["scenes"])
        self.trip(SHOP)
        self.trip(FOREST)
        sheet, = self.query(original)["scenes"]
        self.assertEqual(sheet["scene"], FOREST)
        leaf, = sheet["leaves"]
        self.assertTrue(leaf["changed"])
        self.assertIn(SHOP, leaf["ours"]["cause"])
        self.assertEqual([leaf[k]["title"] for k in ("ours", "theirs")], ["萤粉篱笆", "纸签林"])
        self.assertNotIn("矢田寺成美", str(leaf))
        self.act("moss.1", "choose", pick=0)
        folder = storage.get_characters_dir()

        def files():
            return {p: p.read_bytes() for p in folder.rglob("*.json")}

        before = files()
        with patch.object(storage, "load_character", side_effect=AssertionError("A preview must not repair saves")):
            result = self.query(original)
            self.assertEqual(result, self.query(original))
        self.assertTrue(before == files())
        self.assertEqual(result["revision"], self.read()["revision"])
        self.assertEqual(result["other_day"], 1)
        leaves = result["scenes"][0]["leaves"]
        self.assertEqual([entry["kind"] for entry in leaves], ["风物", "指路"])
        for phrase in ("矢田寺成美", "露米娅"):
            self.assertIn(phrase, str(leaves[1]))
        for phrase in ("橙", "领结狛犬", "路牌前", "别放进风景里", "这句名字", "conversation_history",
                       "npc_memories", "profile", "snapshot", original, "character_id", self.cid):
            self.assertNotIn(phrase, str(result))

    def test_same_landscape_opposite_wind_no_new_lines_until_both_arrive(self):
        self.prepare()
        self.cross(KEY, FOREST)
        self.wait_for(KEY)
        self.act(KEY, "visit")
        self.find_guest("矢田寺成美")
        restore = self.point()
        self.act(KEY, "relay", pick=0)
        if self.read()["current"] != FOREST:
            self.trip(FOREST)
        self.trip(SHOP)
        original = restore()
        self.act(KEY, "relay", pick=1)
        sketch = SKETCHES["矢田寺成美"]
        prior = self.query(original)["scenes"][0]["leaves"]
        self.assertTrue(all(not leaf["changed"] for leaf in prior))
        self.assertNotIn(sketch.outbound, str(prior))
        self.assertNotIn(sketch.inbound, str(prior))
        if self.read()["current"] != SHOP:
            self.trip(SHOP)
        self.trip(FOREST)
        row, = self.query(original)["scenes"]
        difference, = [leaf for leaf in row["leaves"] if leaf["changed"]]
        self.assertEqual(difference["kind"], "顺风签")
        self.assertEqual(difference["ours"]["text"], sketch.inbound)
        self.assertEqual(difference["theirs"]["text"], sketch.outbound)

    def test_wrong_identifiers_pending_damaged_and_newer_saves_stay_untouched(self):
        other = self.create()
        args = {"character_id": self.cid, "other_id": other}
        self.assertEqual(self.client.get(URL, params=args).status_code, 403)
        self.query(self.cid, 400)
        self.query("unknown", 404)
        self.query("../unknown", 400)
        folder = storage.get_characters_dir()
        path = folder / f"{other}.json"
        journal = folder / "_transactions" / path.name
        journal.parent.mkdir(exist_ok=True)
        journal.write_text("{}", encoding="utf8")
        self.query(other, 503)
        self.assertEqual(journal.read_text(encoding="utf8"), "{}")
        journal.unlink()
        data = json.loads(path.read_bytes())
        for invalid, status in (({"world_id": "unrelated"}, 404), ({"character_id": self.cid}, 404),
                                ({"save_version": 999}, 409), ({"world_state": {"waybook": "torn"}}, 422)):
            payload = json.dumps({**data, **invalid}).encode()
            path.write_bytes(payload)
            self.query(other, status)
            self.assertEqual(path.read_bytes(), payload)
        path.write_bytes(b"{")
        self.query(other, 422)
        self.assertEqual(path.read_bytes(), b"{")
