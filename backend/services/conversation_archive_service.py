"""Immutable history chunks; only the manifest participates in save commits."""

import copy
import hashlib
import json
import re
import threading
import uuid

from backend.services.storage_paths import contained_path

CHUNK_SIZE = 200
RECENT_MESSAGES = 200
_chunk_lock = threading.RLock()


def _root(root=None):
    if root is None:
        from backend.world_manager import get_characters_dir
        root = get_characters_dir()
    return root


def _read(chunk, root):
    if not isinstance(chunk, dict):
        raise ValueError("剧情档案索引条目无效")
    identity = chunk.get("id", "")
    if not isinstance(identity, str) or not re.fullmatch(r"[a-f0-9]{64}", identity):
        raise ValueError("剧情档案标识无效")
    path = contained_path(root, "_history", identity + ".json")
    try:
        raw = path.read_text(encoding="utf-8").encode("utf-8")
    except OSError as exc:
        raise ValueError("剧情档案缺失，请恢复完整备份或重新导入导出的角色文件") from exc
    if hashlib.sha256(raw).hexdigest() != identity:
        raise ValueError("剧情档案校验失败，请恢复备份")
    messages = json.loads(raw)
    if not isinstance(messages, list) or len(messages) != chunk.get("count"):
        raise ValueError("剧情档案条目不完整")
    return messages


def verify_archive(character, root):
    """Check actual dependencies, never treat missing history as an empty list."""
    errors = []
    archive = character.get("conversation_archive") if isinstance(character, dict) else None
    chunks = archive.get("chunks") if isinstance(archive, dict) else []
    if not isinstance(chunks, list):
        chunks = []
    for chunk in chunks:
        try:
            _read(chunk, root)
        except (OSError, ValueError, TypeError) as exc:
            errors.append({"id": chunk.get("id") if isinstance(chunk, dict) else None, "message": str(exc)})
    return {"checked_chunks": len(chunks), "errors": errors}


def history_count(character):
    if not isinstance(character, dict):
        return 0
    archive = character.get("conversation_archive")
    chunks = archive.get("chunks") if isinstance(archive, dict) else []
    archived_total = 0
    if isinstance(chunks, list):
        for chunk in chunks:
            if isinstance(chunk, dict):
                try:
                    archived_total += max(0, int(chunk.get("count") or 0))
                except (TypeError, ValueError):
                    continue
    history = character.get("conversation_history")
    recent_total = len(history) if isinstance(history, list) else 0
    return archived_total + recent_total


def ensure_message_ids(history):
    """Repair only identity. Schema-only migrations preserve historical evidence."""
    changed = False
    seen = set()
    for message in history:
        if not isinstance(message, dict):
            continue
        identity = message.get("message_id")
        if not isinstance(identity, str) or not identity or identity in seen:
            identity = "msg_" + uuid.uuid4().hex
            message["message_id"] = identity
            changed = True
        seen.add(identity)
    return changed


def ensure_message_metadata(history):
    """Review controls belong to the full runtime record and newly saved lines."""
    changed = False
    for message in history:
        if not isinstance(message, dict):
            continue
        for key in ("rating", "reroll_of"):
            if key not in message:
                message[key] = None
                changed = True
        if not isinstance(message.get("rewrite_candidates"), list):
            message["rewrite_candidates"] = []
            changed = True
    return changed


def compact_history(character, root=None):
    history = character.get("conversation_history", [])
    ensure_message_ids(history)
    ensure_message_metadata(history)
    if len(history) <= RECENT_MESSAGES:
        return
    root = _root(root)
    from backend.world_manager import _atomic_json_write
    manifest = copy.deepcopy(character.get("conversation_archive") or {"version": 1, "chunks": []})
    archived = (len(history) - RECENT_MESSAGES) // CHUNK_SIZE * CHUNK_SIZE
    if not archived:
        return
    for start in range(0, archived, CHUNK_SIZE):
        messages = history[start:min(start + CHUNK_SIZE, archived)]
        # Match the shared atomic writer's serialization exactly.
        raw = json.dumps(messages, ensure_ascii=False, indent=2).encode("utf-8")
        identity = hashlib.sha256(raw).hexdigest()
        path = contained_path(root, "_history", identity + ".json")
        with _chunk_lock:
            if not path.exists():
                _atomic_json_write(path, messages)
        manifest["chunks"].append({"id": identity, "count": len(messages)})
    character["conversation_archive"] = manifest
    character["conversation_history"] = history[archived:]


def all_history(character, root=None):
    if not character.get("conversation_archive", {}).get("chunks"):
        return list(character.get("conversation_history", []))
    root = _root(root)
    result = []
    for chunk in character.get("conversation_archive", {}).get("chunks", []):
        result.extend(_read(chunk, root))
    return result + character.get("conversation_history", [])


def hydrate_history(character, root=None):
    character["conversation_history"] = all_history(character, root)
    character["conversation_archive"] = {"version": 1, "chunks": []}
    return character["conversation_history"]


def portable_character(character, root=None):
    result = copy.deepcopy(character)
    hydrate_history(result, root)
    return result


def history_page(character, before_id=None, limit=80, query="", root=None):
    import sqlite3
    from backend.services.history_index_service import indexed_history_page
    root = _root(root)
    limit = max(1, min(200, limit))
    if character.get("conversation_archive", {}).get("chunks") and (before_id or query.strip()):
        try:
            return indexed_history_page(character, root, before_id, limit, query)
        except (sqlite3.DatabaseError, OSError) as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("conversation_archive.indexed_history_page", exc)
    return _scan_history_page(character, before_id, limit, query, root)


def _scan_history_page(character, before_id=None, limit=80, query="", root=None):
    root = _root(root)
    limit = max(1, min(200, limit))
    total = history_count(character)
    position = total
    chunks = list(reversed(character.get("conversation_archive", {}).get("chunks", [])))
    batches = [None] + chunks
    found = not before_id
    matches = []
    needle = query.strip().casefold()
    for chunk in batches:
        messages = character.get("conversation_history", []) if chunk is None else _read(chunk, root)
        for message in reversed(messages):
            position -= 1
            if not found:
                found = message.get("message_id") == before_id
                continue
            if needle and needle not in (str(message.get("speaker", "")) + " " + str(message.get("content", ""))).casefold():
                continue
            matches.append((position, message))
            if len(matches) == limit:
                break
        if len(matches) == limit:
            break
    if not found:
        raise ValueError("剧情记录已改变，请重新加载角色")
    matches.reverse()
    start = matches[0][0] if matches else 0
    return {"messages": [message for _, message in matches], "indices": [index for index, _ in matches],
            "start": start, "total": total, "has_more": start > 0}


def gc_orphan_history_chunks(root=None, *, min_age_seconds: float = 60.0) -> int:
    """Delete unreferenced _history/*.json chunks via reference counting across active and backup saves."""
    import time

    root = _root(root)
    history_dir = contained_path(root, "_history")
    if not history_dir.exists():
        return 0
    referenced: set[str] = set()

    def _collect_from_json(path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(data, dict):
            return
        # Handle character save files, snapshot envelopes, and transaction envelopes
        sources = [data]
        if isinstance(data.get("character"), dict):
            sources.append(data["character"])
        if isinstance(data.get("payload"), dict):
            sources.append(data["payload"])
            if isinstance(data["payload"].get("character"), dict):
                sources.append(data["payload"]["character"])
        for obj in sources:
            archive = obj.get("conversation_archive")
            if isinstance(archive, dict):
                for chunk in archive.get("chunks") or []:
                    if isinstance(chunk, dict) and isinstance(chunk.get("id"), str):
                        referenced.add(chunk["id"])

    # Scan all top-level JSON files so characters whose IDs end with `_tasks` are never skipped
    # (task sidecars have no `conversation_archive` key and are harmless no-ops).
    for char_file in root.glob("*.json"):
        _collect_from_json(char_file)
    for subdir_name in ("_snapshots", "_archived", "_deleted", "_recovery", "_migrations", "_transactions"):
        subdir = root / subdir_name
        if subdir.exists():
            for snap_file in subdir.rglob("*.json"):
                _collect_from_json(snap_file)

    now = time.time()
    grace = max(0.0, float(min_age_seconds or 0.0))
    removed = 0
    with _chunk_lock:
        for chunk_file in list(history_dir.glob("*.json")):
            if chunk_file.stem in referenced:
                continue
            try:
                if grace > 0.0 and (now - chunk_file.stat().st_mtime) < grace:
                    continue
                chunk_file.unlink(missing_ok=True)
                removed += 1
            except OSError as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("conversation_archive.gc_unlink", exc, context=chunk_file.name)
    return removed
