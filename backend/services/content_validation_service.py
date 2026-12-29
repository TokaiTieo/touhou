"""Dependency-free JSON Schema subset and cross-reference validation."""

import ast
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.utils.runtime_diagnostics import record_suppressed_error


SCHEMA_FILES = {
    "locations/location_base.json": "locations.schema.json",
    "npcs/npc_index.json": "npcs.schema.json",
    "npc_schedules.json": "schedules.schema.json",
    "events.json": "events.schema.json",
    "incidents.json": "incidents.schema.json",
    "world_info.json": "world-info.schema.json",
}

OPTIONAL_SCHEMA_FILES = {"life_content.json": "life.schema.json"}


def _load(path: Path) -> Dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _resolve_ref(root_schema: Dict, reference: str) -> Dict:
    if not reference.startswith("#/"):
        raise ValueError(f"unsupported schema reference: {reference}")
    current: Any = root_schema
    for part in reference[2:].split("/"):
        current = current[part.replace("~1", "/").replace("~0", "~")]
    return current


def _matches_type(value: Any, expected: str) -> bool:
    types = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "boolean": lambda item: isinstance(item, bool),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, int | float) and not isinstance(item, bool),
        "null": lambda item: item is None,
    }
    return expected in types and types[expected](value)


def _validate_schema(
    value: Any,
    schema: Dict,
    root_schema: Dict,
    path: str,
    errors: List[str],
) -> None:
    if "$ref" in schema:
        _validate_schema(value, _resolve_ref(root_schema, schema["$ref"]), root_schema, path, errors)
        return
    expected = schema.get("type")
    if expected and not _matches_type(value, expected):
        errors.append(f"{path}: expected {expected}, got {type(value).__name__}")
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is not in the allowed enum")
    if isinstance(value, int | float) and not isinstance(value, bool) and (value < schema.get("minimum", float("-inf")) or value > schema.get("maximum", float("inf"))):
        errors.append(f"{path}: number is outside the allowed range")
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        errors.append(f"{path}: string is shorter than minLength")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: array is shorter than minItems")
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                _validate_schema(item, item_schema, root_schema, f"{path}[{index}]", errors)
    if isinstance(value, dict):
        for required in schema.get("required", []):
            if required not in value:
                errors.append(f"{path}: missing required field '{required}'")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                _validate_schema(item, properties[key], root_schema, f"{path}.{key}", errors)
            elif isinstance(schema.get("additionalProperties"), dict):
                _validate_schema(
                    item,
                    schema["additionalProperties"],
                    root_schema,
                    f"{path}.{key}",
                    errors,
                )


def _duplicates(values: List[str]) -> List[str]:
    seen = set()
    duplicates = []
    for value in values:
        if value in seen and value not in duplicates:
            duplicates.append(value)
        seen.add(value)
    return duplicates


def _check_aliases(
    aliases: Dict[str, str],
    canonical: set,
    label: str,
    errors: List[str],
) -> None:
    for alias, target in aliases.items():
        if alias in canonical:
            errors.append(f"{label} alias collides with canonical name: {alias}")
        if target not in canonical:
            errors.append(f"{label} alias target does not exist: {alias} -> {target}")


EDITABLE_CONTENT_FILES = {
    "world.json": "世界资料",
    "world_info.json": "动态世界书",
    "events.json": "事件池",
    "incidents.json": "异变库",
    "npc_schedules.json": "NPC 日程",
    "life_content.json": "日常活动与人物偏好",
    "locations/location_base.json": "地点库",
    "npcs/npc_index.json": "NPC 名册",
}


def _normalize_editable_key(relative: str) -> str:
    normalized = str(relative or "").replace("\\", "/").strip("/")
    if normalized not in EDITABLE_CONTENT_FILES:
        raise ValueError("该内容文件不在制作人编辑白名单中")
    return normalized


def _resolve_editable(world_root: Path, relative: str) -> tuple[str, Path]:
    normalized = _normalize_editable_key(relative)
    root = Path(world_root).resolve()
    target = (root / normalized).resolve()
    if root != target and root not in target.parents:
        raise ValueError("内容路径超出当前世界")
    return normalized, target


def _editable_path(world_root: Path, relative: str) -> Path:
    _, target = _resolve_editable(world_root, relative)
    return target


def list_editable_content(world_root: Path) -> List[Dict]:
    root = Path(world_root)
    return [
        {"path": relative, "label": label, "exists": (root / relative).exists()}
        for relative, label in EDITABLE_CONTENT_FILES.items()
    ]


def read_editable_content(world_root: Path, relative: str) -> Dict:
    normalized, path = _resolve_editable(world_root, relative)
    document = _load(path)
    return {
        "path": normalized,
        "label": EDITABLE_CONTENT_FILES[normalized],
        "content": document,
        "formatted": json.dumps(document, ensure_ascii=False, indent=2),
        "editor": _editor_descriptor(Path(world_root), document),
    }


def _editor_descriptor(world_root: Path, document: Dict) -> Dict:
    collections = []
    for key, value in document.items():
        if isinstance(value, list):
            collections.append({
                "key": key,
                "type": "array",
                "item_type": "object" if value and all(isinstance(item, dict) for item in value) else "scalar",
                "count": len(value),
            })
        elif isinstance(value, dict):
            collections.append({"key": key, "type": "object", "count": len(value)})
    references = {"locations": [], "npcs": []}
    try:
        locations = _load(world_root / "locations" / "location_base.json")
        references["locations"] = [
            item.get("name") for item in locations.get("locations", []) if item.get("name")
        ]
        npcs = _load(world_root / "npcs" / "npc_index.json")
        references["npcs"] = [item.get("name") for item in npcs.get("npcs", []) if item.get("name")]
    except (OSError, json.JSONDecodeError, AttributeError) as exc:
        record_suppressed_error("content_validation.editor_descriptor", exc)
    return {"collections": collections, "references": references}


def validate_editable_content(
    world_root: Path, relative: str, document: Dict, schemas_root: Path = None
) -> Dict:
    excluded_runtime_dirs = ("sessions", "wiki", "_content_backups", ".git")
    normalized = str(relative or "").replace("\\", "/").strip("/")
    if any(part in excluded_runtime_dirs for part in Path(normalized).parts):
        raise ValueError("该内容路径属于运行期目录，禁止预览或编辑")
    _editable_path(world_root, normalized)
    if not isinstance(document, dict):
        return {"valid": False, "errors": ["JSON 顶层必须是对象"], "counts": {}}
    if normalized not in {**SCHEMA_FILES, **OPTIONAL_SCHEMA_FILES}:
        return {"valid": True, "errors": [], "counts": {}, "mode": "object"}
    result = validate_world_content(
        world_root,
        schemas_root,
        overrides={normalized: document},
        check_code_tables=False,
    )
    result["mode"] = "schema_and_references"
    return result


def save_editable_content(
    world_root: Path,
    backup_root: Path,
    relative: str,
    document: Dict,
    schemas_root: Path = None,
) -> Dict:
    import os
    import shutil
    import tempfile
    from datetime import datetime

    normalized = str(relative or "").replace("\\", "/").strip("/")
    path = _editable_path(world_root, normalized)
    validation = validate_editable_content(world_root, normalized, document, schemas_root)
    if not validation.get("valid"):
        return {"saved": False, "validation": validation, "backup": None}
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_name = normalized.replace("/", "__")
    backup_path = Path(backup_root) / f"{timestamp}__{safe_name}"
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, backup_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".producer.tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    # Record explicit producer override outside worlds/ so ensure_worlds_available() never resurrects deleted entries.
    try:
        overrides_path = Path(backup_root) / "producer_overrides.json"
        overrides = {}
        if overrides_path.is_file():
            try:
                loaded = json.loads(overrides_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    overrides = loaded
            except (OSError, json.JSONDecodeError):
                overrides = {}
        bundled_ver = 1
        try:
            from backend.config import BASE_DIR
            bundled_file = BASE_DIR / "worlds" / Path(world_root).name / normalized
            if bundled_file.is_file():
                bdata = json.loads(bundled_file.read_text(encoding="utf-8-sig"))
                if isinstance(bdata, dict):
                    bundled_ver = int(float(bdata.get("content_version", bdata.get("version", 1)) or 1))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            bundled_ver = 1
        overrides[normalized] = {"bundled_version": bundled_ver, "saved_at": timestamp}
        overrides_path.parent.mkdir(parents=True, exist_ok=True)
        overrides_path.write_text(json.dumps(overrides, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        record_suppressed_error("content_validation.record_producer_override", exc)
    try:
        from backend.services.npc_identity_service import clear_npc_registry_cache
        clear_npc_registry_cache()
    except Exception as exc:
        record_suppressed_error("content_validation.clear_npc_cache", exc)
    return {
        "saved": True,
        "validation": validation,
        "backup": str(backup_path) if backup_path.exists() else None,
        "path": normalized,
    }


def list_content_backups(backup_root: Path, relative: str) -> List[Dict]:
    normalized = _normalize_editable_key(relative)
    safe_name = normalized.replace("/", "__")
    suffix = f"__{safe_name}"
    root = Path(backup_root)
    if not root.exists():
        return []
    items = []
    for path in root.iterdir():
        if not path.is_file() or not path.name.endswith(suffix):
            continue
        items.append({
            "backup_id": path.name,
            "path": normalized,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(),
            "size_bytes": path.stat().st_size,
        })
    return sorted(items, key=lambda item: item["created_at"], reverse=True)[:30]


def restore_content_backup(
    world_root: Path,
    backup_root: Path,
    relative: str,
    backup_id: str,
    schemas_root: Path = None,
) -> Dict:
    normalized, _ = _resolve_editable(world_root, relative)
    safe_name = normalized.replace("/", "__")
    candidate = (Path(backup_root) / Path(str(backup_id or "")).name).resolve()
    root = Path(backup_root).resolve()
    if root not in candidate.parents or not candidate.name.endswith(f"__{safe_name}"):
        raise ValueError("备份文件与当前内容不匹配")
    document = _load(candidate)
    validation = validate_editable_content(world_root, normalized, document, schemas_root)
    if not validation.get("valid"):
        return {"restored": False, "validation": validation}
    restore_backup = save_editable_content(
        world_root, backup_root, normalized, document, schemas_root
    )
    if not restore_backup.get("saved"):
        return {"restored": False, **restore_backup}
    return {
        "restored": True,
        "path": normalized,
        "backup_id": candidate.name,
        "validation": validation,
        "previous_version_backup": restore_backup.get("backup"),
        "content": document,
    }


def _resolve_repo_asset_file(project_root: Path, url_path: str) -> Path | None:
    clean = str(url_path or "").strip()
    if not clean.startswith(("/avatars/", "/static/")):
        return None
    relative = clean.lstrip("/")
    candidate = project_root / relative
    if candidate.is_file():
        return candidate
    if candidate.suffix.lower() in (".png", ".jpg", ".jpeg"):
        webp_candidate = candidate.with_suffix(".webp")
        if webp_candidate.is_file():
            return webp_candidate
    return None


def _extract_python_literal_constants(source_path: Path, names: tuple[str, ...]) -> Dict[str, Any]:
    """Safely extract top-level literal constants via AST without importing runtime deps."""
    if not source_path.is_file():
        return {}
    tree = ast.parse(source_path.read_text(encoding="utf-8-sig"), filename=str(source_path))
    wanted = set(names)
    extracted: Dict[str, Any] = {}
    for node in tree.body:
        target_name = None
        value_node = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_name = node.targets[0].id
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            target_name = node.target.id
            value_node = node.value
        if target_name in wanted and value_node is not None:
            extracted[target_name] = ast.literal_eval(value_node)
    return extracted


def _extract_js_bgm_map(audio_js_path: Path) -> Dict[str, str]:
    """Extract SCENE_BGM_MAP entries from js/ghost/ui/audio.js using stdlib regex."""
    if not audio_js_path.is_file():
        return {}
    text = audio_js_path.read_text(encoding="utf-8-sig")
    match = re.search(r"const\s+SCENE_BGM_MAP\s*=\s*\{(?P<body>[^}]*)\}", text, re.DOTALL)
    if not match:
        return {}
    entries: Dict[str, str] = {}
    for pair in re.finditer(r"['\"]([^'\"]+)['\"]\s*:\s*['\"]([^'\"]+)['\"]", match.group("body")):
        entries[pair.group(1)] = pair.group(2)
    return entries


def _validate_cross_tables(
    project_root: Path,
    location_items: List[Dict],
    incident_items: List[Dict],
    errors: List[str],
    *,
    npc_items: Optional[List[Dict]] = None,
    npc_names: Optional[set] = None,
    schedules: Optional[Dict] = None,
    life: Optional[Dict] = None,
    events_document: Optional[Dict] = None,
) -> Dict[str, int]:
    """Cross-validate code-side location/incident/audio/progression/item tables against canonical world JSON."""
    location_names = {item.get("name") for item in location_items if item.get("name")}
    location_parents = {
        item.get("name"): item.get("parent")
        for item in location_items
        if item.get("name")
    }
    incident_ids = {item.get("id") for item in incident_items if item.get("id")}
    npc_names = set(npc_names or ())

    counts = {
        "region_group_locations": 0,
        "shop_locations": 0,
        "bgm_mapped_locations": 0,
    }

    progression_path = project_root / "backend" / "services" / "progression_service.py"
    canonical_factions: set = set()
    if progression_path.is_file():
        try:
            prog_constants = _extract_python_literal_constants(
                progression_path, ("SCENE_FACTIONS", "BOSS_DERIVED_SPELLCARDS")
            )
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"cross-table: unable to parse progression_service.py ({exc})")
            prog_constants = {}
        scene_factions = prog_constants.get("SCENE_FACTIONS") or {}
        if isinstance(scene_factions, dict):
            counts["scene_faction_locations"] = len(scene_factions)
            canonical_factions = set(scene_factions.values())
            for loc_name in scene_factions:
                if loc_name not in location_names:
                    errors.append(f"cross-table progression_service.SCENE_FACTIONS unknown location: {loc_name}")
            for loc_name in sorted(location_names - set(scene_factions)):
                errors.append(f"cross-table progression_service.SCENE_FACTIONS missing canonical location: {loc_name}")
        boss_spellcards = prog_constants.get("BOSS_DERIVED_SPELLCARDS") or {}
        if isinstance(boss_spellcards, dict) and npc_names:
            counts["boss_derived_spellcards"] = len(boss_spellcards)
            for boss_name in boss_spellcards:
                if boss_name not in npc_names:
                    errors.append(
                        f"cross-table progression_service.BOSS_DERIVED_SPELLCARDS non-canonical NPC: {boss_name}"
                    )

    economy_path = project_root / "backend" / "services" / "world_economy_service.py"
    if economy_path.is_file():
        try:
            constants = _extract_python_literal_constants(
                economy_path,
                (
                    "REGION_GROUPS",
                    "SHOP_CATALOGS",
                    "ENGRAVING_SCENES",
                    "HIGH_DANGER_SCENES",
                    "INCIDENT_WEATHER_MAP",
                    "WEATHER_META",
                    "ORIGIN_PRESETS",
                ),
            )
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"cross-table: unable to parse world_economy_service.py ({exc})")
            constants = {}

        valid_weathers = set((constants.get("WEATHER_META") or {}).keys()) if isinstance(constants.get("WEATHER_META"), dict) else set()

        region_groups = constants.get("REGION_GROUPS") or {}
        if isinstance(region_groups, dict):
            counts["region_group_locations"] = len(region_groups)
            for loc_name, region_id in region_groups.items():
                if loc_name not in location_names:
                    errors.append(f"cross-table REGION_GROUPS unknown location: {loc_name}")
                elif location_parents.get(loc_name) != region_id:
                    errors.append(
                        f"cross-table REGION_GROUPS region mismatch for {loc_name}: "
                        f"{region_id} != {location_parents.get(loc_name)}"
                    )
            for loc_name in sorted(location_names - set(region_groups)):
                errors.append(f"cross-table REGION_GROUPS missing canonical location: {loc_name}")

        shop_catalogs = constants.get("SHOP_CATALOGS") or {}
        if isinstance(shop_catalogs, dict):
            counts["shop_locations"] = len(shop_catalogs)
            for loc_name in shop_catalogs:
                if loc_name not in location_names:
                    errors.append(f"cross-table SHOP_CATALOGS unknown location: {loc_name}")

        for scene in constants.get("ENGRAVING_SCENES") or ():
            if scene not in location_names:
                errors.append(f"cross-table ENGRAVING_SCENES unknown location: {scene}")

        for scene in constants.get("HIGH_DANGER_SCENES") or ():
            if scene not in location_names:
                errors.append(f"cross-table HIGH_DANGER_SCENES unknown location: {scene}")

        for preset in constants.get("ORIGIN_PRESETS") or ():
            if isinstance(preset, dict):
                start_loc = preset.get("starting_location")
                if start_loc and start_loc not in location_names:
                    errors.append(
                        f"cross-table ORIGIN_PRESETS unknown starting_location: "
                        f"{preset.get('id')} -> {start_loc}"
                    )
                preset_rep = preset.get("reputation")
                if isinstance(preset_rep, dict) and canonical_factions:
                    for faction in preset_rep:
                        if faction not in canonical_factions:
                            errors.append(
                                f"cross-table ORIGIN_PRESETS unknown reputation faction: "
                                f"{preset.get('id')} -> {faction}"
                            )

        weather_map = constants.get("INCIDENT_WEATHER_MAP") or {}
        if isinstance(weather_map, dict):
            for inc_id in weather_map:
                if inc_id not in incident_ids:
                    errors.append(f"cross-table INCIDENT_WEATHER_MAP unknown incident: {inc_id}")
            for inc_id in sorted(incident_ids - set(weather_map)):
                errors.append(f"cross-table INCIDENT_WEATHER_MAP missing incident: {inc_id}")
    else:
        valid_weathers = set()

    rules_path = project_root / "backend" / "services" / "game_rules.py"
    if rules_path.is_file():
        try:
            rule_constants = _extract_python_literal_constants(rules_path, ("HIGH_DANGER_SCENES",))
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"cross-table: unable to parse game_rules.py ({exc})")
            rule_constants = {}
        rule_danger = rule_constants.get("HIGH_DANGER_SCENES") or ()
        counts["game_rules_high_danger_scenes"] = len(rule_danger)
        for scene in rule_danger:
            if scene not in location_names:
                errors.append(f"cross-table game_rules.HIGH_DANGER_SCENES unknown location: {scene}")

    item_effects_path = project_root / "backend" / "services" / "item_effects.py"
    if item_effects_path.is_file() and isinstance(life, dict):
        try:
            item_constants = _extract_python_literal_constants(item_effects_path, ("ITEMS",))
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"cross-table: unable to parse item_effects.py ({exc})")
            item_constants = {}
        items_table = item_constants.get("ITEMS") or {}
        if isinstance(items_table, dict):
            reachable_tags = {
                tag
                for entry in items_table.values()
                if isinstance(entry, dict)
                for tag in (entry.get("tags") or ())
            } | {"粗劣"}
            counts["item_effect_tags"] = len(reachable_tags)
            for npc_name, traits in (life.get("npc_traits") or {}).items():
                if not isinstance(traits, dict):
                    continue
                need = traits.get("need")
                if need and need not in reachable_tags:
                    errors.append(f"cross-table life_content.npc_traits unreachable need tag: {npc_name} -> {need}")
                for field in ("likes", "dislikes"):
                    for tag in traits.get(field) or ():
                        if tag not in reachable_tags:
                            errors.append(
                                f"cross-table life_content.npc_traits unreachable {field} tag: {npc_name} -> {tag}"
                            )

    if isinstance(schedules, dict) and npc_names:
        scheduled_canonical = set(schedules) & npc_names
        counts["scheduled_canonical_npcs"] = len(scheduled_canonical)
        for missing_npc in sorted(npc_names - set(schedules)):
            errors.append(f"cross-table npc_schedules.json missing canonical NPC: {missing_npc}")

    # Stage A2 roster coverage gates: 94/94 npc_traits, 94/94 sample_lines, >=42 personal_events NPCs,
    # and 12/12 incidents with >=3 structured clues + valid 80% escalation_beat.
    if isinstance(life, dict) and npc_names:
        traits_map = life.get("npc_traits") if isinstance(life.get("npc_traits"), dict) else {}
        covered_traits = set(traits_map) & npc_names
        counts["npc_traits"] = len(covered_traits)
        for missing_npc in sorted(npc_names - covered_traits):
            errors.append(f"coverage life_content.npc_traits missing canonical NPC: {missing_npc}")
        for npc_name in sorted(covered_traits):
            trait = traits_map.get(npc_name)
            if not isinstance(trait, dict):
                errors.append(f"coverage life_content.npc_traits invalid entry: {npc_name}")
                continue
            if str(trait.get("style") or "").strip() not in ("主动", "含蓄", "直率"):
                errors.append(f"coverage life_content.npc_traits invalid style: {npc_name} -> {trait.get('style')}")
            if not str(trait.get("need") or "").strip():
                errors.append(f"coverage life_content.npc_traits missing need: {npc_name}")

    if npc_items is not None and npc_names:
        sample_covered = 0
        for npc in npc_items:
            name = npc.get("name")
            profile = npc.get("profile") if isinstance(npc.get("profile"), dict) else {}
            raw_lines = profile.get("sample_lines")
            valid_lines = [
                str(line).strip()
                for line in (raw_lines if isinstance(raw_lines, list) else [])
                if isinstance(line, str) and 0 < len(line.strip()) <= 60
            ]
            if len(valid_lines) >= 2:
                sample_covered += 1
            else:
                errors.append(f"coverage npc_index.sample_lines requires >=2 bounded lines: {name}")
        counts["npc_sample_lines"] = sample_covered

    if isinstance(events_document, dict) and npc_names:
        pe_npcs = {
            ev.get("npc")
            for ev in (events_document.get("personal_events") or [])
            if isinstance(ev, dict) and ev.get("npc") in npc_names
        }
        counts["personal_event_npcs"] = len(pe_npcs)
        if len(pe_npcs) < 42:
            errors.append(f"coverage events.personal_events requires >=42 distinct canonical NPCs, got {len(pe_npcs)}")

    clue_total = 0
    beat_total = 0
    for inc in incident_items:
        inc_id = inc.get("id")
        clues = inc.get("clues") if isinstance(inc.get("clues"), list) else []
        valid_clues = [c for c in clues if isinstance(c, dict) and c.get("id") and c.get("title") and c.get("summary")]
        clue_total += len(valid_clues)
        if len(valid_clues) < 3:
            errors.append(f"coverage incidents.json requires >=3 structured clues: {inc_id} (got {len(valid_clues)})")
        beat = inc.get("escalation_beat")
        if not isinstance(beat, dict):
            errors.append(f"coverage incidents.json missing escalation_beat: {inc_id}")
        else:
            beat_total += 1
            weather = str(beat.get("weather") or "").strip()
            if valid_weathers and weather not in valid_weathers:
                errors.append(f"coverage incidents.escalation_beat unknown weather: {inc_id} -> {weather}")
    counts["incident_clues"] = clue_total
    counts["incident_escalation_beats"] = beat_total

    if isinstance(events_document, dict) and isinstance(life, dict):
        life_activity_ids = {
            item.get("id")
            for item in (life.get("activities") or ())
            if isinstance(item, dict) and item.get("id")
        }
        if life_activity_ids:
            for kind in ("personal_events", "ambient_events"):
                for event in events_document.get(kind, []) or ():
                    if isinstance(event, dict) and not str(event.get("activity_id") or "").strip():
                        errors.append(f"cross-table events.json missing activity_id: {event.get('id')}")

    audio_js_path = project_root / "js" / "ghost" / "ui" / "audio.js"
    if audio_js_path.is_file():
        bgm_map = _extract_js_bgm_map(audio_js_path)
        mapped_canonical = location_names & set(bgm_map)
        counts["bgm_mapped_locations"] = len(mapped_canonical)
        for loc_name in sorted(location_names - mapped_canonical):
            errors.append(f"cross-table SCENE_BGM_MAP missing canonical location: {loc_name}")

    counts.update(
        _validate_offline_subsystems(
            location_names=location_names,
            npc_names=npc_names,
            incident_items=incident_items,
            errors=errors,
            project_root=project_root,
        )
    )

    return counts


def _validate_waymarks_tables(
    *,
    location_names: set,
    npc_names: set,
    incident_ids: set,
    errors: List[str],
    project_root: Path,
    sites: Dict,
    edition: Dict,
    album: Dict,
    trail: Dict,
    approaches: Dict,
    forks: Dict,
    goods: Dict,
    sketches: Dict,
    letters: Dict,
    impressions: Dict,
    duets: Dict,
    books: Dict,
    kettles: Optional[Dict] = None,
    nights: Optional[Dict] = None,
) -> Dict[str, int]:
    """Validate all Waymarks (「风物志」) static tables against canonical world registries."""
    counts: Dict[str, int] = {}
    counts["offline_waymarks_sites"] = len(sites)

    site_scenes: set = set()
    for site_key, site in sites.items():
        if site.scene not in location_names:
            errors.append(f"cross-table waymarks.places.SITES unknown location: {site_key} -> {site.scene}")
        if site.scene in site_scenes:
            errors.append(f"cross-table waymarks.places.SITES duplicate location: {site_key} -> {site.scene}")
        site_scenes.add(site.scene)
    for missing_loc in sorted(location_names - site_scenes):
        errors.append(f"cross-table waymarks.places.SITES missing canonical location: {missing_loc}")

    for inc_id in edition:
        if inc_id not in incident_ids:
            errors.append(f"cross-table waymarks.places.EDITION unknown incident: {inc_id}")
    for missing_inc in sorted(incident_ids - set(edition)):
        errors.append(f"cross-table waymarks.places.EDITION missing canonical incident: {missing_inc}")

    for approach_key, origin_scenes in approaches.items():
        if approach_key not in trail:
            errors.append(f"cross-table waymarks.places.APPROACHES unknown trail key: {approach_key}")
        target_scene = trail[approach_key].scene if approach_key in trail else None
        for origin in origin_scenes:
            if origin not in location_names:
                errors.append(
                    f"cross-table waymarks.places.APPROACHES unknown location: {approach_key} -> {origin}"
                )
            elif target_scene and origin == target_scene:
                errors.append(
                    f"cross-table waymarks.places.APPROACHES self-referencing origin: {approach_key} -> {origin}"
                )
    for missing_approach in sorted(set(trail) - set(approaches)):
        errors.append(f"cross-table waymarks.places.APPROACHES missing trail key: {missing_approach}")

    route_count = 0
    route_guests: set = set()
    for fork_key, fork in forks.items():
        if fork_key not in sites:
            errors.append(f"cross-table waymarks.forks.FORKS unknown site key: {fork_key}")
        site_scene = sites[fork_key].scene if fork_key in sites else None
        for road in fork.paths:
            route_count += 1
            if road.destination not in location_names:
                errors.append(
                    f"cross-table waymarks.forks.FORKS unknown destination: "
                    f"{fork_key}/{road.guest} -> {road.destination}"
                )
            elif site_scene and road.destination == site_scene:
                errors.append(
                    f"cross-table waymarks.forks.FORKS self-loop destination: "
                    f"{fork_key}/{road.guest} -> {road.destination}"
                )
            if npc_names and road.guest not in npc_names:
                errors.append(f"cross-table waymarks.forks.FORKS unknown guest NPC: {fork_key} -> {road.guest}")
            if road.guest in route_guests:
                errors.append(f"cross-table waymarks.forks.FORKS duplicate guest NPC: {fork_key} -> {road.guest}")
            route_guests.add(road.guest)
    for missing_fork in sorted(set(sites) - set(forks)):
        errors.append(f"cross-table waymarks.forks.FORKS missing site key: {missing_fork}")
    counts["offline_waymarks_routes"] = route_count
    counts["offline_waymarks_npcs"] = len(route_guests)

    for label, table in (
        ("waymarks.wares.GOODS", goods),
        ("waymarks.sketches.SKETCHES", sketches),
        ("waymarks.afterwords.LETTERS", letters),
    ):
        for npc_name in table:
            if npc_names and npc_name not in npc_names:
                errors.append(f"cross-table {label} unknown NPC: {npc_name}")
            if npc_name not in route_guests:
                errors.append(f"cross-table {label} orphan NPC not in FORKS: {npc_name}")
        for missing_npc in sorted(route_guests - set(table)):
            errors.append(f"cross-table {label} missing FORKS guest NPC: {missing_npc}")

    for loc_name in impressions:
        if loc_name not in location_names:
            errors.append(f"cross-table waymarks.streets.IMPRESSIONS unknown location: {loc_name}")
    for missing_loc in sorted(location_names - set(impressions)):
        errors.append(f"cross-table waymarks.streets.IMPRESSIONS missing canonical location: {missing_loc}")

    for pair in duets:
        if not isinstance(pair, tuple) or len(pair) != 2:
            errors.append(f"cross-table waymarks.streets.DUETS malformed pair: {pair!r}")
            continue
        for member in pair:
            if npc_names and member not in npc_names:
                errors.append(f"cross-table waymarks.streets.DUETS unknown NPC: {pair} -> {member}")
            elif member not in route_guests:
                errors.append(f"cross-table waymarks.streets.DUETS NPC not in FORKS: {pair} -> {member}")

    for book_key in books:
        if book_key not in album:
            errors.append(f"cross-table waymarks.woodcuts.BOOKS unknown album key: {book_key}")
    for missing_book in sorted(set(album) - set(books)):
        errors.append(f"cross-table waymarks.woodcuts.BOOKS missing album key: {missing_book}")

    waymarks_dir = project_root / "backend" / "services" / "waymarks"
    if kettles is None:
        tea_path = waymarks_dir / "tea.py"
        if tea_path.is_file():
            try:
                kettles = _extract_python_literal_constants(tea_path, ("KETTLES",)).get("KETTLES")
            except (OSError, SyntaxError, ValueError) as exc:
                errors.append(f"cross-table waymarks.tea: unable to parse tea.py ({exc})")
    if isinstance(kettles, dict):
        counts["offline_waymarks_kettles"] = len(kettles)
        for loc_name in kettles:
            if loc_name not in location_names:
                errors.append(f"cross-table waymarks.tea.KETTLES unknown location: {loc_name}")
        for missing_loc in sorted(location_names - set(kettles)):
            errors.append(f"cross-table waymarks.tea.KETTLES missing canonical location: {missing_loc}")
    else:
        errors.append("cross-table waymarks.tea.KETTLES missing or unreadable")

    if nights is None:
        lodging_path = waymarks_dir / "lodging.py"
        if lodging_path.is_file():
            try:
                nights = _extract_python_literal_constants(lodging_path, ("NIGHTS",)).get("NIGHTS")
            except (OSError, SyntaxError, ValueError) as exc:
                errors.append(f"cross-table waymarks.lodging: unable to parse lodging.py ({exc})")
    if isinstance(nights, dict):
        counts["offline_waymarks_nights"] = len(nights)
        for loc_name in nights:
            if loc_name not in location_names:
                errors.append(f"cross-table waymarks.lodging.NIGHTS unknown location: {loc_name}")
        for missing_loc in sorted(location_names - set(nights)):
            errors.append(f"cross-table waymarks.lodging.NIGHTS missing canonical location: {missing_loc}")
    else:
        errors.append("cross-table waymarks.lodging.NIGHTS missing or unreadable")

    return counts


def _validate_offline_subsystems(
    *,
    location_names: set,
    npc_names: set,
    incident_items: List[Dict],
    errors: List[str],
    project_root: Optional[Path] = None,
) -> Dict[str, int]:
    """Cross-validate all 6 offline story/activity subsystems using stdlib-only data modules."""
    counts: Dict[str, int] = {}
    project_root = project_root or Path(__file__).resolve().parents[2]
    incident_by_id = {
        item["id"]: item
        for item in incident_items
        if isinstance(item, dict) and item.get("id")
    }
    incident_ids = set(incident_by_id)

    # 1. Press (《明日勘误》 + 《余墨花火》)
    try:
        from backend.services.press import afterglow as press_afterglow
        from backend.services.press import editions as press_editions
        from backend.services.press import sky as press_sky
    except Exception as exc:
        errors.append(f"cross-table press: unable to load data modules ({exc})")
    else:
        issues = press_editions.ISSUES
        scores = press_sky.SCORES
        afterglow_letters = press_afterglow.LETTERS
        counts["offline_press_issues"] = len(issues)
        press_witnesses: set = set()
        for inc_id, issue in issues.items():
            if inc_id not in incident_ids:
                errors.append(f"cross-table press.ISSUES unknown incident: {inc_id}")
            allowed_paths = set((incident_by_id.get(inc_id) or {}).get("resolution_paths") or ())
            for lead in issue.leads:
                if lead.place not in location_names:
                    errors.append(f"cross-table press.ISSUES unknown location: {inc_id} -> {lead.place}")
                if npc_names and lead.witness not in npc_names:
                    errors.append(f"cross-table press.ISSUES unknown witness NPC: {inc_id} -> {lead.witness}")
                press_witnesses.add(lead.witness)
            for decision in issue.decisions:
                if allowed_paths and decision.path not in allowed_paths:
                    errors.append(
                        f"cross-table press.ISSUES unknown resolution_path: {inc_id} -> {decision.path}"
                    )
        for missing_inc in sorted(incident_ids - set(issues)):
            errors.append(f"cross-table press.ISSUES missing canonical incident: {missing_inc}")
        for score_inc in scores:
            if score_inc not in incident_ids:
                errors.append(f"cross-table press.sky.SCORES unknown incident: {score_inc}")
        for missing_score in sorted(incident_ids - set(scores)):
            errors.append(f"cross-table press.sky.SCORES missing canonical incident: {missing_score}")
        for letter_npc in afterglow_letters:
            if npc_names and letter_npc not in npc_names:
                errors.append(f"cross-table press.afterglow.LETTERS unknown NPC: {letter_npc}")
            if letter_npc not in press_witnesses:
                errors.append(f"cross-table press.afterglow.LETTERS orphan witness NPC: {letter_npc}")
        for missing_letter in sorted(press_witnesses - set(afterglow_letters)):
            errors.append(f"cross-table press.afterglow.LETTERS missing witness NPC: {missing_letter}")

    # 2. Lantern (《借一盏明天》)
    try:
        from backend.services.lantern import crossing as lantern_crossing
        from backend.services.lantern import letters as lantern_letters
        from backend.services.lantern import tale as lantern_tale
    except Exception as exc:
        errors.append(f"cross-table lantern: unable to load data modules ({exc})")
    else:
        counts["offline_lantern_guides"] = len(lantern_tale.GUIDES)
        counts["offline_lantern_endings"] = len(lantern_tale.ENDINGS)
        counts["offline_lantern_letters"] = len(lantern_letters.LETTERS)
        for label, scene in (("SHRINE", lantern_tale.SHRINE), ("LAKE", lantern_tale.LAKE)):
            if scene not in location_names:
                errors.append(f"cross-table lantern.tale.{label} unknown location: {scene}")
        for guide_key, guide in lantern_tale.GUIDES.items():
            if npc_names and guide.name not in npc_names:
                errors.append(f"cross-table lantern.tale.GUIDES unknown NPC: {guide_key} -> {guide.name}")
            if guide.scene not in location_names:
                errors.append(f"cross-table lantern.tale.GUIDES unknown location: {guide_key} -> {guide.scene}")
        for witness_key, witness in lantern_tale.WITNESSES.items():
            if npc_names and witness.name not in npc_names:
                errors.append(f"cross-table lantern.tale.WITNESSES unknown NPC: {witness_key} -> {witness.name}")
            if witness.scene not in location_names:
                errors.append(f"cross-table lantern.tale.WITNESSES unknown location: {witness_key} -> {witness.scene}")
        for trace_guide, trace_map in lantern_tale.TRACES.items():
            if trace_guide not in lantern_tale.GUIDES:
                errors.append(f"cross-table lantern.tale.TRACES unknown guide: {trace_guide}")
            for clue_key in trace_map:
                if clue_key not in lantern_tale.WITNESSES:
                    errors.append(f"cross-table lantern.tale.TRACES unknown witness key: {trace_guide}.{clue_key}")
        for ending_key, ending in lantern_tale.ENDINGS.items():
            if ending.scene not in location_names:
                errors.append(f"cross-table lantern.tale.ENDINGS unknown location: {ending_key} -> {ending.scene}")
        for echo_key in lantern_tale.ECHOES:
            if echo_key not in lantern_tale.WITNESSES:
                errors.append(f"cross-table lantern.tale.ECHOES unknown witness key: {echo_key}")
        for guide_key, ending_key in lantern_tale.RESPONSES:
            if guide_key not in lantern_tale.GUIDES:
                errors.append(f"cross-table lantern.tale.RESPONSES unknown guide: {guide_key}")
            if ending_key not in lantern_tale.ENDINGS:
                errors.append(f"cross-table lantern.tale.RESPONSES unknown ending: {ending_key}")
        chart_count = len(lantern_crossing.CHARTS)
        valid_letter_keys = set(lantern_tale.GUIDES) | set(lantern_tale.WITNESSES)
        for letter_key, letter in lantern_letters.LETTERS.items():
            if letter_key not in valid_letter_keys:
                errors.append(f"cross-table lantern.letters.LETTERS unknown key: {letter_key}")
            if npc_names and letter.sender not in npc_names:
                errors.append(f"cross-table lantern.letters.LETTERS unknown sender NPC: {letter_key} -> {letter.sender}")
            if letter.scene not in location_names:
                errors.append(f"cross-table lantern.letters.LETTERS unknown scene: {letter_key} -> {letter.scene}")
            for side_name, reply in (("left", letter.left), ("right", letter.right)):
                if npc_names and reply.name not in npc_names:
                    errors.append(
                        f"cross-table lantern.letters.LETTERS unknown {side_name} NPC: {letter_key} -> {reply.name}"
                    )
                if reply.scene not in location_names:
                    errors.append(
                        f"cross-table lantern.letters.LETTERS unknown {side_name} scene: {letter_key} -> {reply.scene}"
                    )
            for idx_name, idx in (("chart", letter.chart), ("express", letter.express)):
                if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx >= chart_count:
                    errors.append(
                        f"cross-table lantern.letters.LETTERS out-of-range {idx_name} index: {letter_key} -> {idx}"
                    )

    # 3. Soundwalk (《窗外有多远》)
    try:
        from backend.services.soundwalk import score as soundwalk_score
    except Exception as exc:
        errors.append(f"cross-table soundwalk: unable to load data modules ({exc})")
    else:
        counts["offline_soundwalk_fields"] = len(soundwalk_score.FIELDS)
        counts["offline_soundwalk_voices"] = len(soundwalk_score.VOICES)
        for loc_name, field in soundwalk_score.FIELDS.items():
            if loc_name not in location_names:
                errors.append(f"cross-table soundwalk.FIELDS unknown location: {loc_name}")
            if field.district not in soundwalk_score.RULES:
                errors.append(f"cross-table soundwalk.FIELDS unknown district: {loc_name} -> {field.district}")
        for missing_loc in sorted(location_names - set(soundwalk_score.FIELDS)):
            errors.append(f"cross-table soundwalk.FIELDS missing canonical location: {missing_loc}")
        for district_key, rule in soundwalk_score.RULES.items():
            for voice_id in rule.voices:
                if voice_id not in soundwalk_score.VOICES:
                    errors.append(f"cross-table soundwalk.RULES unknown voice: {district_key} -> {voice_id}")
        for voice_id, voice in soundwalk_score.VOICES.items():
            if voice.destination not in location_names:
                errors.append(f"cross-table soundwalk.VOICES unknown destination: {voice_id} -> {voice.destination}")
            if npc_names and voice.name not in npc_names:
                errors.append(f"cross-table soundwalk.VOICES unknown NPC: {voice_id} -> {voice.name}")

    # 4. Outings (「同游手帖」与寄景拼图)
    try:
        from backend.services.outings import postcards as outings_postcards
        from backend.services.outings import stories as outings_stories
    except Exception as exc:
        errors.append(f"cross-table outings: unable to load data modules ({exc})")
    else:
        counts["offline_outings_companions"] = len(outings_stories.COMPANIONS)
        counts["offline_outings_walks"] = len(outings_stories.WALKS)
        for comp_key, comp in outings_stories.COMPANIONS.items():
            if npc_names and comp.name not in npc_names:
                errors.append(f"cross-table outings.COMPANIONS unknown NPC: {comp_key} -> {comp.name}")
        for walk_key, walk in outings_stories.WALKS.items():
            if walk.person not in outings_stories.COMPANIONS:
                errors.append(f"cross-table outings.WALKS unknown companion key: {walk_key} -> {walk.person}")
            if walk.scene not in location_names:
                errors.append(f"cross-table outings.WALKS unknown location: {walk_key} -> {walk.scene}")
            for option in walk.options:
                if npc_names and option.guest not in npc_names:
                    errors.append(f"cross-table outings.WALKS unknown guest NPC: {walk_key} -> {option.guest}")
        for card_walk, cards in outings_postcards.CARDS.items():
            if card_walk not in outings_stories.WALKS:
                errors.append(f"cross-table outings.postcards.CARDS unknown walk: {card_walk}")
            else:
                expected_cards = len(outings_stories.WALKS[card_walk].options)
                if len(cards) != expected_cards:
                    errors.append(
                        f"cross-table outings.postcards.CARDS option count mismatch: "
                        f"{card_walk} ({len(cards)} != {expected_cards})"
                    )
            for card in cards:
                if card.scene not in location_names:
                    errors.append(f"cross-table outings.postcards.CARDS unknown location: {card_walk} -> {card.scene}")
        for missing_card in sorted(set(outings_stories.WALKS) - set(outings_postcards.CARDS)):
            errors.append(f"cross-table outings.postcards.CARDS missing walk: {missing_card}")

    # 5. Kites (「纸鸢会」)
    try:
        from backend.services.kites import stories as kites_stories
    except Exception as exc:
        errors.append(f"cross-table kites: unable to load data modules ({exc})")
    else:
        counts["offline_kites_invites"] = len(kites_stories.INVITES)
        for opponent, invite in kites_stories.INVITES.items():
            if npc_names and opponent not in npc_names:
                errors.append(f"cross-table kites.INVITES unknown opponent NPC: {opponent}")
            for branch_name, tail in (("duel", invite.duel), ("peace", invite.peace)):
                if npc_names and tail.guest not in npc_names:
                    errors.append(
                        f"cross-table kites.INVITES unknown {branch_name} guest NPC: {opponent} -> {tail.guest}"
                    )

    # 6. Waymarks (「风物志」)
    try:
        from backend.services.waymarks import (
            afterwords as waymarks_afterwords,
            forks as waymarks_forks,
            places as waymarks_places,
            sketches as waymarks_sketches,
            streets as waymarks_streets,
            wares as waymarks_wares,
            woodcuts as waymarks_woodcuts,
        )
    except Exception as exc:
        errors.append(f"cross-table waymarks: unable to load data modules ({exc})")
    else:
        counts.update(
            _validate_waymarks_tables(
                location_names=location_names,
                npc_names=npc_names,
                incident_ids=incident_ids,
                errors=errors,
                project_root=project_root,
                sites=waymarks_places.SITES,
                edition=waymarks_places.EDITION,
                album=waymarks_places.ALBUM,
                trail=waymarks_places.TRAIL,
                approaches=waymarks_places.APPROACHES,
                forks=waymarks_forks.FORKS,
                goods=waymarks_wares.GOODS,
                sketches=waymarks_sketches.SKETCHES,
                letters=waymarks_afterwords.LETTERS,
                impressions=waymarks_streets.IMPRESSIONS,
                duets=waymarks_streets.DUETS,
                books=waymarks_woodcuts.BOOKS,
            )
        )

    return counts


def validate_world_content(
    world_root: Path,
    schemas_root: Path = None,
    *,
    overrides: Optional[Dict[str, Dict]] = None,
    check_code_tables: Optional[bool] = None,
) -> Dict:
    world_root = Path(world_root)
    schemas_root = schemas_root or Path(__file__).resolve().parents[2] / "content_schemas"
    project_root = Path(__file__).resolve().parents[2]
    errors: List[str] = []
    documents: Dict[str, Dict] = {}
    override_map = {
        str(k).replace("\\", "/").strip("/"): v
        for k, v in (overrides or {}).items()
    }

    for relative, schema_name in {**SCHEMA_FILES, **OPTIONAL_SCHEMA_FILES}.items():
        content_path = world_root / relative
        has_override = relative in override_map
        if relative in OPTIONAL_SCHEMA_FILES and not has_override and not content_path.exists():
            continue
        schema_path = schemas_root / schema_name
        try:
            document = override_map[relative] if has_override else _load(content_path)
            schema = _load(schema_path)
            documents[relative] = document
            _validate_schema(document, schema, schema, relative, errors)
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
            errors.append(f"{relative}: unable to validate ({exc})")

    required = set(SCHEMA_FILES)
    if not required.issubset(documents):
        return {"valid": False, "errors": errors, "counts": {}}

    locations = documents["locations/location_base.json"]
    npcs_document = documents["npcs/npc_index.json"]
    schedules = documents["npc_schedules.json"].get("schedules", {})
    events_document = documents["events.json"]
    incidents = documents["incidents.json"].get("incidents", [])
    world_info = documents["world_info.json"].get("entries", [])

    if not isinstance(locations, dict):
        locations = {}
    if not isinstance(npcs_document, dict):
        npcs_document = {}
    if not isinstance(schedules, dict):
        schedules = {}
    if not isinstance(events_document, dict):
        events_document = {}
    if not isinstance(incidents, list):
        incidents = []
    if not isinstance(world_info, list):
        world_info = []

    raw_regions = locations.get("regions", [])
    region_items = [item for item in (raw_regions if isinstance(raw_regions, list) else []) if isinstance(item, dict)]
    region_ids = {item.get("id") for item in region_items}
    raw_locations = locations.get("locations", [])
    location_items = [item for item in (raw_locations if isinstance(raw_locations, list) else []) if isinstance(item, dict)]
    location_ids = {item.get("id") for item in location_items}
    location_names = {item.get("name") for item in location_items}
    location_aliases = locations.get("aliases", {}) if isinstance(locations.get("aliases"), dict) else {}
    valid_scenes = location_names | set(location_aliases)
    _check_aliases(location_aliases, location_names, "location", errors)

    raw_npcs = npcs_document.get("npcs", [])
    npc_items = [item for item in (raw_npcs if isinstance(raw_npcs, list) else []) if isinstance(item, dict)]
    npc_names = {item.get("name") for item in npc_items}
    npc_aliases = npcs_document.get("aliases", {}) if isinstance(npcs_document.get("aliases"), dict) else {}
    valid_npcs = npc_names | set(npc_aliases)
    _check_aliases(npc_aliases, npc_names, "npc", errors)
    id_aliases_map = npcs_document.get("id_aliases", {}) if isinstance(npcs_document.get("id_aliases"), dict) else {}
    _check_aliases(id_aliases_map, {item.get("id") for item in npc_items}, "npc id", errors)

    incident_items = [item for item in incidents if isinstance(item, dict)]
    world_info_items = [item for item in world_info if isinstance(item, dict)]

    life = documents.get("life_content.json", {})
    if life and not any(error.startswith("life_content.json") for error in errors):
        for name in set(life["npc_traits"]) | set(life["plans"]):
            if name not in valid_npcs:
                errors.append(f"life npc does not exist: {name}")
        entries = list(life["plans"].values()) + life["activities"] + life["festivals"]
        for item in entries:
            if item["scene"] not in location_names:
                errors.append(f"life scene must be a canonical location: {item['scene']}")
            if item.get("npc") and item["npc"] not in valid_npcs:
                errors.append(f"life activity npc does not exist: {item['npc']}")
        for identity in _duplicates([item["id"] for item in life["activities"] + life["festivals"]]):
            errors.append(f"duplicate life id: {identity}")

    duplicate_groups = {
        "location id": _duplicates([item.get("id") for item in location_items]),
        "location name": _duplicates([item.get("name") for item in location_items]),
        "npc id": _duplicates([item.get("id") for item in npc_items]),
        "npc name": _duplicates([item.get("name") for item in npc_items]),
        "event id": _duplicates([
            item.get("id")
            for key in ("personal_events", "ambient_events")
            for item in (events_document.get(key, []) if isinstance(events_document.get(key), list) else [])
            if isinstance(item, dict)
        ]),
        "incident id": _duplicates([item.get("id") for item in incident_items]),
        "incident task id": _duplicates([item.get("completion_task_id") for item in incident_items]),
        "world info id": _duplicates([item.get("id") for item in world_info_items]),
    }
    for label, duplicates in duplicate_groups.items():
        for value in duplicates:
            errors.append(f"duplicate {label}: {value}")

    for location in location_items:
        if location.get("parent") not in region_ids | location_ids:
            errors.append(f"location parent does not exist: {location.get('name')} -> {location.get('parent')}")
    for npc in npc_items:
        if npc.get("location_id") not in location_ids:
            errors.append(f"npc location does not exist: {npc.get('name')} -> {npc.get('location_id')}")
        avatar_url = npc.get("avatar_url")
        if avatar_url and (project_root / "avatars").is_dir() and _resolve_repo_asset_file(project_root, avatar_url) is None:
            errors.append(f"npc avatar asset does not exist: {npc.get('name')} -> {avatar_url}")
        profile = npc.get("profile") if isinstance(npc.get("profile"), dict) else {}
        if "sample_lines" in profile:
            raw_samples = profile.get("sample_lines")
            if not isinstance(raw_samples, list) or any(
                not isinstance(line, str) or not line.strip() or len(line.strip()) > 60
                for line in raw_samples
            ):
                errors.append(f"npc sample_lines must be non-empty strings (<=60 chars): {npc.get('name')}")
    for npc_name, periods in schedules.items():
        if npc_name not in valid_npcs:
            errors.append(f"schedule npc does not exist: {npc_name}")
        if not isinstance(periods, dict):
            continue
        for period, scene in periods.items():
            if not isinstance(scene, str) or scene not in valid_scenes:
                errors.append(f"schedule scene does not exist: {npc_name}.{period} -> {scene}")
    life_activity_ids = {
        item.get("id")
        for item in (life.get("activities") or [])
        if isinstance(item, dict) and item.get("id")
    }
    for kind in ("personal_events", "ambient_events"):
        raw_evts = events_document.get(kind, [])
        for event in (raw_evts if isinstance(raw_evts, list) else []):
            if not isinstance(event, dict):
                continue
            if event.get("npc") and event.get("npc") not in valid_npcs:
                errors.append(f"event npc does not exist: {event.get('id')} -> {event.get('npc')}")
            for scene in (event.get("scenes") if isinstance(event.get("scenes"), list) else []):
                if scene not in location_names:
                    errors.append(f"event scene must be a canonical location: {event.get('id')} -> {scene}")
            activity_id = event.get("activity_id")
            if activity_id and life_activity_ids and activity_id not in life_activity_ids:
                errors.append(f"event activity_id does not exist in life_content.json: {event.get('id')} -> {activity_id}")
    seen_clue_ids = set()
    for incident in incident_items:
        inc_id = incident.get("id")
        for npc_name in (incident.get("related_npcs") if isinstance(incident.get("related_npcs"), list) else []):
            if npc_name not in valid_npcs:
                errors.append(f"incident npc does not exist: {inc_id} -> {npc_name}")
        for scene in (incident.get("related_locations") if isinstance(incident.get("related_locations"), list) else []):
            if scene not in location_names:
                errors.append(f"incident scene must be a canonical location: {inc_id} -> {scene}")
        if "clues" in incident:
            clues = incident.get("clues")
            if not isinstance(clues, list):
                errors.append(f"incident clues must be a list: {inc_id}")
            else:
                for clue in clues:
                    if not isinstance(clue, dict):
                        errors.append(f"incident clue must be an object: {inc_id}")
                        continue
                    cid = str(clue.get("id") or "").strip()
                    if not cid:
                        errors.append(f"incident clue missing id: {inc_id}")
                    elif cid in seen_clue_ids:
                        errors.append(f"duplicate incident clue id: {cid}")
                    else:
                        seen_clue_ids.add(cid)
                    if clue.get("scene") not in location_names:
                        errors.append(f"incident clue scene must be canonical: {inc_id}.{cid} -> {clue.get('scene')}")
                    if clue.get("npc") not in valid_npcs:
                        errors.append(f"incident clue npc does not exist: {inc_id}.{cid} -> {clue.get('npc')}")
                    if not str(clue.get("title") or "").strip() or not str(clue.get("summary") or "").strip():
                        errors.append(f"incident clue missing title or summary: {inc_id}.{cid}")
        if "escalation_beat" in incident:
            beat = incident.get("escalation_beat")
            if not isinstance(beat, dict):
                errors.append(f"incident escalation_beat must be an object: {inc_id}")
            else:
                sender = beat.get("sender")
                if sender not in valid_npcs:
                    errors.append(f"incident escalation_beat unknown sender NPC: {inc_id} -> {sender}")
                threshold = beat.get("threshold")
                if not isinstance(threshold, int | float) or isinstance(threshold, bool) or not (0 < float(threshold) <= 100):
                    errors.append(f"incident escalation_beat invalid threshold: {inc_id} -> {threshold}")
                for req_field in ("weather", "atmosphere", "letter_title", "letter_body"):
                    if not str(beat.get(req_field) or "").strip():
                        errors.append(f"incident escalation_beat missing {req_field}: {inc_id}")
    for entry in world_info_items:
        for npc_name in (entry.get("npcs") if isinstance(entry.get("npcs"), list) else []):
            if npc_name not in valid_npcs:
                errors.append(f"world info npc does not exist: {entry.get('id')} -> {npc_name}")
        for scene in (entry.get("scenes") if isinstance(entry.get("scenes"), list) else []):
            if scene not in valid_scenes:
                errors.append(f"world info scene does not exist: {entry.get('id')} -> {scene}")

    counts = {
        "locations": len(location_items),
        "location_aliases": len(location_aliases),
        "npcs": len(npc_items),
        "npc_aliases": len(npc_aliases),
        "schedules": len(schedules),
        "events": sum(len(events_document.get(key, [])) for key in ("personal_events", "ambient_events")),
        "incidents": len(incidents),
        "world_info_entries": len(world_info),
    }
    default_world_root = (project_root / "worlds" / "world_touhou").resolve()
    should_check_code = (
        check_code_tables
        if check_code_tables is not None
        else (world_root.resolve() == default_world_root)
    )
    if should_check_code:
        counts.update(
            _validate_cross_tables(
                project_root,
                location_items,
                incident_items,
                errors,
                npc_items=npc_items,
                npc_names=npc_names,
                schedules=schedules,
                life=life,
                events_document=events_document,
            )
        )
    pointer = world_root / "wiki" / "published.json"
    if pointer.exists():
        from backend.services.wiki_store import Store, INVALID
        store = Store(world_root, pointer.parent)
        try:
            if store.index()["active"]:
                _, bundle = store.read()
                counts["wiki_pages"] = len(bundle["pages"])
        except INVALID as exc:
            errors.append(f"static wiki: {exc}")
    return {"valid": not errors, "errors": errors, "counts": counts}
