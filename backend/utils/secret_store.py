"""Cross-platform secret storage for the player's API key.

Uses Windows DPAPI when running on Windows; on Linux/macOS falls back gracefully
to system keyring (when available) or a 0o600-restricted local secret file so
saving an API key never fails with HTTP 500.
"""

import base64
import ctypes
import hashlib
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
_KEYRING_MARKER_V2 = b"THKEYRING2\n"
_LOCAL_FILE_MARKER = b"THLOCAL600\n"
_KEYRING_SERVICE = "touhou-ai-adventure"
_KEYRING_ACCOUNT = "deepseek_api_key"
_WARNED_LOCAL_FALLBACK = False


def _keyring_account_for_path(path: Path | None = None) -> str:
    if path is None:
        return _KEYRING_ACCOUNT
    resolved = str(Path(path).expanduser().resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:16]
    return f"{_KEYRING_ACCOUNT}:{digest}"


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


def _try_keyring_set(value: str, account: str = _KEYRING_ACCOUNT) -> bool:
    try:
        import keyring  # type: ignore[import-not-found]
        keyring.set_password(_KEYRING_SERVICE, account, value)
        return True
    except Exception:
        return False


def _try_keyring_get(account: str = _KEYRING_ACCOUNT, *, fallback_legacy: bool = False) -> str:
    try:
        import keyring  # type: ignore[import-not-found]
        value = str(keyring.get_password(_KEYRING_SERVICE, account) or "")
        if not value and fallback_legacy and account != _KEYRING_ACCOUNT:
            value = str(keyring.get_password(_KEYRING_SERVICE, _KEYRING_ACCOUNT) or "")
        return value
    except Exception:
        return ""


def protect_secret(value: str, *, scope_path: Path | None = None) -> bytes:
    global _WARNED_LOCAL_FALLBACK
    raw = str(value or "").encode("utf-8")
    if not raw:
        return b""
    if os.name != "nt":
        account = _keyring_account_for_path(scope_path)
        if _try_keyring_set(raw.decode("utf-8"), account=account):
            if scope_path is not None:
                return _KEYRING_MARKER_V2 + account.encode("ascii") + b"\n"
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


def unprotect_secret(data: bytes, *, scope_path: Path | None = None) -> str:
    if not data:
        return ""
    if os.name != "nt":
        if data.startswith(_KEYRING_MARKER_V2):
            stored_account = data[len(_KEYRING_MARKER_V2):].decode("ascii", errors="ignore").strip()
            account = stored_account or _keyring_account_for_path(scope_path)
            return _try_keyring_get(account=account, fallback_legacy=False)
        if data.startswith(_KEYRING_MARKER):
            account = _keyring_account_for_path(scope_path)
            return _try_keyring_get(account=account, fallback_legacy=True)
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
        return unprotect_secret(path.read_bytes(), scope_path=path) if path.exists() else ""
    except (OSError, UnicodeDecodeError):
        return ""


def save_secret(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    protected = protect_secret(value, scope_path=path)
    fd, tmp_name = tempfile.mkstemp(prefix=".secret_", suffix=".tmp", dir=str(path.parent))
    temp = Path(tmp_name)
    fd_wrapped = False
    try:
        if os.name != "nt" and hasattr(os, "fchmod"):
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
        if os.name != "nt" and hasattr(os, "chmod"):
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
