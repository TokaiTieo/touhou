import copy
import json
import tempfile
import unittest
from pathlib import Path

from backend.services.content_validation_service import (
    list_content_backups,
    list_editable_content,
    read_editable_content,
    restore_content_backup,
    save_editable_content,
    validate_editable_content,
    validate_world_content,
)


class ContentValidationTests(unittest.TestCase):
    @property
    def world_root(self):
        return Path(__file__).resolve().parents[2] / "worlds" / "world_touhou"

    def test_bundled_content_matches_schemas_and_references(self):
        result = validate_world_content(self.world_root)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(result["counts"]["locations"], 20)
        self.assertGreaterEqual(result["counts"]["npcs"], 90)
        self.assertGreaterEqual(result["counts"]["world_info_entries"], 60)
        self.assertEqual(result["counts"]["offline_waymarks_sites"], 20)
        self.assertEqual(result["counts"]["offline_waymarks_routes"], 63)
        self.assertEqual(result["counts"]["offline_waymarks_npcs"], 63)
        self.assertEqual(result["counts"]["offline_waymarks_kettles"], 20)
        self.assertEqual(result["counts"]["offline_waymarks_nights"], 20)

    def test_broken_waymarks_location_and_npc_references_fail_validation(self):
        from backend.services.content_validation_service import (
            _extract_python_literal_constants,
            _validate_waymarks_tables,
        )
        from backend.services.waymarks import (
            afterwords,
            forks,
            places,
            sketches,
            streets,
            wares,
            woodcuts,
        )

        locations_doc = json.loads((self.world_root / "locations" / "location_base.json").read_text(encoding="utf-8-sig"))
        npcs_doc = json.loads((self.world_root / "npcs" / "npc_index.json").read_text(encoding="utf-8-sig"))
        incidents_doc = json.loads((self.world_root / "incidents.json").read_text(encoding="utf-8-sig"))
        location_names = {item["name"] for item in locations_doc["locations"]}
        npc_names = {item["name"] for item in npcs_doc["npcs"]}
        incident_ids = {item["id"] for item in incidents_doc["incidents"]}
        project_root = Path(__file__).resolve().parents[2]
        kettles = dict(
            _extract_python_literal_constants(
                project_root / "backend" / "services" / "waymarks" / "tea.py", ("KETTLES",)
            )["KETTLES"]
        )
        nights = dict(
            _extract_python_literal_constants(
                project_root / "backend" / "services" / "waymarks" / "lodging.py", ("NIGHTS",)
            )["NIGHTS"]
        )

        broken_sites = dict(places.SITES)
        first_site_key = next(iter(broken_sites))
        broken_sites[first_site_key] = broken_sites[first_site_key]._replace(scene="不存在的雾桥")

        broken_forks = dict(forks.FORKS)
        first_fork = broken_forks[first_site_key]
        broken_road = first_fork.paths[0]._replace(guest="虚构访客", destination="不存在的终点")
        broken_forks[first_site_key] = first_fork._replace(paths=(broken_road, *first_fork.paths[1:]))

        broken_goods = dict(wares.GOODS)
        broken_goods["幽灵商贩"] = next(iter(wares.GOODS.values()))
        broken_kettles = dict(kettles)
        broken_kettles["不存在的茶棚"] = next(iter(kettles.values()))
        broken_nights = dict(nights)
        broken_nights["不存在的客栈"] = next(iter(nights.values()))

        errors = []
        _validate_waymarks_tables(
            location_names=location_names,
            npc_names=npc_names,
            incident_ids=incident_ids,
            errors=errors,
            project_root=project_root,
            sites=broken_sites,
            edition=places.EDITION,
            album=places.ALBUM,
            trail=places.TRAIL,
            approaches=places.APPROACHES,
            forks=broken_forks,
            goods=broken_goods,
            sketches=sketches.SKETCHES,
            letters=afterwords.LETTERS,
            impressions=streets.IMPRESSIONS,
            duets=streets.DUETS,
            books=woodcuts.BOOKS,
            kettles=broken_kettles,
            nights=broken_nights,
        )
        self.assertTrue(any("waymarks.places.SITES unknown location" in err for err in errors), errors)
        self.assertTrue(any("waymarks.forks.FORKS unknown destination" in err for err in errors), errors)
        self.assertTrue(any("waymarks.forks.FORKS unknown guest NPC" in err for err in errors), errors)
        self.assertTrue(any("waymarks.wares.GOODS unknown NPC" in err for err in errors), errors)
        self.assertTrue(any("waymarks.tea.KETTLES unknown location" in err for err in errors), errors)
        self.assertTrue(any("waymarks.lodging.NIGHTS unknown location" in err for err in errors), errors)

    def test_duplicate_and_broken_reference_are_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            for relative in (
                "locations/location_base.json",
                "npcs/npc_index.json",
                "npc_schedules.json",
                "events.json",
                "incidents.json",
                "world_info.json",
            ):
                target = temp_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((self.world_root / relative).read_bytes())
            npc_path = temp_root / "npcs" / "npc_index.json"
            document = json.loads(npc_path.read_text(encoding="utf-8-sig"))
            duplicate = copy.deepcopy(document["npcs"][0])
            duplicate["location_id"] = "missing_location"
            document["npcs"].append(duplicate)
            npc_path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
            result = validate_world_content(temp_root)
            self.assertFalse(result["valid"])
            self.assertTrue(any("duplicate npc id" in error for error in result["errors"]))
            self.assertTrue(any("npc location does not exist" in error for error in result["errors"]))

    def test_content_editor_whitelist_validation_and_backup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir) / "world"
            backup_root = Path(temp_dir) / "backups"
            for relative in (
                "world.json", "locations/location_base.json", "npcs/npc_index.json",
                "npc_schedules.json", "events.json", "incidents.json", "world_info.json",
            ):
                target = temp_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((self.world_root / relative).read_bytes())
            files = list_editable_content(temp_root)
            self.assertTrue(any(item["path"] == "npcs/npc_index.json" for item in files))
            descriptor = read_editable_content(temp_root, "world.json")["editor"]
            self.assertTrue(all(item["item_type"] == "scalar" for item in descriptor["collections"]))
            document = read_editable_content(temp_root, "world_info.json")["content"]
            self.assertTrue(validate_editable_content(temp_root, "world_info.json", document)["valid"])
            document["content_editor_test"] = True
            saved = save_editable_content(temp_root, backup_root, "world_info.json", document)
            self.assertTrue(saved["saved"])
            self.assertTrue(Path(saved["backup"]).exists())
            saved_document = json.loads((temp_root / "world_info.json").read_text(encoding="utf-8"))
            self.assertTrue(saved_document["content_editor_test"])
            backups = list_content_backups(backup_root, "world_info.json")
            self.assertEqual(len(backups), 1)
            restored = restore_content_backup(
                temp_root, backup_root, "world_info.json", backups[0]["backup_id"]
            )
            self.assertTrue(restored["restored"])
            restored_document = json.loads(
                (temp_root / "world_info.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("content_editor_test", restored_document)
            with self.assertRaises(ValueError):
                read_editable_content(temp_root, "../sessions/characters/player.json")
