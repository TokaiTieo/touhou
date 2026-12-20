"""Exercise the real travel endpoint with 90 local trips and a delayed retry.

Run from the repository with the development dependencies installed. The
character, world files, database and all snapshots live in temporary storage.
"""

import json
import logging
import os
import statistics
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

STOPS = ("人间之里", "雾之湖", "红魔馆", "魔法之森", "妖怪之山", "博丽神社")


def measure():
    from backend import world_manager as storage
    from backend.services import npc_identity_service as roles
    from tests.integration.traveller import TravellerAPICase

    with ExitStack() as stack:
        case = TravellerAPICase()
        case.setUpClass()
        stack.callback(case.tearDownClass)
        stack.callback(case.doCleanups)
        case.setUp()
        cid = case.cid

        def travel(payload):
            started = time.perf_counter()
            response = case.client.post("/api/ghost/travel", json=payload, headers=case.headers)
            elapsed = (time.perf_counter() - started) * 1000
            response.raise_for_status()
            return elapsed, response.json()

        trips, loads = [], []
        for step in range(90):
            request = {"character_id": cid, "target_scene": STOPS[step % len(STOPS)], "operation_id": uuid.uuid4().hex}
            elapsed, reply = travel(request)
            trips.append(elapsed)
            started = time.perf_counter()
            character = storage.load_character(cid)
            loads.append((time.perf_counter() - started) * 1000)
            case.assertEqual(character["status"]["current_scene"], request["target_scene"])
            if step == 31:
                earlier, expected = request, reply

        case.assertEqual(travel(earlier)[1], expected)
        with patch.object(roles, "_registry_data", wraps=roles._registry_data) as reads:
            case.assertEqual(storage.load_character(cid), character)
        path = storage.get_characters_dir() / (cid + ".json")
        snap = storage.create_character_snapshot(cid, character, label="路测", force=True)
        snapshot = storage.get_character_snapshots_dir(cid) / (snap["snapshot_id"] + ".json")
        case.assertEqual(json.loads(path.read_text(encoding="utf-8")), character)
        case.assertEqual(json.loads(snapshot.read_text(encoding="utf-8"))["character"]["command_receipts"], [])

        return {
            "synthetic_only": True, "trips": len(trips), "retry_of_trip": 32,
            "retained_commands": len(character["command_receipts"]), "registry_reads_on_last_load": reads.call_count,
            "save_bytes": path.stat().st_size, "snapshot_bytes": snapshot.stat().st_size,
            "same_save_indented_bytes": len(json.dumps(character, ensure_ascii=False, indent=2).encode()),
            "trip_medians_per_10_ms": [round(statistics.median(trips[i:i+10]), 2) for i in range(0, 90, 10)],
            "load_medians_per_10_ms": [round(statistics.median(loads[i:i+10]), 2) for i in range(0, 90, 10)],
        }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="touhou-travel-") as root:
        os.environ["TOUHOU_DATA_DIR"] = root
        os.environ["TOUHOU_E2E_MOCK_AI"] = "1"
        try:
            print(json.dumps(measure(), ensure_ascii=False, indent=2))
        finally:
            # Windows keeps the app log locked while its file handler is open.
            logging.shutdown()
