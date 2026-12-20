"""Validate interrupted save records without treating I/O errors as corruption."""

import json
import logging
from pathlib import Path
from uuid import uuid4

from backend.services.storage_paths import FutureSaveVersion, contained_path, require_supported_save, safe_identifier

logger = logging.getLogger(__name__)


def read_pending_transaction(path: Path, root: Path, character_id: str, *, preview=False) -> dict | None:
    """Only a locked recovery may quarantine a corrupt record. Menu previews are read-only."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        pending = json.loads(data.decode("utf-8-sig"))
        if not isinstance(pending, dict):
            raise ValueError("Not a save transaction")
        if pending.get("transaction_version", 1) not in (1, 2):
            raise FutureSaveVersion("无法识别待写入的存档版本，请使用支持此版本的程序。")
        character, tasks = pending.get("character"), pending.get("tasks")
        if pending.get("transaction_version") == 2 and (not character or tasks is None):
            raise ValueError("Incomplete two-file transaction")
        if character is None and tasks is None:
            raise ValueError("Empty save transaction")
        if character is not None and not isinstance(character, dict):
            raise ValueError("Invalid character payload")
        if tasks is not None and not isinstance(tasks, dict):
            raise ValueError("Invalid task payload")
        for part in (pending, character or {}):
            if part.get("character_id", character_id) != character_id:
                raise ValueError("Transaction belongs to another character")
        require_supported_save(character)
        return pending
    except FutureSaveVersion:
        raise
    except ValueError as exc:
        if preview:
            return None
        # Only malformed contents go to quarantine. If the move fails, keep
        # the original in place and let the caller retry after unlocking it.
        directory = contained_path(root, "_corrupt")
        directory.mkdir(parents=True, exist_ok=True)
        path.replace(directory / f"{character_id}_tx_{uuid4().hex}.json")
        logger.warning("存档事务格式错误，已隔离原文件: %s", exc)
        return None


def pending_characters(root: Path) -> dict[str, dict]:
    """A crash during the first save may leave a journal and no main file."""
    found = {}
    try:
        directory = contained_path(root, "_transactions")
        paths = list(directory.glob("*.json"))
    except (OSError, ValueError):
        return found
    for path in paths:
        if not safe_identifier(path.stem):
            continue
        try:
            file = contained_path(directory, path.name)
            journal = read_pending_transaction(file, root, path.stem, preview=True)
            character = (journal or {}).get("character")
            if (isinstance(character, dict) and character.get("character_id") == path.stem
                    and character.get("world_id") and isinstance(character.get("profile"), dict)
                    and character["profile"] and isinstance(character.get("status", {}), dict)):
                found[path.name] = character
        except (OSError, ValueError):
            # A busy/unsupported journal must not hide other characters.
            continue
    return found
