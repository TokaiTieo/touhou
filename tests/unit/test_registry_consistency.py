import copy
import unittest
from unittest.mock import patch

from backend.services import npc_identity_service as identity


class RegistryConsistencyTests(unittest.TestCase):
    def test_every_field_uses_one_snapshot_then_next_character_sees_reload(self):
        def registry(name):
            return identity._parse_registry_document({
                "npcs": [{"id": "npc_bell", "name": name}],
                "aliases": {"小铃": name},
                "id_aliases": {"npc_bell_old": "npc_bell"},
            })

        source = {
            "npc_agency": {"social_graph": {"old": {"npcs": ["小铃", "纸灯"]}}},
            "life_state": {"diaries": {"npc_bell_old": [{"owner_npc_name": "小铃"}]}},
            "open_events": [{"npc_name": "小铃", "npc_id": "npc_bell_old", "detail": "小铃曾来过"}],
            "relationship_dimensions": {"小铃": {"status": "friend"}},
            "semantic_memory_index": {"小铃": {"old": True}},
        }
        before, after = registry("初铃"), registry("晚铃")
        original = copy.deepcopy((before, after))
        with patch.object(identity, "_registry_data", side_effect=(before, after)) as lookups:
            for name in ("初铃", "晚铃"):
                value = copy.deepcopy(source)
                self.assertTrue(identity.migrate_npc_identities(value))
                self.assertIn(name, value["relationship_dimensions"])
                self.assertEqual(value["open_events"][0], {
                    "npc_name": name, "npc_id": "npc_bell", "detail": "小铃曾来过"})
                self.assertIn(name, next(iter(value["npc_agency"]["social_graph"].values()))["npcs"])
                self.assertEqual(value["life_state"]["diaries"]["npc_bell"][0]["owner_npc_name"], name)
                self.assertEqual(value["semantic_memory_index"], {})
                self.assertEqual(value["npc_identity_archive"]["open_events"], source["open_events"])
        self.assertEqual(lookups.call_count, 2)
        self.assertEqual(original, (before, after))
