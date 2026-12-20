"""The offline quality gate must also work on Windows with redirected output."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class NarrativeConsoleTests(unittest.TestCase):
    def evaluate(self, encoding):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items()
                   if not k.upper().endswith("_API_KEY") and not k.upper().startswith("TOUHOU_")}
            env.update(PYTHONIOENCODING=encoding, PYTHONUTF8="0", TOUHOU_DATA_DIR=tmp)
            report = Path(tmp) / "评测.json"
            proc = subprocess.run(
                [sys.executable, "evaluate_narrative.py", "--output", str(report)],
                cwd=ROOT, env=env, capture_output=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(encoding, errors="replace")[-600:])
            text = report.read_text(encoding="utf-8")
            self.assertIn(json.loads(text)["results"][0]["title"], text)
            raw = proc.stdout.decode(encoding)
            self.assertEqual(json.loads(raw), json.loads(text))
            self.assertEqual(json.loads(raw)["failed"], 0)
            return raw

    def test_windows_ansi_pipe_preserves_the_json_report(self):
        self.evaluate("cp1252")

    def test_utf8_pipe_keeps_chinese_readable(self):
        raw = self.evaluate("utf-8")
        title = json.loads(raw)["results"][0]["title"]
        self.assertFalse(title.isascii())
        self.assertIn(title, raw)
