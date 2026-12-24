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

ENDING_CATALOG: Dict[str, Dict[str, str]] = {
    "ending_true_harmony": {
        "title": "幻想乡和鸣",
        "subtitle": "以调停善意与深厚羁绊平息十二章异变",
        "category": "真结局",
    },
    "ending_danmaku_master": {
        "title": "弹幕大宗师",
        "subtitle": "以凌厉华丽的符卡对决通关十二章异变",
        "category": "武斗结局",
    },
    "ending_sage_investigator": {
        "title": "境界真理探寻者",
        "subtitle": "凭借缜密推理与仪轨揭开十二章异变真相",
        "category": "智略结局",
    },
    "ending_shrine_guardian": {
        "title": "博丽结界守护者",
        "subtitle": "走完十二章异变并守护幻想乡的安宁",
        "category": "常驻结局",
    },
    "ending_hard_cycle": {
        "title": "异变征服者·极",
        "subtitle": "在高难二周目下征服全部十二章异变",
        "category": "挑战结局",
    },
    "ending_peaceful_days": {
        "title": "四季茶烟·和平日常",
        "subtitle": "异变落幕后选择留在幻想乡享受静谧日常",
        "category": "余韵结局",
    },
}


def resolve_final_ending_id(character: Dict, incident: Optional[Dict] = None) -> str:
    """Derive a canonical ending ID from the save's final-chapter playstyle and mode."""
    inc = incident if isinstance(incident, dict) else (character.get("incident_state") or {})
    campaign = character.get("campaign_state") or {}
    if bool(inc.get("hard_mode") or campaign.get("hard_mode")):
        return "ending_hard_cycle"
    history = [item for item in (character.get("incident_history") or []) if isinstance(item, dict)]
    cur_cycle = max(1, int(campaign.get("cycle", 1) or 1))
    cycle_history = [
        item for item in history
        if int(item.get("cycle", 1) or 1) == cur_cycle
    ]
    paths = [str(item.get("path") or "").lower() for item in cycle_history]
    cur_id = inc.get("id")
    cur_in_history = bool(
        cur_id
        and any(item.get("id") == cur_id for item in cycle_history)
    )
    cur_path = str(inc.get("resolution_path") or "").lower()
    if cur_path and not cur_in_history:
        paths.append(cur_path)
    spellcard_hits = sum(1 for p in paths if "spell" in p or "battle" in p or "duel" in p)
    diplomacy_hits = sum(1 for p in paths if any(w in p for w in ("negoti", "diplom", "peace", "social")))
    invest_hits = sum(1 for p in paths if "invest" in p or "ritual" in p)
    deep_bonds = sum(
        1 for dims in (character.get("relationship_dimensions") or {}).values()
        if isinstance(dims, dict) and dims.get("bond_archetype")
    )
    if spellcard_hits >= max(3, diplomacy_hits, invest_hits) and spellcard_hits > 0:
        return "ending_danmaku_master"
    if diplomacy_hits >= max(2, invest_hits) and diplomacy_hits > 0:
        return "ending_true_harmony"
    if invest_hits >= 2:
        return "ending_sage_investigator"
    if deep_bonds >= 3 and diplomacy_hits >= 1:
        return "ending_true_harmony"
    return "ending_shrine_guardian"


def record_ending_unlock(ending_id: str, *, data_dir: Path = None) -> Dict[str, Any]:
    clean = str(ending_id or "").strip()
    if not clean:
        return load_codex(data_dir)

    def _mutate(codex: Dict[str, Any]) -> bool:
        if clean in codex["endings"]:
            return False
        codex["endings"].append(clean)
        return True

    return _update_codex(_mutate, data_dir)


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
        # Sanitize nested collections so corrupt values never crash codex_summary()
        clean_incidents: Dict[str, Dict[str, Any]] = {}
        for inc_id, val in merged["solved_incidents"].items():
            if not isinstance(val, dict):
                continue
            routes = val.get("routes")
            clean_routes = [str(r).strip() for r in routes if isinstance(r, str) and r.strip()] if isinstance(routes, list) else []
            clean_incidents[str(inc_id)] = {
                "title": str(val.get("title") or inc_id),
                "routes": clean_routes,
                "clears": int(val.get("clears") or 0) if isinstance(val.get("clears"), int | float) and not isinstance(val.get("clears"), bool) else 0,
                "last_cleared_at": str(val.get("last_cleared_at") or ""),
            }
        merged["solved_incidents"] = clean_incidents

        clean_cards: Dict[str, Dict[str, Any]] = {}
        for card_name, val in merged["learned_spellcards"].items():
            if isinstance(val, dict):
                clean_cards[str(card_name)] = val
        merged["learned_spellcards"] = clean_cards

        clean_bonds: dict[str, list[str]] = {}
        for npc_name, val in merged["bond_milestones"].items():
            if isinstance(val, list):
                clean_bonds[str(npc_name)] = [str(item).strip() for item in val if isinstance(item, str) and item.strip()]
        merged["bond_milestones"] = clean_bonds

        for list_key in ("met_npcs", "endings"):
            merged[list_key] = [str(item).strip() for item in merged[list_key] if isinstance(item, str) and item.strip()]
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
        rel_progress = character.get("relationship_progress") or {}
        for npc_name, dims in (character.get("relationship_dimensions") or {}).items():
            if not isinstance(dims, dict) or npc_name in custom_names:
                continue
            track = str(dims.get("bond_archetype") or "").strip()
            if track:
                tracks = codex["bond_milestones"].setdefault(npc_name, [])
                if track not in tracks:
                    tracks.append(track)
                    changed = True
            prog = rel_progress.get(npc_name) if isinstance(rel_progress, dict) else None
            if dims.get("status") == "beloved" or (isinstance(prog, dict) and prog.get("stage") == "挚爱"):
                tracks = codex["bond_milestones"].setdefault(npc_name, [])
                if "top_bond:挚爱" not in tracks:
                    tracks.append("top_bond:挚爱")
                    changed = True

        # Endings (from unlocked_endings, final chapter resolution, peace mode)
        discovered_endings = []
        for raw_end in (character.get("unlocked_endings") or []):
            clean_end = str(raw_end or "").strip()
            if clean_end:
                discovered_endings.append(clean_end)
        if campaign.get("peace_mode") or (isinstance(current_inc, dict) and current_inc.get("peace_mode")):
            discovered_endings.append("ending_peaceful_days")
        if isinstance(current_inc, dict) and current_inc.get("final_chapter") and current_inc.get("status") == "resolved":
            end_id = str(current_inc.get("ending_id") or "").strip() or resolve_final_ending_id(character, current_inc)
            discovered_endings.append(end_id)
            if bool(current_inc.get("hard_mode") or campaign.get("hard_mode")):
                discovered_endings.append("ending_hard_cycle")
        for end_id in discovered_endings:
            if end_id and end_id not in codex["endings"]:
                codex["endings"].append(end_id)
                changed = True
        return changed

    return _update_codex(_mutate, data_dir)


def codex_summary(data_dir: Path = None) -> Dict[str, Any]:
    codex = load_codex(data_dir)
    total_incidents = 12
    solved_count = len(codex["solved_incidents"])
    total_routes = sum(len(v.get("routes") or []) for v in codex["solved_incidents"].values())
    endings_details = [
        {
            "id": eid,
            "title": ENDING_CATALOG.get(eid, {}).get("title", eid),
            "subtitle": ENDING_CATALOG.get(eid, {}).get("subtitle", ""),
            "category": ENDING_CATALOG.get(eid, {}).get("category", "特别结局"),
        }
        for eid in codex["endings"]
    ]
    return {
        **codex,
        "ending_catalog": ENDING_CATALOG,
        "endings_details": endings_details,
        "stats": {
            "solved_incidents_count": solved_count,
            "total_incidents": total_incidents,
            "incident_completion_pct": round(min(100.0, solved_count / total_incidents * 100), 1),
            "distinct_routes_count": total_routes,
            "spellcards_collected": len(codex["learned_spellcards"]),
            "bond_milestones_count": sum(len(v) for v in codex["bond_milestones"].values()),
            "met_npcs_count": len(codex["met_npcs"]),
            "endings_count": len(codex["endings"]),
            "total_endings": len(ENDING_CATALOG),
        },
    }
