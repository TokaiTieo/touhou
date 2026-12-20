"""Release inputs must round-trip on Windows PowerShell 5.1 outside UTF-8 locales."""

from pathlib import Path
import unittest


SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'


class ReleaseLocaleTests(unittest.TestCase):
    def test_script_literals_survive_windows_powershell_legacy_defaults(self):
        for name in ('package-test', 'verify-test-package', 'smoke-exe', 'sign-release'):
            raw = (SCRIPTS / (name + '.ps1')).read_bytes()
            expected = raw.decode('utf-8-sig')
            for codepage in ('cp1252', 'gbk'):
                with self.subTest(script=name, codepage=codepage):
                    encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else codepage
                    actual = raw.decode(encoding, errors='replace')
                    self.assertTrue(actual == expected, f'{name} loses literals under {codepage}')

    def test_utf8_json_receipts_and_non_ascii_file_names(self):
        for name in ('package-test', 'verify-test-package', 'smoke-exe'):
            script = (SCRIPTS / (name + '.ps1')).read_text(encoding='utf-8-sig')
            for line in script.splitlines():
                if 'Get-Content' in line and 'ConvertFrom-Json' in line:
                    with self.subTest(script=name, line=line.strip()):
                        self.assertRegex(line, r'(?i)-encoding\s+utf8\b')
            if 'package' in name:
                for file in ('启动touhou.bat', '停止服务.bat', '玩前必读.txt'):
                    self.assertIn(file, script)
                    self.assertTrue((SCRIPTS.parent / file).is_file())
