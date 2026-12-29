"""Fast unit tests for Windows file-lock retry behavior in world_manager."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import world_manager as wm


def _win_permission_error(code: int, message: str = "locked") -> PermissionError:
    err = PermissionError(message)
    err.winerror = code
    return err


class WorldManagerFileLockRetryTests(unittest.TestCase):
    def test_retry_backoff_schedule_totals_720ms(self):
        self.assertEqual(wm.FILE_CHANGE_RETRY_DELAYS, (0.02, 0.05, 0.1, 0.2, 0.35))
        self.assertAlmostEqual(sum(wm.FILE_CHANGE_RETRY_DELAYS), 0.72, places=6)

    @staticmethod
    def _make_flaky_replace(real_replace, attempts, fail_count, code):
        def flaky_replace(source, target):
            attempts.append((source, target))
            if len(attempts) <= fail_count:
                raise _win_permission_error(code, f"winerror {code}")
            return real_replace(source, target)
        return flaky_replace

    @staticmethod
    def _make_flaky_unlink(real_unlink, attempts, fail_count, code):
        def flaky_unlink(path, *args, **kwargs):
            attempts.append(path)
            if len(attempts) <= fail_count:
                raise _win_permission_error(code, f"unlink winerror {code}")
            return real_unlink(path, *args, **kwargs)
        return flaky_unlink

    def test_transient_winerror_32_and_5_retry_on_replace(self):
        for code in (32, 5):
            with self.subTest(winerror=code), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "next.tmp"
                dst = Path(tmp) / "save.json"
                src.write_text('{"ok": true}', encoding="utf-8")
                dst.write_text('{"ok": false}', encoding="utf-8")
                attempts = []
                flaky_replace = self._make_flaky_replace(os.replace, attempts, 2, code)

                with patch.object(os, "replace", flaky_replace), patch.object(wm.time, "sleep") as sleep_mock:
                    wm._finish_file_change(os.replace, str(src), dst)

                self.assertEqual(len(attempts), 3)
                self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [0.02, 0.05])
                self.assertEqual(dst.read_text(encoding="utf-8"), '{"ok": true}')

    def test_transient_winerror_32_and_5_retry_on_journal_unlink(self):
        for code in (32, 5):
            with self.subTest(winerror=code), tempfile.TemporaryDirectory() as tmp:
                journal = Path(tmp) / "tx.json"
                journal.write_text("{}", encoding="utf-8")
                attempts = []
                flaky_unlink = self._make_flaky_unlink(Path.unlink, attempts, 3, code)

                with patch.object(Path, "unlink", flaky_unlink), patch.object(wm.time, "sleep") as sleep_mock:
                    wm._finish_file_change(journal.unlink, missing_ok=True)

                self.assertEqual(len(attempts), 4)
                self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [0.02, 0.05, 0.1])
                self.assertFalse(journal.exists())

    def test_transient_winerror_5_retries_os_unlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "orphan.tmp"
            target.write_text("temp", encoding="utf-8")
            real_unlink = os.unlink
            attempts = []

            def flaky_os_unlink(path):
                attempts.append(path)
                if len(attempts) == 1:
                    raise _win_permission_error(5, "access denied")
                return real_unlink(path)

            with patch.object(os, "unlink", flaky_os_unlink), patch.object(wm.time, "sleep") as sleep_mock:
                wm._finish_file_change(os.unlink, target)

            self.assertEqual(len(attempts), 2)
            self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [0.02])
            self.assertFalse(target.exists())

    def test_persistent_winerror_5_on_journal_unlink_exhausts_all_retries_and_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "stuck.json"
            journal.write_text("{}", encoding="utf-8")
            attempts = []

            def always_denied(path, *args, **kwargs):
                attempts.append(path)
                raise _win_permission_error(5, "persistent access denied")

            with patch.object(Path, "unlink", always_denied), patch.object(wm.time, "sleep") as sleep_mock:
                with self.assertRaises(PermissionError):
                    wm._finish_file_change(journal.unlink, missing_ok=True)

            self.assertEqual(len(attempts), len(wm.FILE_CHANGE_RETRY_DELAYS) + 1)
            self.assertEqual(
                [call.args[0] for call in sleep_mock.call_args_list],
                list(wm.FILE_CHANGE_RETRY_DELAYS),
            )
            self.assertTrue(journal.exists())

    def test_non_replace_non_unlink_winerror_5_fails_immediately(self):
        calls = []

        def read_only_op():
            calls.append(1)
            raise _win_permission_error(5, "real permission denied")

        with patch.object(wm.time, "sleep") as sleep_mock:
            with self.assertRaises(PermissionError):
                wm._finish_file_change(read_only_op)

        self.assertEqual(len(calls), 1)
        sleep_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
