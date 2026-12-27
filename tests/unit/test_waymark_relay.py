"""The unused sketch has an author, never a second unchecked two-way road."""

from unittest import TestCase

from backend.services.waymarks import ledger
from backend.services.waymarks.forks import FORKS
from backend.services.waymarks.sketches import SKETCHES


def example(pick, at=8):
    return {"pick": pick, "at": at, "met": {"at": 12, "scene": "博丽神社"},
            "link": {"at": 12, "mode": "wind"}, "first": {"at": 13, "scene": "魔法之森"}, "visit": 32}


def fixture(book):
    return {"time": {"current_day": 4, "current_hour": 10}, "world_state": {"waybook": book}}


class OtherSketch(TestCase):
    def test_every_offer_has_two_distinct_arrivals_and_its_own_question(self):
        guests = {r.guest for f in FORKS.values() for r in f.paths}
        self.assertEqual(set(SKETCHES), guests)
        self.assertEqual(len(guests), 63)
        lines = {line for g in SKETCHES.values() for line in g}
        self.assertEqual(len(lines), 3 * len(guests))
        for line in lines:
            self.assertGreater(len(line.strip()), 12)

    def test_first_agreement_only_even_when_histories_are_reordered(self):
        for ref, mark in ledger.KNOWN.items():
            for pick in (0, 1):
                rec = example(pick)
                rec["first"]["scene"] = mark.scene
                invite, = ledger.reverse_drafts(ledger.read(fixture({ref: rec}))).values()
                self.assertEqual(invite, ledger.route(mark, 1 - pick))
                self.assertNotEqual(invite.guest, ledger.route(mark, pick).guest)
                self.assertFalse(ledger.reverse_drafts({ref: {k: v for k, v in rec.items() if k != "visit"}}))
        first, last = example(1), example(0, 9)
        for rows in ({"moss.1": last, "moss.0": first}, {"moss.0": first, "moss.1": last}):
            self.assertEqual(list(ledger.reverse_drafts(ledger.read(fixture(rows)))), ["moss.0"])
            self.assertEqual(ledger.reverse_drafts(rows)["moss.0"].guest, "矢田寺成美")
            self.assertFalse(ledger.reverse_drafts({**rows, "moss.0": {"pick": 1, "at": 8}}))

    def test_broken_or_duplicate_arrow_cannot_change_a_save(self):
        permit = {"pick": 0, "at": 33, "scene": "人间之里"}
        valid = {**example(0), "relay": permit}

        def read(rec):
            return ledger.read(fixture({"moss.0": rec}))

        self.assertEqual(read(valid)["moss.0"], valid)
        for bad in (None, "late", {}, dict(permit, at=31), dict(permit, at=96),
                    dict(permit, pick=False), dict(permit, pick=2), dict(permit, scene=""),
                    dict(permit, guest="橙"), dict(permit, arrived=33), dict(permit, arrived=84)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read({**valid, "relay": bad})
        with self.assertRaises(ValueError):
            read({k: v for k, v in valid.items() if k != "visit"})
        with self.assertRaises(ValueError):
            ledger.read(fixture({"moss.0": valid, "moss.1": {**valid, "at": 9}}))

    def test_old_ordinary_arrow_does_not_accelerate_a_later_fully_opened_road(self):
        from backend.services.world_economy_service import preview_travel, travel_hours

        older, newer = example(0), example(1, 10)
        for record in (older, newer):
            record["first"]["scene"] = "人间之里"
        older["relay"] = {"at": 34, "pick": 0, "scene": "博丽神社"}
        c = fixture({"touhou_rift.0": older, "touhou_rift.1": newer})
        c["status"] = {"current_scene": "人间之里"}
        target = "命莲寺"
        self.assertEqual(ledger.read(c)["touhou_rift.0"], older)
        normal = preview_travel(c, target)
        self.assertEqual(normal["minutes"], travel_hours("人间之里", target) * 60 - 15)
        self.assertEqual(normal["relay"]["guest"], "多多良小伞")
        link = preview_travel(c, target, waymark="touhou_rift.1")
        self.assertEqual(link["minutes"], 15)
        self.assertNotIn("relay", link)
        self.assertNotIn("arrived", older["relay"])
