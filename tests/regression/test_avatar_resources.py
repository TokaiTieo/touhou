import hashlib
import json
import struct
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.routes.system import mount_static_files
from backend.services.npc_identity_service import resolve_npc


ROOT = Path(__file__).resolve().parents[2]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_image_dimensions(data: bytes) -> tuple[str, int, int]:
    if data[:8] == PNG_SIGNATURE:
        width, height = struct.unpack_from(">II", data, 16)
        return "png", width, height
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8 ":
            width = struct.unpack_from("<H", data, 26)[0] & 0x3FFF
            height = struct.unpack_from("<H", data, 28)[0] & 0x3FFF
            return "webp", width, height
        if chunk == b"VP8L":
            bits = struct.unpack_from("<I", data, 21)[0]
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return "webp", width, height
    raise AssertionError("Unsupported or corrupt image header")


def _resolve_avatar_file(avatar_rel: str) -> Path:
    candidate = ROOT / avatar_rel
    if candidate.is_file():
        return candidate
    webp_candidate = candidate.with_suffix(".webp")
    if webp_candidate.is_file():
        return webp_candidate
    return candidate


class AvatarResourceTests(unittest.TestCase):
    def test_shipped_npcs_have_images_at_the_resolved_urls(self):
        document = json.loads((ROOT / "worlds/world_touhou/npcs/npc_index.json").read_text(encoding="utf-8-sig"))
        for npc in document["npcs"]:
            with self.subTest(npc=npc["name"]):
                registered = resolve_npc(npc["id"])
                self.assertIsNotNone(registered)
                self.assertEqual(registered["avatar_url"], f"/avatars/{registered['id']}.png")
                path = _resolve_avatar_file(f"avatars/{registered['id']}.png")
                self.assertTrue(path.is_file(), str(path))
                fmt, width, height = _read_image_dimensions(path.read_bytes()[:64])
                self.assertIn(fmt, ("png", "webp"))
                self.assertEqual(width, height)
                self.assertGreaterEqual(width, 256)

    def test_new_portraits_match_their_manifest_and_are_complete_distinct_images(self):
        manifest = json.loads((ROOT / "docs/avatar-generation-2026-10-29.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["completed"])
        self.assertEqual(len(manifest["entries"]), 33)
        self.assertEqual(len({entry["id"] for entry in manifest["entries"]}), 33)
        self.assertEqual(sum(bool(entry["game"]) for entry in manifest["entries"]), 31)
        digests = set()
        for entry in manifest["entries"]:
            with self.subTest(npc=entry["name"]):
                self.assertEqual(entry["status"], "saved")
                self.assertTrue(entry.get("exact_prompt") or entry.get("subject_prompt"))
                if entry["game"]:
                    self.assertTrue(entry["wiki_reference_reviewed"])
                    self.assertTrue(entry["source_image"].startswith("https://thwiki.cc/文件:"))
                else:
                    self.assertEqual(entry["source"], "project-original")
                path = _resolve_avatar_file(entry["output"])
                self.assertTrue(path.is_file(), str(path))
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                self.assertNotIn(digest, digests)
                digests.add(digest)
                fmt, width, height = _read_image_dimensions(data[:64])
                self.assertIn(fmt, ("png", "webp"))
                self.assertEqual(width, height)
                self.assertGreaterEqual(width, 256)

    def test_server_serves_all_avatar_urls_and_resolved_legacy_identities(self):
        document = json.loads((ROOT / "worlds/world_touhou/npcs/npc_index.json").read_text(encoding="utf-8-sig"))
        app = FastAPI()
        mount_static_files(app)
        with TestClient(app) as client:
            for npc in document["npcs"]:
                url = resolve_npc(npc["id"])["avatar_url"]
                with self.subTest(url=url):
                    response = client.head(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(response.headers["content-type"], ("image/png", "image/webp"))
            for identity in ("npc_chiyoda", "千亦", "npc_hisami_c", "日狭美", "npc_patchouli_n"):
                response = client.get(resolve_npc(identity)["avatar_url"])
                self.assertEqual(response.status_code, 200)
                fmt, _, _ = _read_image_dimensions(response.content[:64])
                self.assertIn(fmt, ("png", "webp"))


if __name__ == "__main__":
    unittest.main()
