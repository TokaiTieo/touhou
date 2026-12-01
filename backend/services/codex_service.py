"""Cross-save Gensokyo Codex (profile_codex.json).

Intentionally persists account-wide achievements (solved incidents/routes,
learned/custom spellcards, relationship milestones, met characters, endings)
without ever leaking save-local custom NPCs or character stats between saves.
"""

from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Dict, Optional

_CODEX_LOCK = threading.RLock()


def _codex_path(data_dir: Path = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / "profile_codex.json"
    from backend import world_manager
    return Path(world_manager.WORLDS_DIR) / "profile_codex.json"


def _default_codex() -> Dict[str, Any]:
    return {
        "version": 1,
        "solved_incidents": {},
        "learned_spellcards": {},
        "bond_milestones": {},
        "met_npcs": [],
        "endings": [],
        "updated_at": None,
    }


def _atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".codex_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_codex(data_dir: Path = None) -> Dict[str, Any]:
    path = _codex_path(data_dir)
    with _CODEX_LOCK:
        if not path.is_file():
            return _default_codex()
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return _default_codex()
        if not isinstance(data, dict):
            return _default_codex()
        merged = _default_codex()
        for key in merged:
            if key in data and type(data[key]) is type(merged[key]):
                merged[key] = data[key]
        return merged


def _update_codex(mutator, data_dir: Path = None) -> Dict[str, Any]:
    path = _codex_path(data_dir)
    with _CODEX_LOCK:
        codex = load_codex(data_dir)
        changed = mutator(codex)
        if changed:
            codex["updated_at"] = datetime.now().isoformat()
            _atomic_write(path, codex)
        return codex


def record_incident_clear(
    incident_id: str,
    title: str,
    route: str,
    *,
    ending_id: str = "",
    data_dir: Path = None,
) -> Dict[str, Any]:
    inc_id = str(incident_id or "").strip()
    if not inc_id:
        return load_codex(data_dir)

    def _mutate(codex: Dict[str, Any]) -> bool:
        entry = codex["solved_incidents"].setdefault(
            inc_id, {"title": str(title or inc_id), "routes": [], "clears": 0}
        )
        entry["title"] = str(title or entry.get("title") or inc_id)
        entry["clears"] = int(entry.get("clears", 0) or 0) + 1
        route_clean = str(route or "自由解决").strip()
        if route_clean and route_clean not in entry["routes"]:
            entry["routes"].append(route_clean)
        if ending_id and ending_id not in codex["endings"]:
            codex["endings"].append(ending_id)
        return True

    return _update_codex(_mutate, data_dir)


def record_spellcard_unlock(
    name: str,
    *,
    source: str = "learned",
    trait: str = "homing",
    data_dir: Path = None,
) -> Dict[str, Any]:
    clean = str(name or "").strip()
    if not clean:
        return load_codex(data_dir)

    def _mutate(codex: Dict[str, Any]) -> bool:
        if clean in codex["learned_spellcards"]:
            return False
        codex["learned_spellcards"][clean] = {
            "source": str(source or "learned"),
            "trait": str(trait or "homing"),
            "unlocked_at": datetime.now().isoformat(),
        }
        return True

    return _update_codex(_mutate, data_dir)


def record_bond_milestone(
    npc_name: str,
    archetype: str,
    *,
    character: Optional[Dict] = None,
    custom_npc_names: Optional[set] = None,
    data_dir: Path = None,
) -> Dict[str, Any]:
    npc = str(npc_name or "").strip()
    track = str(archetype or "").strip()
    if not npc or not track:
        return load_codex(data_dir)
    excluded = set(custom_npc_names or ())
    if isinstance(character, dict):
        for item in (character.get("custom_npcs") or []):
            if isinstance(item, dict) and item.get("name"):
                excluded.add(str(item["name"]).strip())
    if npc in excluded:
        return load_codex(data_dir)

    def _mutate(codex: Dict[str, Any]) -> bool:
        changed = False
        tracks = codex["bond_milestones"].setdefault(npc, [])
        if track not in tracks:
            tracks.append(track)
            changed = True
        if npc not in codex["met_npcs"]:
            codex["met_npcs"].append(npc)
            changed = True
        return changed

    return _update_codex(_mutate, data_dir)


def sync_character_to_codex(character: Dict, *, data_dir: Path = None) -> Dict[str, Any]:
    """Sync canonical achievements from an active save into the cross-save codex."""
    if not isinstance(character, dict):
        return load_codex(data_dir)

    def _mutate(codex: Dict[str, Any]) -> bool:
        changed = False
        # Met canonical NPCs (exclude save-local custom NPCs to preserve strict isolation)
        custom_names = {
            str(item.get("name") or "").strip()
            for item in (character.get("custom_npcs") or [])
            if isinstance(item, dict)
        }
        for npc_name in (character.get("relationships_map") or {}):
            clean = str(npc_name or "").strip()
            if clean and clean not in custom_names and clean not in codex["met_npcs"]:
                codex["met_npcs"].append(clean)
                changed = True

        # Solved incidents from incident_history, resolved incident_state, and any legacy campaign epilogues
        solved_sources = []
        for item in (character.get("incident_history") or []):
            if isinstance(item, dict):
                solved_sources.append(item)
        current_inc = character.get("incident_state")
        if isinstance(current_inc, dict) and current_inc.get("status") == "resolved":
            solved_sources.append(current_inc)
        campaign = character.get("campaign_state") or {}
        for ep in (campaign.get("epilogues") or []):
            if isinstance(ep, dict):
                solved_sources.append(ep)
        for ep in solved_sources:
            inc_id = str(ep.get("incident_id") or ep.get("id") or "").strip()
            if not inc_id:
                continue
            is_new = inc_id not in codex["solved_incidents"]
            entry = codex["solved_incidents"].setdefault(
                inc_id, {"title": str(ep.get("title") or inc_id), "routes": [], "clears": 1}
            )
            if is_new:
                changed = True
            if ep.get("title") and entry.get("title") != str(ep.get("title")):
                entry["title"] = str(ep.get("title"))
                changed = True
            route = str(ep.get("resolution_path_title") or ep.get("path_title") or ep.get("resolution_path") or "").strip()
            if route and route not in entry["routes"]:
                entry["routes"].append(route)
                changed = True

        # Learned / custom spellcards
        for card in (character.get("learned_spellcards") or []):
            if isinstance(card, dict) and card.get("name"):
                cname = str(card["name"]).strip()
                if cname and cname not in codex["learned_spellcards"]:
                    codex["learned_spellcards"][cname] = {
                        "source": str(card.get("source") or "boss"),
                        "trait": str(card.get("trait") or "homing"),
                        "unlocked_at": card.get("unlocked_at") or datetime.now().isoformat(),
                    }
                    changed = True

        # Relationship milestones
        for npc_name, dims in (character.get("relationship_dimensions") or {}).items():
            if not isinstance(dims, dict) or npc_name in custom_names:
                continue
            track = str(dims.get("bond_archetype") or "").strip()
            if track:
                tracks = codex["bond_milestones"].setdefault(npc_name, [])
                if track not in tracks:
                    tracks.append(track)
                    changed = True
        return changed

    return _update_codex(_mutate, data_dir)


def codex_summary(data_dir: Path = None) -> Dict[str, Any]:
    codex = load_codex(data_dir)
    total_incidents = 12
    solved_count = len(codex["solved_incidents"])
    total_routes = sum(len(v.get("routes") or []) for v in codex["solved_incidents"].values())
    return {
        **codex,
        "stats": {
            "solved_incidents_count": solved_count,
            "total_incidents": total_incidents,
            "incident_completion_pct": round(min(100.0, solved_count / total_incidents * 100), 1),
            "distinct_routes_count": total_routes,
            "spellcards_collected": len(codex["learned_spellcards"]),
            "bond_milestones_count": sum(len(v) for v in codex["bond_milestones"].values()),
            "met_npcs_count": len(codex["met_npcs"]),
            "endings_count": len(codex["endings"]),
        },
    }
