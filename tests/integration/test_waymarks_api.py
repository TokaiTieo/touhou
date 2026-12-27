"""Real loaded travellers, parallel timelines and in-person encounters."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

from backend import world_manager as storage
from backend.services.waymarks import ledger
from tests.integration.traveller import ATLAS, RouteAPICase


class WaymarkCase(RouteAPICase):
    book_url = "/api/ghost/waymarks"
    player_name = "送信人"

    @staticmethod
    def row(page, key):
        return next(r for r in page["rows"] if r["id"] == key)

    def command(self, key, command, **kwargs):
        page = self.read()
        return {"operation_id": uuid4().hex, "character_id": self.cid, "epoch": page["epoch"],
                "revision": page["revision"], "key": key, "command": command, **kwargs}

    def send(self, data, status=200):
        response = self.client.post(self.book_url, json=data, headers=self.headers)
        self.assertEqual(response.status_code, status, response.text[:240])
        return response.json()

    def act(self, key, action, **kw):
        payload = self.command(key, action, **kw)
        reply = self.send(payload)
        self.assertEqual(reply["page"]["revision"], payload["revision"] + 1)
        self.assertEqual(reply["character"]["waymarks"], reply["page"]["summary"])
        self.assertNotIn("world_state", reply["character"])
        return self.row(reply["page"], key)

    def edition(self, face=0):
        from tests.integration.test_press_api import PressAPITests

        press = PressAPITests()
        press.client, press.headers, press.cid = self.client, self.headers, self.cid
        press.act("issue", pick=face, page=press.prove())
        if self.read()["current"] != "人间之里":
            self.trip("人间之里")
        return "touhou_rift." + str(face)

    def seek(self, key, pick=0):
        row = self.act(key, "choose", pick=pick)
        self.assertEqual(row["step"], "seek")
        guest = row["route"]["guest"]
        self.find_guest(guest)
        self.assertTrue(self.row(self.read(), key)["present"])
        return guest


class WaymarkEncounters(WaymarkCase):
    def test_first_delivery_across_a_real_snapshot_no_overwrite(self):
        from tests.integration.test_choice_points import ChoicePointTests

        saves = ChoicePointTests()
        saves.client, saves.headers, saves.cid = self.client, self.headers, self.cid
        key = self.edition()
        pid = self.cid
        source = self.row(self.read(), key)
        self.assertEqual(source["step"], "choose")
        self.assertEqual([r["guest"] for r in source["offers"]], ["上白泽慧音", "多多良小伞"])
        self.assertNotIn("河城荷取", str(source))
        self.assertNotIn("answer", source)
        anchor = saves.post("create", saves.point("只剩一块木条"))["snapshot"]
        original = None
        for pick in (0, 1):
            if pick:
                self.cid = saves.post("restore", {"character_id": pid, "snapshot_id": anchor["snapshot_id"],
                    "operation_id": "take-the-umbrella", "branch": True, "branch_name": "另一边"})["character_id"]
            guest = self.seek(key, pick)
            self.assertEqual(guest, source["offers"][pick]["guest"])
            self.assertEqual(self.reopen()["waymarks"]["waiting"], [guest])
            body = self.command(key, "meet")
            first = self.send(body)
            row = self.row(first["page"], key)
            self.assertIn(row["answer"], first["receipt"]["entry"]["content"])
            self.assertEqual(row["step"], "fold")
            self.assertNotIn("reunion", row)
            self.assertNotIn("news", row)
            once = self.load()
            self.assertEqual(self.send(body)["receipt"], first["receipt"])
            self.send(self.command(key, "meet"), 400)
            self.assertEqual(self.reopen()["waymarks"]["fold"], key)
            self.assertEqual(once, self.load())
            evidence = [m for m in once["npc_memories"][guest] if m.get("source_event_id") == f"offline:wayside:{key}:meet"]
            self.assertEqual(len(evidence), 1)
            self.assertEqual(evidence[0]["attribution_status"], "confirmed")
            self.assertIn(row["route"]["title"], evidence[0]["summary"])
            self.assertIn(guest, evidence[0]["summary"])
            if not pick:
                original = self.load()
        self.cid = pid
        self.assertEqual(original, self.load())
        self.assertEqual(self.row(self.read(), key)["route"]["destination"], "永远亭")

    def test_start_menu_resumes_real_plans_without_reading_or_revealing_other_choices(self):
        self.trip("魔法之森")
        self.assertNotIn("waymarks", storage._story_bookmarks(self.load()))
        key = "moss.0"
        self.seek(key)
        before = self.load()
        note = storage._story_bookmarks(before)["waymarks"]
        self.assertEqual(note, {"linked": 0, "waiting": 1, "fold": False, "visited": 0, "markets": 0,
                                "landmark": "纸签林"})
        self.assertEqual(before, self.load())
        self.act(key, "meet")
        self.assertTrue(storage._story_bookmarks(self.load())["waymarks"]["fold"])
        before["world_state"]["waybook"][key]["pick"] = False
        self.assertNotIn("waymarks", storage._story_bookmarks(before))

    def test_imported_branch_shows_both_dates_and_no_parent_identifiers(self):
        row = {"branch_origin": {"character_id": "other", "snapshot_id": "private"},
               "created_at": "2026-12-18T14:15:09.255", "imported_at": "2026-12-25T20:00:01.714"}
        self.assertEqual(storage._record_note(row), "分路 · 2026-12-18 14:15:09　导入 · 2026-12-25 20:00:01")
        self.assertEqual(storage._record_note({**row, "created_at": [], "imported_at": "bad"}), "")

    def test_real_road_discovery_and_delayed_retries(self):
        untouched = self.load()
        self.assertFalse(self.read()["rows"])
        self.assertTrue(self.read()["hints"])
        k = "moss.0"
        self.send(self.command(k, "choose", pick=0), 400)
        self.assertEqual(untouched, self.load())
        self.trip("魔法之森")
        self.assertEqual(self.row(self.read(), k)["title"], "纸签林")
        data = self.command(k, "choose", pick=0)
        for fake in [{"pick": True}, {"pick": 2}, {"destination": "月之都"}, {"guest": "上白泽慧音"}]:
            self.send({**data, **fake}, 422)
        self.send({**data, "epoch": "expired"}, 409)
        self.send({**data, "key": "moss.1"}, 400)
        self.trip("永远亭")
        self.send(data, 409)
        self.send(self.command(k, "choose", pick=0), 400)
        self.trip("魔法之森")
        choice = self.command(k, "choose", pick=0)
        with ThreadPoolExecutor(2) as executor:
            responses = list(executor.map(self.send, [choice, choice]))
        self.assertEqual(responses[0]["receipt"], responses[1]["receipt"])
        self.assertEqual(self.read()["revision"], choice["revision"] + 1)
        self.send({**choice, "pick": 1}, 409)
        self.send(self.command(k, "choose", pick=1), 400)
        self.find_guest("矢田寺成美")
        self.act(k, "meet")
        self.assertEqual(self.send(choice)["page"], self.read())

    def test_missing_person_duel_injury_and_privacy_keep_the_plan(self):
        key = self.edition(1)
        branch = self.act(key, "choose", pick=0)
        actor = branch["route"]["guest"]
        self.assertEqual(actor, "河城荷取")
        wrong = next(p for p in self.read(ATLAS)["locations"] if actor not in p["expected"] and p["minutes"])
        self.trip(wrong["name"])
        self.send(self.command(key, "meet"), 400)
        self.find_guest(actor)
        base = self.load()
        for field, value, word in (
            ("active_duel", {"status": "active"}, "符卡"),
            ("status", {**base["status"], "is_dead": True}, "救护"),
            ("relationship_boundaries", {actor: {"cooldown_until_hour": 500}}, "独处"),
        ):
            record = deepcopy(self.load())
            for name in ("active_duel", "status", "relationship_boundaries"):
                record[name] = deepcopy(base.get(name, {}))
            record[field] = value
            storage.save_character(self.cid, record)
            before = self.load()
            result = self.send(self.command(key, "meet"), 400)
            self.assertIn(word, result["detail"])
            self.assertEqual(before, self.load())

    def test_malformed_volumes_block_only_their_own_commands(self):
        self.trip("魔法之森")
        for broken in ([], {"missing": {}}, {"moss.0": {"pick": False, "at": 0}},
                       {"moss.0": {"pick": 0, "at": 1, "met": {"scene": "x", "at": 0}}},
                       {"moss.0": {"pick": 1, "at": 0}, "moss.1": {"pick": 1, "at": 0}}):
            bad = self.load()
            bad["world_state"]["waybook"] = broken
            storage.save_character(self.cid, bad)
            current = self.load()
            self.assertIsNone(self.reopen()["waymarks"])
            self.assertEqual(self.read(ATLAS)["current"], "魔法之森")
            response = self.client.get(self.book_url, headers=self.headers, params={"character_id": self.cid})
            self.assertEqual(response.status_code, 422)
            self.assertIn(ledger.DAMAGED, response.text)
            self.assertEqual(current, self.load())

    def test_fold_routes_are_exclusive_verified_and_retry_safe(self):
        from tests.unit.test_waymark_folds import solution

        for face, kind in enumerate(("wind", "shade")):
            if face:
                self.cid = self.create()
            key = self.edition(face)
            self.assertNotIn("diagram", self.row(self.read(), key))
            self.send(self.command(key, "join", folds=[0] * 5), 400)
            self.seek(key)
            row = self.act(key, "meet")
            solved = solution(row["diagram"], kind)
            before = self.load()
            data = self.command(key, "join", folds=solved)
            for changes, status in (({"folds": [0] * 5}, 400), ({"mode": kind}, 422), ({"folds": [True] * 5}, 422),
                                    ({"folds": solved[:-1]}, 422), ({"pick": 0}, 400), ({"epoch": "stale"}, 409)):
                self.send({**data, **changes}, status)
            self.assertEqual(before, self.load())
            r = self.send(data)
            self.assertEqual(r["page"], self.read())
            row = self.row(r["page"], key)
            self.assertNotIn("diagram", row)
            self.assertEqual((row["step"], row["link"]["mode"]), ("ride", kind))
            self.assertEqual(r["character"]["waymarks"]["linked"], 1)
            self.assertEqual(r["character"]["waymarks"]["fold"], "")
            self.assertNotIn("news", row)
            saved = self.load()
            self.assertEqual(saved["time"], before["time"])
            self.assertEqual(r, self.send(data))
            self.send(self.command(key, "join", folds=solved), 400)
            self.assertEqual(saved, self.load())
