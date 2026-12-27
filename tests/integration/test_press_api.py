"""Exercise both offline campaigns through the real command queue and save files."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.codex_service import load_codex
from backend.services.incident_service import sync_incident_from_tasks
from backend.services.life_simulation_service import life_context
from backend.services.press.editions import ISSUES, LETTER
from backend.services.press.rules import PAPER, PRIVATE
from backend.services.turn_service import apply_task_updates
from tests.integration.traveller import RouteAPICase

URL = "/api/ghost/press"
ATLAS = "/api/ghost/locations/atlas"
ROOT = "touhou_rift"
SHRINE = "博丽神社"


class PressAPITests(RouteAPICase):
    player_name = "排字员"

    book_url = URL

    def request(self, command, *, page=None, **data):
        page = page or self.read()
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex, key=page["key"],
                    revision=page["revision"], epoch=page["epoch"], command=command, **data)

    def send(self, req):
        return self.client.post(URL, headers=self.headers, json=req)

    def act(self, command, **options):
        req = self.request(command, **options)
        res = self.send(req)
        self.assertEqual(res.status_code, 200, (command, req["key"], res.text[:250]))
        data = res.json()
        page = data["page"]
        self.assertNotIn("life_state", data["character"])
        self.assertEqual(page["revision"], req["revision"] + 1)
        self.assertEqual(page["revision"], data["receipt"]["revision"])
        self.assertEqual(page["revision"], data["character"]["state_revision"])
        self.assertEqual(page["summary"], data["character"]["press"])
        return page

    def incident(self, action, **options):
        res = self.client.post("/api/ghost/incident_command", headers=self.headers, json={
            "character_id": self.cid, "operation_id": uuid.uuid4().hex, "action": action, **options})
        self.assertEqual(res.status_code, 200, res.text[:200])
        return res.json()["incident_state"]

    def prove(self, route=0):
        page = self.act("follow", pick=route)
        lead = ISSUES[page["key"]].leads[route]
        self.assertEqual(page["summary"]["place"], lead.place)
        if page["current"] != lead.place:
            self.trip(lead.place)
        page = self.act("inspect")
        self.assertEqual(page["trace"], lead.trace)
        self.assertEqual(self.load()["incident_state"]["stage"], "investigation")
        self.assertNotIn("puzzle", page)
        atlas = self.read(ATLAS)
        self.assertEqual(atlas["press"], page["summary"])
        if not page["nearby"]:
            places = [p for p in atlas["locations"] if lead.witness in p["expected"]]
            # A witness may be due back here after closing a market elsewhere.
            # Only wait a second time if the map forecasts their return in 30 minutes.
            for step in range(2):
                if places:
                    break
                if step:
                    self.assertEqual(atlas["back_soon"].get(lead.witness, {}).get("minutes"), 30)
                pause = self.client.post("/api/ghost/locations/wait", headers=self.headers, json={
                    "character_id": self.cid, "operation_id": uuid.uuid4().hex,
                    "revision": atlas["revision"], "epoch": atlas["epoch"],
                })
                self.assertEqual(pause.status_code, 200, pause.text[:200])
                atlas = pause.json()["page"]
                places = [p for p in atlas["locations"] if lead.witness in p["expected"]]
            self.assertTrue(places, f"{lead.witness} 没有可抵达的地点")
            nearest = min(places, key=lambda p: p["minutes"])
            if nearest["minutes"]:
                self.trip(nearest["name"])
        page = self.act("interview")
        self.assertEqual(page["quote"], lead.quote)
        self.assertEqual(page["step"], "prove")
        self.assertNotIn("example", page["puzzle"])
        self.assertNotIn(lead.finding, str(page["puzzle"]))
        self.assertEqual(self.read(assist=True)["puzzle"]["example"], list(lead.answer))
        page = self.act("prove", order=list(lead.answer), page=page)
        self.assertEqual(page["step"], "decide")
        self.assertEqual(self.load()["incident_state"]["stage"], "confrontation")
        self.assertEqual(page["finding"], lead.finding)
        return page

    def test_campaign_both_routes_three_cycles_banquets_and_peace(self):
        endings = ("ending_true_harmony", "ending_sage_investigator", "ending_hard_cycle")
        for lap, ending in enumerate(endings):
            route, choice = lap % 2, min(1, lap)
            if lap:
                state = self.incident("start_ng_plus", hard_mode=lap == 2)
                self.assertEqual(state["hard_mode"], lap == 2)
            previous = None
            for i, (key, issue) in enumerate(ISSUES.items()):
                if i:
                    state = self.incident("start_next")
                    self.assertEqual(state["variant"]["previous_path"], previous)
                    self.assertEqual(state["id"], key)
                # Opening an edition cannot be the operation that finishes a chapter change.
                path = storage.get_characters_dir() / f"{self.cid}.json"
                saved = path.read_bytes()
                start = self.read()
                self.assertTrue(saved == path.read_bytes(), f"unexpected write on opening {key}, lap {lap + 1}")
                if i:
                    self.assertEqual(state["final_chapter"], i == len(ISSUES) - 1)
                self.assertEqual((start["step"], start["cycle"], start["key"]), ("choose", lap + 1, key))
                page = self.prove(route)
                char = self.load()
                self.assertGreaterEqual(char["incident_state"]["investigation_progress"], 85)
                rep = char["reputation"].get(SHRINE, 0)
                done = self.act("issue", pick=choice, page=page)
                self.assertEqual(done, self.read())
                self.assertIsNone(done["summary"])
                self.assertEqual(done["step"], "printed")
                self.assertEqual(done["printed"]["letter"], LETTER[i])
                self.assertEqual(done["printed"]["witness"], issue.leads[route].witness)
                self.assertEqual(done["printed"]["echo"], issue.decisions[choice].echo)
                self.assertEqual(len(done["archive"]), lap * 12 + i + 1)
                char = self.load()
                self.assertEqual(char["reputation"][SHRINE], rep + 5)
                state = char["incident_state"]
                self.assertEqual(state["status"], "resolved")
                self.assertTrue(state["rewards_claimed"])
                previous = issue.decisions[choice].path
                self.assertEqual(state["resolution_path"], previous)
                self.assertEqual(char["incident_history"][-1]["path"], previous)
                self.assertEqual(char["time"]["anomaly_state"], "waiting")
                self.assertEqual(load_codex()["solved_incidents"][key]["clears"], lap + 1)
                tasks = storage.load_tasks(self.cid)
                self.assertFalse(any(t["id"] == state["completion_task_id"] for t in tasks["active_tasks"]))
                complete = [t for t in tasks["completed_tasks"] if t["id"] == state["completion_task_id"]]
                self.assertEqual(len(complete), 1)
                self.assertIn(issue.leads[route].finding, complete[0]["completion_description"])
                if not i:
                    self.assertTrue(done["banquet"])
                    feast = self.incident("banquet", travel_to_shrine=True)
                    self.assertTrue(feast["banquet"]["held"])
                    self.assertFalse(self.read()["banquet"])
            self.assertEqual(state["ending_id"], ending)
            self.assertEqual(state["chronicle"]["resolved_count"], 12)
            self.assertEqual(len(state["chronicle"]["chapters"]), 12)
            self.assertEqual(done["colophon"]["line"], LETTER)
            self.assertEqual(done["colophon"]["closing"], PRIVATE if choice else PAPER)
        self.assertIn("异变征服者·极", self.load()["titles"])
        self.assertTrue(self.incident("enter_peace_mode")["peace_mode"])
        self.assertEqual(len(self.read()["archive"]), 36)
        self.assertEqual(set(load_codex()["endings"]), {*endings, "ending_peaceful_days"})

    def test_publish_only_after_a_successful_commit_and_never_twice(self):
        page = self.prove()
        old, tasks = self.load(), storage.load_tasks(self.cid)
        cmd = self.request("issue", pick=1, page=page)
        with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError):
            self.assertEqual(self.send(cmd).status_code, 409)
        self.assertEqual(old, self.load())
        self.assertEqual(tasks, storage.load_tasks(self.cid))
        self.assertFalse(load_codex()["solved_incidents"])
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.send, [cmd] * 3))
        self.assertEqual([res.status_code for res in results], [200] * 3)
        self.assertEqual(len({r.json()["receipt"]["entry"]["message_id"] for r in results}), 1)
        after = self.load()
        self.assertEqual(after["state_revision"], old["state_revision"] + 1)
        self.assertEqual(after["incident_state"]["resolution_path"], "ritual")
        self.assertEqual(after["player_state"]["结界共鸣"], old["player_state"]["结界共鸣"] + 10)
        self.assertEqual(self.send(dict(cmd, pick=0)).status_code, 409)
        self.assertEqual(self.send(self.request("issue", pick=1)).status_code, 409)
        self.assertEqual(load_codex()["solved_incidents"][ROOT]["clears"], 1)
        self.assertEqual(after, self.load())
        self.incident("start_next")
        late = self.send(cmd).json()
        self.assertEqual(late["page"]["key"], "scarlet_mist_echo")
        self.assertGreater(late["page"]["revision"], late["receipt"]["revision"])
        self.assertEqual(load_codex()["solved_incidents"][ROOT]["clears"], 1)

    def test_snapshot_branches_activate_different_witnesses_and_preserve_other_tasks(self):
        original = self.cid
        snap = storage.create_character_snapshot(original, self.load(), force=True)
        initial = self.request("follow", pick=0)
        first = self.prove(0)
        self.act("issue", page=first, pick=0)
        after = self.load()
        self.cid = storage.restore_character_snapshot(original, snap["snapshot_id"], branch=True)["character_id"]
        new = self.read()
        self.assertNotEqual(new["epoch"], initial["epoch"])
        self.assertEqual(self.send(dict(initial, character_id=self.cid, revision=new["revision"])).status_code, 409)
        self.assertFalse(new["archive"])
        self.prove(1)
        finish = self.act("issue", pick=1)
        self.assertEqual(finish["printed"]["witness"], "雾雨魔理沙")
        self.assertEqual(after, storage.load_character(original))
        self.assertEqual(after["incident_state"]["resolution_path"], "negotiation")
        self.assertEqual(self.load()["incident_state"]["resolution_path"], "ritual")
        self.assertEqual({t["id"] for t in storage.load_tasks(self.cid)["active_tasks"]},
                         {t["id"] for t in storage.load_tasks(original)["active_tasks"]})
        self.assertEqual(set(load_codex()["solved_incidents"][ROOT]["routes"]), {"共同修复", "结界仪式"})

    def test_free_action_can_finish_first_and_the_old_issue_must_close(self):
        self.prove()
        old = self.request("issue", pick=1)
        char, tasks = self.load(), storage.load_tasks(self.cid)
        self.assertTrue(apply_task_updates(tasks, [{
            "action": "complete", "task_id": "main_touhou_rift_01", "info": "自由行动已完成",
        }]))
        sync_incident_from_tasks(char, tasks, {}, action_text="符卡战斗")
        storage.save_turn_bundle(self.cid, char, tasks)
        finished = self.load()
        self.assertEqual(finished["incident_state"]["resolution_path"], "spellcard")
        self.assertEqual(self.send(old).status_code, 409)
        self.assertEqual(self.send(self.request("issue", pick=1)).status_code, 409)
        page = self.read()
        self.assertEqual(page["step"], "closed")
        self.assertEqual(page["archive"], [])
        self.assertIsNone(page["summary"])
        self.assertIsNone(self.read(ATLAS)["press"])
        self.assertEqual(finished, self.load())
        self.incident("start_next")
        self.assertEqual(self.act("follow", pick=1)["key"], "scarlet_mist_echo")

    def test_reopening_during_an_interview_keeps_other_windows_current(self):
        self.act("follow", pick=0)
        self.act("interview")
        for progress in (25, 55, 85):
            with self.subTest(progress=progress):
                self.assertEqual(self.load()["incident_state"]["investigation_progress"], progress)
                files = [storage.get_characters_dir() / f"{self.cid}.json", storage.get_tasks_path(self.cid)]
                before = [file.read_bytes() for file in files]
                plan = self.read(ATLAS)
                loaded = self.reopen()
                self.assertEqual(loaded["state_revision"], plan["revision"])
                self.assertTrue(all(f.read_bytes() == content for f, content in zip(files, before, strict=True)))
                request = {"character_id": self.cid, "operation_id": uuid.uuid4().hex,
                           "revision": plan["revision"], "epoch": plan["epoch"]}
                wait = self.client.post("/api/ghost/locations/wait", headers=self.headers, json=request)
                self.assertEqual(wait.status_code, 200, wait.text[:180])
                request["operation_id"] = uuid.uuid4().hex
                stale = self.client.post("/api/ghost/locations/wait", headers=self.headers, json=request)
                self.assertEqual(stale.status_code, 409)
            if progress == 25:
                self.trip(ISSUES[ROOT].leads[0].place)
                self.act("inspect")
            elif progress == 55:
                self.act("prove", order=[1])

    def test_interview_first_hides_unseen_leads_guards_location_and_rejects_wrong_proof(self):
        old = self.load()
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        page = self.read(assist=True)
        self.assertNotIn("press", old["life_state"])
        self.assertEqual(old, self.load())
        for lead in ISSUES[ROOT].leads:
            for spoiler in (lead.trace, lead.quote, lead.hint, lead.finding):
                self.assertNotIn(spoiler, str(page))
        follow = self.request("follow", pick=0)
        for data in ({"key": []}, {"pick": False}, {"pick": 4}, {"path": "ritual"}, {"rewards": 100}):
            self.assertEqual(self.send({**follow, **data}).status_code, 422)
        self.assertEqual(self.send({**follow, "key": "market_ownership"}).status_code, 409)
        self.act("follow", pick=0)
        self.assertEqual(self.send(self.request("inspect")).status_code, 400)
        self.assertEqual(self.send(self.request("issue", pick=1)).status_code, 400)
        page = self.act("interview")
        lead = ISSUES[ROOT].leads[0]
        self.assertEqual(page["interview"], SHRINE)
        self.assertNotIn(lead.trace, str(page))
        self.assertIn(lead.quote, life_context(self.load(), SHRINE))
        self.assertNotIn(lead.trace, life_context(self.load(), SHRINE))
        self.assertNotIn("puzzle", self.read(assist=True))
        self.trip(lead.place)
        self.act("inspect")
        info = self.read()
        self.assertEqual(info["step"], "prove")
        for order, expected in [([False], 422), (["1"], 422), ([2], 400), ([0, 0], 400)]:
            self.assertEqual(self.send(self.request("prove", order=order)).status_code, expected)
        self.assertEqual(self.read(), info)
        self.assertNotIn("example", self.read()["puzzle"])
        self.assertEqual(len([e for e in self.load()["life_state"]["shared_experiences"]
                              if e["id"].startswith("press:")]), 1)

    def test_deleted_main_task_is_recovered_only_when_explicitly_requested(self):
        page = self.act("follow", pick=0)
        before = storage.load_tasks(self.cid)
        main_id = self.load()["incident_state"]["completion_task_id"]
        task = next(t for t in before["active_tasks"] if t["id"] == main_id)
        other_id = next(t["id"] for t in before["active_tasks"] if t["id"] != main_id)
        for key in (other_id, main_id):
            res = self.client.post("/api/ghost/delete_task", json={
                "character_id": self.cid, "task_id": key, "operation_id": uuid.uuid4().hex,
            }, headers=self.headers)
            self.assertEqual(res.status_code, 200, res.text)
        old = storage.load_tasks(self.cid)
        gone = self.read()
        self.assertEqual(gone["step"], "recover")
        self.assertEqual(gone["task"], task["name"])
        self.assertEqual(old, storage.load_tasks(self.cid))
        self.assertEqual(self.send(self.request("interview")).status_code, 409)
        self.assertEqual(self.send(self.request("recover", page=page)).status_code, 409)
        found = self.act("recover")
        self.assertEqual(found["step"], "gather")
        self.assertEqual(found["summary"], page["summary"])
        self.assertEqual(self.send(self.request("recover")).status_code, 400)
        tasks = storage.load_tasks(self.cid)
        self.assertEqual([t for t in tasks["active_tasks"] if t["id"] == main_id], [task])
        self.assertEqual([t["id"] for t in tasks["removed_tasks"]], [other_id])
        self.act("interview")
        self.trip(ISSUES[ROOT].leads[0].place)
        self.act("inspect")
        self.act("prove", order=[1])
        self.assertEqual(self.act("issue", pick=0)["step"], "printed")

    def test_chapter_commands_keep_one_message_and_reject_a_stale_next_chapter(self):
        self.prove(1)
        page = self.act("issue", pick=1)
        def cmd(action):
            return {"character_id": self.cid, "operation_id": uuid.uuid4().hex, "action": action,
                    "plan": {"revision": page["revision"], "epoch": page["epoch"]}}
        def send(body):
            return self.client.post("/api/ghost/incident_command", json=body, headers=self.headers)
        stale = cmd("start_next")
        banquet = dict(cmd("banquet"), travel_to_shrine=True)
        before = self.load()["conversation_history"]
        first = send(banquet)
        self.assertEqual(first.status_code, 200, first.text[:150])
        line = first.json()["entry"]
        self.assertEqual(line["speaker"], "博丽神社庆功宴")
        after = self.load()["conversation_history"]
        self.assertEqual(len(before) + 1, len(after))
        self.assertEqual(line["message_id"], after[-1]["message_id"])
        self.assertEqual(send(banquet).json()["entry"], line)
        self.assertEqual(send(stale).status_code, 409)
        self.assertEqual(after, self.load()["conversation_history"])
        page = self.read()
        request = cmd("start_next")
        self.assertEqual(send({**request, "plan": {**request["plan"], "epoch": "old"}}).status_code, 409)
        new = send(request)
        self.assertEqual(new.status_code, 200, new.text[:150])
        self.assertIn("红雾残响", new.json()["entry"]["content"])
        self.assertEqual(new.json()["entry"]["message_id"], self.load()["conversation_history"][-1]["message_id"])
        self.assertEqual(send(request).json()["entry"], new.json()["entry"])
        self.assertEqual(self.read()["key"], "scarlet_mist_echo")

    def photo(self, plate_id):
        return self.read(URL + "/photo", plate_id=plate_id)

    def expose(self, body):
        return self.client.post(URL + "/photo", headers=self.headers, json=body)

    def frames(self, page):
        from tests.unit.test_press_sky import routes
        paths = routes(page["rows"])
        return [
            dict(character_id=self.cid, operation_id=uuid.uuid4().hex, epoch=page["epoch"],
                 revision=page["revision"], plate_id=page["id"], path=paths[signs])
            for signs in ("ssm", "msm")
        ]

    def test_forked_choice_meets_a_different_guest_and_saves_at_most_one_of_each_photo(self):
        from backend.services.press.afterglow import LETTERS
        from backend.services.relationship_dynamics_service import relationship_dimensions
        self.prove(0)
        original = self.cid
        snap = storage.create_character_snapshot(original, self.load(), force=True)
        public = self.act("issue", pick=0)["printed"]["photo"]
        self.assertEqual(public["actor"], "雾雨魔理沙")
        self.assertEqual(self.read(ATLAS)["photo_calls"], [public])
        self.incident("start_next")
        self.act("follow", pick=1)
        before = self.load()
        old = self.photo(public["id"])
        self.assertNotIn(LETTERS[public["actor"]].moon, str(old))
        self.assertNotIn(LETTERS[public["actor"]].sun, str(old))
        self.assertEqual(before, self.load())
        self.assertFalse(old["nearby"])
        missed = self.frames(old)[0]
        self.assertEqual(self.expose(missed).status_code, 400)
        self.assertEqual(before, self.load())

        here = self.find_guest(public["actor"])
        self.assertEqual(self.expose(missed).status_code, 409)
        page = self.photo(public["id"])
        self.assertTrue(page["nearby"])
        command, stale = self.frames(page)
        before = self.load()
        quest = storage.load_tasks(original)
        self.assertEqual(self.client.post(URL + "/photo", json=command).status_code, 403)
        for field in [{"style": "moon"}, {"actor": "博丽灵梦"}, {"reward": 10}, {"path": True}, {"path": "７" * 12}]:
            self.assertEqual(self.expose(dict(command, **field)).status_code, 422)
        for field in [{"path": "0" * 12}, {"plate_id": "unprinted"}]:
            self.assertEqual(self.expose(dict(command, **field)).status_code, 400)
        with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError):
            self.assertEqual(self.expose(command).status_code, 409)
        self.assertEqual(before, self.load())
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.expose, [command] * 3))
        self.assertEqual([r.status_code for r in results], [200, 200, 200])
        self.assertEqual(len({r.json()["receipt"]["entry"]["message_id"] for r in results}), 1)
        page = self.photo(public["id"])
        stored, = page["photos"]
        self.assertEqual(stored["story"], LETTERS["雾雨魔理沙"].sun)
        self.assertEqual(stored["scene"], here)
        self.assertEqual(stored["path"], command["path"])
        self.assertNotIn(LETTERS[public["actor"]].moon, str(page))
        self.assertEqual(self.read(ATLAS)["photo_calls"], [])
        self.assertEqual(results[0].json()["character"]["photo_calls"], [])
        self.assertEqual(self.expose(stale).status_code, 409)
        repeated, second = self.frames(page)
        self.assertEqual(self.expose(repeated).status_code, 400)
        self.assertEqual(self.expose(dict(command, path=second["path"])).status_code, 409)
        self.assertEqual(self.expose(second).status_code, 200)
        after = self.load()
        self.assertEqual(after["state_revision"], before["state_revision"] + 2)
        # Character and task files are a single transaction, including
        # their write metadata. No quest may change as a side effect.
        saved = storage.load_tasks(original)
        self.assertGreater(saved["last_updated"], quest["last_updated"])
        self.assertEqual(saved, {**quest, "last_updated": saved["last_updated"],
                                 "state_revision": quest["state_revision"] + 2})
        self.assertEqual(before["incident_state"], after["incident_state"])
        self.assertEqual(before["life_state"]["press"]["active"], after["life_state"]["press"]["active"])
        for key in ["time", "inventory_state", "player_state"]:
            self.assertEqual(before[key], after[key])
        self.assertEqual(self.read()["archive"][0]["photo"]["count"], 2)
        self.assertEqual([photo["style"] for photo in self.expose(command).json()["page"]["photos"]], ["sun", "moon"])
        for char, events in [(before, 0), (after, 2)]:
            shared = [e for e in char["life_state"]["shared_experiences"] if e["id"].startswith("sky:")]
            self.assertEqual(len(shared), events)
        self.assertEqual(relationship_dimensions(after, public["actor"])["shared_events"],
                         relationship_dimensions(before, public["actor"])["shared_events"] + 1)

        self.cid = storage.restore_character_snapshot(original, snap["snapshot_id"], branch=True)["character_id"]
        sealed = self.act("issue", pick=1)["printed"]["photo"]
        self.assertEqual(sealed["actor"], "博丽灵梦")
        self.assertEqual(self.read(ATLAS)["photo_calls"], [sealed])
        self.assertEqual(self.photo(sealed["id"])["request"], LETTERS["博丽灵梦"].private)
        self.assertEqual(self.expose(dict(command, character_id=self.cid)).status_code, 409)
        self.assertEqual(len(storage.load_character(original)["life_state"]["press"]["archive"][0]["photos"]), 2)

    def test_all_twenty_four_past_correspondents_can_really_meet_and_keep_their_stories(self):
        from backend.services.press import afterglow, rules

        # Simulate starting a new cycle with two earlier copies of each
        # edition. The full campaign test covers obtaining the plates.
        char = self.load()
        char["campaign_state"]["cycle"] = 3
        journal = rules.initial()
        for cycle in (1, 2):
            for index, key in enumerate(ISSUES):
                decision = index % 2
                route = cycle - 1 if decision else 2 - cycle
                journal["archive"].append(dict(
                    key=key, route=route, decision=decision, cycle=cycle, interview=SHRINE))
        char["life_state"]["press"] = journal
        storage.save_character(self.cid, char)
        calls = self.read(ATLAS)["photo_calls"]
        self.assertEqual({i["actor"] for i in calls}, set(afterglow.LETTERS))
        for i, info in enumerate(calls):
            with self.subTest(name=info["actor"]):
                place = self.find_guest(info["actor"])
                page = self.photo(info["id"])
                self.assertTrue(page["nearby"])
                result = self.expose(self.frames(page)[i % 2])
                self.assertEqual(result.status_code, 200, result.text[:200])
                stored, = result.json()["page"]["photos"]
                self.assertEqual(stored["style"], "moon" if i % 2 else "sun")
                self.assertEqual(stored["story"], getattr(afterglow.LETTERS[info["actor"]], stored["style"]))
                self.assertEqual(stored["scene"], place)
                self.assertEqual(len(result.json()["character"]["photo_calls"]), len(calls) - i - 1)
        before = self.load()
        self.assertFalse(self.read(ATLAS)["photo_calls"])
        self.assertTrue(all(p["photo"]["count"] == 1 for p in self.read()["archive"]))
        self.assertTrue(self.photo(calls[0]["id"])["photos"])
        self.assertEqual(before, self.load())

    def test_a_photo_never_bypasses_privacy_or_an_active_duel(self):
        self.prove(0)
        info = self.act("issue", pick=1)["printed"]["photo"]
        self.find_guest(info["actor"])
        chars = self.load()
        for field, value, expected in [
            ("active_duel", {"status": "active"}, "符卡"),
            ("relationship_boundaries", {info["actor"]: {"cooldown_until_hour": 10000}}, "独处"),
        ]:
            storage.save_character(self.cid, {**chars, field: value})
            page = self.photo(info["id"])
            self.assertIn(expected, page["blocked"])
            before = self.load()
            self.assertEqual(self.expose(self.frames(page)[1]).status_code, 400)
            self.assertEqual(before, self.load())
            chars = {**before, field: chars.get(field)}
