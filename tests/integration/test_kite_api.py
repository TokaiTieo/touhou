"""The player picks an action, the live save determines the cast, result and consequences."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.kites.stories import INVITES
from backend.services.turn_service import absolute_hour
from tests.integration.traveller import ATLAS, RouteAPICase

SHRINE = "博丽灵梦"
FOREST = "雾雨魔理沙"
FROST = "琪露诺"


class KiteAPITests(RouteAPICase):
    player_name = "放风筝的人"
    book_url = "/api/ghost/kites"

    def request(self, move, actor=SHRINE, page=None, **fields):
        page = page or self.read()
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex,
                    epoch=page["epoch"], revision=page["revision"], actor=actor, move=move, **fields)

    def submit(self, body):
        return self.client.post(self.book_url, json=body, headers=self.headers)

    def act(self, move, actor=SHRINE, **fields):
        body = self.request(move, actor, **fields)
        res = self.submit(body)
        self.assertEqual(res.status_code, 200, res.text[:150])
        data = res.json()
        self.assertEqual(data["page"]["revision"], body["revision"] + 1)
        self.assertEqual(data["receipt"]["revision"], data["page"]["revision"])
        self.assertEqual(data["receipt"]["entry"], self.load()["conversation_history"][-1])
        self.assertEqual(data["character"]["active_duel"], data["page"]["active"])
        return data

    def test_branch_at_last_tactic_finds_two_different_people_after_the_bout(self):
        self.assertTrue(next(i for i in self.read()["people"] if i["name"] == SHRINE)["present"])
        char = self.load()
        first = self.act("read_pattern")
        self.assertTrue(first["page"]["active"]["observed_pattern"])
        intent = first["page"]["active"]["enemy_intent"]
        second = self.act(intent["recommended_tactic"])
        self.assertGreater(second["page"]["active"]["counter_bonus"], 0)
        original = self.cid
        snap = storage.create_character_snapshot(self.cid, self.load(), label="风筝即将落地", force=True)
        for action, guest, ending in [("final", FOREST, "duel"), ("peace", FROST, "peace")]:
            if action == "peace":
                self.cid = storage.restore_character_snapshot(original, snap["snapshot_id"], branch=True)["character_id"]
            with self.subTest(guest=guest):
                reply = self.act(action)
                self.assertIsNone(reply["page"]["active"])
                tail, = reply["page"]["spool"]
                self.assertFalse(tail["reply"])
                self.assertEqual(tail["guest"], guest)
                self.assertEqual(tail["ending"], ending)
                self.assertEqual(self.read(ATLAS)["kites"]["waiting"], [guest])
                self.assertEqual(reply["character"]["kites"], self.read(ATLAS)["kites"])
                after = self.load()
                self.assertEqual(absolute_hour(after) - absolute_hour(char), .75)
                self.assertEqual(len(after["spellcard_history"]), 3)
                self.assertGreater(after["player_state"]["疲劳"], char["player_state"]["疲劳"])
                self.assertEqual(after["status"]["health"], 100 - after["player_state"]["受伤"])
                self.assertEqual(after["incident_state"]["status"], "active")
                self.assertEqual(self.submit(self.request("deliver", guest, thread=tail["id"])).status_code, 400)
                location = self.find_guest(guest)
                before = self.load()
                body = self.request("deliver", guest, thread=tail["id"])
                res = self.submit(body)
                self.assertEqual(res.status_code, 200, res.text[:120])
                page = res.json()["page"]
                self.assertEqual(self.submit(body).json(), res.json())
                self.assertEqual(page["spool"][0]["received"], location)
                self.assertIn(getattr(INVITES[SHRINE], ending).reply, res.json()["receipt"]["entry"]["content"])
                self.assertEqual(self.read(ATLAS)["kites"], {"collected": 1, "sent": 1, "waiting": []})
                if action == "final":
                    self.assertTrue(page["prepared"])
                else:
                    self.assertGreater(before["player_state"]["疲劳"], self.load()["player_state"]["疲劳"])
                self.assertEqual(self.submit(self.request("deliver", guest, thread=tail["id"])).status_code, 400)
        self.assertEqual(storage.load_character(original)["life_state"]["kites"].keys(), {SHRINE + ":duel"})

    def test_nonparticipants_stale_forms_and_privacy_cannot_be_dodged(self):
        before = self.load()
        request = self.request("graze")
        self.assertEqual(self.client.post(self.book_url, json=request).status_code, 403)
        for data, code in [
            ({"actor": FOREST}, 400), ({"actor": "八云紫"}, 400), ({"card": "没有装备"}, 400),
            ({"move": "ally_assist"}, 400), ({"outcome": "胜利"}, 422), ({"move": "peace"}, 400),
            ({"move": "invent"}, 422), ({"thread": "伪造"}, 400), ({"revision": True}, 422),
            ({"epoch": "elsewhere"}, 409), ({"scene": "红魔馆"}, 422),
        ]:
            with self.subTest(data=data):
                self.assertEqual(self.submit(dict(request, **data)).status_code, code)
        self.assertEqual(self.load(), before)
        for key, patch_value in [
            ("status", {**before["status"], "is_dead": True}),
            ("player_state", {**before["player_state"], "受伤": 98}),
            ("relationship_boundaries", {SHRINE: {"cooldown_until_hour": 23}}),
            ("life_state", {"appointments": [{"npc_name": SHRINE, "status": "scheduled", "hour": 9.5}]}),
        ]:
            changed = dict(before, **{key: patch_value})
            storage.save_character(self.cid, changed)
            blocked = self.request("graze")
            snapshot = self.load()
            self.assertEqual(self.submit(blocked).status_code, 400, key)
            self.assertEqual(self.load(), snapshot)
        self.assertEqual(self.submit(request).status_code, 409)

    def test_equipped_card_and_codex_publish_only_once_on_durable_commit(self):
        hero = self.load()
        hero["player_state"].update(弹幕熟练度=110, 灵力=150, 受伤=0)
        named = "「休息」或「认输」"
        hero["spellcard_loadout"] = [named]
        storage.save_character(self.cid, hero)
        first = self.act("graze", card=named)
        self.assertEqual(first["page"]["active"]["spellcard_name"], named)
        self.assertTrue(first["page"]["active"]["graze_stacks"])
        self.act("read_pattern")
        before = self.load()
        tasks = storage.load_tasks(self.cid)
        final = self.request("final")
        with patch("backend.services.codex_service.record_spellcard_unlock") as publish:
            with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError):
                self.assertEqual(self.submit(final).status_code, 409)
            publish.assert_not_called()
            self.assertEqual(before, self.load())
            self.assertEqual(tasks, storage.load_tasks(self.cid))
            with ThreadPoolExecutor(max_workers=3) as pool:
                responses = list(pool.map(self.submit, [final] * 3))
            self.assertEqual([x.status_code for x in responses], [200] * 3)
            self.assertEqual(len({x.json()["receipt"]["entry"]["message_id"] for x in responses}), 1)
            publish.assert_called_once()
        after = self.load()
        self.assertEqual(after["state_revision"], before["state_revision"] + 1)
        self.assertEqual(len(after["learned_spellcards"]), 1)
        self.assertEqual(after["spellcard_mastery"][named]["wins"], 1)
        self.assertEqual(self.submit(dict(final, move="peace")).status_code, 409)
        self.assertEqual(self.submit(dict(final, operation_id=uuid.uuid4().hex)).status_code, 409)
        self.assertEqual(self.load(), after)

    def test_honour_a_bout_over_the_hour_and_recover_older_ones(self):
        hero = self.load()
        hero["time"]["current_hour"] = 16.75
        storage.save_character(self.cid, hero)
        self.act("graze")
        self.assertEqual(self.load()["time"]["current_hour"], 17)
        self.assertEqual(self.submit(self.request("graze", FOREST)).status_code, 400)
        self.act("switch_card")
        self.assertFalse(self.act("leave")["page"]["spool"])
        old = self.load()
        old["active_duel"] = {"phase": 1, "status": "active", "opponent": "离开的旅人", "spellcard_name": "落花"}
        storage.save_character(self.cid, old)
        page = self.read()
        self.assertEqual([option["id"] for option in page["options"]], ["leave"])
        self.assertEqual(self.submit(self.request("graze", "离开的旅人")).status_code, 400)
        self.assertIsNone(self.act("leave", "离开的旅人")["page"]["active"])
        self.assertFalse(self.read()["spool"])

    def test_complete_six_consecutive_real_relays_in_both_directions(self):
        for last in ["peace", "final"]:
            sent = set()
            actor = SHRINE
            for _ in INVITES:
                with self.subTest(actor=actor, last=last):
                    self.find_guest(actor)
                    self.act("graze", actor)
                    self.act("read_pattern", actor)
                    result = self.act(last, actor)
                    line = result["page"]["spool"][-1]
                    self.assertEqual(line["actor"], actor)
                    sent.add(actor)
                    actor = line["guest"]
                    self.find_guest(actor)
                    self.act("deliver", actor, thread=line["id"])
            self.assertEqual(sent, set(INVITES))
            self.assertEqual(actor, SHRINE)
            self.assertEqual(len(self.read()["epilogues"]), 1 if last == "peace" else 2)
        self.assertEqual(self.read(ATLAS)["kites"]["collected"], 12)
