import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.lantern import story
from backend.services.life_simulation_service import create_appointment, life_context
from backend.services.npc_identity_service import resolve_npc
from backend.services.outings.stories import WALKS
from backend.services.outings.postcards import CARDS
from tests.unit.test_postcards import solve
from backend.services.soundwalk import game
from tests.integration.traveller import TravellerAPICase

URL = "/api/ghost/outings"
SHRINE, VILLAGE, LAKE = "博丽神社", "人间之里", "雾之湖"
ACTOR = "博丽灵梦"


class OutingAPITests(TravellerAPICase):
    def read(self, path=URL):
        response = self.client.get(path, headers=self.headers, params={"character_id": self.cid})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def load(self):
        return storage.load_character(self.cid)

    def send(self, req):
        return self.client.post(URL, json=req, headers=self.headers)

    def request(self, command, key="coin", **options):
        page = self.read()
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex, key=key, revision=page["revision"],
                    epoch=page["epoch"], command=command, **options)

    def act(self, command, key="coin", **kw):
        request = self.request(command, key, **kw)
        response = self.send(request)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["page"], self.read())
        self.assertNotIn("life_state", data["character"])
        self.assertEqual(data["receipt"]["revision"], request["revision"] + 1)
        self.assertEqual(data["page"]["revision"], data["receipt"]["revision"])
        self.assertEqual(data["character"]["state_revision"], data["page"]["revision"])
        self.assertEqual(data["receipt"]["entry"]["message_id"], self.load()["conversation_history"][-1]["message_id"])
        return data["page"]

    def trip(self, target):
        result = self.client.post("/api/ghost/travel", headers=self.headers,
                                  json={"character_id": self.cid, "target_scene": target})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_preview_hides_future_speakers_no_premature_relationship_changes(self):
        before = self.load()
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        page = self.read()
        self.assertEqual(before, self.load())
        self.assertNotIn("outings", before["life_state"])
        self.assertNotIn("diaries", page)
        for walk in WALKS.values():
            self.assertNotIn(walk.arrival, str(page))
            for choice in walk.options:
                self.assertNotIn(choice.reply, str(page))
                self.assertNotIn(choice.moment, str(page))
        invite = self.request("invite")
        self.assertEqual(self.client.post(URL, json=invite).status_code, 403)
        for kw in [{"scene": VILLAGE}, {"reward": 10}, {"answer": False}, {"ink": "other"}, {"revision": True}]:
            self.assertEqual(self.send({**invite, **kw}).status_code, 422)
        for invalid in [self.request("invite", key="minute"), self.request("invite", key="absent"),
                        self.request("meet"), self.request("answer", answer=1)]:
            self.assertEqual(self.send(invalid).status_code, 400)
        self.assertEqual(before, self.load())
        self.assertEqual(self.act("invite")["active"]["remaining"], 360)
        self.assertEqual(self.load()["time"], before["time"])
        self.assertEqual(self.act("leave")["pages"], [])
        self.assertEqual(self.load()["relationship_progress"], before["relationship_progress"])

    def test_real_travel_detour_private_drawing_and_delayed_retry_preserve_world_state(self):
        start = self.request("invite")
        invited = self.send(start).json()
        self.assertFalse(invited["page"]["active"]["options"])
        self.assertEqual(invited["character"]["outings"]["destination"], VILLAGE)
        moved = self.trip(LAKE)
        summary = moved["character"]["outings"]
        self.assertTrue(summary["can_draw"])
        self.assertEqual(summary["remaining"], 300)
        for here in (LAKE, SHRINE):
            names = [n["name"] for n in self.read("/api/ghost/npcs/by_scene/" + here)["npcs"]]
            self.assertEqual(names.count(ACTOR), int(here == LAKE))
        self.assertEqual(self.read("/api/ghost/locations/atlas")["outings"], summary)
        self.assertEqual(self.send(self.request("draw", ink="lamp")).status_code, 400)
        self.assertEqual(self.send(self.request("draw", ink="music")).status_code, 400)
        drawn = self.act("draw", ink="pencil")
        self.assertEqual(drawn["active"]["drawing"]["scene"], LAKE)
        self.assertFalse(drawn["active"]["inks"])
        stale = self.request("leave")
        self.trip(VILLAGE)
        self.assertEqual(self.send(stale).status_code, 409)
        self.assertEqual(self.send({**start, "key": "rain"}).status_code, 409)
        current = self.load()
        retried = self.send(start).json()
        self.assertEqual(retried["receipt"], invited["receipt"])
        self.assertEqual(retried["page"], self.read())
        self.assertEqual(retried["page"]["current"], VILLAGE)
        self.assertEqual(len(retried["page"]["active"]["options"]), 2)
        self.assertEqual(current, self.load())
        self.assertIn("同游计划", life_context(current, VILLAGE))
        other = self.create()
        self.assertNotIn("outings", storage.load_character(other)["life_state"])

    def test_fork_two_answers_change_the_actual_encounter_and_protect_diaries(self):
        self.act("invite")
        self.trip(VILLAGE)
        origin = self.cid
        snap = storage.create_character_snapshot(origin, self.load(), force=True)
        req = self.request("answer", answer=0)
        before = self.load()
        with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError("冲突")):
            self.assertEqual(self.send(req).status_code, 409)
        self.assertEqual(before, self.load())
        with ThreadPoolExecutor(max_workers=3) as workers:
            results = list(workers.map(self.send, [req] * 3))
        self.assertEqual([r.status_code for r in results], [200] * 3)
        self.assertEqual(results[0].json(), results[-1].json())
        waiting = self.read()["pages"][0]
        self.assertEqual(waiting["guest"], "上白泽慧音")
        self.assertEqual(waiting["reply"], "")
        self.assertEqual(self.load()["state_revision"], req["revision"] + 1)
        self.assertEqual([e["id"] for e in self.load()["life_state"]["shared_experiences"]], ["walk:coin:answer"])
        self.assertEqual(self.send(self.request("answer", answer=1)).status_code, 400)
        self.trip(SHRINE)
        self.assertEqual(self.send(self.request("meet")).status_code, 400)
        self.trip(VILLAGE)
        first = self.act("meet")
        self.assertIn("休假券", first["pages"][0]["reply"])
        settled = self.load()
        self.assertEqual(self.send(self.request("meet")).status_code, 400)
        self.assertEqual(self.load(), settled)
        self.assertIn(resolve_npc("上白泽慧音")["id"], settled["life_state"]["diaries"])
        self.assertNotIn("秦心", life_context(settled, VILLAGE))

        self.cid = storage.restore_character_snapshot(origin, snap["snapshot_id"], branch=True)["character_id"]
        self.assertNotEqual(self.read()["epoch"], req["epoch"])
        self.assertEqual(self.send({**self.request("answer", answer=0), "epoch": req["epoch"]}).status_code, 409)
        fork = self.act("answer", answer=1)
        self.assertEqual(fork["pages"][0]["guest"], "秦心")
        other = self.act("meet")
        self.assertIn("面具", other["pages"][0]["subject"])
        self.assertNotIn("休假券", json.dumps(self.load(), ensure_ascii=False))
        self.assertIn("秦心", life_context(self.load(), VILLAGE))
        self.assertEqual(storage.load_character(origin), settled)

    def test_existing_appointments_cooldown_duel_and_expiration_respected(self):
        value = self.load()
        date = create_appointment(value, ACTOR, 1, 12, "命莲寺")
        date["status"] = "scheduled"
        storage.save_character(self.cid, value)
        self.assertIn("约定", next(p for p in self.read()["people"] if p["name"] == ACTOR)["busy"])
        self.assertEqual(self.send(self.request("invite")).status_code, 400)
        value = self.load()
        value["life_state"]["appointments"][0]["status"] = "cancelled"
        value["relationship_boundaries"][ACTOR] = {"cooldown_until_hour": 11}
        storage.save_character(self.cid, value)
        self.assertEqual(self.send(self.request("invite")).status_code, 400)
        value = self.load()
        value["relationship_boundaries"] = {}
        value["active_duel"] = {"status": "active", "opponent": "琪露诺"}
        storage.save_character(self.cid, value)
        self.assertTrue(self.read()["blocked"])
        self.assertEqual(self.send(self.request("invite")).status_code, 400)
        value = self.load()
        value["active_duel"] = None
        storage.save_character(self.cid, value)
        self.act("invite")
        value = self.load()
        value["time"]["current_hour"] = 15
        storage.save_character(self.cid, value)
        self.assertEqual(self.read()["expired"], ACTOR)
        self.assertEqual(self.act("invite", key="rain")["active"]["key"], "rain")

    def test_keepsake_and_real_recording_unlock_prints_but_never_overwrite_other_books(self):
        value = self.load()
        lamp = story.initial()
        for choice in ("paper", "ledger", "bell", "ledger", "lamp", "guided", "home", "visit"):
            lamp = story.advance(lamp, choice)[0]
        score = game.advance(game.initial(), SHRINE, "listen", "skate", "132")[0]
        score = game.advance(score, LAKE, "collect")[0]
        value["life_state"].update(lantern_trail=lamp, soundwalk=score)
        storage.save_character(self.cid, value)
        self.act("invite")
        self.trip(LAKE)
        self.assertEqual([i["id"] for i in self.read()["active"]["inks"]], ["pencil", "lamp", "music"])
        drawing = self.act("draw", ink="music")["active"]["drawing"]
        self.trip(VILLAGE)
        page = self.act("answer", answer=1)["pages"][0]
        self.assertEqual(page["drawing"], drawing)
        kept = self.load()["life_state"]
        self.assertEqual(kept["lantern_trail"], lamp)
        self.assertEqual(kept["soundwalk"], score)

    def test_postcard_rejects_unknown_costs_and_incomplete_exchanges_and_replays_once(self):
        from backend.services.outings.puzzle import deal
        self.act("invite")
        self.trip(VILLAGE)
        answer = self.act("answer", answer=0)
        self.assertIsNone(answer["pages"][0]["card"])
        target = CARDS["coin"][0]
        swaps = solve(deal("coin", 0))
        self.assertEqual(self.send(self.request("restore", swaps=swaps)).status_code, 400)
        clue = self.act("meet")["pages"][0]["card"]
        self.assertNotIn("tiles", clue)
        self.assertEqual(clue["clue"], target.clue)
        self.assertEqual(self.send(self.request("restore", swaps=swaps)).status_code, 400)
        arrival = self.trip(target.scene)
        self.assertEqual(arrival["character"]["outings"]["cards_here"][0]["key"], "coin")
        self.assertNotIn("rest_stop", arrival["travel"])
        cmd = self.request("restore", swaps=swaps)
        old = self.load()
        for body, status in [({"reward": 10}, 422), ({"swaps": [0, True]}, 422), ({"swaps": [0, 1] * 65}, 422),
                             ({"swaps": swaps[:-2]}, 400), ({"swaps": swaps + [8]}, 400), ({"ink": "lamp"}, 400),
                             ({"answer": 0}, 400), ({"epoch": "other"}, 409)]:
            self.assertEqual(self.send({**cmd, **body}).status_code, status)
        self.assertEqual(self.load(), old)
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda _: self.send(cmd), range(3)))
        self.assertEqual([r.status_code for r in replies], [200] * 3)
        self.assertEqual(replies[0].json(), replies[-1].json())
        new = self.load()
        for field in ("time", "relationship_progress", "inventory_state", "player_state"):
            self.assertEqual(old[field], new[field])
        self.assertEqual(new["state_revision"], old["state_revision"] + 1)
        self.assertEqual(self.send(self.request("restore", swaps=swaps)).status_code, 400)
        self.trip(SHRINE)
        atlas = self.read("/api/ghost/locations/atlas")
        stop = next(p for p in atlas["locations"] if p["name"] == target.scene)
        self.assertEqual(stop["rest_stop"], target.title)
        self.assertNotIn("cards_here", atlas["outings"])
        again = self.trip(target.scene)["travel"]
        self.assertIn(target.title, again["travel_note"])
        self.assertEqual(again["fatigue_delta"], stop["fatigue"])
        self.assertIn(target.title, life_context(self.load(), target.scene))
        other = storage.load_character(self.create())
        self.assertNotIn("outings", other["life_state"])

    def test_import_with_invalid_book_is_not_silently_replaced(self):
        value = self.load()
        value["life_state"]["outings"] = {"version": 1, "active": {"key": "coin"}, "pages": {}}
        storage.save_character(self.cid, value)
        before = self.load()
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}, headers=self.headers).status_code, 422)
        self.assertFalse(self.read("/api/ghost/locations/atlas")["outings"])
        self.assertFalse(self.read("/api/ghost/soundwalk")["takes"])
        self.assertEqual(self.load(), before)

    def find(self, name):
        atlas = self.read("/api/ghost/locations/atlas")
        places = [p for p in atlas["locations"] if name in p["expected"]]
        self.assertTrue(places, f"没有找到{name}的行程")
        target = min(places, key=lambda p: p["minutes"])["name"]
        if target != atlas["current"]:
            self.trip(target)
        people = self.read("/api/ghost/npcs/by_scene/" + target)["npcs"]
        self.assertIn(name, [n["name"] for n in people])
        return target

    def test_all_twenty_four_followups_can_be_reached_on_the_normal_map(self):
        from backend.services.outings.rules import person
        for key, route in WALKS.items():
            for index, choice in enumerate(route.options):
                with self.subTest(route=route.title, guest=choice.guest):
                    self.cid = self.create()
                    origin = self.find(person(key).name)
                    self.act("invite", key)
                    if origin == route.scene:
                        self.trip("梦境世界")
                        self.act("draw", key, ink="pencil")
                    self.trip(route.scene)
                    pending = self.act("answer", key, answer=index)["pages"][0]
                    self.assertFalse(pending["reply"])
                    self.assertEqual(pending["guest"], choice.guest)
                    target = self.find(choice.guest)
                    result = self.act("meet", key)["pages"][0]
                    self.assertEqual(result["reply"], choice.reply)
                    self.assertEqual(result["met"]["scene"], target)
                    card = CARDS[key][index]
                    if target != card.scene:
                        self.trip(card.scene)
                    photo = self.read()["pages"][0]["card"]
                    self.assertTrue(photo["here"])
                    self.assertNotIn("ending", photo)
                    done = self.act("restore", key, swaps=solve(photo["tiles"]))
                    self.assertEqual(done["pages"][0]["card"]["ending"], card.ending)
                    self.assertEqual(done["summary"]["stops"][0]["scene"], card.scene)
                    self.assertNotIn("cards_here", done["summary"])
                    self.assertEqual(
                        [x["id"] for x in self.load()["life_state"]["shared_experiences"] if x["id"].startswith("walk:")],
                        [f"walk:{key}:answer", f"walk:{key}:meet"])
