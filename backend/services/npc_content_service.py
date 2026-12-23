"""Patch known erroneous built-in fields without replacing player-authored data."""

import copy
import hashlib
import json
from pathlib import Path
import threading


_UPGRADE_LOCK = threading.RLock()
BUNDLED_NPC_BACKFILL_FIELDS = (
    "species",
    "ability",
    "faction",
    "spellcard_style",
    "speech_style",
    "story_hook",
    "initial_attitude",
    "sample_lines",
)
BUNDLED_NPC_BACKFILL_VERSION = 5


def _patch_fields(record, fields):
    for key, patch in fields.items():
        if key not in record or record[key] in patch["previous"]:
            record[key] = copy.deepcopy(patch["value"])
            continue
        # Romance text is a separate suffix, including in customized installs.
        marker = {"background": "至今保持", "personality": "面对拥有独特魅力的玩家"}.get(key)
        if not marker or not isinstance(record[key], str):
            continue
        new_prefix, found, _ = str(patch["value"]).partition(marker)
        if not found:
            continue
        for old in patch["previous"]:
            if not isinstance(old, str):
                continue
            prefix, found, _ = old.partition(marker)
            if found and record[key].startswith(prefix + marker):
                record[key] = new_prefix + record[key][len(prefix):]
                break


def upgrade_npc_document(document, corrections):
    """Return a detached upgraded document, archiving every changed original."""
    from backend.services.npc_identity_service import _merge

    result = copy.deepcopy(document)
    originals = []
    by_id = {item["id"]: item for item in corrections["profiles"]}
    id_aliases = corrections["id_aliases"]
    aliases = corrections["aliases"]
    records, positions = [], {}
    for record in result.get("npcs", []):
        if not isinstance(record, dict):
            records.append(record)
            continue
        before = copy.deepcopy(record)
        identity = record.get("id")
        target = id_aliases.get(identity, identity)
        patch = by_id.get(target)
        # An unknown/custom identity is not inferred from transliteration or ID.
        if not patch or aliases.get(record.get("name"), record.get("name")) != patch["name"]:
            records.append(record)
            continue
        record.update(id=target, name=patch["name"])
        if isinstance(record.get("profile"), dict):
            _patch_fields(record["profile"], patch["fields"])
        _patch_fields(record, corrections.get("record_fields", {}).get(target, {}))
        if target in positions:
            index = positions[target]
            primary, secondary = (record, records[index]) if identity == target else (records[index], record)
            records[index] = _merge(primary, secondary)
            originals.append(before)
        else:
            positions[target] = len(records)
            records.append(record)
            if record != before:
                originals.append(before)
    result["npcs"] = records
    for key in ("aliases", "id_aliases"):
        mapping = result.setdefault(key, {})
        for alias, target in corrections[key].items():
            if alias in mapping and mapping[alias] != target:
                result.setdefault("npc_content_archive", {}).setdefault(corrections["revision"], {}).setdefault(key, {})[alias] = mapping[alias]
            mapping[alias] = target
    if originals:
        archive = result.setdefault("npc_content_archive", {}).setdefault(corrections["revision"], {}).setdefault("npcs", [])
        archive.extend(item for item in originals if item not in archive)
    result["content_revision"] = corrections["revision"]
    return result


def upgrade_installed_npcs(bundled_world: Path, installed_world: Path, atomic_write):
    with _UPGRADE_LOCK:
        return _upgrade_installed_npcs(bundled_world, installed_world, atomic_write)


def backfill_bundled_npc_fields(bundled_world: Path, installed_world: Path, atomic_write) -> bool:
    """Non-destructively backfill missing/empty Phase 2 NPC metadata fields from bundled npc_index.json."""
    with _UPGRADE_LOCK:
        return _backfill_bundled_npc_fields(bundled_world, installed_world, atomic_write)


def _apply_bundled_npc_backfill(installed: dict, bundled: dict) -> bool:
    bundled_by_id = {}
    bundled_by_name = {}
    for item in bundled.get("npcs", []):
        if not isinstance(item, dict):
            continue
        if item.get("id"):
            bundled_by_id[str(item["id"])] = item
        if item.get("name"):
            bundled_by_name[str(item["name"])] = item

    changed = False
    for record in installed.get("npcs", []):
        if not isinstance(record, dict):
            continue
        source = bundled_by_id.get(str(record.get("id") or "")) or bundled_by_name.get(str(record.get("name") or ""))
        if not isinstance(source, dict):
            continue
        src_profile = source.get("profile") if isinstance(source.get("profile"), dict) else {}
        dst_profile = record.get("profile")
        if not isinstance(dst_profile, dict):
            dst_profile = {}
            record["profile"] = dst_profile
        for field in BUNDLED_NPC_BACKFILL_FIELDS:
            src_val = src_profile.get(field)
            if not src_val:
                continue
            dst_val = dst_profile.get(field)
            if dst_val is None or (isinstance(dst_val, str) and not dst_val.strip()) or (isinstance(dst_val, list) and not dst_val):
                dst_profile[field] = copy.deepcopy(src_val)
                changed = True
        if source.get("avatar_url") and not str(record.get("avatar_url") or "").strip():
            record["avatar_url"] = source["avatar_url"]
            changed = True
    return changed


def _backfill_bundled_npc_fields(bundled_world: Path, installed_world: Path, atomic_write) -> bool:
    bundled_path = Path(bundled_world) / "npcs" / "npc_index.json"
    installed_path = Path(installed_world) / "npcs" / "npc_index.json"
    if (
        not bundled_path.is_file()
        or not installed_path.is_file()
        or bundled_path.resolve() == installed_path.resolve()
    ):
        return False
    try:
        bundled = json.loads(bundled_path.read_text(encoding="utf-8-sig"))
        original_bytes = installed_path.read_bytes()
        installed = json.loads(original_bytes.decode("utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False

    updated = copy.deepcopy(installed)
    changed = _apply_bundled_npc_backfill(updated, bundled)
    if not changed:
        return False

    updated["bundled_npc_backfill_version"] = BUNDLED_NPC_BACKFILL_VERSION
    current_rev = str(updated.get("content_revision") or "base")
    revision_tag = f"{current_rev}_p2_backfill_v{BUNDLED_NPC_BACKFILL_VERSION}"
    _persist_upgrade(installed_path, original_bytes, updated, revision_tag, atomic_write)
    return True


def _upgrade_installed_npcs(bundled_world, installed_world, atomic_write):
    path = installed_world / "npcs" / "npc_index.json"
    bundled_path = bundled_world / "npcs" / "npc_index.json"
    patch_path = bundled_world / "npcs" / "canon_corrections.json"
    if not path.is_file() or not patch_path.is_file() or bundled_world.resolve() == installed_world.resolve():
        return False
    corrections = json.loads(patch_path.read_text(encoding="utf-8-sig"))
    location_changed = _upgrade_related_locations(installed_world, corrections, atomic_write)
    original_bytes = path.read_bytes()
    original = json.loads(original_bytes.decode("utf-8-sig"))
    bundled = (
        json.loads(bundled_path.read_text(encoding="utf-8-sig"))
        if bundled_path.is_file()
        else None
    )

    needs_canon_upgrade = original.get("content_revision") != corrections["revision"]
    updated = upgrade_npc_document(original, corrections) if needs_canon_upgrade else copy.deepcopy(original)
    backfilled = _apply_bundled_npc_backfill(updated, bundled) if isinstance(bundled, dict) else False

    if not needs_canon_upgrade and not backfilled:
        return location_changed

    if backfilled:
        updated["bundled_npc_backfill_version"] = BUNDLED_NPC_BACKFILL_VERSION
    revision_tag = (
        corrections["revision"]
        if needs_canon_upgrade
        else f"{updated.get('content_revision') or 'base'}_p2_backfill_v{BUNDLED_NPC_BACKFILL_VERSION}"
    )
    _persist_upgrade(path, original_bytes, updated, revision_tag, atomic_write)
    return True


def _upgrade_related_locations(installed_world, corrections, atomic_write):
    path = installed_world / "locations" / "location_base.json"
    if not path.is_file() or not corrections.get("location_fields"):
        return False
    original_bytes = path.read_bytes()
    original = json.loads(original_bytes.decode("utf-8-sig"))
    updated = copy.deepcopy(original)
    for record in updated.get("locations", []):
        patch = corrections["location_fields"].get(record.get("id"))
        if patch and record.get("name") == patch["name"]:
            _patch_fields(record, patch["fields"])
    if updated == original:
        return False
    _persist_upgrade(path, original_bytes, updated, corrections["revision"], atomic_write)
    return True


def _persist_upgrade(path, original_bytes, updated, revision, atomic_write):
    fingerprint = hashlib.sha256(original_bytes).hexdigest()[:16]
    backup = path.parent / "_migrations" / f"{revision}_{path.stem}_{fingerprint}.backup.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        # Preserve the exact original bytes, not only a parsed approximation.
        try:
            with backup.open("xb") as handle:
                handle.write(original_bytes)
        except FileExistsError:
            pass
    atomic_write(path, updated)
