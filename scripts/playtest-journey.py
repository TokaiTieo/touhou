"""Play a mixed campaign, then fork its earliest choice without editing saves.

Usage: python scripts/playtest-journey.py
The test drives the same FastAPI endpoints as the game, using the integration
helpers for each story. Nothing is written to a player's profile.
"""

import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from report_console import print_report


def walk(press, outings, answer):
    from tests.integration.test_outings_api import CARDS, solve

    guest = outings.act("answer", answer=answer)["pages"][0]["guest"]
    press.find_guest(guest)
    response = outings.act("meet")["pages"][0]
    press.assertTrue(response["reply"])
    card = CARDS["coin"][answer]
    if press.load()["status"]["current_scene"] != card.scene:
        press.trip(card.scene)
    puzzle = outings.read()["pages"][0]["card"]
    journal = outings.act("restore", swaps=solve(puzzle["tiles"]))
    press.assertEqual(journal["pages"][0]["card"]["ending"], card.ending)
    return {"guest": guest, "postcard": card.scene}


def finish_side_stories(press, tune, lamp, kites):
    from backend.services.soundwalk import game

    # The first melody and the shrine invitation were already active at
    # the fork. Finish the five districts before returning to the lamp.
    press.trip("雾之湖")
    page = tune.act(tune.read(), "collect")
    for _ in range(4):
        key = page["local"]["options"][0]["id"]
        route = tune.act(page, "listen", key, game.answer(page["current"]))
        page = tune.act(tune.trip(route["destination"]), "collect")
    concert = tune.act(tune.trip(page["destination"]), "perform")
    press.assertEqual(concert["total"], 5)

    page = lamp.read()
    if page["away"]:
        page = lamp.move(page, "return")
    for choice in ("ledger", "bell", "ledger", "lamp", "guided", "name", "visit"):
        page = lamp.move(page, choice)
    press.assertEqual(page["stage"], "afterword")

    press.find_guest("博丽灵梦")
    kites.act("graze")
    kites.act("read_pattern")
    thread = kites.act("peace")["page"]["spool"][-1]
    press.find_guest(thread["guest"])
    kites.act("deliver", thread["guest"], thread=thread["id"])


def report(press, marker):
    from backend.services.press.editions import ISSUES, LETTER

    photos = []
    for index, issue in enumerate(ISSUES.values()):
        if index:
            press.incident("start_next")
        # Cross both leads with both delivery choices. Alternate the kind of
        # picture across sets, using legal input paths through the sky.
        lead, decision = index % 2, (index // 2) % 2
        page = press.prove(lead)
        if index % 3 == 0:
            marker(f"第 {index + 1} 章落印前")
        printed = press.act("issue", pick=decision, page=page)["printed"]
        plate = printed["photo"]
        witness = issue.leads[lead if decision else 1 - lead].witness
        press.assertEqual(plate["actor"], witness)
        press.find_guest(witness)
        command = press.frames(press.photo(plate["id"]))[(index // 4) % 2]
        response = press.expose(command)
        press.assertEqual(response.status_code, 200, response.text[:160])
        press.assertEqual(len(press.photo(plate["id"])["photos"]), 1)
        photos.append(witness)
        if index in (0, 5) and press.read()["banquet"]:
            press.incident("banquet", travel_to_shrine=True)
    press.assertEqual(press.read()["colophon"]["line"], LETTER)
    return photos


def play(folder, *, revisit=None):
    # Import the backend only after selecting the disposable data directory.
    from fastapi.testclient import TestClient

    from backend import world_manager as storage
    from backend.api import app
    from backend.security import SESSION_TOKEN, TOKEN_HEADER
    from tests.integration.test_choice_points import ChoicePointTests
    from tests.integration.test_kite_api import KiteAPITests
    from tests.integration.test_lantern_api import LanternAPITests
    from tests.integration.test_outings_api import OutingAPITests
    from tests.integration.test_press_api import ATLAS, PressAPITests
    from tests.integration.test_soundwalk_api import SoundwalkAPITests

    if not storage.get_characters_dir().resolve().is_relative_to(Path(folder).resolve()):
        raise RuntimeError("The test needs an isolated profile")

    # Use only the clients' action and assertion helpers. Their individual
    # test fixtures would create six different characters and alter the clock.
    books = (PressAPITests(), OutingAPITests(), ChoicePointTests(),
             SoundwalkAPITests(), LanternAPITests(), KiteAPITests())
    press, outings, saves, tune, lamp, kites = books

    def select(character_id):
        for book in books:
            book.cid = character_id

    def mark(label):
        return saves.post("create", saves.point(label))["snapshot"]["snapshot_id"]

    with TestClient(app) as client:
        for book in books:
            book.client = client
            book.headers = {TOKEN_HEADER: SESSION_TOKEN}
        # A traveller's ID can change who comes to meet them. Keep the two
        # identities stable across disposable profiles so routes are comparable.
        original = press.create(operation_id="journey-shrine-routes-v1")
        select(original)
        outings.act("invite")
        tune.act(tune.read(), "listen", "skate", "132")
        lamp.move(lamp.read(), "paper")
        fork = mark("买空课还是买面具")
        lesson = walk(press, outings, 0)
        finish_side_stories(press, tune, lamp, kites)
        photos = report(press, mark)
        chapter = press.load()
        press.assertEqual(len(press.read()["archive"]), 12)
        press.assertEqual(len(photos), 12)
        rows = saves.rows()
        press.assertEqual(len([row for row in rows if not row.get("manual")]), 40)
        manual = [row["snapshot_id"] for row in rows if row.get("manual")]
        press.assertEqual(len(manual), 5)
        press.assertIn(fork, manual)
        press.assertTrue(press.incident("enter_peace_mode")["peace_mode"])
        before_fork = press.load()

        branch = saves.post("restore", {
            "character_id": original, "snapshot_id": fork, "branch": True,
            "branch_name": "面具", "operation_id": "journey-mask-branch-v1",
        })
        select(branch["character_id"])
        mask = walk(press, outings, 1)
        press.assertEqual((lesson["guest"], mask["guest"]), ("上白泽慧音", "秦心"))
        press.assertNotEqual(lesson["postcard"], mask["postcard"])
        press.assertFalse(press.read()["archive"])
        press.assertEqual(tune.read()["destination"], "雾之湖")

        select(original)
        press.assertEqual(press.load(), before_fork)
        press.assertEqual(len(press.read()["archive"]), 12)
        press.assertEqual(lamp.read()["stage"], "afterword")
        press.assertEqual(press.read(ATLAS)["kites"]["collected"], 1)
        result = {
            "ending": chapter["incident_state"]["ending_id"], "revision": chapter["state_revision"],
            "photos": photos, "original": lesson, "branch": mask,
            "manual_markers": len(manual), "original_unchanged": True,
        }
        if revisit:
            result["revisit"] = revisit(press, saves, branch["character_id"])
        return result


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="touhou-journey-") as directory:
        for key in list(os.environ):
            if key.upper().endswith("_API_KEY") or key.upper().startswith("TOUHOU_"):
                del os.environ[key]
        os.environ.update(TOUHOU_DATA_DIR=directory, TOUHOU_E2E_MOCK_AI="1")
        try:
            print_report(play(directory))
        finally:
            logging.shutdown()
