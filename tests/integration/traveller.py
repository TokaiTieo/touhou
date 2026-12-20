"""Local FastAPI client and a clean save directory per traveller."""

import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import world_manager as storage
from backend.api import app
from backend.security import SESSION_TOKEN, TOKEN_HEADER


class TravellerAPICase(unittest.TestCase):
    player_name = "看图人"

    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {TOKEN_HEADER: SESSION_TOKEN}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def reopen(self):
        response = self.client.post("/api/ghost/load_character", headers=self.headers, json={"character_id": self.cid})
        self.assertEqual(response.status_code, 200, response.text[:180])
        return response.json()

    def create(self, *, operation_id=None):
        body = {"profile": {"name": self.player_name, "origin_preset": "outsider_shrine", "age": 24,
                            "identity": "旅行者", "background": "在渡口等人"}}
        if operation_id is not None:
            body["operation_id"] = operation_id
        response = self.client.post("/api/ghost/create_character", headers=self.headers, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["character_id"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = patch("backend.world_manager.get_characters_dir", return_value=Path(tmp.name))
        directory.start()
        self.addCleanup(directory.stop)
        self.cid = self.create()


ATLAS = "/api/ghost/locations/atlas"


class RouteAPICase(TravellerAPICase):
    """Walk the live atlas and isolate the profile codex as well as the character."""

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("backend.services.codex_service._codex_path", return_value=folder / "codex.json"))
        super().setUp()

    def read(self, url=None, **options):
        res = self.client.get(url or self.book_url, headers=self.headers, params={"character_id": self.cid, **options})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def load(self):
        return storage.load_character(self.cid)

    def trip(self, target):
        result = self.client.post("/api/ghost/travel", headers=self.headers,
            json={"character_id": self.cid, "target_scene": target, "operation_id": uuid.uuid4().hex})
        self.assertEqual(result.status_code, 200, result.text[:200])
        return result.json()

    def find_guest(self, name):
        for _ in range(4):
            atlas = self.read(ATLAS)
            options = [p for p in atlas["locations"] if name in p["expected"]]
            if options:
                place = min(options, key=lambda p: p["minutes"])["name"]
                if place != atlas["current"]:
                    self.trip(place)
                people = self.read("/api/ghost/npcs/by_scene/" + place)["npcs"]
                self.assertIn(name, [n["name"] for n in people], (name, place))
                return place
            waiting = self.client.post("/api/ghost/locations/wait", headers=self.headers, json={
                "character_id": self.cid, "operation_id": uuid.uuid4().hex, "revision": atlas["revision"],
                "epoch": atlas["epoch"]})
            self.assertEqual(waiting.status_code, 200, waiting.text[:120])
        self.fail(f"{name}长时间无法抵达")
