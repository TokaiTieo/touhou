"""Unit tests for the zero-dependency CSS merge script (scripts/build-css.mjs)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = ROOT / "scripts" / "build-css.mjs"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for scripts/build-css.mjs")
class CssBundleTests(unittest.TestCase):
    def _run_node(self, *args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(BUILD_SCRIPT), *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_repo_css_bundle_is_in_sync_and_referenced_by_index(self):
        proc = self._run_node("--check")
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("CSS bundle up to date: css/vue-game.bundle.css", proc.stdout)

        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("css/app.css?v=runtime", index_html)
        self.assertIn("css/vue-game.bundle.css?v=runtime", index_html)
        self.assertNotIn("css/vue-game.css?v=runtime", index_html)

        bundle_css = (ROOT / "css" / "vue-game.bundle.css").read_text(encoding="utf-8")
        self.assertNotIn("@import", bundle_css)
        self.assertIn("/* >>> css/components/messages.css */", bundle_css)
        self.assertIn("/* >>> css/components/waymark-relay.css */", bundle_css)

        gitattributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("/css/vue-game.bundle.css text eol=lf", gitattributes)

    def test_crlf_bundle_passes_check_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css" / "components").mkdir(parents=True)
            (root / "css" / "components" / "part.css").write_text(".a { color: #111; }\n", encoding="utf-8")
            (root / "css" / "entry.css").write_text("@import url('./components/part.css');\n", encoding="utf-8")

            built = self._run_node("--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertEqual(built.returncode, 0, built.stderr)

            # Simulate Windows core.autocrlf=true checkout writing CRLF line endings
            out_path = root / "css" / "out.bundle.css"
            lf_text = out_path.read_text(encoding="utf-8")
            out_path.write_bytes(lf_text.replace("\n", "\r\n").encode("utf-8"))

            checked = self._run_node("--check", "--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertEqual(checked.returncode, 0, checked.stderr or checked.stdout)

    def test_nested_imports_and_deep_output_path_preserve_imports_and_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css" / "components" / "sub").mkdir(parents=True)
            (root / "css" / "components" / "sub" / "leaf.css").write_text(
                "/* Example comment url('./do-not-rewrite.png') */\n"
                ".leaf { background: url('../../images/leaf.png'); }\n",
                encoding="utf-8",
            )
            (root / "css" / "components" / "mid.css").write_text(
                "@import url('./sub/leaf.css');\n"
                ".mid { background: url('../images/mid.png'); }\n",
                encoding="utf-8",
            )
            (root / "css" / "entry.css").write_text(
                "@import url('./components/mid.css');\n"
                ".root { background: url('./images/root.png'); }\n",
                encoding="utf-8",
            )

            # Deep multi-level output directory outside css/
            built = self._run_node("--entry", "css/entry.css", "--out", "dist/nested/out.bundle.css", cwd=root)
            self.assertEqual(built.returncode, 0, built.stderr)

            out_text = (root / "dist" / "nested" / "out.bundle.css").read_text(encoding="utf-8")
            self.assertNotIn("@import", out_text)
            self.assertIn("/* Example comment url('./do-not-rewrite.png') */", out_text)
            self.assertIn("url('../../css/images/leaf.png')", out_text)
            self.assertIn("url('../../css/images/mid.png')", out_text)
            self.assertIn("url('../../css/images/root.png')", out_text)

            checked = self._run_node("--check", "--entry", "css/entry.css", "--out", "dist/nested/out.bundle.css", cwd=root)
            self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_import_layer_supports_and_media_modifiers_emit_valid_css_or_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css").mkdir(parents=True)
            (root / "css" / "base.css").write_text(".l { display: block; }\n", encoding="utf-8")
            (root / "css" / "grid.css").write_text(".g { display: grid; }\n", encoding="utf-8")
            (root / "css" / "entry.css").write_text(
                "@import './base.css' layer(base);\n"
                "@import './base.css' layer supports(display: grid);\n"
                "@import url('./grid.css') layer(components.grid) supports((display: grid) and (gap: 1px)) screen and (min-width: 640px);\n",
                encoding="utf-8",
            )

            built = self._run_node("--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertEqual(built.returncode, 0, built.stderr)
            out_text = (root / "css" / "out.bundle.css").read_text(encoding="utf-8")
            self.assertNotIn("@media layer(", out_text)
            self.assertIn("@layer base {\n.l { display: block; }\n}", out_text)
            self.assertIn("@layer {\n@supports (display: grid) {\n.l { display: block; }\n}\n}", out_text)
            self.assertIn(
                "@layer components.grid {\n@supports (display: grid) and (gap: 1px) {\n"
                "@media screen and (min-width: 640px) {\n.g { display: grid; }\n}\n}\n}",
                out_text,
            )

            # Out-of-order modifier is rejected explicitly instead of emitting invalid @media
            (root / "css" / "bad.css").write_text("@import './base.css' screen layer(base);\n", encoding="utf-8")
            bad = self._run_node("--entry", "css/bad.css", "--out", "css/bad.bundle.css", cwd=root)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Unsupported or out-of-order @import modifier", bad.stderr)

    def test_check_fails_when_source_drifts_or_bundle_missing_and_rewrites_relative_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css" / "components").mkdir(parents=True)
            (root / "css" / "components" / "part.css").write_text(
                ".a { background: url('../images/bg.png?v=1#top'); }\n"
                ".b { background: url('/static/ui/keep.png'); }\n"
                ".c { background: url('data:image/svg+xml,<svg/>'); }\n"
                ".d { background: url('https://example.com/x.png'); }\n",
                encoding="utf-8",
            )
            (root / "css" / "entry.css").write_text(
                "@import url('./components/part.css');\n.main { color: var(--ink); }\n",
                encoding="utf-8",
            )

            # Missing bundle fails --check
            missing = self._run_node("--check", "--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("missing", missing.stderr.lower())

            # Building succeeds and rewrites relative URLs from css/components -> css/
            built = self._run_node("--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertEqual(built.returncode, 0, built.stderr)
            out_text = (root / "css" / "out.bundle.css").read_text(encoding="utf-8")
            self.assertIn("url('./images/bg.png?v=1#top')", out_text)
            self.assertIn("url('/static/ui/keep.png')", out_text)
            self.assertIn("url('data:image/svg+xml,<svg/>')", out_text)
            self.assertIn("url('https://example.com/x.png')", out_text)
            self.assertNotIn("@import", out_text)

            # Sync check passes right after build
            ok = self._run_node("--check", "--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertEqual(ok.returncode, 0, ok.stderr)

            # Editing source without rebuilding fails --check
            (root / "css" / "components" / "part.css").write_text(".a { color: red; }\n", encoding="utf-8")
            stale = self._run_node("--check", "--entry", "css/entry.css", "--out", "css/out.bundle.css", cwd=root)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("out of sync", stale.stderr.lower())

    def test_circular_import_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css").mkdir(parents=True)
            (root / "css" / "a.css").write_text("@import url('./b.css');\n", encoding="utf-8")
            (root / "css" / "b.css").write_text("@import url('./a.css');\n", encoding="utf-8")
            proc = self._run_node("--entry", "css/a.css", "--out", "css/out.css", cwd=root)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Circular CSS @import", proc.stderr)


if __name__ == "__main__":
    unittest.main()
