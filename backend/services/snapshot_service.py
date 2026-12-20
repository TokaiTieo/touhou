"""Character snapshot storage kept independent from world orchestration."""

import hashlib
import json
import uuid
import copy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from backend.services.storage_paths import contained_path, require_identifier, require_supported_save
from backend.services.conversation_archive_service import history_count


def snapshot_signature(data: Dict, tasks: Dict = None) -> str:
    ignored = {"last_saved_at", "last_played", "command_receipts", "_migrated"}
    marker = {"character": {key: value for key, value in data.items() if key not in ignored},
              "tasks": {key: value for key, value in (tasks or {}).items() if key != "last_updated"}}
    raw = json.dumps(marker, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


_STAMP = "%Y%m%d_%H%M%S_%f"


def _recorded_time(path: Path) -> datetime:
    # Windows can report the same mtime for a whole burst of atomic writes.
    # Automatic node names already encode the time. Avoid reading 40 saves
    # on every turn. Manually named nodes carry their date in metadata.
    if not path.name.startswith("manual-"):
        try:
            return datetime.strptime(path.stem, _STAMP)
        except ValueError:
            pass
    try:
        with path.open(encoding="utf-8-sig") as handle:
            timestamp = json.load(handle)["metadata"]["created_at"]
        return datetime.fromisoformat(timestamp).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError, OSError):
        return datetime.fromtimestamp(path.stat().st_mtime)


def create_snapshot(
    character_id: str,
    data: Dict,
    snapshots_dir: Path,
    tasks: Dict,
    atomic_write: Callable[[Path, Any], None],
    *,
    save_version: int,
    max_snapshots: int = 40,
    label: Optional[str] = None,
    force: bool = False,
    manual: bool = False,
) -> Optional[Dict]:
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    require_supported_save(data)
    signature = snapshot_signature(data, tasks)
    # Each player marker should survive a long session of automatic turns.
    # Keep both windows bounded. Legacy timestamp-only filenames stay valid.
    snapshot_id = None
    if manual:
        key = json.dumps([character_id, signature, label], ensure_ascii=False)
        snapshot_id = "manual-" + uuid.uuid5(uuid.NAMESPACE_URL, key).hex
        if (snapshots_dir / f"{snapshot_id}.json").exists():
            previous = load_snapshot(snapshots_dir, snapshot_id)
            saved = previous.get("metadata")
            if (not isinstance(saved, dict) or saved.get("snapshot_id") != snapshot_id
                    or saved.get("character_id") != character_id or saved.get("signature") != signature
                    or snapshot_signature(previous["character"], previous.get("tasks")) != signature):
                raise ValueError("手动节点记录不完整，请检查存档。")
            return saved
    stamps = {p: _recorded_time(p) for p in snapshots_dir.glob("*.json")
              if p.name.startswith("manual-") == manual}
    existing = sorted(stamps, key=lambda path: (stamps[path], path.name), reverse=True)
    if existing and not force:
        try:
            with open(existing[0], encoding="utf-8-sig") as handle:
                latest = json.load(handle)
            metadata = latest.get("metadata") if isinstance(latest, dict) else None
            if isinstance(metadata, dict) and metadata.get("signature") == signature:
                return None
        except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError):
            pass

    now = datetime.now()
    taken = set(stamps.values())
    while now in taken:
        now += timedelta(microseconds=1)
    snapshot_id = snapshot_id or now.strftime(_STAMP)
    history = data.get("conversation_history", []) or []
    if not isinstance(history, list):
        history = []
    status = data.get("status", {}) or {}
    if not isinstance(status, dict):
        status = {}
    payload = {
        "metadata": {
            "snapshot_id": snapshot_id,
            "character_id": character_id,
            "created_at": now.isoformat(),
            "label": label or f"对话节点 {history_count(data)}",
            **({"manual": True} if manual else {}),
            "history_count": history_count(data),
            "scene": status.get("current_scene", "未知"),
            "signature": signature,
            "save_version": data.get("save_version", save_version),
        },
        # Restores always start a new epoch and reset command receipts.
        # The live save and transaction journal must retain the original list.
        "character": {**data, "command_receipts": []} if data.get("command_receipts") else data,
        "tasks": tasks,
    }
    atomic_write(snapshots_dir / f"{snapshot_id}.json", payload)
    for old_path in existing[max(0, max_snapshots - 1):]:
        try:
            old_path.unlink()
        except OSError:
            pass
    return payload["metadata"]


def list_snapshots(snapshots_dir: Path) -> List[Dict]:
    snapshots = []
    for path in snapshots_dir.glob("*.json"):
        try:
            with open(path, encoding="utf-8") as handle:
                payload = json.load(handle)
            metadata = payload.get("metadata", {}) if isinstance(payload, dict) else {}
            if isinstance(metadata, dict) and metadata:
                snapshots.append({**metadata, "snapshot_id": path.stem})
        except (OSError, ValueError):
            continue
    return sorted(snapshots, key=lambda item: str(item.get("created_at", "")), reverse=True)


def load_snapshot(snapshots_dir: Path, snapshot_id: str) -> Dict:
    snapshot_path = contained_path(snapshots_dir, f"{require_identifier(snapshot_id)}.json")
    if not snapshot_path.exists():
        raise FileNotFoundError("存档快照不存在")
    with open(snapshot_path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict) or not isinstance(payload.get("character"), dict):
        raise ValueError("存档快照缺少角色数据")
    if not isinstance(payload.get("tasks", {}), dict):
        raise ValueError("存档快照任务数据无效")
    return payload


def inspect_snapshots(snapshots_dir: Path, archive_root: Path) -> List[Dict]:
    from backend.services.save_health_service import inspect_character_payload
    reports = []
    for path in snapshots_dir.glob("*.json"):
        metadata = {"snapshot_id": path.stem, "created_at": ""}
        try:
            payload = load_snapshot(snapshots_dir, path.stem)
            if isinstance(payload.get("metadata"), dict):
                metadata.update(payload["metadata"])
                metadata["snapshot_id"] = path.stem
            report = inspect_character_payload(payload["character"], archive_root)
            errors = report["errors"]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            errors = [str(exc)]
        reports.append({**metadata, "recoverable": not errors, "errors": errors})
    return sorted(reports, key=lambda item: str(item.get("created_at", "")), reverse=True)


def prepare_restore_payload(
    character_id: str,
    payload: Dict,
    ensure_fields: Callable[[Dict], Dict],
    default_tasks: Callable[[], Dict],
    *,
    branch: bool = False,
    branch_name: Optional[str] = None,
    branch_id: Optional[str] = None,
    snapshot_id: str = "",
    memory_corrections: Optional[Dict] = None,
) -> Dict:
    character = ensure_fields(copy.deepcopy(payload.get("character", {})))
    from backend.services.npc_memory_service import apply_memory_corrections
    apply_memory_corrections(character, memory_corrections)
    tasks = copy.deepcopy(payload.get("tasks") or default_tasks())
    target_id = character_id
    character["character_id"] = character_id
    if branch:
        target_id = branch_id or str(uuid.uuid4())
        character["character_id"] = target_id
        profile = character.setdefault("profile", {})
        cleaned_branch_name = str(branch_name or "").strip()
        fallback_base = str(profile.get("name") or "").strip() or "角色"
        profile["name"] = cleaned_branch_name or f"{fallback_base} · 分支"
        character["created_at"] = datetime.now().isoformat()
        character["branch_origin"] = {
            "character_id": character_id,
            "snapshot_id": snapshot_id,
            **({"requested_name": cleaned_branch_name} if branch_id else {}),
        }
    character.pop("_migrated", None)
    character["command_receipts"] = []
    character["resolved_turn_ids"] = []
    character["turn_receipts"] = []
    old_epoch = character.get("timeline_epoch")
    character["timeline_epoch"] = uuid.uuid4().hex
    if old_epoch:
        # Rebind only evidence actually retained in this snapshot, never future state.
        def rebind(value):
            if isinstance(value, dict):
                if value.get("timeline_epoch") == old_epoch:
                    value.setdefault("source_timeline_epoch", old_epoch)
                    value["timeline_epoch"] = character["timeline_epoch"]
                for key, child in value.items():
                    if key not in ("originals", "legacy_identity_records", "npc_identity_archive"):
                        rebind(child)
            elif isinstance(value, list):
                for child in value:
                    rebind(child)
        for field in ("npc_memories", "npc_memory_archive", "npc_memory_layers", "conversation_history", "life_state", "agent_state"):
            rebind(character.get(field))
    if character.get("agent_state"):
        character["agent_state"]["permission_version"] = int(character["agent_state"].get("permission_version", 1)) + 1
        character["agent_state"]["last_turn"] = {}
    tasks["last_updated"] = datetime.now().isoformat()
    return {"target_id": target_id, "character": character, "tasks": tasks}
