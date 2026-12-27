"""The desktop launcher must address only the selected save directory."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import desktop_launcher as desktop


class DesktopInstanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.open = self.enterContext(mock.patch.object(desktop.webbrowser, "open"))

    def runtime(self, name, port):
        folder = self.root / name
        folder.mkdir()
        path = folder / "runtime.json"
        path.write_text(f'{{"url":"http://127.0.0.1:{port}","status":"ready"}}', encoding="utf-8")
        return path

    def acquire(self, path):
        lock = desktop._acquire_single_instance(path)
        self.assertIsNotNone(lock)
        self.addCleanup(desktop._release_single_instance, lock)

    def test_two_separate_profiles_can_run_together(self):
        first = self.runtime("提灯", 8311)
        second = self.runtime("采音", 8312)
        self.acquire(first)
        self.acquire(second)
        self.open.assert_not_called()
        self.assertIsNone(desktop._acquire_single_instance(second))
        self.open.assert_called_once_with("http://127.0.0.1:8312")

    def test_exports_use_a_save_dialog_only_while_the_local_window_is_open(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                viewer = mock.Mock(settings={"ALLOW_DOWNLOADS": False, "ALLOW_FILE_URLS": False})
                active = []

                def start(**kwargs):
                    active.append((dict(viewer.settings), kwargs))
                    if fail:
                        raise RuntimeError("renderer unavailable")

                viewer.start.side_effect = start
                env = {"TOUHOU_SMOKE_TEST": "0", "TOUHOU_DISABLE_WATCHDOG": "1"}
                with mock.patch.dict(os.environ, env), mock.patch.dict(sys.modules, webview=viewer), \
                        mock.patch.object(desktop, "_wait_for_server", return_value=True), \
                        mock.patch.object(desktop.uvicorn, "Server"), mock.patch.object(desktop, "logger"):
                    desktop.run_desktop(mock.Mock(), "127.0.0.1", 0, self.root)
                self.assertEqual(active, [({"ALLOW_DOWNLOADS": True, "ALLOW_FILE_URLS": False},
                                          {"private_mode": False, "storage_path": str(self.root / "runtime" / "webview")})])
                self.assertEqual(viewer.settings, {"ALLOW_DOWNLOADS": False, "ALLOW_FILE_URLS": False})

    def test_shared_profile_opens_only_its_own_window(self):
        first = self.runtime("同游", 8422)
        self.acquire(first)
        self.assertIsNone(desktop._acquire_single_instance(first.parent / ".." / "同游" / "runtime.json"))
        self.open.assert_called_once_with("http://127.0.0.1:8422")

    def test_missing_or_stale_runtime_never_guesses_a_url(self):
        path = self.root / "runtime.json"
        desktop._open_existing_instance(path)
        for text in ("{", "[]", '{"url":"not local"}',
                     '{"url":"http://localhost:8411","status":"failed"}',
                     '{"url":"http://localhost:8422","status":"starting"}'):
            path.write_text(text, encoding="utf-8")
            desktop._open_existing_instance(path)
        self.open.assert_not_called()

    def test_preferred_port_busy_keeps_both_profiles_listening(self):
        first_port, first_socket = desktop._reserve_port_socket("127.0.0.1", 0)
        self.addCleanup(first_socket.close)
        other_port, other_socket = desktop._reserve_port_socket("127.0.0.1", first_port)
        self.addCleanup(other_socket.close)
        self.assertNotEqual(first_port, other_port)
        self.assertEqual(first_socket.getsockname()[1], first_port)

    def test_blocked_urls_and_preferences_never_reach_the_browser(self):
        for blocked in (21, 6000, 6566, 6665, 6666, 6669, 6697, 10080):
            self.assertFalse(desktop._is_valid_local_url(f"http://127.0.0.1:{blocked}"))
        self.assertTrue(desktop._is_valid_local_url("http://localhost:8000"))
        desktop._open_existing_instance(self.runtime("提灯", 6666))
        self.open.assert_not_called()
        host = "127.0.0.1"
        candidate = mock.Mock()
        candidate.getsockname.return_value = (host, 8001)
        with mock.patch.object(desktop.socket, "socket", return_value=candidate):
            port, bound = desktop._reserve_port_socket(host, 6666)
        candidate.bind.assert_called_once_with((host, 0))
        self.assertEqual(port, 8001)
        self.assertIs(bound, candidate)

    def test_browser_can_use_fallback_when_os_returns_a_run_of_reserved_ports(self):
        host = "127.0.0.1"
        blocked = [mock.Mock() for _ in range(5)]
        for offset, sock in enumerate(blocked):
            sock.getsockname.return_value = (host, 6665 + offset)
        blocked[0].bind.side_effect = [OSError("preferred port in use"), None]
        ready = mock.Mock()

        def answer():
            for sock in blocked:
                sock.close.assert_not_called()
            return host, 6670

        ready.getsockname.side_effect = answer
        with mock.patch.object(desktop.socket, "socket", side_effect=[*blocked, ready]):
            port, bound = desktop._reserve_port_socket(host, 8000)
        self.assertEqual((port, bound), (6670, ready))
        for sock in blocked:
            sock.close.assert_called_once()
            sock.listen.assert_not_called()
        ready.listen.assert_called_once()
        ready.close.assert_not_called()

    def test_failed_fallback_closes_all_provisional_sockets(self):
        host = "127.0.0.1"
        first, last = mock.Mock(), mock.Mock()
        first.getsockname.return_value = (host, 10080)
        last.bind.side_effect = OSError("no available port")
        with mock.patch.object(desktop.socket, "socket", side_effect=[first, last]):
            with self.assertRaisesRegex(OSError, "no available port"):
                desktop._reserve_port_socket(host, 0)
        first.close.assert_called_once()
        last.close.assert_called_once()

    def test_windows_default_profile_retains_the_legacy_name(self):
        from backend.config import _default_frozen_data_dir

        path = _default_frozen_data_dir() / "runtime.json"
        legacy = "TouHou_DongfangYibianlu_Instance"
        self.assertEqual(desktop._instance_mutex_name(path), legacy)
        self.assertNotEqual(desktop._instance_mutex_name(self.root / "runtime.json"), legacy)


@unittest.skipUnless(sys.platform == "win32", "Windows desktop helpers")
class WindowsHelperTests(unittest.TestCase):
    def test_stop_ignores_unrelated_process_and_missing_profile(self):
        scripts = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(prefix="试 启停") as tmp:
            folder = Path(tmp)
            helper = folder / "停止服务.bat"
            shutil.copyfile(scripts / helper.name, helper)
            env = dict(os.environ, TOUHOU_DATA_DIR=str(folder))
            # An unrelated PID must never receive a close request, even with
            # stale runtime metadata in a different copy of the game.
            for pid in (None, os.getpid()):
                if pid:
                    (folder / "runtime.json").write_text(f'{{"pid":{pid}}}', encoding="utf-8")
                result = subprocess.run(
                    ["cmd.exe", "/d", "/c", helper.name], input=b"\r\n", capture_output=True,
                    timeout=20, cwd=folder, env=env,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stderr, b"")
                self.assertIn("请用游戏右上角", result.stdout.decode("utf-8"))
