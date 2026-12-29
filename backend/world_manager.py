# backend/world_manager.py

import os
import sys
import json
import logging
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List, Any

logger = logging.getLogger(__name__)

# ========== 配置 ==========
# 从 config 导入路径配置，确保用户数据保存在持久化目录
from backend.config import BASE_DIR, WORLDS_DIR, DATA_DIR, DEFAULT_WORLD_ID as CONFIG_DEFAULT_WORLD_ID
from backend.services.save_migrations import LATEST_SAVE_VERSION
from backend.services.save_upgrade_service import write_upgrade_artifacts
from backend.utils.runtime_diagnostics import record_suppressed_error
from backend.services.storage_paths import (
    CorruptSaveError,
    FutureSaveVersion,
    PendingSaveError,
    contained_path,
    require_identifier,
    require_supported_save,
)
from backend.services.turn_journal import pending_characters, read_pending_transaction
from backend.services.snapshot_service import (
    create_snapshot,
    list_snapshots,
    load_snapshot,
    prepare_restore_payload,
)

WORLDS_INDEX_FILE = WORLDS_DIR / "worlds_index.json"

# 默认世界 ID
DEFAULT_WORLD_ID = CONFIG_DEFAULT_WORLD_ID
CURRENT_SAVE_VERSION = LATEST_SAVE_VERSION
MAX_CHARACTER_SNAPSHOTS = 40
_CHARACTER_LOCKS = {}
_CHARACTER_LOCKS_GUARD = threading.Lock()


class StaleTurnError(RuntimeError):
    """Raised when a turn tries to commit over newer persisted state."""


def _lock_key(character_id: str, world_id: str = None) -> str:
    require_identifier(character_id)
    return f"{world_id or DEFAULT_WORLD_ID}:{character_id}"


def get_character_lock(character_id: str, world_id: str = None):
    key = _lock_key(character_id, world_id)
    with _CHARACTER_LOCKS_GUARD:
        return _CHARACTER_LOCKS.setdefault(key, threading.RLock())


@contextmanager
def character_write_lock(character_id: str, world_id: str = None):
    lock = get_character_lock(character_id, world_id)
    with lock:
        yield


FILE_CHANGE_RETRY_DELAYS = (0.02, 0.05, 0.1, 0.2, 0.35)


def _is_retryable_winerror_5(operation) -> bool:
    return (
        operation is os.replace
        or operation is os.unlink
        or operation is Path.unlink
        or getattr(operation, "__func__", None) is Path.unlink
        or getattr(operation, "__name__", None) == "unlink"
    )


def _finish_file_change(operation, *args, **kwargs):
    """Retry just the file operation, never the world changes, turn or snapshot.

    On Windows an open reader or scanner can block unlink (32/5) or MoveFileEx (5).
    A persistent error must still reach the caller, leaving recovery intact.
    """
    for delay in FILE_CHANGE_RETRY_DELAYS:
        try:
            return operation(*args, **kwargs)
        except PermissionError as exc:
            code = getattr(exc, "winerror", None)
            if code not in (32, 33) and not (code == 5 and _is_retryable_winerror_5(operation)):
                raise
            time.sleep(delay)
    return operation(*args, **kwargs)


def _atomic_json_write(path: Path, data: Any):
    """Write JSON through a unique sibling temporary file, then atomically replace it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            # Save bundles can contain 60 full command results. Encode these in
            # one pass rather than formatting and writing every nested token.
            # Keep the JSON schema and existing atomic commit protocol intact.
            bundle = data.get("character") if isinstance(data, dict) else None
            if ((isinstance(data, dict) and "command_receipts" in data)
                    or (isinstance(bundle, dict) and "command_receipts" in bundle)):
                handle.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
            else:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        _finish_file_change(os.replace, tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_text_write(path: Path, content: str):
    """Write UTF-8 text atomically using a unique temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        _finish_file_change(os.replace, tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


_DYNAMIC_LOCATION_LOCK = threading.RLock()


def _apply_world_changes(world_changes: Dict, world_id: str = None) -> None:
    """Apply idempotent world-file additions recorded in a turn journal."""
    if not isinstance(world_changes, dict):
        return
    additions = world_changes.get("dynamic_locations")
    if not isinstance(additions, list) or not additions:
        return
    with _DYNAMIC_LOCATION_LOCK:
        dynamic_path = get_locations_dir(world_id) / "location_dynamic.json"
        data = {
            "version": 1,
            "last_updated": datetime.now().isoformat(),
            "regions": [],
            "locations": [],
        }
        if dynamic_path.exists():
            try:
                with open(dynamic_path, encoding="utf-8-sig") as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    data.update(loaded)
            except json.JSONDecodeError:
                pass
        locations = data.setdefault("locations", [])
        known_ids = {
            str(item.get("id"))
            for item in locations
            if isinstance(item, dict) and item.get("id")
        }
        known_names = {
            str(item.get("name"))
            for item in locations
            if isinstance(item, dict) and item.get("name")
        }
        changed = False
        for addition in additions:
            if not isinstance(addition, dict):
                continue
            identity = str(addition.get("id") or "")
            name = str(addition.get("name") or "")
            if not identity or not name or identity in known_ids or name in known_names:
                continue
            locations.append(addition)
            known_ids.add(identity)
            known_names.add(name)
            changed = True
        if changed:
            data["last_updated"] = datetime.now().isoformat()
            _atomic_json_write(dynamic_path, data)


def get_character_snapshots_dir(character_id: str, world_id: str = None, *, create: bool = True) -> Path:
    path = contained_path(get_characters_dir(world_id), "_snapshots", require_identifier(character_id))
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def create_character_snapshot(character_id: str, data: Dict, world_id: str = None, label: str = None,
                              force: bool = False, *, manual: bool = False):
    snapshots_dir = get_character_snapshots_dir(character_id, world_id)
    tasks_path = get_tasks_path(character_id, world_id)
    tasks = get_default_tasks()
    if tasks_path.exists():
        try:
            with open(tasks_path, encoding="utf-8-sig") as handle:
                loaded_tasks = json.load(handle)
            if manual and not _is_valid_tasks_payload(loaded_tasks):
                raise ValueError("任务数据不完整，无法记录手动节点。")
            if isinstance(loaded_tasks, dict):
                tasks = loaded_tasks
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            if manual:
                raise
    return create_snapshot(
        character_id,
        data,
        snapshots_dir,
        tasks,
        _atomic_json_write,
        save_version=CURRENT_SAVE_VERSION,
        max_snapshots=MAX_CHARACTER_SNAPSHOTS,
        label=label,
        force=force,
        manual=manual,
    )


def list_character_snapshots(character_id: str, world_id: str = None) -> List[Dict]:
    snapshots_dir = get_character_snapshots_dir(character_id, world_id, create=False)
    if not snapshots_dir.exists():
        return []
    return list_snapshots(snapshots_dir)


def inspect_character_snapshots(character_id: str, world_id: str = None) -> List[Dict]:
    from backend.services.snapshot_service import inspect_snapshots
    snapshots_dir = get_character_snapshots_dir(character_id, world_id, create=False)
    if not snapshots_dir.exists():
        return []
    return inspect_snapshots(snapshots_dir, get_characters_dir(world_id))


def restore_character_snapshot(character_id: str, snapshot_id: str, branch: bool = False, branch_name: str = None,
                               world_id: str = None, *, operation_id: str = None) -> Dict:
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id)
        branch_id = None
        if branch and operation_id:
            # Losing the first HTTP reply must not create a second character
            # or replay an earlier state onto one that has already advanced.
            identity = json.dumps(["branch", world_id or DEFAULT_WORLD_ID, character_id, operation_id])
            branch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
            if has_character_files(branch_id, world_id):
                saved = load_character(branch_id, world_id)
                expected = {"character_id": character_id, "snapshot_id": snapshot_id,
                            "requested_name": str(branch_name or "").strip()}
                if not saved or saved.get("branch_origin") != expected:
                    raise StaleTurnError("分支记录与本次选择不一致，请重新查看存档。")
                return {"character_id": branch_id, "branched": True, "profile": saved.get("profile", {})}
        payload = load_snapshot(get_character_snapshots_dir(character_id, world_id), snapshot_id)
        current_path = contained_path(get_characters_dir(world_id), f"{character_id}.json")
        memory_corrections = {}
        if current_path.exists():
            try:
                current = json.loads(current_path.read_text(encoding="utf-8"))
                if isinstance(current, dict):
                    require_supported_save(current)
                    memory_corrections = current.get("npc_memory_corrections", {})
            except json.JSONDecodeError:
                pass
        restored = prepare_restore_payload(
            character_id,
            payload,
            ensure_character_fields,
            get_default_tasks,
            branch=branch,
            branch_name=branch_name,
            branch_id=branch_id,
            snapshot_id=snapshot_id,
            memory_corrections=memory_corrections,
        )
        target_id = restored["target_id"]
        character = restored["character"]
        tasks = restored["tasks"]
        from backend.services.conversation_archive_service import all_history
        all_history(character, get_characters_dir(world_id))
        if not branch:
            current_path = contained_path(get_characters_dir(world_id), f"{character_id}.json")
            if current_path.exists():
                try:
                    current = json.loads(current_path.read_text(encoding="utf-8"))
                    if not isinstance(current, dict):
                        raise ValueError("主存档顶层不是 JSON 对象")
                    require_supported_save(current)
                    create_character_snapshot(character_id, current, world_id, label="恢复前备份", force=True)
                except FutureSaveVersion:
                    raise
                except (json.JSONDecodeError, ValueError):
                    backup = contained_path(get_characters_dir(world_id), "_recovery", f"{character_id}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json")
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(current_path, backup)
        save_turn_bundle(target_id, character, tasks, world_id, recover_corrupt=not branch, create_snapshot=False,
                         expected_character_revision=0 if branch else None,
                         expected_tasks_revision=0 if branch else None)
        create_character_snapshot(target_id, character, world_id, label="分支起点" if branch else "恢复点", force=True)
        return {"character_id": target_id, "branched": branch, "profile": character.get("profile", {})}


# ========== 世界数据结构 ==========

_WORLD_SYNCED_KEYS: set[tuple[str, str]] = set()
_WORLD_SYNC_LOCK = threading.Lock()


def invalidate_world_sync_cache() -> None:
    """Clear the process-level world sync once-guard (called on producer content edits/restores)."""
    with _WORLD_SYNC_LOCK:
        _WORLD_SYNCED_KEYS.clear()


def _parse_content_version(raw: Any, default: int = 1) -> int:
    if raw is None or isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)
    text = str(raw).strip()
    if not text:
        return default
    try:
        return int(float(text))
    except ValueError:
        import re as _re
        match = _re.match(r"^(\d+)", text)
        return int(match.group(1)) if match else default


def _merge_bundled_content(
    relative_path: Path,
    collection_key: str,
    item_key: str = "id",
    backfill_fields: tuple[str, ...] = (),
) -> bool:
    """Add official content missing from an existing install and backfill whitelisted metadata fields."""
    bundled_file = BASE_DIR / "worlds" / relative_path
    target_file = WORLDS_DIR / relative_path
    if not bundled_file.exists() or bundled_file.resolve() == target_file.resolve():
        return False
    if not target_file.exists():
        target_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bundled_file, target_file)
        return True
    try:
        bundled = json.loads(bundled_file.read_text(encoding="utf-8-sig"))
        target = json.loads(target_file.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, AttributeError):
        return False
    if not isinstance(bundled, dict) or not isinstance(target, dict):
        return False
    bundled_version = _parse_content_version(bundled.get("content_version", bundled.get("version", 1)), 1)
    target_version = _parse_content_version(target.get("content_version", target.get("version", 1)), 1)
    if target_version > bundled_version:
        return False

    # Respect explicit Producer Console edits for this bundled content version so deleted entries stay deleted.
    try:
        world_name = relative_path.parts[0]
        rel_key = Path(*relative_path.parts[1:]).as_posix()
        overrides_file = DATA_DIR / "content_backups" / world_name / "producer_overrides.json"
        if overrides_file.is_file():
            ov_data = json.loads(overrides_file.read_text(encoding="utf-8-sig"))
            rec = ov_data.get(rel_key) if isinstance(ov_data, dict) else None
            if isinstance(rec, dict) and int(rec.get("bundled_version", 0) or 0) >= bundled_version:
                return False
    except (OSError, ValueError, TypeError, json.JSONDecodeError, IndexError):
        pass

    source_collection = bundled.get(collection_key)
    target_collection = target.get(collection_key)
    changed = False
    if isinstance(source_collection, list):
        if not isinstance(target_collection, list):
            target_collection = []
            target[collection_key] = target_collection
        known_by_id = {
            str(item.get(item_key)): item
            for item in target_collection
            if isinstance(item, dict) and item.get(item_key) is not None
        }
        for item in source_collection:
            identity = str(item.get(item_key)) if isinstance(item, dict) else ""
            if not identity:
                continue
            if identity not in known_by_id:
                target_collection.append(item)
                known_by_id[identity] = item
                changed = True
            elif backfill_fields:
                existing_item = known_by_id[identity]
                for field in backfill_fields:
                    src_val = item.get(field)
                    if not src_val:
                        continue
                    dst_val = existing_item.get(field)
                    if dst_val is None or (isinstance(dst_val, str) and not dst_val.strip()):
                        existing_item[field] = src_val
                        changed = True
    elif isinstance(source_collection, dict):
        if not isinstance(target_collection, dict):
            target_collection = {}
            target[collection_key] = target_collection
        for key, value in source_collection.items():
            if key not in target_collection:
                target_collection[key] = value
                changed = True
    if target_version != bundled_version:
        target["content_version"] = bundled_version
        changed = True
    if changed:
        _atomic_json_write(target_file, target)
    return changed


def _upgrade_location_regions(bundled_world: Path, installed_world: Path) -> bool:
    """Non-destructively upgrade legacy single-region gensokyo_r installs to the 5 macro-regions."""
    bundled_file = bundled_world / "locations" / "location_base.json"
    target_file = installed_world / "locations" / "location_base.json"
    if not bundled_file.exists() or not target_file.exists():
        return False
    if bundled_file.resolve() == target_file.resolve():
        return False
    try:
        bundled = json.loads(bundled_file.read_text(encoding="utf-8-sig"))
        target = json.loads(target_file.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, AttributeError):
        return False
    bundled_regions = bundled.get("regions") or []
    target_regions = target.get("regions") or []
    if len(bundled_regions) <= 1:
        return False
    bundled_parent_by_id = {
        str(loc.get("id")): str(loc.get("parent"))
        for loc in (bundled.get("locations") or [])
        if isinstance(loc, dict) and loc.get("id") and loc.get("parent")
    }
    target_region_ids = {str(r.get("id")) for r in target_regions if isinstance(r, dict) and r.get("id")}
    changed = False
    # Add missing official regions without removing custom ones
    for reg in bundled_regions:
        rid = str(reg.get("id") or "")
        if rid and rid not in target_region_ids:
            target_regions.append(dict(reg))
            target_region_ids.add(rid)
            changed = True
    # Migrate official locations still pointing at legacy gensokyo_r to their bundled macro-region
    for loc in (target.get("locations") or []):
        if not isinstance(loc, dict):
            continue
        lid = str(loc.get("id") or "")
        if loc.get("parent") == "gensokyo_r" and lid in bundled_parent_by_id:
            loc["parent"] = bundled_parent_by_id[lid]
            changed = True
    # Prune legacy gensokyo_r region only if no location references it anymore
    still_uses_legacy = any(
        isinstance(loc, dict) and loc.get("parent") == "gensokyo_r"
        for loc in (target.get("locations") or [])
    )
    if not still_uses_legacy and any(isinstance(r, dict) and r.get("id") == "gensokyo_r" for r in target_regions):
        target["regions"] = [r for r in target_regions if not (isinstance(r, dict) and r.get("id") == "gensokyo_r")]
        changed = True
    else:
        target["regions"] = target_regions
    if changed:
        target["content_version"] = max(
            int(target.get("content_version", 1) or 1),
            int(bundled.get("content_version", 2) or 2),
        )
        _atomic_json_write(target_file, target)
    return changed


def ensure_worlds_available(force: bool = False):
    """Initialize bundled world data and sync missing official content once per (bundled, data) pair."""
    bundled_worlds = BASE_DIR / "worlds"
    required_files = [
        WORLDS_DIR / "worlds_index.json",
        WORLDS_DIR / DEFAULT_WORLD_ID / "locations" / "location_base.json",
        WORLDS_DIR / DEFAULT_WORLD_ID / "npcs" / "npc_index.json",
        WORLDS_DIR / DEFAULT_WORLD_ID / "timeline.json",
        WORLDS_DIR / DEFAULT_WORLD_ID / "worldview.txt",
    ]
    sync_key = (str(bundled_worlds.resolve()), str(WORLDS_DIR.resolve()))
    missing_required = any(not path.exists() for path in required_files)

    if not force and not missing_required:
        with _WORLD_SYNC_LOCK:
            if sync_key in _WORLD_SYNCED_KEYS:
                return

    with _WORLD_SYNC_LOCK:
        missing_required = any(not path.exists() for path in required_files)
        if not force and not missing_required and sync_key in _WORLD_SYNCED_KEYS:
            return

        if missing_required and bundled_worlds.exists() and bundled_worlds.resolve() != WORLDS_DIR.resolve():
            WORLDS_DIR.mkdir(parents=True, exist_ok=True)
            for src in bundled_worlds.rglob("*"):
                rel = src.relative_to(bundled_worlds)
                dst = WORLDS_DIR / rel
                if src.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            logger.info(f"📦 已初始化世界数据: {WORLDS_DIR}")

        # Content packs are merged by stable identity. Existing entries and mod fields
        # win; only missing official entries and whitelisted missing metadata fields are backfilled.
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "world_info.json", "entries")
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "incidents.json", "incidents")
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "npc_schedules.json", "schedules", "name")
        _merge_bundled_content(
            Path(DEFAULT_WORLD_ID) / "events.json",
            "personal_events",
            backfill_fields=("activity_id",),
        )
        _merge_bundled_content(
            Path(DEFAULT_WORLD_ID) / "events.json",
            "ambient_events",
            backfill_fields=("activity_id",),
        )
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "life_content.json", "npc_traits")
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "life_content.json", "plans")
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "life_content.json", "activities")
        _merge_bundled_content(Path(DEFAULT_WORLD_ID) / "life_content.json", "festivals")
        _upgrade_location_regions(bundled_worlds / DEFAULT_WORLD_ID, WORLDS_DIR / DEFAULT_WORLD_ID)

        from backend.services.npc_content_service import upgrade_installed_npcs
        upgrade_installed_npcs(bundled_worlds / DEFAULT_WORLD_ID, WORLDS_DIR / DEFAULT_WORLD_ID, _atomic_json_write)

        WORLDS_DIR.mkdir(parents=True, exist_ok=True)
        _WORLD_SYNCED_KEYS.add(sync_key)

def get_worlds_dir() -> Path:
    """获取世界根目录"""
    ensure_worlds_available()
    return WORLDS_DIR


def get_world_path(world_id: str = DEFAULT_WORLD_ID) -> Path:
    """Return the fixed Touhou world directory."""
    ensure_worlds_available()
    world_path = WORLDS_DIR / DEFAULT_WORLD_ID
    world_path.mkdir(parents=True, exist_ok=True)
    return world_path


def get_world_index() -> Dict:
    """获取世界索引"""
    ensure_worlds_available()
    if WORLDS_INDEX_FILE.exists():
        with open(WORLDS_INDEX_FILE, encoding='utf-8') as f:
            return json.load(f)
    
    return {
        "worlds": [],
        "current_world": DEFAULT_WORLD_ID,
        "version": "1.0"
    }


def save_world_index(index: Dict):
    """保存世界索引"""
    _atomic_json_write(WORLDS_INDEX_FILE, index)


def register_world(world_id: str, world_name: str, description: str = ""):
    """注册新世界"""
    index = get_world_index()
    
    for w in index["worlds"]:
        if w["id"] == world_id:
            return False
    
    index["worlds"].append({
        "id": world_id,
        "name": world_name,
        "description": description,
        "created_at": datetime.now().isoformat(),
        "last_played": None
    })
    save_world_index(index)
    return True


def set_current_world(world_id: str) -> bool:
    """Persist the only supported runtime world."""
    if world_id != DEFAULT_WORLD_ID:
        return False
    index = get_world_index()
    touhou = next((item for item in index.get("worlds", []) if item.get("id") == DEFAULT_WORLD_ID), None)
    index["worlds"] = [touhou or {
        "id": DEFAULT_WORLD_ID,
        "name": "TouHou",
        "description": "东方异变录",
        "created_at": datetime.now().isoformat(),
        "last_played": None,
    }]
    index["current_world"] = DEFAULT_WORLD_ID
    save_world_index(index)
    return True


def get_current_world() -> str:
    """Return the fixed Touhou runtime world, including for old indexes."""
    return DEFAULT_WORLD_ID


def get_current_world_path() -> Path:
    """获取当前世界的目录路径"""
    return get_world_path(get_current_world())


# ========== 世界初始化检测 ==========

def is_world_initialized(world_id: str = None) -> bool:
    """检查世界是否已初始化（有地点库、NPC、时间线）"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    
    locations_base = world_path / "locations" / "location_base.json"
    npc_index = world_path / "npcs" / "npc_index.json"
    timeline = world_path / "timeline.json"
    
    # 三个文件都必须存在才算初始化
    logger.info(f"🔍 检查世界初始化: {world_path}")
    return locations_base.exists() and npc_index.exists() and timeline.exists()


def get_world_worldview(world_id: str = None) -> str:
    """获取世界观设定"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    worldview_path = world_path / "worldview.txt"
    
    if worldview_path.exists():
        with open(worldview_path, encoding='utf-8') as f:
            return f.read()
    
    return """幻想乡是被博丽大结界隔离的秘境，人类、妖怪、神明与妖精共同生活。异变通常通过调查、交涉与符卡规则解决，玩家可以自由选择探索方式。"""


def save_world_worldview(content: str, world_id: str = None):
    """保存世界观设定"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    worldview_path = world_path / "worldview.txt"
    _atomic_text_write(worldview_path, content)


# ========== 世界数据访问 ==========

def get_locations_dir(world_id: str = None) -> Path:
    """获取地点目录"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    locations_dir = world_path / "locations"
    locations_dir.mkdir(parents=True, exist_ok=True)
    return locations_dir


def get_npcs_dir(world_id: str = None) -> Path:
    """获取 NPC 目录"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    npcs_dir = world_path / "npcs"
    npcs_dir.mkdir(parents=True, exist_ok=True)
    return npcs_dir


def get_sessions_dir(world_id: str = None) -> Path:
    """获取会话目录"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    sessions_dir = world_path / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    return sessions_dir


def get_characters_dir(world_id: str = None) -> Path:
    """获取角色目录"""
    sessions_dir = get_sessions_dir(world_id)
    characters_dir = sessions_dir / "characters"
    characters_dir.mkdir(parents=True, exist_ok=True)
    return characters_dir


def get_timeline_path(world_id: str = None) -> Path:
    """获取时间线文件路径"""
    world_path = get_world_path(world_id) if world_id else get_current_world_path()
    return world_path / "timeline.json"


def load_timeline(world_id: str = None) -> Dict:
    """加载时间线"""
    timeline_path = get_timeline_path(world_id)
    if timeline_path.exists():
        with open(timeline_path, encoding='utf-8') as f:
            return json.load(f)
    
    return {
        "version": "1.0",
        "milestones": [
            {
                "id": "milestone_1",
                "name": "结界来客",
                "order": 1,
                "description": "玩家开始在幻想乡自由行动",
                "default_time_remaining": 72
            }
        ],
        "current_milestone": "milestone_1"
    }


def save_timeline(timeline: Dict, world_id: str = None):
    """保存时间线"""
    timeline_path = get_timeline_path(world_id)
    _atomic_json_write(timeline_path, timeline)


# ========== 默认数据（fallback） ==========

def get_default_locations() -> Dict:
    """获取默认地点数据（AI 生成失败时的 fallback）"""
    return {
        "regions": [
            {
                "id": "region_hakurei",
                "name": "博丽神社周边",
                "description": "大结界边缘与通往人间之里的参道",
                "icon": "社"
            },
            {
                "id": "region_village",
                "name": "人间之里",
                "description": "幻想乡人类主要聚居地",
                "icon": "里"
            }
        ],
        "locations": [
            {
                "id": "loc_hakurei",
                "name": "博丽神社",
                "parent": "region_hakurei",
                "description": "位于幻想乡边缘、由博丽巫女守护的神社",
                "icon": "社"
            },
            {
                "id": "loc_village",
                "name": "人间之里",
                "parent": "region_village",
                "description": "商店、寺子屋与居民街道集中的村落",
                "icon": "里"
            },
            {
                "id": "loc_magic_forest",
                "name": "魔法森林",
                "parent": "region_hakurei",
                "description": "魔法使与妖怪出没的迷雾森林",
                "icon": "森"
            }
        ]
    }


def get_default_npcs() -> Dict:
    """获取默认 NPC 数据（AI 生成失败时的 fallback）"""
    return {
        "npcs": [
            {
                "id": "npc_reimu",
                "name": "博丽灵梦",
                "gender": "女",
                "profile": {
                    "identity": "博丽巫女",
                    "description": "红白巫女服、白袜与黑色小皮鞋",
                    "personality_traits": ["从容", "直率"],
                    "background": "维护博丽大结界并解决幻想乡异变"
                },
                "location_id": "loc_hakurei",
                "active": True,
                "dead": False
            },
            {
                "id": "npc_marisa",
                "name": "雾雨魔理沙",
                "gender": "女",
                "profile": {
                    "identity": "普通的魔法使",
                    "description": "金发、黑白魔法使装束，常携迷你八卦炉",
                    "personality_traits": ["爽朗", "好奇"],
                    "background": "居住在魔法森林并热衷魔法研究"
                },
                "location_id": "loc_magic_forest",
                "active": True,
                "dead": False
            }
        ]
    }


def get_default_timeline() -> Dict:
    """获取默认时间线（AI 生成失败时的 fallback）"""
    return {
        "version": "1.0",
        "milestones": [
            {
                "id": "milestone_1",
                "name": "结界来客",
                "order": 1,
                "description": "开始探索幻想乡与结界裂隙",
                "default_time_remaining": 72
            },
            {
                "id": "milestone_2",
                "name": "异变调查",
                "order": 2,
                "description": "结识幻想乡居民并追踪异变线索",
                "default_time_remaining": 120
            },
            {
                "id": "milestone_3",
                "name": "异变余波",
                "order": 3,
                "description": "异变解决后继续自由探索新的故事",
                "default_time_remaining": 168
            }
        ],
        "current_milestone": "milestone_1"
    }


# ========== 迁移 V3 数据 ==========

def migrate_v3_data():
    """将 V3 数据迁移到 default 世界"""
    logger.info("📦 开始迁移 V3 数据...")
    
    default_path = get_world_path(DEFAULT_WORLD_ID)
    
    # 迁移 worldview
    old_worldview = DATA_DIR / "worldview_setting.txt"
    if old_worldview.exists():
        new_worldview = default_path / "worldview.txt"
        shutil.copy(old_worldview, new_worldview)
        logger.info("  ✅ 迁移 worldview.txt")
    
    # 迁移 chapters
    old_chapters = DATA_DIR / "chapters"
    if old_chapters.exists():
        new_chapters = default_path / "chapters"
        if new_chapters.exists():
            shutil.rmtree(new_chapters)
        shutil.copytree(old_chapters, new_chapters)
        logger.info("  ✅ 迁移 chapters/")
    
    # 迁移 locations
    old_locations = DATA_DIR / "locations"
    if old_locations.exists():
        new_locations = default_path / "locations"
        new_locations.mkdir(parents=True, exist_ok=True)
        
        for file in ["location_base.json", "location_dynamic.json"]:
            old_file = old_locations / file
            if old_file.exists():
                shutil.copy(old_file, new_locations / file)
                logger.info(f"  ✅ 迁移 locations/{file}")
    
    # 迁移 npcs
    old_npcs = DATA_DIR / "npcs"
    if old_npcs.exists():
        new_npcs = default_path / "npcs"
        new_npcs.mkdir(parents=True, exist_ok=True)
        
        old_npc_index = old_npcs / "npc_index.json"
        if old_npc_index.exists():
            shutil.copy(old_npc_index, new_npcs / "npc_index.json")
            logger.info("  ✅ 迁移 npcs/npc_index.json")
    
    # 迁移角色存档
    old_characters = DATA_DIR / "sessions" / "ghost" / "characters"
    if old_characters.exists():
        new_characters = default_path / "sessions" / "characters"
        new_characters.mkdir(parents=True, exist_ok=True)
        
        for file in old_characters.iterdir():
            if file.suffix == '.json':
                shutil.copy(file, new_characters / file.name)
        logger.info("  ✅ 迁移 sessions/characters/")
    
    register_world(DEFAULT_WORLD_ID, "默认世界", "V3 迁移的默认世界")
    
    logger.info("📦 V3 数据迁移完成！")

# ========== 角色管理函数（从 api.py 迁移） ==========

def _energy_from_fatigue(fatigue) -> str:
    from backend.services.character_fields_service import energy_from_fatigue

    return energy_from_fatigue(parse_number_local(fatigue, 0))


def parse_number_local(value, default=0):
    try:
        if isinstance(value, str) and value.strip() == "":
            return default
        num = float(value)
        return int(num) if num.is_integer() else num
    except (TypeError, ValueError):
        return default


def ensure_character_fields(character: Dict) -> Dict:
    """确保角色 JSON 包含所有必要字段（向前兼容 V8-V14）"""
    from backend.services.character_fields_service import ensure_character_fields as _ensure_fields
    return _ensure_fields(character)

def has_character_files(character_id: str, world_id: str = None) -> bool:
    """Check for existing or interrupted saves inside the same storage root as load_character."""
    require_identifier(character_id)
    root = get_characters_dir(world_id)
    return (contained_path(root, f"{character_id}.json").exists()
            or contained_path(root, "_transactions", f"{character_id}.json").exists()
            or get_tasks_path(character_id, world_id).exists())


def _finish_pending_transaction(pending, journal, character_path, tasks_path, world_id):
    """Replay is idempotent. Remove the journal only after the last write."""
    _apply_world_changes(pending.get("world_changes", {}), world_id)
    if isinstance(pending.get("character"), dict):
        _atomic_json_write(character_path, pending["character"])
    if isinstance(pending.get("tasks"), dict):
        _atomic_json_write(tasks_path, pending["tasks"])
    _finish_file_change(journal.unlink, missing_ok=True)


def _resume_pending_transaction(character_id, world_id, *, before_write=False):
    """Run inside the character lock, before reading either half or replacing a save."""
    directory = get_characters_dir(world_id)
    name = f"{require_identifier(character_id)}.json"
    journal = contained_path(directory, "_transactions", name)
    try:
        pending = read_pending_transaction(journal, directory, character_id)
        if pending is not None:
            main = contained_path(directory, name)
            try:
                existing = json.loads(main.read_text(encoding="utf-8-sig"))
            except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
                existing = {}
            require_supported_save(existing)
            _finish_pending_transaction(pending, journal, main, get_tasks_path(character_id, world_id), world_id)
            logger.info("已恢复未完成的存档事务: %s", character_id)
            if before_write:
                # The caller prepared its update before we replayed a newer state.
                raise StaleTurnError("已恢复上次操作，请刷新后重试。")
    except OSError as exc:
        raise PendingSaveError("上次保存尚未完成，请检查存档文件占用和磁盘空间后重试。") from exc
    return journal


def load_character(character_id: str, world_id: str = None) -> Optional[Dict]:
    """加载角色数据（自动补全缺失字段）"""
    characters_dir = get_characters_dir(world_id)
    char_path = contained_path(characters_dir, f"{require_identifier(character_id)}.json")
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id)

        if char_path.exists():
            raw_text = None
            try:
                raw_text = char_path.read_text(encoding='utf-8-sig')
                character = json.loads(raw_text)
                if not isinstance(character, dict):
                    raise ValueError(f"存档顶层不是 JSON 对象: {type(character).__name__}")
            except ValueError as exc:
                logger.warning("主存档读取失败，尝试从快照恢复: %s", exc)
                snapshots = [item for item in inspect_character_snapshots(character_id, world_id) if item["recoverable"]]
                if not snapshots:
                    raise CorruptSaveError("主存档损坏且没有完整可恢复快照，请恢复完整备份；原文件未改写") from exc
                restore_character_snapshot(character_id, snapshots[0]["snapshot_id"], world_id=world_id)
                raw_text = char_path.read_text(encoding='utf-8-sig')
                character = json.loads(raw_text)
                if not isinstance(character, dict):
                    raise CorruptSaveError("快照恢复后的存档顶层不是 JSON 对象") from exc
            if isinstance(character, dict):
                # 验证是否为有效的角色数据
                if character.get("character_id") and isinstance(character.get("profile"), dict):
                    from backend.services.save_health_service import repair_character_payload_types
                    type_repair = repair_character_payload_types(character)
                    character = ensure_character_fields(type_repair["payload"])
                    migrated = character.pop("_migrated", False) or bool(type_repair["repaired_fields"])
                    if migrated:
                        try:
                            before_upgrade = json.loads(raw_text) if raw_text else {}
                        except (TypeError, json.JSONDecodeError):
                            before_upgrade = {}
                        if isinstance(before_upgrade, dict):
                            write_upgrade_artifacts(characters_dir, character_id, before_upgrade, character)
                        save_character(character_id, character, world_id)
                    return character
                else:
                    logger.warning("文件 %s 不是有效的角色数据", char_path.name)
                    return None
        
        # 兼容旧格式：遍历查找（如果直接路径不存在）
        for filename in characters_dir.iterdir():
            if filename.suffix == '.json' and filename.stem == character_id:
                try:
                    raw_text = filename.read_text(encoding='utf-8')
                    character = json.loads(raw_text)
                except (OSError, json.JSONDecodeError):
                    break
                if (isinstance(character, dict) and
                    character.get("character_id") and 
                    character.get("world_id") and 
                    isinstance(character.get("profile"), dict)):
                    from backend.services.save_health_service import repair_character_payload_types
                    type_repair = repair_character_payload_types(character)
                    character = ensure_character_fields(type_repair["payload"])
                    migrated = character.pop("_migrated", False) or bool(type_repair["repaired_fields"])
                    if migrated:
                        before_upgrade = json.loads(raw_text)
                        write_upgrade_artifacts(characters_dir, character_id, before_upgrade, character)
                        save_character(character_id, character, world_id)
                    return character
                break
    
    return None

def save_character(character_id: str, data: Dict, world_id: str = None):
    """保存角色数据（确保是有效的角色数据）"""
    characters_dir = get_characters_dir(world_id)
    
    # 验证必要字段
    if not data.get("character_id") or not data.get("profile"):
        logger.warning(f"警告：尝试保存无效的角色数据 {character_id}")
        return
    
    require_supported_save(data)
    char_path = contained_path(characters_dir, f"{require_identifier(character_id)}.json")
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id, before_write=True)
        current_revision = 0
        if char_path.exists():
            try:
                with open(char_path, encoding="utf-8") as handle:
                    persisted = json.load(handle)
                    if isinstance(persisted, dict):
                        require_supported_save(persisted)
                        current_revision = int(persisted.get("state_revision", 0) or 0)
            except FutureSaveVersion:
                raise
            except (TypeError, ValueError):
                current_revision = int(data.get("state_revision", 0) or 0)
        data["state_revision"] = current_revision + 1
        data["last_saved_at"] = datetime.now().isoformat()
        from backend.services.conversation_archive_service import compact_history
        compact_history(data, characters_dir)
        _atomic_json_write(char_path, data)
        create_character_snapshot(character_id, data, world_id)


def get_all_characters(world_id: str = None) -> List[Dict]:
    """获取所有角色列表（通过验证数据结构识别角色文件）"""
    characters = []
    
    if world_id:
        # 获取指定世界的角色
        characters_dir = get_characters_dir(world_id)
        logger.info(f"🔍 加载get_all_characters - 指定世界: {world_id}, 目录: {characters_dir}")
        if characters_dir.exists():
            characters = _load_characters_from_dir(characters_dir)
    else:
        # 获取所有世界的角色
        logger.info("🔍 加载get_all_characters - 遍历所有世界")
        worlds_dir = get_worlds_dir()
        seen_ids = set()
        seen_dirs = set()
        if worlds_dir.exists():
            for world_folder in worlds_dir.iterdir():
                if world_folder.is_dir() and not world_folder.name.startswith('_'):
                    folder_world_id = world_folder.name
                    try:
                        characters_dir = get_characters_dir(folder_world_id)
                        resolved_dir = str(characters_dir.resolve())
                        if resolved_dir in seen_dirs:
                            continue
                        seen_dirs.add(resolved_dir)
                        if characters_dir.exists():
                            world_chars = _load_characters_from_dir(characters_dir)
                            for item in world_chars:
                                cid = item.get("character_id")
                                if cid and cid not in seen_ids:
                                    seen_ids.add(cid)
                                    characters.append(item)
                    except Exception as e:
                        logger.warning(f"❌ 读取世界 {folder_world_id} 角色失败: {e}")
    
    return characters


def _story_bookmarks(data: Dict) -> Dict:
    """Project optional books onto the menu without loading, repairing or saving the character."""
    life = data.get("life_state")
    if not isinstance(life, dict):
        return {}
    result = {}
    if isinstance(life.get("lantern_trail"), dict):
        from backend.services.lantern.presentation import summary as lantern_summary
        try:
            lamp = lantern_summary(data)
            if lamp and lamp["stage"] != "invalid" and (lamp["endings"] or lamp["stage"] != "invitation"):
                result["lantern"] = {key: lamp[key] for key in ("chapter", "scene", "endings", "letters")}
        except (KeyError, TypeError, ValueError, AttributeError):
            logger.warning("无法读取灯路书签，保留原记录")
    if isinstance(life.get("press"), dict):
        from backend.services.press.presentation import summary as press_summary
        from backend.services.press.rules import read as read_press
        try:
            report = press_summary(data) or {}
            count = len(read_press(data)["archive"])
            if report or count:
                result["press"] = {"lead": report.get("lead", ""), "count": count}
        except (AttributeError, TypeError, ValueError):
            logger.warning("无法读取勘误书签，保留原记录")
    if isinstance(life.get("outings"), dict):
        from backend.services.outings.presentation import summary as walk_summary
        try:
            walk = walk_summary(data)
            if walk and (walk.get("actor") or walk.get("count")):
                result["outings"] = {key: walk.get(key) for key in ("actor", "destination", "count")}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            record_suppressed_error("world_manager.story_bookmarks.outings", exc)
            logger.warning("无法读取同游书签，保留原记录")
    if isinstance(life.get("soundwalk"), dict):
        from backend.services.soundwalk.presentation import summary as sound_summary
        try:
            song = sound_summary(data)
            if song["destination"] or song["count"]:
                result["soundwalk"] = {key: song[key] for key in ("count", "destination", "returning")}
        except (KeyError, TypeError, ValueError, AttributeError):
            logger.warning("无法读取采音书签，保留原记录")
    world = data.get("world_state")
    profile = data.get("profile")
    opening = isinstance(profile, dict) and profile.get("opening_story") == "waymarks"
    if (isinstance(world, dict) and world.get("waybook")) or opening:
        from backend.services.waymarks.presentation import summary as way_summary
        try:
            ways = way_summary(data)
            if ways:
                result["waymarks"] = {
                    "linked": ways["linked"], "fold": bool(ways["fold"]), "visited": ways["visited"],
                    "waiting": len(ways["waiting"]), "markets": len(ways["markets"]),
                }
                if ways.get("local"):
                    result["waymarks"]["landmark"] = ways["local"]["title"]
                if opening and not (isinstance(world, dict) and world.get("waybook")):
                    result["waymarks"]["first"] = True
            elif opening:
                result["waymarks"] = {"first": True}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            record_suppressed_error("world_manager.story_bookmarks.waymarks", exc)
    return result


def read_character_preview(character_id: str) -> Optional[Dict]:
    """Inspect a published save without triggering upgrade, repair or a pending commit."""
    directory = get_characters_dir()
    name = require_identifier(character_id) + ".json"
    with character_write_lock(character_id):
        if contained_path(directory, "_transactions", name).exists():
            raise PendingSaveError("这份记录还有保存未完成。请先在标题页恢复进度。")
        path = contained_path(directory, name)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_bytes().decode("utf-8-sig"))
        except (ValueError, RecursionError) as exc:
            raise CorruptSaveError("这份记录暂时无法并读，请先核对存档。") from exc
    if (not isinstance(data, dict) or data.get("character_id") != character_id
            or not isinstance(data.get("profile"), dict)):
        return None
    require_supported_save(data)
    return data


def _record_note(data: Dict) -> str:
    """Distinguish even an imported branch, without exposing its parent or snapshot ID."""
    notes = []
    for action, at in (("分路", data.get("created_at") if data.get("branch_origin") else None),
                       ("导入", data.get("imported_at"))):
        if isinstance(at, str):
            try:
                notes.append(action + " · " + datetime.fromisoformat(at).isoformat(" ", timespec="seconds")[:19])
            except ValueError:
                pass
    return "　".join(notes)


def _load_characters_from_dir(characters_dir: Path) -> List[Dict]:
    """从指定目录加载角色"""
    chars = []
    pending = pending_characters(characters_dir)
    names = dict.fromkeys(path.name for path in characters_dir.iterdir())
    names.update(dict.fromkeys(pending))
    for name in names:
        filename = characters_dir / name
        if filename.suffix == '.json' and not filename.name.startswith('_'):
            try:
                data = pending.get(filename.name)
                if data is None:
                    # Close the preview handle before decoding a large save.
                    data = json.loads(filename.read_bytes().decode("utf-8-sig"))

                # 验证是否为有效的角色数据
                has_char_id = data.get("character_id")
                has_world_id = data.get("world_id")
                has_profile = data.get("profile")
                profile_is_dict = isinstance(data.get("profile"), dict)
                
                if has_char_id and has_world_id and has_profile and profile_is_dict:
                    incident_state = data.get("incident_state") if isinstance(data.get("incident_state"), dict) else {}
                    campaign_state = data.get("campaign_state") if isinstance(data.get("campaign_state"), dict) else {}
                    time_state = data.get("time") if isinstance(data.get("time"), dict) else {}
                    inv_state = data.get("inventory_state") if isinstance(data.get("inventory_state"), dict) else {}
                    resources = data.get("resources") if isinstance(data.get("resources"), dict) else {}
                    try:
                        seq_idx = max(0, int(incident_state.get("sequence_index", 0) or 0))
                    except (TypeError, ValueError):
                        seq_idx = 0
                    try:
                        current_day = max(1, int(time_state.get("current_day", 1) or 1))
                    except (TypeError, ValueError):
                        current_day = 1
                    try:
                        cycle = max(1, int(campaign_state.get("cycle", 1) or 1))
                    except (TypeError, ValueError):
                        cycle = 1
                    raw_currency = inv_state.get("currency") if inv_state.get("currency") is not None else resources.get("currency", 0)
                    try:
                        currency = float(raw_currency or 0)
                    except (TypeError, ValueError):
                        currency = 0.0
                    chars.append({
                        "character_id": data.get("character_id"),
                        "profile": data.get("profile", {}),
                        "bookmarks": _story_bookmarks(data),
                        "record_note": _record_note(data),
                        "pending_save": filename.name in pending,
                        "current_scene": data.get("status", {}).get("current_scene", "unknown"),
                        "is_dead": data.get("status", {}).get("is_dead", False),
                        "created_at": data.get("created_at"),
                        "last_played": data.get("last_played"),
                        "unlocked_locations": data.get("unlocked_locations", {}),
                        "gm_mode": bool(data.get("gm_mode", False)),
                        "chapter_index": seq_idx + 1,
                        "incident_title": str(incident_state.get("title") or time_state.get("chapter_node_name") or "结界裂隙异变"),
                        "incident_status": str(incident_state.get("status") or time_state.get("chapter_status") or "active"),
                        "current_day": current_day,
                        "cycle": cycle,
                        "currency": currency,
                        "peace_mode": bool(campaign_state.get("peace_mode") or incident_state.get("peace_mode")),
                        "hard_mode": bool(campaign_state.get("hard_mode") or incident_state.get("hard_mode")),
                    })
            except Exception as e:
                logger.warning(f"❌ 读取文件失败 {filename}: {e}")
    return chars

# ========== 任务数据管理 ==========

def get_tasks_path(character_id: str, world_id: str = None) -> Path:
    """获取任务文件路径"""
    characters_dir = get_characters_dir(world_id)
    return contained_path(characters_dir, f"{require_identifier(character_id)}_tasks.json")


def _is_valid_tasks_payload(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    for field in ("active_tasks", "completed_tasks"):
        if field in data and not isinstance(data[field], list):
            return False
    return True


def _recover_tasks_from_snapshot(character_id: str, world_id: str = None) -> Optional[Dict]:
    snapshots_dir = get_character_snapshots_dir(character_id, world_id)
    if not snapshots_dir.exists():
        return None
    for item in inspect_character_snapshots(character_id, world_id):
        if not item.get("recoverable"):
            continue
        snap_path = contained_path(snapshots_dir, f"{require_identifier(item['snapshot_id'])}.json")
        try:
            payload = json.loads(snap_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        tasks = payload.get("tasks") if isinstance(payload, dict) else None
        if _is_valid_tasks_payload(tasks):
            recovered = dict(tasks)
            recovered.setdefault("active_tasks", [])
            recovered.setdefault("completed_tasks", [])
            recovered.setdefault("state_revision", 0)
            return recovered
    return None


def repair_corrupt_tasks(character_id: str, world_id: str = None) -> Dict:
    """Quarantine corrupt _tasks.json and restore from latest valid snapshot or default tasks."""
    tasks_path = get_tasks_path(character_id, world_id)
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id, before_write=True)
        if tasks_path.exists():
            corrupt_dir = contained_path(get_characters_dir(world_id), "_corrupt")
            corrupt_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            quarantine_path = corrupt_dir / f"{require_identifier(character_id)}_tasks_{stamp}.json"
            tasks_path.replace(quarantine_path)
        recovered = _recover_tasks_from_snapshot(character_id, world_id) or get_default_tasks()
        recovered.setdefault("state_revision", 0)
        _atomic_json_write(tasks_path, recovered)
        return recovered


def load_tasks(character_id: str, world_id: str = None) -> Dict:
    """加载任务数据（损坏时自动隔离并尝试快照/默认值恢复）"""
    tasks_path = get_tasks_path(character_id, world_id)
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id)
        try:
            with open(tasks_path, encoding="utf-8-sig") as f:
                data = json.load(f)
            if _is_valid_tasks_payload(data):
                data.setdefault("active_tasks", [])
                data.setdefault("completed_tasks", [])
                data.setdefault("state_revision", 0)
                return data
            logger.warning("任务文件 %s 结构异常，执行自动隔离与恢复", tasks_path.name)
        except FileNotFoundError:
            return get_default_tasks()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.warning("任务文件 %s 损坏（%s），执行自动隔离与恢复", tasks_path.name, exc)
        return repair_corrupt_tasks(character_id, world_id)


def save_tasks(character_id: str, data: Dict, world_id: str = None):
    """保存任务数据"""
    tasks_path = get_tasks_path(character_id, world_id)
    
    with character_write_lock(character_id, world_id):
        _resume_pending_transaction(character_id, world_id, before_write=True)
        character_path = contained_path(get_characters_dir(world_id), f"{character_id}.json")
        if character_path.exists():
            require_supported_save(json.loads(character_path.read_text(encoding="utf-8")))
        current_revision = 0
        if tasks_path.exists():
            try:
                with open(tasks_path, encoding="utf-8") as handle:
                    current_revision = int(json.load(handle).get("state_revision", 0) or 0)
            except (TypeError, ValueError):
                current_revision = int(data.get("state_revision", 0) or 0)
        data["state_revision"] = current_revision + 1
        data["last_updated"] = datetime.now().isoformat()
        _atomic_json_write(tasks_path, data)
        if character_path.exists():
            create_character_snapshot(character_id, json.loads(character_path.read_text(encoding="utf-8")), world_id)


def save_turn_bundle(
    character_id: str,
    character: Dict,
    tasks: Dict,
    world_id: str = None,
    *,
    expected_character_revision: int = None,
    expected_tasks_revision: int = None,
    world_changes: Dict = None,
    recover_corrupt: bool = False,
    create_snapshot: bool = True,
):
    """Commit character and task state as a recoverable two-file transaction."""
    require_identifier(character_id)
    require_supported_save(character)
    characters_dir = get_characters_dir(world_id)
    with character_write_lock(character_id, world_id):
        transaction_path = _resume_pending_transaction(character_id, world_id, before_write=True)
        char_path = contained_path(characters_dir, f"{character_id}.json")
        tasks_path = get_tasks_path(character_id, world_id)
        persisted_character_revision = 0
        persisted_tasks_revision = 0
        if char_path.exists():
            try:
                with open(char_path, encoding="utf-8") as handle:
                    persisted = json.load(handle)
                    if not isinstance(persisted, dict):
                        if not recover_corrupt:
                            raise ValueError("主存档顶层不是 JSON 对象")
                    else:
                        require_supported_save(persisted)
                        persisted_character_revision = int(persisted.get("state_revision", 0) or 0)
            except FutureSaveVersion:
                raise
            except json.JSONDecodeError:
                if not recover_corrupt:
                    raise
        if tasks_path.exists():
            try:
                with open(tasks_path, encoding="utf-8") as handle:
                    persisted_tasks = json.load(handle)
                    if not isinstance(persisted_tasks, dict):
                        if not recover_corrupt:
                            raise ValueError("任务存档顶层不是 JSON 对象")
                    else:
                        persisted_tasks_revision = int(persisted_tasks.get("state_revision", 0) or 0)
            except json.JSONDecodeError:
                if not recover_corrupt:
                    raise
        if (
            expected_character_revision is not None
            and persisted_character_revision != expected_character_revision
        ):
            raise StaleTurnError(
                f"角色状态已从 revision {expected_character_revision} 更新为 "
                f"{persisted_character_revision}，本回合未覆盖新存档"
            )
        if (
            expected_tasks_revision is not None
            and persisted_tasks_revision != expected_tasks_revision
        ):
            raise StaleTurnError(
                f"任务状态已从 revision {expected_tasks_revision} 更新为 "
                f"{persisted_tasks_revision}，本回合未覆盖新存档"
            )

        character["state_revision"] = persisted_character_revision + 1
        tasks["state_revision"] = persisted_tasks_revision + 1
        character["last_saved_at"] = datetime.now().isoformat()
        tasks["last_updated"] = datetime.now().isoformat()
        from backend.services.conversation_archive_service import compact_history
        compact_history(character, characters_dir)
        transaction = {
            "transaction_version": 2,
            "character_id": character_id,
            "created_at": datetime.now().isoformat(),
            "character": character,
            "tasks": tasks,
            "world_changes": world_changes or {},
        }
        _atomic_json_write(transaction_path, transaction)
        _finish_pending_transaction(transaction, transaction_path, char_path, tasks_path, world_id)
        if create_snapshot:
            create_character_snapshot(character_id, character, world_id)


def get_turn_receipt(character: Dict, turn_id: str):
    if not turn_id:
        return None
    for item in reversed(character.get("turn_receipts", [])):
        if item.get("turn_id") == turn_id:
            return item.get("response")
    return None


def record_turn_receipt(character: Dict, turn_id: str, response: Dict):
    if not turn_id:
        return
    receipts = [item for item in character.setdefault("turn_receipts", []) if item.get("turn_id") != turn_id]
    receipts.append({"turn_id": turn_id, "created_at": datetime.now().isoformat(), "response": response})
    character["turn_receipts"] = receipts[-30:]


def get_default_tasks() -> Dict:
    """返回默认任务数据结构"""
    return {
        "active_tasks": [],
        "completed_tasks": [],
        "removed_tasks": [],
        "applied_turn_ids": [],
        "state_revision": 0,
        "version": "1.0",
        "last_updated": None
    }

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "migrate":
        migrate_v3_data()
