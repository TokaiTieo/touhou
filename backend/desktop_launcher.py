"""Desktop lifecycle for the frozen application."""

import ctypes
import hashlib
import json
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import uvicorn

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None


logger = logging.getLogger(__name__)
ERROR_ALREADY_EXISTS = 183
DEFAULT_STARTUP_TIMEOUT = 60.0
DEFAULT_WATCHDOG_INTERVAL = 30.0
DEFAULT_WATCHDOG_TIMEOUT = 3.0
DEFAULT_WATCHDOG_FAILURES = 3
_LOCAL_URL_RE = re.compile(r"^http://(127\.0\.0\.1|localhost):(\d{1,5})/?$")


# HTTP navigation can fail even after a successful bind and health check.
# See https://fetch.spec.whatwg.org/#port-blocking.
_BROWSER_BLOCKED = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79,
    87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139,
    143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548,
    554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659,
    4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080,
})


def _browser_port(port: int) -> bool:
    return 1 <= port <= 65535 and port not in _BROWSER_BLOCKED


def _is_valid_local_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    match = _LOCAL_URL_RE.match(value.strip())
    if not match:
        return False
    return _browser_port(int(match.group(2)))


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_startup_diagnostic(data_dir: Path, phase: str, status: str, **details) -> dict:
    path = Path(data_dir) / "logs" / "startup-diagnostics.json"
    payload = {
        "product": "TouHou",
        "pid": os.getpid(),
        "phase": phase,
        "status": status,
        "updated_at": datetime.now().isoformat(),
        **details,
    }
    _write_json_atomic(path, payload)
    return payload


def _reserve_port_socket(host: str, preferred: int) -> tuple[int, socket.socket]:
    """Bind and return a listening-ready socket to eliminate port-probe TOCTOU races."""
    target = preferred if _browser_port(preferred) else 0
    # Hold rejected kernel assignments until a usable port is reserved.
    # Otherwise bind(0) can immediately hand out the same port again.
    with ExitStack() as rejected:
        for _ in range(len(_BROWSER_BLOCKED) + 1):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if sys.platform != "win32":
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind((host, target))
                except OSError:
                    if not target:
                        raise
                    sock.bind((host, 0))
                port = int(sock.getsockname()[1])
                if not _browser_port(port):
                    rejected.callback(sock.close)
                    target = 0
                    continue
                sock.listen(128)
                return port, sock
            except BaseException:
                sock.close()
                raise
    raise OSError("没有可供浏览器访问的本地端口，请关闭闲置的本地服务后重试。")


def _available_port(host: str, preferred: int) -> int:
    port, sock = _reserve_port_socket(host, preferred)
    sock.close()
    return port


def _startup_timeout() -> float:
    try:
        configured = float(os.environ.get("TOUHOU_STARTUP_TIMEOUT", DEFAULT_STARTUP_TIMEOUT))
    except (TypeError, ValueError):
        configured = DEFAULT_STARTUP_TIMEOUT
    return max(10.0, min(180.0, configured))


def _runtime_watchdog_config() -> tuple[float, float, int]:
    def number(name: str, default: float, low: float, high: float) -> float:
        try:
            value = float(os.environ.get(name, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    interval = number("TOUHOU_WATCHDOG_INTERVAL", DEFAULT_WATCHDOG_INTERVAL, 5.0, 300.0)
    timeout = number("TOUHOU_WATCHDOG_TIMEOUT", DEFAULT_WATCHDOG_TIMEOUT, 0.5, 15.0)
    failures = int(number("TOUHOU_WATCHDOG_FAILURES", DEFAULT_WATCHDOG_FAILURES, 1, 10))
    return interval, timeout, failures


def _probe_runtime_health(url: str, timeout: float = DEFAULT_WATCHDOG_TIMEOUT) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode("utf-8"))
            return payload.get("status") == "ok"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _watch_runtime_health(
    stop_event: threading.Event,
    server_thread,
    url: str,
    on_failure,
    *,
    interval: float,
    timeout: float,
    failure_limit: int,
    probe=_probe_runtime_health,
) -> None:
    consecutive_failures = 0
    while not stop_event.wait(interval):
        if not server_thread.is_alive():
            on_failure("server_thread_exited", consecutive_failures + 1)
            return
        if probe(url, timeout):
            consecutive_failures = 0
            continue
        consecutive_failures += 1
        logger.warning("Runtime health probe failed (%s/%s)", consecutive_failures, failure_limit)
        if consecutive_failures >= failure_limit:
            on_failure("health_probe_timeout", consecutive_failures)
            return


def _wait_for_server(host: str, port: int, timeout: float = DEFAULT_STARTUP_TIMEOUT, server_thread=None) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if server_thread is not None and not server_thread.is_alive():
            return False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.3)
            if probe.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.15)
    return False


def _configure_win32_mutex_api(kernel32) -> None:
    """Configure 64-bit-safe ctypes signatures for Win32 mutex APIs."""
    handle_type = ctypes.c_void_p
    try:
        from ctypes import wintypes
        handle_type = wintypes.HANDLE
        bool_type = wintypes.BOOL
        dword_type = wintypes.DWORD
        lpcwstr_type = wintypes.LPCWSTR
    except (ImportError, AttributeError):
        bool_type = ctypes.c_int
        dword_type = ctypes.c_uint32
        lpcwstr_type = ctypes.c_wchar_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, bool_type, lpcwstr_type]
    kernel32.CreateMutexW.restype = handle_type
    kernel32.CloseHandle.argtypes = [handle_type]
    kernel32.CloseHandle.restype = bool_type
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = dword_type


def _open_existing_instance(runtime_path: Path) -> None:
    try:
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        candidate = runtime.get("url")
        if runtime.get("status", "ready") == "ready" and _is_valid_local_url(candidate):
            webbrowser.open(candidate.strip())
    except (OSError, ValueError, AttributeError):
        # A second click while the first process is still starting is harmless.
        # Port 8000 may belong to an entirely separate game or another app.
        logger.debug("No usable desktop window recorded at %s", runtime_path)


def _uses_default_profile(directory: Path) -> bool:
    from backend.config import _default_frozen_data_dir

    return directory.resolve() == _default_frozen_data_dir().resolve()


def _instance_mutex_name(runtime_path: Path) -> str:
    """Match the POSIX per-profile lock while interoperating with installed builds."""
    name = "TouHou_DongfangYibianlu_Instance"
    directory = runtime_path.parent
    if _uses_default_profile(directory):
        return name
    identity = os.path.normcase(str(directory.resolve())).encode("utf-8")
    return f"{name}_{hashlib.sha256(identity).hexdigest()[:24]}"


def _acquire_single_instance(runtime_path: Path):
    if sys.platform == "win32" and hasattr(ctypes, "windll"):
        kernel32 = ctypes.windll.kernel32
        _configure_win32_mutex_api(kernel32)
        handle = kernel32.CreateMutexW(None, False, _instance_mutex_name(runtime_path))
        error = kernel32.GetLastError()
        if not handle:
            raise ctypes.WinError(error)
        if error == ERROR_ALREADY_EXISTS:
            try:
                _open_existing_instance(runtime_path)
            finally:
                kernel32.CloseHandle(handle)
            return None
        return handle

    if fcntl is not None:
        lock_path = Path(runtime_path).parent / ".touhou-instance.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = open(lock_path, "a+", encoding="utf-8")  # noqa: SIM115 - lock held for process lifetime
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock_file.seek(0)
            lock_file.truncate()
            lock_file.write(f"{os.getpid()}\n")
            lock_file.flush()
            return lock_file
        except OSError:
            lock_file.close()
            _open_existing_instance(runtime_path)
            return None

    return object()


def _release_single_instance(mutex) -> None:
    if mutex is None:
        return
    if sys.platform == "win32" and hasattr(ctypes, "windll") and isinstance(mutex, int):
        try:
            kernel32 = ctypes.windll.kernel32
            _configure_win32_mutex_api(kernel32)
            kernel32.CloseHandle(mutex)
        except Exception:
            logger.exception("Failed to release single-instance mutex")
        return
    if fcntl is not None and hasattr(mutex, "fileno") and hasattr(mutex, "close"):
        try:
            try:
                fcntl.flock(mutex.fileno(), fcntl.LOCK_UN)
            finally:
                mutex.close()
        except Exception:
            logger.exception("Failed to release POSIX single-instance lock")


def _smoke_seconds() -> float:
    try:
        return max(1.0, min(600.0, float(os.environ.get("TOUHOU_SMOKE_SECONDS", "20"))))
    except (TypeError, ValueError):
        return 20.0


def run_desktop(app, host: str, preferred_port: int, data_dir: Path) -> None:
    runtime_path = data_dir / "runtime.json"
    mutex = _acquire_single_instance(runtime_path)
    if mutex is None:
        return
    mutex_closed = False

    def release_mutex():
        nonlocal mutex_closed
        if not mutex_closed and mutex is not None:
            mutex_closed = True
            _release_single_instance(mutex)

    bound_socket = None
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe_path = data_dir / ".touhou-write-probe"
        probe_path.write_text("ok", encoding="ascii")
        probe_path.unlink()
        _write_startup_diagnostic(data_dir, "preflight", "ok", data_path=str(data_dir))
        port, bound_socket = _reserve_port_socket(host, preferred_port)
        url = f"http://{host}:{port}"
        logger.info("Desktop launch selected %s", url)
        started_at = datetime.now().isoformat()

        def write_runtime(status: str, phase: str, **details):
            _write_json_atomic(
                runtime_path,
                {
                    "url": url,
                    "port": port,
                    "pid": os.getpid(),
                    "status": status,
                    "phase": phase,
                    "started_at": started_at,
                    "updated_at": datetime.now().isoformat(),
                    **details,
                },
            )

        write_runtime("starting", "server_config")
        _write_startup_diagnostic(data_dir, "server_config", "ok", url=url)

        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
            log_config=None
        )
        server = uvicorn.Server(config)
        window_holder = {"window": None}
        watchdog_stop = threading.Event()
        runtime_failure = threading.Event()
        watchdog_thread = None

        def shutdown():
            server.should_exit = True
            window = window_holder.get("window")
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    logger.exception("Failed to close native window")

        app.state.shutdown_callback = shutdown
        server_errors = []

        def serve():
            try:
                server.run(sockets=[bound_socket])
            except BaseException as exc:
                server_errors.append(exc)
                logger.exception("Embedded API server crashed")
            finally:
                try:
                    bound_socket.close()
                except OSError:
                    pass

        thread = threading.Thread(target=serve, name="touhou-api", daemon=True)
        thread.start()
        startup_timeout = _startup_timeout()
        write_runtime("starting", "health_wait", timeout_seconds=startup_timeout)
        _write_startup_diagnostic(data_dir, "health_wait", "running", url=url, timeout_seconds=startup_timeout)
        if not _wait_for_server(host, port, startup_timeout, thread):
            server.should_exit = True
            thread.join(timeout=3)
            reason = "server_error" if server_errors else "thread_exited" if not thread.is_alive() else "timeout"
            detail = str(server_errors[0])[:500] if server_errors else ""
            write_runtime("failed", "health_wait", reason=reason, detail=detail)
            _write_startup_diagnostic(
                data_dir,
                "health_wait",
                "failed",
                reason=reason,
                detail=detail,
                log_file=str(data_dir / "logs" / "touhou.log"),
            )
            if server_errors:
                detail = f"：{server_errors[0]}"
                raise RuntimeError(f"本地游戏服务启动失败{detail}")
            if not thread.is_alive():
                raise RuntimeError(
                    f"本地游戏服务线程提前结束；诊断日志位于 {data_dir / 'logs' / 'touhou.log'}"
                )
            raise RuntimeError(
                f"本地游戏服务在 {int(startup_timeout)} 秒内未就绪，请稍后重试；"
                f"诊断日志位于 {data_dir / 'logs' / 'touhou.log'}"
            )
        logger.info("Embedded API server is healthy")
        write_runtime("ready", "ready")
        _write_startup_diagnostic(data_dir, "ready", "ok", url=url)

        def runtime_failed(reason: str, failure_count: int):
            runtime_failure.set()
            server.should_exit = True
            write_runtime("failed", "runtime_watchdog", reason=reason, failure_count=failure_count)
            _write_startup_diagnostic(
                data_dir,
                "runtime_watchdog",
                "failed",
                reason=reason,
                failure_count=failure_count,
                log_file=str(data_dir / "logs" / "touhou.log"),
            )
            window = window_holder.get("window")
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    logger.exception("Failed to close an unresponsive native window")
            try:
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"本地游戏服务已失去响应。请重新启动游戏。\n诊断日志：{data_dir / 'logs' / 'touhou.log'}",
                    "东方异变录",
                    0x10,
                )
            except Exception:
                logger.exception("Failed to show runtime watchdog warning")

        if os.environ.get("TOUHOU_DISABLE_WATCHDOG", "").lower() not in ("1", "true", "yes"):
            interval, health_timeout, failure_limit = _runtime_watchdog_config()
            watchdog_thread = threading.Thread(
                target=_watch_runtime_health,
                args=(watchdog_stop, thread, url, runtime_failed),
                kwargs={"interval": interval, "timeout": health_timeout, "failure_limit": failure_limit},
                name="touhou-watchdog",
                daemon=True,
            )
            watchdog_thread.start()

        def cleanup():
            watchdog_stop.set()
            if watchdog_thread is not None and watchdog_thread.is_alive():
                watchdog_thread.join(timeout=2)
            server.should_exit = True
            if thread.is_alive():
                thread.join(timeout=10)
            try:
                runtime_path.unlink()
            except OSError:
                pass
            _write_startup_diagnostic(data_dir, "shutdown", "ok")
            release_mutex()

        if os.environ.get("TOUHOU_SMOKE_TEST", "").lower() in ("1", "true", "yes"):
            smoke_seconds = _smoke_seconds()
            deadline = time.time() + smoke_seconds
            while time.time() < deadline and thread.is_alive() and not server.should_exit:
                time.sleep(0.1)
            cleanup()
            return

        try:
            import webview
        except ImportError:
            logger.info("pywebview unavailable; falling back to the default browser")
            try:
                webbrowser.open(url)
                while thread.is_alive() and not runtime_failure.wait(0.5):
                    pass
            finally:
                cleanup()
            return

        window = webview.create_window(
            "东方异变录",
            url=url,
            width=1440,
            height=900,
            min_size=(960, 640),
            confirm_close=False
        )
        window_holder["window"] = window
        logger.info("Opening native WebView window")
        write_runtime("ready", "window")
        _write_startup_diagnostic(data_dir, "window", "running", url=url)
        try:
            try:
                # Keep portable UI preferences and caches out of the installed game.
                storage = None if _uses_default_profile(data_dir) else str(data_dir / "runtime" / "webview")
                # pywebview otherwise silently cancels even user-requested blob exports.
                # The Windows renderer asks for a destination and honours Cancel.
                had_allow_downloads = "ALLOW_DOWNLOADS" in webview.settings
                previous = webview.settings.get("ALLOW_DOWNLOADS", False)
                webview.settings["ALLOW_DOWNLOADS"] = True
                try:
                    webview.start(private_mode=False, storage_path=storage)
                finally:
                    if had_allow_downloads:
                        webview.settings["ALLOW_DOWNLOADS"] = previous
                    elif hasattr(webview.settings, "pop"):
                        webview.settings.pop("ALLOW_DOWNLOADS", None)
                    else:
                        webview.settings["ALLOW_DOWNLOADS"] = False
            except Exception:
                logger.exception("Native WebView failed; falling back to the default browser")
                window_holder["window"] = None
                webbrowser.open(url)
                while thread.is_alive() and not runtime_failure.wait(0.5):
                    pass
        finally:
            cleanup()
    finally:
        if bound_socket is not None:
            try:
                bound_socket.close()
            except OSError:
                pass
        release_mutex()
