"""Exercise both outcomes of every paper route with real travel and commitments.

Run with python scripts/playtest-waymarks.py. Only the original unlock is seeded
in a disposable profile. The subsequent journal, NPC, travel and reload checks
use live routes and the same revision constraints as interactive players.
"""

import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from report_console import print_report


def unlock(traveller, key, face):
    """Arrange only a prior milestone; all subsequent actions use the live API."""
    from backend import world_manager as storage
    from backend.services.kites.album import TAILS
    from backend.services.lantern import story
    from backend.services.outings import puzzle
    from backend.services.outings.postcards import CARDS
    from backend.services.soundwalk import game
    from backend.services.waymarks.places import EDITION, SITES, TRAIL
    from tests.unit.test_lantern_story import play
    from tests.unit.test_soundwalk import SoundwalkTests
    from tests.unit.test_waymarks import edition

    record = traveller.load()
    life = record.setdefault("life_state", {})
    if key in EDITION:
        life["press"] = {"version": 1, "active": None, "archive": [edition(key, face)]}
    elif key in TRAIL:
        record.setdefault("world_state", {}).setdefault("first_paths", {})[key] = face
    elif key == "card":
        paper = {"at": 6, "scene": CARDS["coin"][face].scene, "moves": puzzle.shortest(puzzle.deal("coin", face))}
        visit = {"origin": "博丽神社", "detour": None, "start": 3, "answer": face, "end": 4,
                 "met": {"scene": "人间之里", "at": 5}, "postcard": paper}
        life["outings"] = {"version": 1, "active": None, "pages": {"coin": visit}}
    elif key == "song":
        music, here = game.initial(), "博丽神社"
        for v in ((0, 1) if face == 2 else (face,)):
            for _ in range(5):
                music, here = SoundwalkTests().trip(music, here, v)
            music, _ = game.advance(music, music["origin"], "perform")
        if face == 2:
            music, _ = game.advance(music, music["origin"], "perform")
        life["soundwalk"] = music
    elif key == "thread":
        ends = ("duel", "peace")
        book = life["kites"] = {}
        for outcome in (ends if face == 2 else (ends[face],)):
            stamp = next(k for k, (_, which, _) in TAILS.items() if which == outcome)
            book[stamp] = {"sent": "博丽神社", "received": "雾之湖"}
    elif key == "lamp":
        ending = ("home", "name", "relay")[face]
        steps = list(play(story.initial(), "paper", ("ledger", "bell"), "ledger",
                          "lamp", "letter" if face == 2 else "guided", ending))
        life["lantern_trail"] = steps[-1][2]
    else:
        raise ValueError(key)
    storage.save_character(traveller.cid, record)
    scene = SITES[key].scene
    if scene != record["status"]["current_scene"]:
        traveller.trip(scene)
    return f"{key}.{face}"


def walk(traveller, ref, pick, road, mode):
    from backend.services.waymarks.afterwords import LETTERS
    from tests.unit.test_waymark_folds import solution

    offer = traveller.row(traveller.read(), ref)
    traveller.assertNotIn("news", offer)
    name = traveller.seek(ref, pick)
    traveller.assertEqual(name, road.guest)
    response = traveller.act(ref, "meet")
    traveller.assertEqual(response["answer"], road.answer)
    traveller.assertEqual(response["route"]["destination"], road.destination)
    traveller.assertEqual(traveller.reopen()["waymarks"]["fold"], ref)
    page = traveller.act(ref, "join", folds=solution(response["diagram"], mode))
    traveller.assertEqual(page["link"]["mode"], mode)
    start = page["scene"]
    if traveller.read()["current"] != start:
        traveller.trip(start)
    first = traveller.cross(ref, road.destination)
    traveller.assertEqual(first["first_crossing"], road.news)
    last = traveller.cross(ref, start)
    traveller.assertNotIn("first_crossing", last)
    traveller.assertEqual(traveller.reopen()["waymarks"]["linked"], 1)
    for _ in range(4):
        row = traveller.row(traveller.read(), ref)
        if row["present"]:
            break
        traveller.act(ref, "wait", until=row["wait"]["until"])
    else:
        raise AssertionError((ref, name, "missed shift"))
    recollection = traveller.act(ref, "visit")
    traveller.assertEqual(recollection["reunion"], road.reunion)
    traveller.assertEqual(traveller.reopen()["waymarks"]["visited"], 1)
    side = int(mode == "shade")
    table = traveller.act(ref, "share", pick=side)["table"]
    traveller.assertNotIn("outcome", table)
    traveller.assertEqual(table["offer"], LETTERS[name].offer)
    if not side:
        traveller.assertNotIn("tea_opened", traveller.cross(ref, road.destination))
    delivery = traveller.cross(ref, table["scene"])
    result = delivery["tea_opened"]
    traveller.assertEqual(result["outcome"], LETTERS[name].away if side else LETTERS[name].home)
    traveller.assertIn(result["outcome"], delivery["travel_note"])
    traveller.assertTrue(traveller.reopen()["waymarks"]["tables"][0]["opened"])
    traveller.assertTrue(traveller.read()["tea"]["blocked"])
    receipt = traveller.load()
    remembered = [m["source_event_id"] for m in receipt["npc_memories"][name] if "source_event_id" in m]
    traveller.assertEqual(remembered.count(f"offline:wayside:{ref}:meet"), 1)
    traveller.assertEqual(remembered.count(f"offline:wayside:{ref}:visit"), 1)
    traveller.assertEqual(remembered.count(f"offline:wayside:{ref}:share"), 1)
    return {"seat": table["scene"], "reply": result["outcome"], "crossings": 4 - side,
            "id": ref, "pick": pick, "npc": name, "met": response["met"]["scene"], "mode": mode,
            "road": road.title, "destination": road.destination, "minutes": first["time_cost"] * 60,
            "reunion": recollection["visit"], "token": recollection["token"]}


def play(folder):
    from backend import world_manager as storage
    from backend.services.waymarks import ledger
    from tests.integration.test_waymark_travel import Crossroads

    if not storage.get_characters_dir().resolve().is_relative_to(Path(folder).resolve()):
        raise RuntimeError("The test needs an isolated profile")
    traveller = Crossroads()
    hits = []
    traveller.setUpClass()
    try:
        for mark in ledger.KNOWN.values():
            for pick in (0, 1):
                for mode in ("wind", "shade"):
                    traveller.cid = traveller.create(operation_id=f"river-route-{mark.key}-{mark.face}-{pick}-{mode}-v1")
                    ref = unlock(traveller, mark.key, mark.face)
                    road = ledger.route(mark, pick)
                    with_context = (ref, pick, mode)
                    try:
                        hits.append(walk(traveller, ref, pick, road, mode))
                    except Exception as exc:
                        raise RuntimeError(with_context) from exc
    finally:
        traveller.tearDownClass()
    traveller.assertEqual(len({x["npc"] for x in hits}), 63)
    traveller.assertEqual(len(hits), 172)
    replies = len({x["reply"] for x in hits})
    traveller.assertEqual(replies, 126)
    return {"people": 63, "journeys": len(hits), "crossings": sum(x["crossings"] for x in hits), "replies": replies,
            "tokens": len({x["token"] for x in hits}), "details": hits}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="touhou-ways-") as directory:
        for key in list(os.environ):
            if key.upper().endswith("_API_KEY") or key.upper().startswith("TOUHOU_"):
                del os.environ[key]
        os.environ.update(TOUHOU_DATA_DIR=directory, TOUHOU_E2E_MOCK_AI="1")
        try:
            print_report(play(directory))
        finally:
            logging.shutdown()
