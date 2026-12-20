import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import world_manager as storage
from backend.services.life_simulation_service import life_context
from backend.services.soundwalk import game
from backend.services.soundwalk.score import VOICES
from tests.integration.traveller import TravellerAPICase

URL = "/api/ghost/soundwalk"


class SoundwalkAPITests(TravellerAPICase):
    player_name = "修鞋人"

    def read(self):
        response = self.client.get(URL, params={"character_id": self.cid}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def atlas(self):
        return self.client.get("/api/ghost/locations/atlas", params={"character_id": self.cid},
                               headers=self.headers).json()

    def trip(self, location):
        response = self.client.post("/api/ghost/travel", json={
            "character_id": self.cid, "target_scene": location, "operation_id": uuid.uuid4().hex,
        }, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return self.read()

    def request(self, page, command, voice="", notes=""):
        return dict(character_id=self.cid, operation_id=uuid.uuid4().hex,
                    revision=page["revision"], epoch=page["epoch"], command=command, voice=voice, notes=notes)

    def send(self, payload):
        return self.client.post(URL, json=payload, headers=self.headers)

    def act(self, page, command, voice="", notes=""):
        response = self.send(self.request(page, command, voice, notes))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["page"]["revision"], page["revision"] + 1)
        self.assertEqual(data["page"]["revision"], data["receipt"]["revision"])
        self.assertEqual(data["page"]["revision"], data["character"]["state_revision"])
        self.assertNotIn("life_state", data["character"])
        self.assertEqual(data["page"], self.read())
        return data["page"]

    def test_read_only_and_no_premature_dialogue(self):
        before = storage.load_character(self.cid)
        self.assertNotIn("soundwalk", before["life_state"])
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}).status_code, 403)
        self.assertEqual(self.client.get(URL, params={"character_id": "missing"}, headers=self.headers).status_code, 404)
        page = self.read()
        self.assertEqual(page["local"]["notes"], "132")
        self.assertEqual(page["takes"], {})
        self.assertEqual(self.atlas()["soundwalk"]["total"], 0)
        for voice in VOICES.values():
            self.assertNotIn(voice.meeting, str(page))
            self.assertNotIn(voice.trace, str(page))
        self.assertEqual(before, storage.load_character(self.cid))

    def test_no_admission_with_false_scene_notes_or_old_save(self):
        page, before = self.read(), storage.load_character(self.cid)
        valid = self.request(page, "listen", "skate", "132")
        for wrong, expected in [
            ({"notes": "123"}, 400), ({"voice": "wheel"}, 400), ({"epoch": "rewound"}, 409),
            ({"notes": [1, 3, 2]}, 422), ({"revision": True}, 422), ({"present": ["琪露诺"]}, 422),
            ({"scene": "雾之湖"}, 422), ({"voice": "rain"}, 400), ({"command": "meet", "notes": ""}, 400),
        ]:
            self.assertEqual(self.send({**valid, **wrong}).status_code, expected)
        self.assertEqual(before, storage.load_character(self.cid))
        for key, flag in [("active_duel", {"status": "active"}), ("status", {"current_scene": "博丽神社", "is_dead": True})]:
            value = storage.load_character(self.cid)
            value["active_duel"] = None
            value[key] = flag
            storage.save_character(self.cid, value)
            blocked = self.read()
            self.assertTrue(blocked["blocked"])
            self.assertEqual(self.send(self.request(blocked, "listen", "skate", "132")).status_code, 400)

    def test_map_hud_and_retries_show_the_same_goals_without_revealing_the_reply(self):
        def resume():
            loaded = self.client.post("/api/ghost/load_character", headers=self.headers, json={
                "character_id": self.cid, "chapter_index": 1,
            })
            self.assertEqual(loaded.status_code, 200, loaded.text)
            return loaded.json()

        self.assertIsNone(resume()["soundwalk"])
        listen = self.request(self.read(), "listen", "skate", "132")
        result = self.send(listen).json()
        goal = result["character"]["soundwalk"]
        self.assertEqual(goal["destination"], "雾之湖")
        self.assertEqual(goal, self.atlas()["soundwalk"])
        self.assertEqual(goal, resume()["soundwalk"])
        trip = {"character_id": self.cid, "operation_id": uuid.uuid4().hex, "target_scene": "雾之湖"}
        for _ in range(2):
            arrival = self.client.post("/api/ghost/travel", json=trip, headers=self.headers)
            self.assertEqual(arrival.json()["character"]["soundwalk"], goal)
        page = self.act(self.read(), "collect")
        waiting = resume()["soundwalk"]
        self.assertEqual(waiting, self.atlas()["soundwalk"])
        self.assertEqual(waiting["waiting"], ["琪露诺"])
        self.assertNotIn(VOICES["skate"].meeting, str(waiting))
        self.assertFalse(waiting["destination"])
        self.act(page, "meet", "skate")
        self.assertEqual(resume()["soundwalk"]["waiting"], [])
        self.assertEqual(self.send(listen).json()["character"]["soundwalk"], resume()["soundwalk"])

    def test_dropouts_detours_idempotence_and_delayed_meeting(self):
        initial = self.read()
        first = self.request(initial, "listen", "skate", "132")
        with ThreadPoolExecutor(max_workers=3) as workers:
            attempts = list(workers.map(lambda _: self.send(first), range(3)))
        self.assertEqual([r.status_code for r in attempts], [200] * 3)
        self.assertEqual(len({r.json()["receipt"]["entry"]["message_id"] for r in attempts}), 1)
        self.assertEqual(self.read()["revision"], initial["revision"] + 1)
        self.assertEqual(self.atlas()["soundwalk"]["destination"], "雾之湖")
        self.assertEqual(self.send({**first, "voice": "clock"}).status_code, 409)
        self.assertEqual(self.send(self.request(initial, "listen", "clock", "132")).status_code, 409)
        detour = self.trip("人间之里")
        self.assertEqual(self.send(self.request(detour, "collect")).status_code, 400)
        self.trip("雾之湖")
        value = storage.load_character(self.cid)
        value.setdefault("npc_runtime", {})["琪露诺"] = {"simulated_location": "人间之里", "simulated_until_hour": 90}
        storage.save_character(self.cid, value)
        p = self.act(self.read(), "collect")
        self.assertFalse(p["takes"]["skate"]["nearby"])
        self.assertFalse(p["takes"]["skate"]["reply"])
        self.assertIn("琪露诺", self.atlas()["soundwalk"]["waiting"])
        self.assertEqual(self.send(self.request(p, "meet", "skate")).status_code, 400)
        saved = storage.load_character(self.cid)
        self.assertFalse(any(x["id"].startswith("soundwalk:") for x in saved["life_state"]["shared_experiences"]))
        p = self.trip("人间之里")
        self.assertTrue(p["takes"]["skate"]["nearby"])
        before = storage.load_character(self.cid)
        old = before["relationship_progress"].get("琪露诺", {}).get("score", 0)
        p = self.act(p, "meet", "skate")
        self.assertEqual(p["takes"]["skate"]["reply"], VOICES["skate"].meeting)
        saved = storage.load_character(self.cid)
        self.assertEqual(saved["relationship_progress"]["琪露诺"]["score"], old + 2)
        self.assertIn("采音帖", life_context(saved, "人间之里"))
        self.assertIn("琪露诺", life_context(saved, "人间之里"))
        records = [e for e in saved["life_state"]["shared_experiences"] if e["id"] == "soundwalk:skate"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["scene"], "人间之里")
        self.assertEqual(self.send(self.request(p, "meet", "skate")).status_code, 400)
        self.assertEqual(self.read(), p)

    def test_both_arrangements_and_encore_use_real_travel_only(self):
        p = self.read()
        self.assertEqual(p["current"], "博丽神社")
        for variant in (0, 1):
            for _ in range(5):
                key = p["local"]["options"][variant]["id"]
                p = self.act(p, "listen", key, game.answer(p["current"]))
                p = self.trip(p["destination"])
                arrived = storage.load_character(self.cid)
                p = self.act(p, "collect")
                after = storage.load_character(self.cid)
                for prop in ("time", "inventory_state", "player_state"):
                    self.assertEqual(arrived[prop], after[prop])
            self.assertTrue(p["returning"])
            self.assertEqual(p["destination"], "博丽神社")
            p = self.act(self.trip(p["destination"]), "perform")
        self.assertEqual(p["total"], 10)
        p = self.act(p, "switch", "skate")
        self.assertEqual(p["score"][0], "skate")
        self.assertEqual(p["shows"][1]["cast"][0], "clock")
        p = self.act(p, "perform")
        self.assertEqual([show["id"] for show in p["shows"]], ["out", "in", "ten"])
        self.assertFalse(p["destination"])
        self.assertNotIn("lantern_trail", storage.load_character(self.cid)["life_state"])
        self.assertEqual(self.send(self.request(p, "perform")).status_code, 400)

    def test_snapshot_diverges_with_no_voice_or_letter_leaks(self):
        pending = self.act(self.read(), "listen", "skate", "132")
        original = self.cid
        snap = storage.create_character_snapshot(original, storage.load_character(original), label="湖与馆", force=True)
        future = self.act(self.trip("雾之湖"), "collect")
        response = self.client.post("/api/ghost/snapshots/restore", headers=self.headers, json={
            "character_id": original, "snapshot_id": snap["snapshot_id"], "branch": True})
        self.assertEqual(response.status_code, 200, response.text)
        self.cid = response.json()["character_id"]
        fork = self.read()
        self.assertEqual(fork["pending"], pending["pending"])
        self.assertNotEqual(fork["epoch"], pending["epoch"])
        stale = self.request(fork, "release")
        self.assertEqual(self.send({**stale, "epoch": pending["epoch"]}).status_code, 409)
        self.act(self.act(fork, "release"), "listen", "clock", "132")
        alternate = self.act(self.trip("红魔馆"), "collect")
        self.assertEqual(set(alternate["takes"]), {"clock"})
        self.cid = original
        self.assertEqual(self.read(), future)

    def test_meeting_and_bond_roll_back_together_if_storage_conflicts(self):
        self.act(self.read(), "listen", "skate", "132")
        self.trip("雾之湖")
        value = storage.load_character(self.cid)
        value.setdefault("npc_runtime", {})["琪露诺"] = {"simulated_location": "雾之湖", "simulated_until_hour": 90}
        storage.save_character(self.cid, value)
        page = self.act(self.read(), "collect")
        before = storage.load_character(self.cid)
        request = self.request(page, "meet", "skate")
        with patch.object(storage, "save_turn_bundle", side_effect=storage.StaleTurnError("冲突")):
            self.assertEqual(self.send(request).status_code, 409)
        self.assertEqual(storage.load_character(self.cid), before)
        retry = self.send(request)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(self.send(request).json(), retry.json())

    def test_cancel_releases_pending_and_bad_import_does_not_break_map(self):
        pending = self.act(self.read(), "listen", "clock", "132")
        self.assertEqual(pending["destination"], "红魔馆")
        released = self.act(pending, "release")
        self.assertFalse(released["destination"])
        self.assertFalse(released["takes"])
        bad = storage.load_character(self.cid)
        bad["life_state"]["soundwalk"]["takes"] = []
        storage.save_character(self.cid, bad)
        self.assertEqual(self.client.get(URL, params={"character_id": self.cid}, headers=self.headers).status_code, 422)
        self.assertTrue(self.atlas()["soundwalk"]["invalid"])
        self.assertEqual(len(self.atlas()["locations"]), 20)
