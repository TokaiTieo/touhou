"""Stable built-in NPC identities and lossless legacy-save reconciliation."""

import copy
import hashlib
import json
import re
from pathlib import Path
from functools import lru_cache
from urllib.parse import quote


_CONVERTED_NPC_ID_RE = re.compile(r"^npc_[0-9a-f]{8}$", re.IGNORECASE)


def _is_custom_npc_record(record, key: str = "") -> bool:
    if not isinstance(record, dict):
        return False
    if record.get("custom_scope"):
        return True
    profile = record.get("profile")
    if isinstance(profile, dict) and profile.get("imported_from"):
        return True
    npc_id = str(key or record.get("id") or "").strip()
    return npc_id.startswith("npc_custom_") or bool(_CONVERTED_NPC_ID_RE.match(npc_id))


def _resolve_avatar_url(record, key: str) -> str:
    if isinstance(record, dict) and isinstance(record.get("avatar_url"), str):
        return record["avatar_url"].strip()
    if _is_custom_npc_record(record, key):
        return ""
    return "/avatars/" + quote(key, safe="") + ".png"


NAME_ALIASES = {"帕秋莉·诺蕾姬": "帕秋莉", "千亦": "天弓千亦", "日狭美": "豫母都日狭美"}
ID_ALIASES = {"npc_patchouli_n": "npc_patchouli", "hakurei_reimu": "npc_reimu",
              "npc_chiyoda": "npc_takane", "npc_hisami_c": "npc_hisami"}
KEY_ALIASES = {**NAME_ALIASES, "npc_patchouli_n": "帕秋莉", "npc_patchouli": "帕秋莉"}


def _parse_registry_document(document: dict):
    raw_npcs = document.get("npcs", [])
    records = {
        item["id"]: item
        for item in (raw_npcs if isinstance(raw_npcs, list) else [])
        if isinstance(item, dict) and item.get("id")
    }
    names = {item["name"]: identity for identity, item in records.items() if item.get("name")}
    raw_aliases = document.get("aliases", {})
    aliases = {**NAME_ALIASES, **(raw_aliases if isinstance(raw_aliases, dict) else {})}
    raw_id_aliases = document.get("id_aliases", {})
    ids = {**ID_ALIASES, **(raw_id_aliases if isinstance(raw_id_aliases, dict) else {})}
    keys = {**aliases, **{identity: item["name"] for identity, item in records.items() if item.get("name")}}
    keys.update({alias: records[target]["name"] for alias, target in ids.items() if target in records})
    return records, names, keys, ids


@lru_cache(maxsize=8)
def _registry(path, modified):
    document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict):
        raise ValueError("npc_index.json 顶层必须为 JSON 对象")
    return _parse_registry_document(document)


def _registry_data():
    from backend.config import WORLDS_DIR, BASE_DIR, DEFAULT_WORLD_ID
    candidates = [
        WORLDS_DIR / DEFAULT_WORLD_ID / "npcs" / "npc_index.json",
        BASE_DIR / "worlds" / DEFAULT_WORLD_ID / "npcs" / "npc_index.json",
    ]
    seen = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        try:
            return _registry(str(resolved), resolved.stat().st_mtime_ns)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("npc_identity.registry_load", exc)
    return _parse_registry_document({})


def npc_registry():
    """Return a caller-owned snapshot. Cached source records never escape."""
    return copy.deepcopy(_registry_data())


def npc_aliases():
    return dict(_registry_data()[2])


def canonical_npc_name(name):
    return _registry_data()[2].get(name, name) if isinstance(name, str) else name


def canonical_npc_id(identity):
    return _registry_data()[3].get(identity, identity) if isinstance(identity, str) else identity


def normalize_npc_references(value, *, registry=None):
    """Normalize explicit metadata, never rewrite narrative or evidence originals."""
    _, _, names, ids = _registry_data() if registry is None else registry

    def visit(value):
        if isinstance(value, list):
            return [visit(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in ("originals", "legacy_identity_records", "npc_identity_archive"):
                result[key] = copy.deepcopy(item)
            elif key in ("npc_name", "owner_npc_name", "source_npc", "opponent") and isinstance(item, str):
                result[key] = names.get(item, item)
            elif key in ("npc_id", "owner_npc_id") and isinstance(item, str):
                result[key] = ids.get(item, item)
            elif key in ("related_npcs", "audience", "npcs", "participants") and isinstance(item, list):
                values = []
                for identity in item:
                    # Visibility audiences use IDs; do not turn these into names.
                    normalized = ids.get(identity, names.get(identity, identity)) if isinstance(identity, str) else visit(identity)
                    if normalized not in values:
                        values.append(normalized)
                result[key] = values
            else:
                result[key] = visit(item)
        return result

    return visit(value)


def _record_key(identity, registry):
    records, names, aliases, ids = registry
    key = ids.get(identity, identity)
    return key if key in records else names.get(aliases.get(identity, identity))


def memory_owner_fields(names):
    """Resolve a migration batch against one catalog, without exporting cached records."""
    registry = _registry_data()
    return {
        name: {"owner_npc_id": _record_key(name, registry), "owner_npc_name": registry[2].get(name, name)}
        for name in set(names)
    }


def resolve_npc(identity):
    registry = _registry_data()
    key = _record_key(identity, registry)
    if key is None:
        return None
    result = copy.deepcopy(registry[0][key])
    result["avatar_url"] = _resolve_avatar_url(result, key)
    return result


def _merge(primary, secondary, *, text=False):
    if isinstance(primary, dict) and isinstance(secondary, dict):
        result = copy.deepcopy(primary)
        for key, value in secondary.items():
            result[key] = _merge(result[key], value, text=text) if key in result else copy.deepcopy(value)
        return result
    if isinstance(primary, list) and isinstance(secondary, list):
        result = copy.deepcopy(primary)
        for value in secondary:
            if value not in result:
                result.append(copy.deepcopy(value))
        return result
    if text and isinstance(primary, str) and isinstance(secondary, str) and secondary not in primary:
        return primary + "\n" + secondary
    return copy.deepcopy(secondary if primary is None or primary == "" else primary)


def normalize_npcs(npcs, *, registry=None):
    """Only coalesce known built-in IDs, never unrelated player-created NPCs."""
    if not isinstance(npcs, list):
        return []
    registry = registry or _registry_data()
    result, positions = [], {}
    for npc in npcs:
        if not isinstance(npc, dict):
            continue
        item = copy.deepcopy(npc)
        identity = registry[3].get(item.get("id"), item.get("id"))
        registered_key = _record_key(identity, registry)
        registered = registry[0].get(registered_key)
        if not registered:
            if _is_custom_npc_record(item) and not isinstance(item.get("avatar_url"), str):
                item["avatar_url"] = ""
            result.append(item)
            continue
        item.update(id=identity, name=registered["name"], avatar_url=_resolve_avatar_url(registered, registered_key))
        if npc.get("id") != identity:
            item.setdefault("legacy_identity_records", []).append(copy.deepcopy(npc))
        if identity not in positions:
            positions[identity] = len(result)
            result.append(item)
        else:
            index = positions[identity]
            primary, secondary = (item, result[index]) if npc.get("id") == identity else (result[index], item)
            result[index] = _merge(primary, secondary)
    return result


def load_npc_document(path):
    document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict):
        return {"npcs": []}
    document["npcs"] = normalize_npcs(document.get("npcs", []))
    return document


def migrate_npc_identities(character):
    """Archive conflicting originals; union memories, prefer latest dated state."""
    changed = False
    affected = set()
    # Reconcile every section against the same registry. A live edit during
    # a load must not produce two identities for a single character.
    registry = _registry_data()

    def canonical(name):
        return registry[2].get(name, name) if isinstance(name, str) else name

    def reconcile(mapping, path, *, text=False, identity_keys=False):
        nonlocal changed
        if not isinstance(mapping, dict):
            return
        aliases = registry[3] if identity_keys else registry[2]
        for alias, name in aliases.items():
            if alias == name:
                continue
            if alias not in mapping:
                continue
            affected.add(canonical(name))
            snapshots = character.setdefault("npc_identity_archive", {})
            snapshots.setdefault(path, copy.deepcopy(mapping))
            old = mapping.pop(alias)
            if name not in mapping:
                mapping[name] = old
            else:
                primary, secondary = mapping[name], old
                if isinstance(primary, dict) and isinstance(secondary, dict) and str(secondary.get("updated_at") or "") > str(primary.get("updated_at") or ""):
                    # Missing timestamps do not override the canonical record.
                    primary, secondary = secondary, primary
                mapping[name] = _merge(primary, secondary, text=text)
                if path == "relationship_dimensions" and mapping[name].get("status") == "unconfirmed":
                    # A confirmed old relationship must not become unconfirmed.
                    for state in (primary, secondary):
                        if state.get("status") in ("lover", "partner", "legacy_confirmed"):
                            mapping[name]["status"] = state["status"]
                            break
            changed = True

    for field in (
        "relationships", "relationships_map", "relationship_progress", "relationship_boundaries",
        "npc_memories", "npc_memory_archive", "npc_memory_layers", "npc_memory_summaries",
        "npc_memory_legacy_summaries", "npc_memory_corrections", "npc_runtime", "opponent_adaptation",
        "relationship_dimensions",
    ):
        reconcile(character.get(field), field, text=field in ("npc_memory_summaries", "npc_memory_legacy_summaries"))
    agency = character.get("npc_agency", {})
    if isinstance(agency, dict):
        for field in ("npcs", "rumor_receipts"):
            reconcile(agency.get(field), "npc_agency." + field)
        graph = agency.get("social_graph", {})
        if isinstance(graph, dict):
            for key, edge in list(graph.items()):
                if not isinstance(edge, dict) or not isinstance(edge.get("npcs"), list):
                    continue
                names = list(dict.fromkeys(canonical(name) for name in edge["npcs"]))
                if names != edge["npcs"]:
                    character.setdefault("npc_identity_archive", {}).setdefault("npc_agency.social_graph", copy.deepcopy(graph))
                    updated = copy.deepcopy(edge)
                    updated["npcs"] = names
                    del graph[key]
                    new_key = "|".join(sorted(names))
                    if len(names) > 1:
                        graph[new_key] = _merge(graph[new_key], updated) if new_key in graph else updated
                    changed = True
    life = character.get("life_state", {})
    if isinstance(life, dict):
        reconcile(life.get("diaries"), "life_state.diaries", identity_keys=True)
        for field in ("known_preferences", "npc_resources"):
            reconcile(life.get(field), "life_state." + field)
    for field in ("open_events", "deferred_consequences", "npc_simulation", "world_state", "incident_state", "incident_history",
                  "npc_memories", "npc_memory_archive", "npc_memory_layers", "npc_runtime", "npc_agency",
                  "relationship_dimensions", "relationship_proposals", "gift_history", "spellcard_history", "life_state"):
        original = character.get(field)
        normalized = normalize_npc_references(original, registry=registry)
        if normalized != original:
            character.setdefault("npc_identity_archive", {}).setdefault(field, copy.deepcopy(original))
            character[field] = normalized
            changed = True
    if changed:
        for field in ("npc_memories", "npc_memory_archive"):
            mapping = character.get(field)
            for bucket in mapping.values() if isinstance(mapping, dict) else []:
                seen = {"id": set(), "archive_id": set()}
                for item in bucket if isinstance(bucket, list) else []:
                    if not isinstance(item, dict):
                        continue
                    for key, identities in seen.items():
                        identity = item.get(key)
                        if not isinstance(identity, str) or not identity:
                            continue
                        if identity in identities:
                            digest = hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
                            item[key] = identity + "_merged_" + digest
                        identities.add(item[key])
        progress_map = character.get("relationship_progress")
        for name, progress in progress_map.items() if isinstance(progress_map, dict) else []:
            if name in affected and isinstance(progress, dict) and progress.get("attitude"):
                character.setdefault("relationships_map", {})[name] = progress["attitude"]
        for field in ("semantic_memory_index", "memory_index_meta"):
            mapping = character.get(field, {})
            if isinstance(mapping, dict):
                for key in list(mapping):
                    if canonical(key) in affected:
                        mapping.pop(key, None)
    return changed
