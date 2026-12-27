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

    def test_complete_memory_has_no_registry_work_and_legacy_buckets_share_one_lookup(self):
        from backend.services.npc_memory_service import upgrade_npc_memory_metadata

        def catalog(tag):
            return identity._parse_registry_document({
                "npcs": [{"id": "bell-" + tag, "name": tag}],
                "aliases": {"小铃": tag},
                "id_aliases": {"bell-old": "bell-" + tag},
            })

        preserved = {"owner_npc_id": "witness", "owner_npc_name": "旧名", "summary": "小铃的旧事"}
        raw = {"npc_memories": {"小铃": [*({"summary": str(n)} for n in range(120)), preserved],
                                "路人": [{"summary": "路上"}]},
               "npc_memory_layers": {"bell-old": {"today": [{"owner_npc_name": "当时的称呼"}]}},
               "npc_memory_archive": {"小铃": [{"summary": "纸条", "archive_identity": "saved"}]}}
        snapshots = [catalog("晨铃"), catalog("暮铃")]
        before = copy.deepcopy(snapshots)
        with patch.object(identity, "_registry_data", side_effect=snapshots) as lookups:
            for tag in ("晨铃", "暮铃"):
                value = copy.deepcopy(raw)
                self.assertTrue(upgrade_npc_memory_metadata(value))
                notes = value["npc_memories"]["小铃"]
                self.assertTrue(all(n["owner_npc_name"] == tag for n in notes[:-1]))
                self.assertTrue(all(n["owner_npc_id"] == "bell-" + tag for n in notes[:-1]))
                self.assertEqual(notes[-1], {**notes[-1], **preserved})
                stranger = value["npc_memories"]["路人"][0]
                self.assertIsNone(stranger["owner_npc_id"])
                self.assertEqual(stranger["owner_npc_name"], "路人")
                layer = value["npc_memory_layers"]["bell-old"]["today"][0]
                self.assertEqual((layer["owner_npc_id"], layer["owner_npc_name"]), ("bell-" + tag, "当时的称呼"))
                archived = value["npc_memory_archive"]["小铃"][0]
                self.assertEqual((archived["archive_identity"], archived["owner_npc_name"]), ("saved", tag))
                done = copy.deepcopy(value)
                self.assertFalse(upgrade_npc_memory_metadata(value))
                self.assertEqual(value, done)
        self.assertEqual(lookups.call_count, 2)
        self.assertEqual(snapshots, before)
