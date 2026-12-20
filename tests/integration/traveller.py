"""Local FastAPI client and a clean save directory per traveller."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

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

    def create(self):
        response = self.client.post("/api/ghost/create_character", headers=self.headers,
            json={"profile": {"name": self.player_name, "origin_preset": "outsider_shrine", "age": 24,
                              "identity": "旅行者", "background": "在渡口等人"}})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["character_id"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = patch("backend.world_manager.get_characters_dir", return_value=Path(tmp.name))
        directory.start()
        self.addCleanup(directory.stop)
        self.cid = self.create()
