"""Auditable, idempotent artifacts for automatic save upgrades."""

import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable


# Bounded stripes keep same-save writers in this process together. The final
# no-replace publish below also protects immutable files from a second process.
_WRITER_LOCKS = tuple(threading.Lock() for _ in range(64))


def _version(data: Dict) -> int:
    try:
        return int(data.get("save_version", 1) or 1)
    except (TypeError, ValueError):
        return 1


def _field_paths(data, prefix: str = "") -> Iterable[str]:
    if not isinstance(data, dict):
        return
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        yield path
        if isinstance(value, dict):
            yield from _field_paths(value, path)


def _publish_once(path: Path, data: Dict) -> Dict:
    """Publish only complete UTF-8 JSON, or return the race winner's content."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".upgrade-", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            if os.name == "nt":
                # Windows rename refuses existing destinations, including on exFAT.
                os.rename(tmp_path, path)
            else:
                os.link(tmp_path, path)
        except FileExistsError:
            return json.loads(path.read_text(encoding="utf-8"))
        return data
    finally:
        tmp_path.unlink(missing_ok=True)


def _check_report(stored, expected):
    keys = ("report_version", "character_id", "source_save_version", "target_save_version",
            "source_fingerprint", "backup_file")
    lists = ("added_fields", "removed_fields", "preserved_source_fields", "migration_history_added")
    if (not isinstance(stored, dict) or any(stored.get(key) != expected[key] for key in keys)
            or any(not isinstance(stored.get(key), list) for key in lists)
            or not isinstance(stored.get("created_at"), str) or not stored["created_at"]):
        raise ValueError("已有升级报告损坏或与原存档不符，已保留原文件")


def write_upgrade_artifacts(
    characters_dir: Path,
    character_id: str,
    before: Dict,
    after: Dict,
) -> Dict:
    """Write one immutable backup/report pair for a distinct source payload."""
    canonical = json.dumps(before, ensure_ascii=False, sort_keys=True, default=str)
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    source_version = _version(before)
    target_version = _version(after)
    artifact_dir = characters_dir / "_migrations" / character_id
    stem = f"v{source_version}_to_v{target_version}_{fingerprint}"
    backup_path = artifact_dir / f"{stem}.backup.json"
    report_path = artifact_dir / f"{stem}.report.json"

    before_paths = set(_field_paths(before))
    after_paths = set(_field_paths(after))
    before_history = before.get("migration_history") if isinstance(before.get("migration_history"), list) else []
    after_history = after.get("migration_history") if isinstance(after.get("migration_history"), list) else []
    added_history = [
        item for item in after_history
        if isinstance(item, dict) and item not in before_history
    ]
    report = {
        "report_version": 1,
        "character_id": character_id,
        "source_save_version": source_version,
        "target_save_version": target_version,
        "source_fingerprint": fingerprint,
        "created_at": datetime.now().isoformat(),
        "backup_file": backup_path.name,
        "added_fields": sorted(after_paths - before_paths),
        "removed_fields": sorted(before_paths - after_paths),
        "preserved_source_fields": sorted(before_paths & after_paths),
        "migration_history_added": added_history,
    }
    with _WRITER_LOCKS[int(fingerprint, 16) % len(_WRITER_LOCKS)]:
        backup = _publish_once(backup_path, before)
        if backup is not before and json.dumps(backup, ensure_ascii=False, sort_keys=True) != canonical:
            raise ValueError("已有升级备份与原存档不符，已保留原文件")
        stored = _publish_once(report_path, report)
        _check_report(stored, report)
        return stored
