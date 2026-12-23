import copy
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.lantern import presentation
from backend.services.life_simulation_service import life_context
from tests.integration.traveller import TravellerAPICase
from tests.unit.test_lantern_crossing import solutions

URL = "/api/ghost/lantern"


class LanternAPITests(TravellerAPICase):
    player_name = "渡口试灯"

    def setUp(self):
        super().setUp()
        value = storage.load_character(self.cid)
        value["status"]["current_scene"] = "博丽神社"
        value["time"].update(current_day=2, current_hour=23.5, anomaly_state="active", chapter_time_remaining=48)
        value["inventory_state"].update(currency=50, items=[], capacity=1)
        storage.save_character(self.cid, value)

    def read(self):
        response = self.client.get(URL, params={"character_id": self.cid}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def submit(self, **payload):
        return self.client.post(URL, json=payload, headers=self.headers)

    def request(self, page, choice, path=None):
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex,
                    revision=page["revision"], save_revision=page["save_revision"],
                    current=page["current"], epoch=page["epoch"],
                    choice=choice, path=path or [])

    def move(self, page, choice, path=None):
        payload = self.request(page, choice, path)
        response = self.submit(**payload)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertNotIn("conversation_history", data["character"])
        self.assertNotIn("life_state", data["character"])
        self.assertEqual(data["page"]["revision"], page["revision"] + 1)
        self.assertEqual(data["page"]["save_revision"], data["character"]["state_revision"])
        self.assertEqual(data["page"]["save_revision"], page["save_revision"] + 1)
        self.assertEqual(data["page"], self.read())
        self.assertEqual(data["character"]["lantern"]["stage"], data["page"]["stage"])
        self.assertEqual(data["character"]["status"]["current_scene"], data["page"]["current"])
        return data["page"]

    def test_unstarted_save_get_is_private_and_side_effect_free(self):
        before = storage.load_character(self.cid)
        self.assertNotIn("lantern_trail", before["life_state"])
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        page = self.read()
        self.assertEqual(storage.load_character(self.cid), before)
        self.assertEqual(page["stage"], "invitation")
        self.assertEqual([o["minutes"] for o in page["actions"]], [30, 60])
        for private in ("diaries", "relationship_progress", "command_receipts", "一桥万盏", "上白泽慧音"):
            self.assertNotIn(private, json.dumps(page, ensure_ascii=False))
        bad = self.request(page, "paper")
        self.assertEqual(self.client.post(URL, json=bad).status_code, 403)
        self.assertEqual(self.submit(**bad, currency=999).status_code, 422)
        self.assertEqual(self.submit(**{**bad, "path": [True]}).status_code, 422)
        self.assertEqual(self.submit(**{**bad, "path": [1] * 40}).status_code, 422)
        self.assertEqual(storage.load_character(self.cid), before)

    def test_choices_travel_at_midnight_and_commit_new_ending_only_once(self):
        page = self.read()
        page = self.move(page, "paper")
        self.assertEqual((page["day"], page["hour"], page["current"]), (3, 0, "人间之里"))
        self.assertEqual(storage.load_character(self.cid)["time"]["chapter_time_remaining"], 47.5)
        for choice in ("ledger", "bell"):
            page = self.move(page, choice)
        self.assertEqual([r["id"] for r in page["actions"]], ["ledger", "bell"])
        page = self.move(page, "ledger")
        self.assertEqual(page["speaker"], "上白泽慧音")
        self.assertEqual(page["current"], "命莲寺")
        saved = storage.load_character(self.cid)
        self.assertEqual(saved["relationship_progress"]["上白泽慧音"]["score"], 2)
        self.assertIn("只有亲口答应", life_context(saved, page["current"]))
        self.assertNotIn("小渡初生", life_context(saved, page["current"]))
        page = self.move(page, "lamp")
        self.assertEqual(page["current"], "雾之湖")
        chart = page["board"]
        path = next(path for path, step in solutions(chart) if step.letter)
        page = self.move(page, "cross", path)
        self.assertIn("铜铃", "".join(page["lines"]))
        self.assertIn("小灯抢先", "".join(page["lines"]))
        self.assertIn("relay", {r["id"] for r in page["actions"]})
        initial_score = storage.load_character(self.cid)["relationship_progress"]["博丽灵梦"]["score"]
        self.assertEqual(initial_score, 12)  # 外界迷途者出身的初始渊源
        payload = self.request(page, "relay")
        first = self.submit(**payload)
        self.assertEqual(first.status_code, 200, first.text)
        before = storage.load_character(self.cid)
        self.assertEqual(before["inventory_state"]["currency"], 80)
        self.assertEqual(before["relationship_progress"]["博丽灵梦"]["score"], initial_score + 4)
        self.assertIn("npc_reimu", before["life_state"]["diaries"])
        self.assertEqual(len(before["life_state"]["shared_experiences"]), 2)
        self.assertEqual(first.json(), self.submit(**payload).json())
        self.assertEqual(before, storage.load_character(self.cid))
        page = self.move(first.json()["page"], "visit")
        self.assertEqual(page["album"]["endings"][0]["keepsake"], "一张百家灯谱")
        self.assertEqual(page["current"], "人间之里")
        inv_items = storage.load_character(self.cid)["inventory_state"]["items"]
        self.assertEqual([item["name"] for item in inv_items], ["一张百家灯谱"])
        self.assertEqual(inv_items[0]["category"], "纪念信物")
        self.assertEqual(self.submit(**payload).json()["page"], page)
        page = self.move(page, "again")
        self.assertEqual(page["run"], 2)
        self.assertEqual(page["clues"], [])
        self.assertEqual(len(page["album"]["endings"]), 1)
        self.assertEqual(storage.load_character(self.cid)["inventory_state"]["currency"], 80)
        self.assertTrue(all(len(json.dumps(i["result"], ensure_ascii=False)) < 1024
                            for i in storage.load_character(self.cid)["command_receipts"]))

    def test_wrong_path_and_locked_ending_do_not_charge_or_overwrite(self):
        page = self.read()
        for choice in ("spark", "doll", "ticket", "doll", "voice"):
            page = self.move(page, choice)
        before = storage.load_character(self.cid)
        for invalid in ([], [0, 1], [20], [2, 2, 3], [0, -1, 4]):
            response = self.submit(**self.request(page, "cross", invalid))
            self.assertEqual(response.status_code, 400, response.text)
            self.assertEqual(before, storage.load_character(self.cid))
        page = self.move(page, "guided")
        self.assertEqual({r["id"] for r in page["actions"]}, {"home", "name"})
        before = storage.load_character(self.cid)
        self.assertEqual(self.submit(**self.request(page, "relay")).status_code, 400)
        self.assertEqual(before, storage.load_character(self.cid))
        page = self.move(page, "name")
        self.assertEqual(page["speaker"], "雾雨魔理沙")
        self.assertIn("爱丽丝", {w["name"] for w in page["album"]["witnesses"]})
        page = self.move(page, "visit")
        self.assertIn("阿澄", page["quote"])

    def test_reject_stale_or_conflicting_choice_and_resume_after_detour(self):
        original = self.read()
        request = self.request(original, "paper")
        with ThreadPoolExecutor(max_workers=3) as pool:
            retries = list(pool.map(lambda _: self.submit(**request), range(3)))
        self.assertEqual([r.status_code for r in retries], [200] * 3)
        self.assertEqual(len({r.json()["receipt"]["entry"]["message_id"] for r in retries}), 1)
        settled = storage.load_character(self.cid)
        self.assertEqual(len(settled["command_receipts"]), 1)
        self.assertEqual(self.submit(**{**request, "choice": "spark"}).status_code, 409)
        self.assertEqual(self.submit(**self.request(original, "spark")).status_code, 409)
        self.assertEqual(settled, storage.load_character(self.cid))
        before = self.read()
        detour = self.client.post("/api/ghost/travel", headers=self.headers,
            json={"character_id": self.cid, "target_scene": "白玉楼", "operation_id": uuid.uuid4().hex})
        self.assertEqual(detour.status_code, 200, detour.text)
        self.assertEqual(self.submit(**self.request(before, "ledger")).status_code, 409)
        away = self.read()
        self.assertTrue(away["away"])
        self.assertEqual(len(away["actions"]), 1)
        back = self.move(away, "return")
        self.assertEqual(back["current"], "人间之里")
        self.assertEqual(back["stage"], "search")
        self.assertEqual(back["clues"], [])

    def _trip(self, scene):
        response = self.client.post("/api/ghost/travel", headers=self.headers, json={
            "character_id": self.cid, "target_scene": scene, "operation_id": uuid.uuid4().hex,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["travel"]["moved"])

    def test_round_trip_back_to_same_place_expires_lantern_preview(self):
        preview = self.read()
        self._trip("人间之里")
        self._trip("博丽神社")
        before = storage.load_character(self.cid)
        self.assertEqual(before["status"]["current_scene"], preview["current"])
        self.assertNotEqual(before["time"]["current_day"], preview["day"])
        self.assertEqual(self.submit(**self.request(preview, "paper")).status_code, 409)
        self.assertEqual(before, storage.load_character(self.cid))
        fresh = self.read()
        self.assertEqual(fresh["save_revision"], before["state_revision"])
        self.move(fresh, "paper")

    def test_replayed_lantern_receipt_names_its_own_commit_after_normal_travel(self):
        request = self.request(self.read(), "paper")
        first = self.submit(**request).json()
        self._trip("雾之湖")
        current = storage.load_character(self.cid)
        replay = self.submit(**request).json()
        self.assertEqual(current, storage.load_character(self.cid))
        self.assertEqual(replay["receipt"], first["receipt"])
        self.assertEqual(replay["page"]["current"], "雾之湖")
        self.assertLess(replay["receipt"]["save_revision"], replay["page"]["save_revision"])
        self.assertEqual(replay["page"]["save_revision"], current["state_revision"])
        self.assertEqual(first["receipt"]["save_revision"], first["character"]["state_revision"])

    def test_lantern_steps_do_not_need_save_migration_on_next_read(self):
        before = storage.load_character(self.cid)
        with patch("backend.world_manager.write_upgrade_artifacts") as upgrade:
            page = self.move(self.read(), "paper")
            self.move(page, "ledger")
            saved = storage.load_character(self.cid)
            self.assertEqual(upgrade.call_count, 0)
        self.assertEqual(saved["state_revision"], before["state_revision"] + 2)
        self.assertEqual(len(saved["conversation_history"]), len(before["conversation_history"]) + 2)

    def test_snapshot_branches_preserve_exact_fork_and_diverge(self):
        page = self.read()
        for choice in ("spark", "bell", "doll"):
            page = self.move(page, choice)
        original = self.cid
        snapshot = storage.create_character_snapshot(original, storage.load_character(original), label="去找谁", force=True)
        future = self.move(page, "doll")
        self.assertEqual(future["current"], "雾雨魔法店")
        resp = self.client.post("/api/ghost/snapshots/restore", headers=self.headers, json={
            "character_id": self.cid, "snapshot_id": snapshot["snapshot_id"], "branch": True})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.cid = resp.json()["character_id"]
        fork = self.read()
        self.assertEqual(fork["clues"], page["clues"])
        self.assertEqual(fork["album"]["witnesses"], [])
        self.assertNotEqual(page["epoch"], fork["epoch"])
        self.assertEqual(self.submit(**self.request(page, "doll")).status_code, 409)
        other = self.move(fork, "bell")
        self.assertEqual(other["current"], "妖怪之山")
        self.assertEqual(other["witness"], "河城荷取")
        self.assertEqual(storage.load_character(original)["status"]["current_scene"], "雾雨魔法店")

    def test_death_and_active_duel_block_writes_even_for_valid_actions(self):
        page = self.read()
        for dead in (False, True):
            value = storage.load_character(self.cid)
            value["status"]["is_dead"] = dead
            value["active_duel"] = None if dead else {"status": "active", "opponent": "博丽灵梦"}
            storage.save_character(self.cid, value)
            before = storage.load_character(self.cid)
            self.assertTrue(self.read()["blocked"])
            self.assertEqual(self.read()["actions"], [])
            self.assertEqual(self.submit(**self.request(page, "paper")).status_code, 400)
            self.assertEqual(before, storage.load_character(self.cid))

    def test_stale_storage_conflict_leaves_no_partial_lantern_or_travel_state(self):
        payload = self.request(self.read(), "spark")
        before = storage.load_character(self.cid)
        tasks = storage.load_tasks(self.cid)
        with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError("另一回合刚提交")):
            conflict = self.submit(**payload)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(storage.load_character(self.cid), before)
        self.assertEqual(storage.load_tasks(self.cid), tasks)
        response = self.submit(**payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["page"]["current"], "魔法之森")
        self.assertEqual(response.json()["page"]["revision"], 1)

    def test_invalid_trail_never_prevents_normal_load_or_creates_new_rewards(self):
        save = storage.load_character(self.cid)
        save["life_state"]["lantern_trail"] = {"version": 2, "future": ["保留"]}
        storage.save_character(self.cid, save)
        before = copy.deepcopy(storage.load_character(self.cid))
        self.assertEqual(presentation.summary(before)["stage"], "invalid")
        response = self.client.get(URL, params={"character_id": self.cid}, headers=self.headers)
        self.assertEqual(response.status_code, 422)
        loaded = self.client.post("/api/ghost/load_character", headers=self.headers, json={"character_id": self.cid})
        self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()["lantern"]["stage"], "invalid")
        self.assertEqual(storage.load_character(self.cid)["life_state"], before["life_state"])

    def post_ready(self):
        page = self.read()
        for choice in ("paper", "ledger", "bell", "ledger", "lamp", "guided", "home", "visit"):
            page = self.move(page, choice)
        return page

    def test_unfollowed_bell_changes_future_encounters_and_diaries(self):
        page = self.post_ready()
        mail = {item["id"]: item for item in page["album"]["letters"]}
        self.assertEqual(set(mail), {"paper", "ledger", "bell"})
        self.assertEqual(mail["bell"]["source"], "未追的线索")
        self.assertNotIn("board", mail["bell"])
        self.assertNotIn("红美铃", json.dumps(page, ensure_ascii=False))
        self.assertEqual(self.submit(**self.request(page, "night.bell", [0])).status_code, 400)
        self.assertEqual(self.submit(**self.request(page, "letter.doll")).status_code, 400)
        opened = self.move(page, "letter.bell")
        self.assertEqual((opened["speaker"], opened["current"]), ("河城荷取", "妖怪之山"))
        self.assertIn("没来得及", opened["lines"][0])
        self.assertEqual({action["scene"] for action in opened["actions"]}, {"红魔馆", "地灵殿", ""})
        self.assertNotIn("古明地觉", json.dumps(opened, ensure_ascii=False))
        first = self.move(opened, "left")
        self.assertEqual((first["current"], first["speaker"]), ("红魔馆", "红美铃"))
        self.assertIn("守门铃", life_context(storage.load_character(self.cid), "红魔馆"))
        closed = self.move(first, "fold")
        self.assertEqual((closed["hour"], closed["current"]), (first["hour"], first["current"]))
        second = self.move(self.move(closed, "letter.bell"), "right")
        self.assertEqual((second["current"], second["speaker"]), ("地灵殿", "古明地觉"))
        mail = next(item for item in second["album"]["letters"] if item["id"] == "bell")
        self.assertEqual([item["name"] for item in mail["encounters"]], ["红美铃", "古明地觉"])
        saved = storage.load_character(self.cid)
        self.assertEqual(saved["inventory_state"]["currency"], 80)
        experiences = [e["id"] for e in saved["life_state"]["shared_experiences"]]
        self.assertIn("lantern:return:bell:left", experiences)
        self.assertIn("lantern:return:bell:right", experiences)
        for choice in ("fold", "letter.bell", "left"):
            second = self.move(second, choice)
        again = storage.load_character(self.cid)
        self.assertEqual(again["relationship_progress"]["红美铃"]["score"], saved["relationship_progress"]["红美铃"]["score"])
        self.assertEqual(again["life_state"]["shared_experiences"], saved["life_state"]["shared_experiences"])

    def test_paper_chart_works_off_site_and_never_transports_or_pays(self):
        page = self.post_ready()
        for choice in ("letter.ledger", "right", "fold", "again", "spark"):
            page = self.move(page, choice)
        self.assertEqual(page["stage"], "search")
        mail = next(item for item in page["album"]["letters"] if item["id"] == "ledger")
        self.assertEqual(mail["guide"], "博丽灵梦")
        self.assertFalse(mail["postscript"])
        chart = mail["board"]
        paths = list(solutions(chart))
        a = min((path for path, step in paths if not step.letter), key=len)
        b = min((path for path, step in paths if step.letter), key=len)
        before = storage.load_character(self.cid)
        for path in ([True], a[:-1], [a[0], a[-1]], [], a + a):
            self.assertIn(self.submit(**self.request(page, "night.ledger", path)).status_code, (400, 422))
        self.assertEqual(storage.load_character(self.cid), before)
        payload = self.request(page, "night.ledger", a)
        scored = self.submit(**payload)
        self.assertEqual(scored.status_code, 200, scored.text)
        self.assertEqual(scored.json(), self.submit(**payload).json())
        page = self.move(scored.json()["page"], "night.ledger", b)
        self.assertEqual((page["current"], page["stage"]), ("魔法之森", "search"))
        mail = next(item for item in page["album"]["letters"] if item["id"] == "ledger")
        self.assertEqual(mail["grade"]["stars"], 3)
        self.assertTrue(mail["postscript"])
        after = storage.load_character(self.cid)
        for field in ("time", "status", "inventory_state", "player_state", "relationship_progress"):
            self.assertEqual(after[field], before[field])
        self.assertEqual(self.submit(**self.request(page, "night.ledger", b)).status_code, 400)
        self.assertEqual(storage.load_character(self.cid), after)

    def test_earlier_finished_record_loads_letters_without_writing_then_folds_from_a_detour(self):
        self.post_ready()
        old = storage.load_character(self.cid)
        old["life_state"]["lantern_trail"].pop("post")
        storage.save_character(self.cid, old)
        page = self.read()
        self.assertEqual(len(page["album"]["letters"]), 3)
        self.assertNotIn("post", storage.load_character(self.cid)["life_state"]["lantern_trail"])
        self.move(page, "letter.ledger")
        detour = storage.load_character(self.cid)
        detour["status"]["current_scene"] = "雾之湖"
        storage.save_character(self.cid, detour)
        away = self.read()
        self.assertEqual([item["id"] for item in away["actions"]], ["return", "fold"])
        self.assertEqual(self.submit(**self.request(away, "left")).status_code, 400)
        closed = self.move(away, "fold")
        self.assertEqual((closed["current"], closed["stage"]), ("雾之湖", "afterword"))

    def test_lantern_travel_can_also_keep_a_calendar_appointment(self):
        from backend.services.life_simulation_service import create_appointment

        save = storage.load_character(self.cid)
        slot = create_appointment(save, "博丽灵梦", 3, 0, "人间之里")
        slot["status"] = "scheduled"
        storage.save_character(self.cid, save)
        page = self.move(self.read(), "paper")
        self.assertEqual((page["day"], page["hour"]), (3, 0))
        saved = storage.load_character(self.cid)
        self.assertEqual(saved["life_state"]["appointments"][0]["status"], "completed")
        self.assertIn("如约相见 · 博丽灵梦", saved["conversation_history"][-1]["content"])
        self.assertEqual(saved["life_state"]["shared_experiences"][-1]["id"], slot["id"])

    def test_night_warning_matches_server_and_accounts_for_gear(self):
        before = storage.load_character(self.cid)
        before["player_state"]["结界共鸣"] = 20
        before["player_state"]["疲劳"] = 20
        storage.save_character(self.cid, before)
        exposed = next(a for a in self.read()["actions"] if a["id"] == "spark")
        self.assertEqual(exposed["pollution"], 2)
        before["inventory_state"].update(items=[{"name": "轻便木屐", "quantity": 1}], equipped=["轻便木屐"])
        storage.save_character(self.cid, before)
        page = self.read()
        equipped = next(a for a in page["actions"] if a["id"] == "spark")
        self.assertEqual(exposed["fatigue"] - equipped["fatigue"], 2)
        self.assertEqual(equipped["arrival_day"], 3)
        self.assertEqual(equipped["arrival_hour"], 0.5)
        self.move(page, "spark")
        arrival = storage.load_character(self.cid)["player_state"]
        self.assertEqual(arrival["疲劳"], 20 + equipped["fatigue"])
        self.assertEqual(arrival["异变污染"], before["player_state"]["异变污染"] + equipped["pollution"])

    def test_roadside_letters_dont_consume_the_new_main_story(self):
        page = self.move(self.post_ready(), "again")
        self.assertEqual(page["stage"], "invitation")
        mail = {item["id"]: item for item in page["album"]["letters"]}
        self.assertEqual(mail["paper"]["minutes"], 0)
        self.assertEqual(mail["bell"]["minutes"], 60)
        page = self.move(page, "letter.paper")
        self.assertIsNone(page["guide"])
        self.assertIn("博丽灵梦的来信", life_context(storage.load_character(self.cid), "博丽神社"))
        # Already looking into one letter: a different one must wait.
        self.assertEqual(self.submit(**self.request(page, "letter.bell")).status_code, 400)
        page = self.move(self.move(page, "left"), "fold")
        self.assertEqual((page["stage"], page["away"]), ("invitation", True))
        for choice in ("return", "spark", "ticket", "doll", "doll", "voice"):
            page = self.move(page, choice)
        self.assertEqual(page["stage"], "crossing")
        chart = page["board"]
        previous = storage.load_character(self.cid)["life_state"]["lantern_trail"]
        for choice in ("letter.bell", "right", "fold"):
            page = self.move(page, choice)
        self.assertEqual((page["stage"], page["current"], page["target"]), ("crossing", "地灵殿", "雾之湖"))
        self.assertTrue(page["away"])
        page = self.move(page, "return")
        self.assertEqual(page["board"], chart)
        now = storage.load_character(self.cid)
        info = presentation.summary(now)
        self.assertEqual(info["letter_scenes"], ["人间之里"])
        after = now["life_state"]["lantern_trail"]
        for key in ("run", "guide", "clues", "witness", "vow", "passage", "ending", "visited"):
            self.assertEqual(previous[key], after[key])
        self.assertEqual(self.move(page, "guided")["stage"], "choice")
