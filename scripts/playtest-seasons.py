"""Two full volumes in a single timeline, with a second character left untouched.

python scripts/playtest-seasons.py
The first volume also plays the mixed campaign, four side stories, twelve
portraits and a fork through playtest-journey. The epilogue follows all 20
paper signs in the same save before export. No profile or clock edits.
"""

import logging
import os
import runpy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from report_console import print_report


def go(book, scene):
    from tests.integration.traveller import ATLAS

    plan = book.read(ATLAS)
    if scene != plan["current"]:
        row = next(r for r in plan["locations"] if r["name"] == scene)
        t = book.trip(scene)["travel"]
        book.assertEqual((t["time_cost"] * 60, t["fatigue_delta"], t["pollution_delta"]),
                         (row["minutes"], row["fatigue"], row["pollution"]))


def wait(book, key, *, market=False):
    for _ in range(6):
        page = book.read()
        row = (next(r for r in page["markets"] if r["key"] == key) if market else book.row(page, key))
        if row["ready" if market else "present"]:
            return
        plan = row["wait"]
        book.assertIn("until", plan, row)
        bed = plan.get("bed") or {}
        before = book.load()
        stay = (bed and not bed.get("blocked") and bed["fatigue"] >= 12
                and (not bed["fee"] or before["player_state"]["疲劳"] >= 42))
        book.act(key, "sleep" if stay else "wait", until=plan["until"])
        after = book.load()
        paid = before["inventory_state"]["currency"] - after["inventory_state"]["currency"]
        gained = before["player_state"]["疲劳"] - after["player_state"]["疲劳"]
        book.assertEqual((paid, gained), (bed["fee"], bed["fatigue"]) if stay else (0, 0))
    book.fail(f"Missed the shift at {key}")


def open_road(book, row, mode, pick, side, partner=None):
    key, start = row["id"], row["scene"]
    go(book, start)
    road = book.lay(key, mode, pick)["route"]
    go(book, start)
    book.assertTrue(book.cross(key, road["destination"])["first_crossing"])
    book.cross(key, start)
    wait(book, key)
    book.act(key, "visit")
    table = book.act(key, "share", pick=side)["table"]
    if partner:
        book.act(key, "pair", partner=partner)
        wait(book, key, market=True)
        book.act(key, "stamp")
    go(book, table["from"])
    opening = book.cross(key, table["scene"])["tea_opened"]
    book.assertEqual(opening["scene"], table["scene"])
    book.assertTrue(opening["outcome"])
    return road


def check_town(book, count):
    summary = book.reopen()["waymarks"]
    book.assertEqual(summary["count"], 20)
    book.assertEqual(summary["linked"], count)
    book.assertEqual(summary["visited"], count)
    book.assertEqual(len(summary["tables"]), count)
    book.assertTrue(all(r["opened"] for r in summary["tables"]))
    book.assertEqual(len(summary["markets"]), min(count // 2, 10))
    book.assertTrue(all(m["stamped"] for m in summary["markets"]))


def first_volume(book):
    for scene in ("博丽神社", "魔法之森", "博丽神社", "地灵殿", "地狱", "永远亭", "月之都"):
        go(book, scene)
    page = book.read()
    book.assertEqual(len(page["rows"]), 20)
    first = (page["current"], "魔法之森", "博丽神社", "人间之里")
    rows = sorted(page["rows"], key=lambda r: first.index(r["scene"]) if r["scene"] in first else len(first))
    for i, row in enumerate(rows):
        partner = rows[i - 1]["id"] if i % 2 else None
        open_road(book, row, "shade" if i % 2 else "wind", i // 2 % 2,
                  i // 2 % 2 if i < 8 else i % 2, partner)
        check_town(book, i + 1)


def second_volume(book, press):
    from backend.services.press.editions import ISSUES
    from backend.services.waymarks import ledger

    original = book.read()
    previous = {r["id"].split(".")[0]: r for r in original["rows"]}
    protected = ledger.read(book.load())
    results = []
    for i, key in enumerate(ISSUES):
        press.incident("start_next" if i else "start_ng_plus")
        old = previous[key]
        page = press.prove(1 - i % 2)
        side = 1 - int(old["id"][-1])
        done = press.act("issue", pick=side, page=page)
        book.assertEqual(len(done["archive"]), 13 + i)
        scene = old["scene"]
        go(book, scene)
        journal = book.read()
        book.assertEqual(len(journal["rows"]), 21 + i)
        book.assertFalse(book.row(journal, old["id"])["current_face"])
        fresh = book.row(journal, f"{key}.{side}")
        book.assertTrue(fresh["current_face"])
        # Both versions of the same street must still work, in both directions.
        book.assertNotIn("first_crossing", book.cross(old["id"], old["route"]["destination"]))
        book.cross(old["id"], scene)
        road = open_road(book, fresh, "wind" if i % 2 else "shade", 0, i % 2)
        book.assertNotEqual(road["guest"], old["route"]["guest"])
        book.assertNotEqual(road["destination"], old["route"]["destination"])
        check_town(book, 21 + i)
        imprint = book.row(book.read(), fresh["id"])
        book.assertEqual(imprint["direction"], "both")
        book.assertCountEqual(imprint["post"]["guests"], [road["guest"], old["route"]["guest"]])
        latest = next(p for p in press.read()["archive"] if p["key"] == key and p["cycle"] == 2)
        book.assertEqual(latest["landmark"]["direction"], "both")
        current = ledger.read(book.load())
        book.assertEqual(protected, {k: current[k] for k in protected})
        results.append({"scene": scene, "then": [old["title"], old["route"]["guest"], old["route"]["title"]],
                        "now": [fresh["title"], road["guest"], road["title"]]})
    journal = book.read()
    posts = [r["post"]["story"] for r in journal["rows"] if r["current_face"] and r.get("post")]
    book.assertEqual(len(set(posts)), 12)
    return {"day": journal["day"], "changes": results, "signposts": len(posts)}


def deliver_signs(book):
    """Carry one sketch per place, then compare the first, reverse and repeat trips."""
    from backend.services.waymarks.sketches import SKETCHES
    from tests.integration.traveller import ATLAS

    pending = book.read()["summary"]["drafts"]
    book.assertEqual(len(pending), 20)
    for i, draft in enumerate(pending):
        key, name = draft["id"], draft["guest"]
        book.find_guest(name)
        arrow = book.act(key, "relay", pick=i % 2)["draft"]["arrow"]
        book.assertFalse(arrow["used"])
        text = SKETCHES[name].inbound if i % 2 else SKETCHES[name].outbound
        start, end = arrow["start"], arrow["end"]
        go(book, start)
        for leg, scene in enumerate((end, start, end)):
            plan = book.read(ATLAS)
            forecast = next(p for p in plan["locations"] if p["name"] == scene)
            book.assertEqual("relay" in forecast, leg != 1)
            if leg != 1:
                book.assertEqual(forecast["relay"]["used"], leg == 2)
            trip = book.trip(scene)["travel"]
            book.assertEqual((trip["time_cost"] * 60, trip["fatigue_delta"], trip["pollution_delta"]),
                             (forecast["minutes"], forecast["fatigue"], forecast["pollution"]))
            book.assertEqual(trip.get("relay_story"), text if not leg else None)
            book.assertEqual(text in trip["travel_note"], not leg)
            book.assertCountEqual(forecast["expected"], [npc["name"] for npc in book.people(scene)],
                                  f"{key} at {scene} on day {forecast['arrival_day']} {forecast['arrival_hour']}")
        page = book.read()
        signs = page["summary"]["arrows"]
        book.assertEqual(len(signs), i + 1)
        book.assertTrue(all(s["used"] for s in signs))
        book.assertEqual(book.row(page, key)["draft"]["arrival"], text)
    go(book, "人间之里")
    check_town(book, 32)
    loaded = book.reopen()["waymarks"]
    book.assertFalse(loaded["drafts"])
    book.assertEqual(len(loaded["arrows"]), 20)
    return {"signs": len(pending), "trips_checked": len(pending) * 3, "day": book.read()["day"]}


def portable(book):
    """Check the real export, including archived dialogue, then move only the imported copy."""
    from backend import world_manager as storage

    origin = book.cid
    source = storage.get_characters_dir() / f"{origin}.json"
    before = source.read_bytes()
    journal = book.read()

    def export():
        response = book.client.get("/api/ghost/export_character/" + book.cid, headers=book.headers)
        book.assertEqual(response.status_code, 200)
        return response.json()

    payload = export()
    history = len(payload["conversation_history"])
    book.assertGreater(history, 400)
    response = book.client.post("/api/ghost/import_character", headers=book.headers, json={"character_data": payload})
    book.assertEqual(response.status_code, 200, response.text[:200])
    book.cid = response.json()["character_id"]
    book.assertNotEqual(book.cid, origin)
    try:
        other = export()
        for key in ("conversation_history", "world_state", "campaign_state", "npc_memories"):
            book.assertTrue(other[key] == payload[key], key)
        for save in (payload, other):
            for key in ("last_updated", "state_revision"):
                save["tasks_export"].pop(key, None)
        book.assertEqual(other["tasks_export"], payload["tasks_export"])
        imported = book.read()
        for field in ("rows", "summary", "markets", "album", "tea"):
            book.assertTrue(journal[field] == imported[field], field)
        book.assertFalse(book.read("/api/ghost/waymarks/branches")["points"])
        checkpoint, = storage.inspect_character_snapshots(book.cid)
        book.assertEqual(checkpoint["history_count"], history)
        book.assertTrue(checkpoint["recoverable"])
        book.assertFalse(checkpoint.get("manual"))
        street = next(r for r in imported["rows"] if r["scene"] == journal["current"] and r.get("post"))
        book.cross(street["id"], street["route"]["destination"])
        book.assertNotEqual(book.read()["current"], journal["current"])
        book.assertTrue(before == source.read_bytes())
    finally:
        book.cid = origin
    book.assertTrue(book.read() == journal)
    return history


def revisit(press, saves, other_id):
    from backend import world_manager as storage
    from tests.integration.test_waymark_market import FairCase

    other = storage.get_characters_dir() / f"{other_id}.json"
    untouched = other.read_bytes()
    manual = {r["snapshot_id"] for r in saves.rows() if r.get("manual")}
    book = FairCase()
    book.client, book.headers, book.cid = press.client, press.headers, press.cid
    first_volume(book)
    day = book.read()["day"]
    report = second_volume(book, press)
    report["epilogue"] = deliver_signs(book)
    report["exported_messages"] = portable(book)
    book.assertTrue(untouched == other.read_bytes(), "The other traveller changed")
    book.assertEqual(manual, {r["snapshot_id"] for r in saves.rows() if r.get("manual")})
    return {"first_day_complete": day, "second": report, "roads": 32, "teahouses": 32, "fairs": 10}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="touhou-seasons-") as directory:
        for key in list(os.environ):
            if key.upper().endswith("_API_KEY") or key.upper().startswith("TOUHOU_"):
                del os.environ[key]
        os.environ.update(TOUHOU_DATA_DIR=directory, TOUHOU_E2E_MOCK_AI="1")
        try:
            mixed = runpy.run_path(str(Path(__file__).with_name("playtest-journey.py")))
            print_report(mixed["play"](directory, revisit=revisit))
        finally:
            logging.shutdown()
