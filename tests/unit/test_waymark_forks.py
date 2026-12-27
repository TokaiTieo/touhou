"""Every route has a unique person, two real ends and consequences of its own."""

from unittest import TestCase

from backend.services.npc_identity_service import npc_registry
from backend.services.waymarks.forks import FORKS
from backend.services.waymarks.places import SITES


class CrossroadsTests(TestCase):
    def test_every_person_and_endpoint_can_be_found(self):
        people = npc_registry()[1]
        self.assertEqual(set(FORKS), set(SITES))
        scenes = {site.scene for site in SITES.values()}
        roads = []
        links = set()
        for key, fork in FORKS.items():
            site = SITES[key]
            self.assertEqual(len(fork.paths), len(site.faces) + 1)
            self.assertGreater(len(fork.question), 18)
            for road in fork.paths:
                self.assertIn(road.guest, people)
                self.assertIn(road.destination, scenes)
                self.assertNotEqual(road.destination, site.scene)
                roads.append(road)
                links.add(frozenset((road.destination, site.scene)))
        self.assertEqual(len(roads), 63)
        self.assertEqual(len(links), len(roads))
        for field in ("guest", "title", "request", "answer", "news", "reunion"):
            self.assertEqual(len({getattr(road, field) for road in roads}), len(roads), field)
