"""A compact comparison of one traveller and their own manual save points."""

from backend import world_manager as storage
from tests.integration.test_waymark_market import FairCase

URL = "/api/ghost/waymarks/branches"


class ReadingChoices(FairCase):
    def points(self):
        from tests.integration.test_choice_points import ChoicePointTests

        saves = ChoicePointTests()
        saves.client, saves.headers, saves.cid = self.client, self.headers, self.cid
        return saves

    def save_as(self, label):
        points = self.points()
        return points.post("create", points.point(label))["snapshot"]["snapshot_id"]

    def test_read_reveals_only_actual_travel_decisions_and_changes_nothing(self):
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        self.assertEqual(self.client.get(URL, params={"character_id": "missing"}, headers=self.headers).status_code, 404)
        self.assertFalse(self.read(URL)["points"])
        original = self.save_as("入林之前")
        self.trip("魔法之森")
        before = self.save_as("迎面的人")
        self.act("moss.0", "choose", pick=0)
        after = self.save_as("留下木牌")
        path = storage.get_characters_dir() / (self.cid + ".json")
        files = self.points().rows()
        old = path.read_bytes()
        page = self.read(URL)
        self.assertEqual(page, self.read(URL))
        self.assertEqual(old, path.read_bytes())
        self.assertEqual(files, self.points().rows())
        self.assertEqual([r["id"] for r in page["points"]], [after, before, original])
        now, same, start = page["points"]
        self.assertEqual((start["day"], start["hour"], start["scene"]), (1, 8, "博丽神社"))
        self.assertEqual(now["changes"], [])
        self.assertEqual(same["changes"][0]["before"]["title"], "纸签林")
        self.assertIn("矢田寺成美", same["changes"][0]["now"]["detail"])
        self.assertNotIn("矢田寺成美", str(same["changes"][0]["before"]))
        self.assertIn("雾雨魔法店", start["changes"][0]["hint"])
        self.assertIsNone(start["changes"][0]["before"])
        for word in ("萤粉篱笆", "露米娅", "npc_memories", "conversation_history", "life_state", "profile", "tasks", "signature"):
            self.assertNotIn(word, str(page))
        self.assertEqual(start["changes"][0]["now"]["id"], "moss.0")
        fork = self.points().post("restore", {
            "character_id": self.cid, "snapshot_id": start["id"], "branch": True,
            "branch_name": "走过林间", "operation_id": "replay-branch-only",
        })
        first = self.cid
        self.cid = fork["character_id"]
        self.assertFalse(self.read(URL)["points"])
        self.trip("雾雨魔法店")
        self.trip("魔法之森")
        self.assertEqual(self.read()["rows"][0]["id"], "moss.1")
        self.cid = first
        self.assertEqual(old, path.read_bytes())
        self.assertEqual(page, self.read(URL))

    def test_mixed_markers_keep_a_market_and_teahouse_comparison(self):
        self.arrange()
        self.save_as("合摊之前")
        self.act("step.1", "pair", partner="moss.0")
        self.wait_for("step.1", market=True)
        self.act("step.1", "stamp")
        self.act("step.1", "share", pick=1)
        self.cross("step.1", "红魔馆")
        point = self.read(URL)["points"][0]
        self.assertEqual(point["label"], "合摊之前")
        self.assertIn("合印", str(point["changes"]))
        self.assertIn("净露凉茶", str(point["changes"]))
        self.assertIn("红魔馆", str(point["changes"]))
        self.assertNotIn("净露凉茶", str(point["changes"][0]["before"]))

    def test_wrong_owner_or_broken_copy_is_skipped_healthy_markers_still_open(self):
        good = self.save_as("健康节点")
        folder = storage.get_character_snapshots_dir(self.cid)
        foreign = self.create()
        owner = self.cid
        self.cid = foreign
        other = self.save_as("另一个旅人的私事")
        self.cid = owner
        filename = other + ".json"
        (folder / filename).write_bytes((storage.get_character_snapshots_dir(foreign) / filename).read_bytes())
        (folder / "manual-broken.json").write_text("{", encoding="utf8")
        bad = self.save_as("见不到的名字")
        path = folder / (bad + ".json")
        path.write_text(path.read_text(encoding="utf8").replace("博丽神社", "破损节点"), encoding="utf8")
        page = self.read(URL)
        self.assertEqual([p["id"] for p in page["points"]], [good])
        self.assertEqual(page["skipped"], 3)
        for name in ("另一个旅人的私事", "破损节点", "见不到的名字"):
            self.assertNotIn(name, str(page))
