"""Regression tests for live FastAPI + real Chrome E2E findings on Round 3."""

import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import app
from backend.security import CONTENT_SECURITY_POLICY

REPO_ROOT = Path(__file__).resolve().parents[2]


def _scan_try_scoped_leaks(js_root: Path):
    """Return list of (path, line_no, var_name) where a try-block let/const is referenced outside try/catch/finally."""
    leaks = []
    for path in sorted(js_root.rglob("*.js")):
        if "vendor" in path.parts:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if not re.search(r"\btry\s*\{", line):
                continue
            depth = 0
            started = False
            try_end = -1
            decls = set()
            for j in range(i, len(lines)):
                for ch in lines[j]:
                    if ch == "{":
                        depth += 1
                        started = True
                    elif ch == "}":
                        depth -= 1
                        if started and depth == 0:
                            try_end = j
                            break
                if depth == 1:
                    match = re.match(r"^\s*(?:let|const)\s+([A-Za-z_$][\w$]*)", lines[j])
                    if match:
                        decls.add(match.group(1))
                if try_end != -1:
                    break
            if try_end == -1 or not decls:
                continue
            k = try_end
            while k < len(lines):
                tail = lines[k][lines[k].find("}") + 1 :] if "}" in lines[k] else ""
                if re.search(r"\b(?:catch|finally)\b", tail):
                    start_line = k
                    d2, s2 = 0, False
                    for j in range(start_line, len(lines)):
                        seg = tail if j == start_line else lines[j]
                        for ch in seg:
                            if ch == "{":
                                d2 += 1
                                s2 = True
                            elif ch == "}":
                                d2 -= 1
                                if s2 and d2 == 0:
                                    k = j
                                    break
                        if s2 and d2 == 0:
                            break
                    else:
                        k = len(lines)
                        break
                    if k == start_line:
                        break
                    continue
                if k + 1 < len(lines) and re.match(r"^\s*(?:catch|finally)\b", lines[k + 1]):
                    k += 1
                    d2, s2 = 0, False
                    for j in range(k, len(lines)):
                        for ch in lines[j]:
                            if ch == "{":
                                d2 += 1
                                s2 = True
                            elif ch == "}":
                                d2 -= 1
                                if s2 and d2 == 0:
                                    k = j
                                    break
                        if s2 and d2 == 0:
                            break
                    continue
                break
            enc = 0
            for j in range(k + 1, len(lines)):
                for ch in lines[j]:
                    if ch == "{":
                        enc += 1
                    elif ch == "}":
                        enc -= 1
                if enc < 0:
                    break
                for name in sorted(decls):
                    if re.search(rf"(?<![.\w$]){re.escape(name)}(?![\w$:])", lines[j]) and not re.search(
                        rf"\b(?:let|const|var|function)\s+{re.escape(name)}\b", lines[j]
                    ):
                        leaks.append((str(path.relative_to(REPO_ROOT)), j + 1, name))
    return leaks


class TestRound3LiveRegressions(unittest.TestCase):
    """Verify all 4 live FastAPI/Chrome bugs and 4 E2E alignment fixes."""

    def test_root_html_sends_full_hardened_csp_not_shadowed(self):
        client = TestClient(app)
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        csp = resp.headers.get("content-security-policy", "")
        self.assertEqual(csp, CONTENT_SECURITY_POLICY)
        self.assertIn("script-src 'self' 'unsafe-eval'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertEqual(resp.headers.get("x-frame-options"), "DENY")
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")

        api_src = (REPO_ROOT / "backend" / "api.py").read_text(encoding="utf-8")
        self.assertNotIn('"Content-Security-Policy": "frame-ancestors \'none\'"', api_src)

    def test_dialogue_hoists_should_trigger_env_followup_and_no_try_leaks(self):
        dialogue_src = (REPO_ROOT / "js" / "ghost" / "modules" / "dialogue.js").read_text(encoding="utf-8")
        fn_start = dialogue_src.index("export async function callAIForDialogue")
        fn_body = dialogue_src[fn_start:]
        decl_idx = fn_body.index("let shouldTriggerEnvFollowup = false;")
        try_idx = fn_body.index("try {")
        self.assertLess(decl_idx, try_idx, "shouldTriggerEnvFollowup must be hoisted before try {")
        self.assertEqual(fn_body.count("let shouldTriggerEnvFollowup"), 1)

        leaks = _scan_try_scoped_leaks(REPO_ROOT / "js")
        self.assertEqual(leaks, [], f"Found try-block scoped JS variable leaks: {leaks}")

    def test_weather_css_preserves_scene_background_panorama(self):
        css_src = (REPO_ROOT / "css" / "vue-game.css").read_text(encoding="utf-8")
        self.assertIn("background-size: auto, auto, cover;", css_src)
        for weather in ("fog", "sakura", "rain", "snow", "scarlet_sky"):
            pattern = rf'\.th-game\[data-weather="{weather}"\]\s+\.th-scene-heading\s*\{{([^}}]+)\}}'
            bodies = [m.group(1) for m in re.finditer(pattern, css_src)]
            bg_bodies = [body for body in bodies if "background-image:" in body]
            self.assertTrue(bg_bodies, f"Missing background-image weather rule for {weather}")
            rule_body = bg_bodies[0]
            self.assertIn("linear-gradient(", rule_body)
            self.assertIn("var(--scene-wash)", rule_body)
            self.assertIn("var(--scene-background", rule_body)
        # Mobile toolbar status pills must stay single-line and collapse on narrow viewports
        # so <header class="app-chrome"> never overflows onto .th-mobile-side-toggle.
        self.assertIn("white-space: nowrap;", css_src)
        self.assertRegex(
            css_src,
            r"@media\s*\(max-width:\s*820px\)\s*\{[^}]*\.th-weather-pill[^}]*display:\s*none;",
        )

    def test_e2e_specs_and_runner_alignment(self):
        loops_src = (REPO_ROOT / "e2e" / "gameplay-loops.spec.mjs").read_text(encoding="utf-8")
        self.assertIn("origin_preset: 'outsider_shrine'", loops_src)

        app_src = (REPO_ROOT / "e2e" / "app.spec.mjs").read_text(encoding="utf-8")
        self.assertIn("type === 'image/png' || type === 'image/webp'", app_src)
        self.assertIn(".th-menu-trigger", app_src)
        self.assertIn("返回异变记录", app_src)

        life_src = (REPO_ROOT / "e2e" / "life.spec.mjs").read_text(encoding="utf-8")
        self.assertIn("filter({ hasText: '今日闲事' })", life_src)

        runner_src = (REPO_ROOT / "scripts" / "run-e2e.mjs").read_text(encoding="utf-8")
        # An external model key must never override the isolated fixture.
        self.assertIn("TOUHOU_E2E_MOCK_AI: '1'", runner_src)
        self.assertIn("DEEPSEEK_API_KEY: 'sk-e2e-mock-key'", runner_src)
        self.assertNotIn("process.env.DEEPSEEK_API_KEY", runner_src)
        self.assertNotIn("...process.env", runner_src)
        self.assertIn("!/_API_KEY$/i.test(key)", runner_src)
        self.assertIn("TOUHOU_DATA_DIR: dataDir", runner_src)


if __name__ == "__main__":
    unittest.main()
