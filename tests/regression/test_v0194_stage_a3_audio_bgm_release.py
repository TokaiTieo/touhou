"""Stage A3 regression tests:
- /api/bgm/manifest backward compatibility & enriched metadata
- POST /api/bgm/upload & DELETE /api/bgm/{filename} security (allowlisted extensions,
  path traversal rejection, size cap, atomic write, bundled-file deletion protection)
- v0.19.4 release metadata parity across version.json, package.json, package-lock.json,
  README.md, 玩前必读.txt, CHANGELOG.md, updatelog.md, and /api/version while preserving
  save_schema=14 and content_schema=8
- Audio & Settings Tab 3 structural invariants (zero v-html, ambient + BGM controls, teardown)
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from fastapi.testclient import TestClient

from backend.api import app
from backend.routes import system as system_routes
from backend.security import SESSION_TOKEN, TOKEN_HEADER
from backend.services.save_migrations import LATEST_SAVE_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]


def _auth_headers(extra: dict | None = None) -> dict:
    headers = {TOKEN_HEADER: SESSION_TOKEN}
    if extra:
        headers.update(extra)
    return headers


class StageA3BgmApiSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="http://127.0.0.1:8000")

    def test_bgm_manifest_upload_serve_and_delete_lifecycle(self):
        with tempfile.TemporaryDirectory() as user_tmp, tempfile.TemporaryDirectory() as bundled_tmp:
            user_root = Path(user_tmp)
            bundled_root = Path(bundled_tmp)
            bundled_bgm = bundled_root / "bgm"
            bundled_bgm.mkdir(parents=True, exist_ok=True)
            (bundled_bgm / "hakurei.ogg").write_bytes(b"OggS-bundled-track")

            with mock.patch.object(system_routes, "DATA_DIR", user_root), mock.patch.object(
                system_routes, "BASE_DIR", bundled_root
            ):
                # Initial manifest includes bundled track and backward-compatible `tracks` dict
                res = self.client.get("/api/bgm/manifest", headers=_auth_headers())
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertEqual(data["tracks"].get("hakurei"), "/bgm/hakurei.ogg")
                self.assertIn(".flac", data["allowed_extensions"])
                self.assertIn(".m4a", data["allowed_extensions"])
                self.assertGreater(data["max_upload_bytes"], 0)
                bundled_item = next(item for item in data["items"] if item["filename"] == "hakurei.ogg")
                self.assertEqual(bundled_item["source"], "bundled")
                self.assertFalse(bundled_item["deletable"])

                # Bundled track cannot be deleted via DELETE /api/bgm/{filename}
                del_bundled = self.client.delete("/api/bgm/hakurei.ogg", headers=_auth_headers())
                self.assertEqual(del_bundled.status_code, 404)
                self.assertTrue((bundled_bgm / "hakurei.ogg").is_file())

                # Upload valid local .wav + .flac + CJK .mp3 tracks into DATA_DIR/bgm
                wav_bytes = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
                up_wav = self.client.post(
                    "/api/bgm/upload?filename=shrine_breeze.wav",
                    headers=_auth_headers({"Content-Type": "audio/wav"}),
                    content=wav_bytes,
                )
                self.assertEqual(up_wav.status_code, 200, up_wav.text)
                up_payload = up_wav.json()
                self.assertEqual(up_payload["status"], "ok")
                self.assertEqual(up_payload["tracks"].get("shrine_breeze"), "/bgm/shrine_breeze.wav")
                self.assertTrue(up_payload["item"]["deletable"])
                self.assertEqual(up_payload["item"]["source"], "user")
                self.assertTrue((user_root / "bgm" / "shrine_breeze.wav").is_file())

                # Upload CJK filename and verify URL encoding + serving + delete round-trip
                cjk_name = "博丽神社夜风.flac"
                up_cjk = self.client.post(
                    "/api/bgm/upload",
                    params={"filename": cjk_name},
                    headers=_auth_headers({"Content-Type": "audio/flac"}),
                    content=b"fLaC-mock-audio-bytes",
                )
                self.assertEqual(up_cjk.status_code, 200, up_cjk.text)
                cjk_url = up_cjk.json()["tracks"]["博丽神社夜风"]
                self.assertEqual(cjk_url, f"/bgm/{quote(cjk_name, safe='')}")
                served_cjk = self.client.get(cjk_url)
                self.assertEqual(served_cjk.status_code, 200)
                self.assertEqual(served_cjk.content, b"fLaC-mock-audio-bytes")
                del_cjk = self.client.delete(f"/api/bgm/{quote(cjk_name, safe='')}", headers=_auth_headers())
                self.assertEqual(del_cjk.status_code, 200, del_cjk.text)
                self.assertFalse((user_root / "bgm" / cjk_name).exists())

                # Served audio file matches uploaded bytes
                served = self.client.get("/bgm/shrine_breeze.wav")
                self.assertEqual(served.status_code, 200)
                self.assertEqual(served.content, wav_bytes)

                # Delete uploaded track cleanly and confirm manifest updates
                del_res = self.client.delete("/api/bgm/shrine_breeze.wav", headers=_auth_headers())
                self.assertEqual(del_res.status_code, 200, del_res.text)
                self.assertNotIn("shrine_breeze", del_res.json()["tracks"])
                self.assertFalse((user_root / "bgm" / "shrine_breeze.wav").exists())

    def test_bgm_same_stem_multi_extension_and_windows_reserved_names(self):
        with tempfile.TemporaryDirectory() as user_tmp, tempfile.TemporaryDirectory() as bundled_tmp:
            user_root = Path(user_tmp)
            bundled_root = Path(bundled_tmp)
            with mock.patch.object(system_routes, "DATA_DIR", user_root), mock.patch.object(
                system_routes, "BASE_DIR", bundled_root
            ):
                # Reject Windows reserved device names regardless of casing or extension
                for reserved in (
                    "CON.mp3",
                    "nul.wav",
                    "PRN.ogg",
                    "aux.flac",
                    "COM1.ogg",
                    "com9.m4a",
                    "LPT1.mp3",
                    "lpt9.wav",
                    "con.mix.mp3",
                ):
                    resp = self.client.post(
                        "/api/bgm/upload",
                        params={"filename": reserved},
                        headers=_auth_headers(),
                        content=b"ID3reserved",
                    )
                    self.assertEqual(resp.status_code, 400, f"Expected 400 for reserved name {reserved!r}")

                # Same-stem multi-extension uploads must both appear in items and return non-null item
                up_mp3 = self.client.post(
                    "/api/bgm/upload?filename=demo.mp3",
                    headers=_auth_headers({"Content-Type": "audio/mpeg"}),
                    content=b"ID3-demo-mp3",
                )
                self.assertEqual(up_mp3.status_code, 200, up_mp3.text)
                self.assertIsNotNone(up_mp3.json()["item"])
                self.assertEqual(up_mp3.json()["item"]["filename"], "demo.mp3")

                up_wav = self.client.post(
                    "/api/bgm/upload?filename=demo.wav",
                    headers=_auth_headers({"Content-Type": "audio/wav"}),
                    content=b"RIFF-demo-wav",
                )
                self.assertEqual(up_wav.status_code, 200, up_wav.text)
                self.assertIsNotNone(up_wav.json()["item"])
                self.assertEqual(up_wav.json()["item"]["filename"], "demo.wav")

                # Upload extension sorting before existing .mp3/.wav (.flac) also returns non-null item
                up_flac = self.client.post(
                    "/api/bgm/upload?filename=demo.flac",
                    headers=_auth_headers({"Content-Type": "audio/flac"}),
                    content=b"fLaC-demo-flac",
                )
                self.assertEqual(up_flac.status_code, 200, up_flac.text)
                self.assertIsNotNone(up_flac.json()["item"])
                self.assertEqual(up_flac.json()["item"]["filename"], "demo.flac")

                manifest = self.client.get("/api/bgm/manifest", headers=_auth_headers()).json()
                filenames = {item["filename"] for item in manifest["items"]}
                self.assertEqual(filenames, {"demo.flac", "demo.mp3", "demo.wav"})
                self.assertIn("demo", manifest["tracks"])

    def test_bgm_upload_and_delete_reject_invalid_extensions_traversal_and_oversize(self):
        with tempfile.TemporaryDirectory() as user_tmp:
            user_root = Path(user_tmp)
            with mock.patch.object(system_routes, "DATA_DIR", user_root):
                # Missing session token rejected by middleware
                no_auth = self.client.post("/api/bgm/upload?filename=test.mp3", content=b"ID3test")
                self.assertIn(no_auth.status_code, (401, 403))

                # Disallowed extensions rejected
                for bad_name in ("script.js", "evil.html", "note.txt", "binary.exe", "noext"):
                    resp = self.client.post(
                        "/api/bgm/upload",
                        params={"filename": bad_name},
                        headers=_auth_headers(),
                        content=b"payload",
                    )
                    self.assertEqual(resp.status_code, 400, f"Expected 400 for {bad_name}, got {resp.status_code}")

                # Path traversal & unsafe characters rejected
                for bad_path in ("../escape.mp3", "sub/dir.mp3", r"sub\dir.mp3", ".hidden.mp3", "bad\x00name.mp3", "a..b.mp3"):
                    resp = self.client.post(
                        "/api/bgm/upload",
                        params={"filename": bad_path},
                        headers=_auth_headers(),
                        content=b"ID3data",
                    )
                    self.assertEqual(resp.status_code, 400, f"Expected 400 for {bad_path!r}, got {resp.status_code}")

                # Empty body rejected
                empty_resp = self.client.post(
                    "/api/bgm/upload?filename=empty.mp3",
                    headers=_auth_headers(),
                    content=b"",
                )
                self.assertEqual(empty_resp.status_code, 400)

                # Oversized upload rejected with 413 and leaves no leftover temp files
                with mock.patch.object(system_routes, "_MAX_BGM_UPLOAD_BYTES", 32):
                    big_resp = self.client.post(
                        "/api/bgm/upload?filename=too_big.mp3",
                        headers=_auth_headers(),
                        content=b"X" * 64,
                    )
                    self.assertEqual(big_resp.status_code, 413)
                    bgm_dir = user_root / "bgm"
                    if bgm_dir.exists():
                        self.assertEqual(list(bgm_dir.iterdir()), [])


class StageA3ReleaseMetadataAndFrontendInvariantsTests(unittest.TestCase):
    def test_release_metadata_consistent_and_schemas_preserved(self):
        version = json.loads((REPO_ROOT / "version.json").read_text(encoding="utf-8"))
        pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((REPO_ROOT / "package-lock.json").read_text(encoding="utf-8"))
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        guide = (REPO_ROOT / "玩前必读.txt").read_text(encoding="utf-8")
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        updatelog = (REPO_ROOT / "updatelog.md").read_text(encoding="utf-8")

        self.assertEqual(version["version"], "0.20.0")
        self.assertEqual(version["display_version"], "v0.20.0")
        self.assertEqual(version["save_schema"], 14)
        self.assertEqual(version["content_schema"], 8)
        self.assertEqual(LATEST_SAVE_VERSION, 14)
        self.assertEqual(pkg["version"], "0.20.0")
        self.assertEqual(lock["version"], "0.20.0")
        self.assertEqual(lock["packages"][""]["version"], "0.20.0")
        self.assertIn("v0.20.0", readme)
        self.assertIn("v0.20.0", guide)
        self.assertIn("## v0.20.0", changelog)
        self.assertLess(changelog.index("## v0.20.0"), changelog.index("## v0.19.4"))
        self.assertLess(updatelog.index("### v0.20.0"), updatelog.index("### v0.19.4"))
        self.assertIn("两程并读", readme)
        self.assertIn("两程并读", guide)
        self.assertIn("## v0.19.4", changelog)
        self.assertIn("## v0.19.3", changelog)
        self.assertLess(changelog.index("## v0.19.4"), changelog.index("## v0.19.3"))
        self.assertIn("### v0.19.4", updatelog)
        self.assertIn("### v0.19.3", updatelog)

        # Live /api/version endpoint reflects v0.20.0 + V14/V8
        client = TestClient(app, base_url="http://127.0.0.1:8000")
        resp = client.get("/api/version")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["version"], "0.20.0")
        self.assertEqual(payload["display_version"], "v0.20.0")
        self.assertEqual(payload["save_schema"], 14)
        self.assertEqual(payload["content_schema"], 8)

    def test_audio_and_settings_tab3_invariants_and_zero_v_html(self):
        audio_js = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        settings_js = (REPO_ROOT / "js" / "vue" / "settings-dialog.js").read_text(encoding="utf-8")
        screen_js = (REPO_ROOT / "js" / "vue" / "game-screen.js").read_text(encoding="utf-8")

        self.assertNotIn("v-html", settings_js)
        self.assertIn("touhou_ambient_enabled", audio_js)
        self.assertIn("touhou_ambient_volume", audio_js)
        self.assertIn("touhou_bgm_scene_bindings", audio_js)
        self.assertIn("export function syncSceneAmbience", audio_js)
        self.assertIn("export function teardownSceneAudio", audio_js)
        self.assertIn("syncSceneAmbience(", screen_js)
        self.assertIn("teardownSceneAudio()", screen_js)
        self.assertIn('data-testid="audio-bgm-manager"', settings_js)
        self.assertIn('data-testid="ambient-profile-indicator"', settings_js)
        self.assertIn('data-testid="bgm-binding-panel"', settings_js)
        self.assertIn("disarmGestureUnlock()", audio_js)
        self.assertIn("safeDecodeLabel(", settings_js)

    def test_canonical_bgm_scenes_match_location_base_json_exactly(self):
        loc_data = json.loads(
            (REPO_ROOT / "worlds" / "world_touhou" / "locations" / "location_base.json").read_text(encoding="utf-8")
        )
        expected_locations = [entry["name"] for entry in loc_data["locations"]]
        self.assertEqual(len(expected_locations), 20)

        audio_js = (REPO_ROOT / "js" / "ghost" / "ui" / "audio.js").read_text(encoding="utf-8")
        match = re.search(
            r"export const CANONICAL_BGM_SCENES\s*=\s*Object\.freeze\(\s*\[(.*?)\]\s*\);",
            audio_js,
            re.DOTALL,
        )
        self.assertIsNotNone(match, "CANONICAL_BGM_SCENES array not found in audio.js")
        actual_locations = re.findall(r"'([^']+)'", match.group(1))
        self.assertEqual(len(actual_locations), 20)
        self.assertEqual(len(set(actual_locations)), 20)
        self.assertEqual(set(actual_locations), set(expected_locations))

        # Every canonical location must also exist in SCENE_BGM_MAP and SCENE_AMBIENT_PROFILE_MAP
        bgm_map_match = re.search(r"const SCENE_BGM_MAP\s*=\s*\{(.*?)\};", audio_js, re.DOTALL)
        ambient_map_match = re.search(
            r"const SCENE_AMBIENT_PROFILE_MAP\s*=\s*Object\.freeze\(\s*\{(.*?)\}\s*\);",
            audio_js,
            re.DOTALL,
        )
        self.assertIsNotNone(bgm_map_match)
        self.assertIsNotNone(ambient_map_match)
        bgm_keys = set(re.findall(r"'([^']+)'\s*:", bgm_map_match.group(1)))
        ambient_keys = set(re.findall(r"'([^']+)'\s*:", ambient_map_match.group(1)))
        self.assertTrue(set(expected_locations).issubset(bgm_keys), f"Missing from SCENE_BGM_MAP: {set(expected_locations) - bgm_keys}")
        self.assertTrue(set(expected_locations).issubset(ambient_keys), f"Missing from SCENE_AMBIENT_PROFILE_MAP: {set(expected_locations) - ambient_keys}")


if __name__ == "__main__":
    unittest.main()
