"""Cross-platform secret storage for the player's API key.

Uses Windows DPAPI when running on Windows; on Linux/macOS falls back gracefully
to system keyring (when available) or a 0o600-restricted local secret file so
saving an API key never fails with HTTP 500.
"""

import base64
import ctypes
import logging
import os
import stat
import tempfile
from pathlib import Path

if os.name == "nt":
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

logger = logging.getLogger(__name__)

_KEYRING_MARKER = b"THKEYRING1\n"
_LOCAL_FILE_MARKER = b"THLOCAL600\n"
_KEYRING_SERVICE = "touhou-ai-adventure"
_KEYRING_ACCOUNT = "deepseek_api_key"
_WARNED_LOCAL_FALLBACK = False


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


def _try_keyring_set(value: str) -> bool:
    try:
        import keyring  # type: ignore[import-not-found]
        keyring.set_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT, value)
        return True
    except Exception:
        return False


def _try_keyring_get() -> str:
    try:
        import keyring  # type: ignore[import-not-found]
        return str(keyring.get_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT) or "")
    except Exception:
        return ""


def protect_secret(value: str) -> bytes:
    global _WARNED_LOCAL_FALLBACK
    raw = str(value or "").encode("utf-8")
    if not raw:
        return b""
    if os.name != "nt":
        if _try_keyring_set(raw.decode("utf-8")):
            return _KEYRING_MARKER
        if not _WARNED_LOCAL_FALLBACK:
            _WARNED_LOCAL_FALLBACK = True
            logger.warning(
                "Non-Windows environment without usable system keyring; "
                "storing API key in 0o600-restricted local file."
            )
        encoded = base64.urlsafe_b64encode(raw)
        return _LOCAL_FILE_MARKER + encoded
    source, source_buffer = _blob(raw)
    output = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(source), "TouHou API Key", None, None, None, 0, ctypes.byref(output)
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)


def unprotect_secret(data: bytes) -> str:
    if not data:
        return ""
    if os.name != "nt":
        if data.startswith(_KEYRING_MARKER):
            return _try_keyring_get()
        if data.startswith(_LOCAL_FILE_MARKER):
            payload = data[len(_LOCAL_FILE_MARKER):].strip()
            try:
                return base64.urlsafe_b64decode(payload).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return ""
        return ""
    source, source_buffer = _blob(data)
    output = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)


def load_secret(path: Path) -> str:
    try:
        return unprotect_secret(path.read_bytes()) if path.exists() else ""
    except (OSError, UnicodeDecodeError):
        return ""


def save_secret(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    protected = protect_secret(value)
    fd, tmp_name = tempfile.mkstemp(prefix=".secret_", suffix=".tmp", dir=str(path.parent))
    temp = Path(tmp_name)
    fd_wrapped = False
    try:
        if os.name != "nt":
            try:
                os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        fd_wrapped = True
        with os.fdopen(fd, "wb") as handle:
            handle.write(protected)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(temp, path)
        if os.name != "nt":
            try:
                os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
    except BaseException:
        if not fd_wrapped:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
