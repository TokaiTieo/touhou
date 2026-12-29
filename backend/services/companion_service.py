"""Companion-in-party state, eligibility checks, and arrival echoes.

Stores an optional ``travel_companion`` dict on the character save so legacy
V8-V14 saves without the field load non-destructively with zero migration
churn. All gameplay bonuses derive exclusively from ``resolve_bond_bonuses``
(1x for 挚友 / >=88 confirmed romance, 2x for 挚爱 >=96).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from backend.services.npc_identity_service import canonical_npc_name, npc_registry
from backend.services.relationship_service import resolve_bond_bonuses
from backend.services.turn_service import absolute_hour
from backend.utils.numbers import safe_float

MAX_SHARED_SCENES = 20


def _boundary_reason(character: Dict[str, Any], npc_name: str) -> str:
    boundaries = character.get("relationship_boundaries")
    if not isinstance(boundaries, dict):
        return ""
    entry = boundaries.get(npc_name)
    if not isinstance(entry, dict):
        return ""
    if safe_float(entry.get("cooldown_until_hour"), -1.0) >= absolute_hour(character):
        return f"{npc_name}想独处一会儿，改日再约吧。"
    return ""


def _npc_exists_in_world(character: Dict[str, Any], npc_name: str) -> bool:
    """Return True if ``npc_name`` exists in the NPC registry or current save's custom_npcs."""
    if not npc_name:
        return False
    for custom in (character.get("custom_npcs") or []):
        if isinstance(custom, dict):
            raw_name = str(custom.get("name") or "").strip()
            if raw_name and canonical_npc_name(raw_name) == npc_name:
                return True
    try:
        _, id_by_name, *_ = npc_registry()
        if npc_name in id_by_name:
            return True
    except Exception:
        pass
    return False


def _npc_is_unavailable(character: Dict[str, Any], npc_name: str) -> bool:
    """Return True if the NPC is missing, dead, inactive, or in a boundary cooldown."""
    if not npc_name or not _npc_exists_in_world(character, npc_name):
        return True
    if _boundary_reason(character, npc_name):
        return True
    for custom in (character.get("custom_npcs") or []):
        if isinstance(custom, dict) and custom.get("name") == npc_name and (
            custom.get("dead") or custom.get("active") is False
        ):
            return True
    try:
        by_id, id_by_name, *_ = npc_registry()
        npc_id = id_by_name.get(npc_name)
        record = by_id.get(npc_id) if npc_id else None
        if isinstance(record, dict) and (record.get("dead") or record.get("active") is False):
            return True
    except Exception:
        pass
    return False


def _npc_home_scene(character: Dict[str, Any], npc_name: str) -> str:
    """Resolve an NPC's canonical home location name if known."""
    from backend.services.npc_schedule_service import resolve_location_name

    for custom in (character.get("custom_npcs") or []):
        if isinstance(custom, dict) and custom.get("name") == npc_name:
            raw = custom.get("location_name") or custom.get("location_id") or ""
            if raw:
                return resolve_location_name(str(raw))
    try:
        by_id, id_by_name, *_ = npc_registry()
        npc_id = id_by_name.get(npc_name)
        record = by_id.get(npc_id) if npc_id else None
        if isinstance(record, dict):
            raw = record.get("location_name") or record.get("location_id") or ""
            if raw:
                return resolve_location_name(str(raw))
    except Exception:
        pass
    return ""


def get_active_companion(character: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return live-validated active companion metadata, or None if absent/ineligible."""
    if not isinstance(character, dict):
        return None
    raw = character.get("travel_companion")
    if not isinstance(raw, dict):
        return None
    raw_name = str(raw.get("npc_name") or "").strip()
    if not raw_name:
        return None
    name = canonical_npc_name(raw_name)
    if _npc_is_unavailable(character, name):
        return None
    bond = resolve_bond_bonuses(character, name)
    mult = int(bond.get("multiplier") or 0)
    if mult < 1:
        return None
    shared_raw = raw.get("shared_scenes")
    shared_scenes = (
        [str(s).strip() for s in shared_raw if isinstance(s, str) and s.strip()][-MAX_SHARED_SCENES:]
        if isinstance(shared_raw, list)
        else []
    )
    trips = raw.get("trips_together")
    trips_count = max(0, int(trips)) if isinstance(trips, int | float) and not isinstance(trips, bool) else 0
    invited_at = raw.get("invited_at")
    invited_hour = float(invited_at) if isinstance(invited_at, int | float) and not isinstance(invited_at, bool) else 0.0
    return {
        "npc_name": name,
        "stage": str(bond.get("stage") or "挚友"),
        "tier": str(bond.get("tier") or "top"),
        "multiplier": mult,
        "score": float(bond.get("score") or 0.0),
        "invited_at": invited_hour,
        "invited_scene": str(raw.get("invited_scene") or ""),
        "trips_together": trips_count,
        "shared_scenes": shared_scenes,
        "fatigue_reduction": mult,
        "pollution_buffer": float(mult),
    }


def is_active_companion(character: Optional[Dict[str, Any]], npc_name: str) -> bool:
    """Fast check used by NPC schedule placement so companions never ghost at origin."""
    if not isinstance(character, dict) or not npc_name:
        return False
    raw = character.get("travel_companion")
    if not isinstance(raw, dict):
        return False
    raw_name = str(raw.get("npc_name") or "").strip()
    if not raw_name:
        return False
    target = canonical_npc_name(npc_name)
    if canonical_npc_name(raw_name) != target:
        return False
    comp = get_active_companion(character)
    return bool(comp and comp["npc_name"] == target)


def companion_summary(character: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Bounded HUD/Atlas summary for the currently active traveling companion."""
    comp = get_active_companion(character)
    if not comp:
        return None
    mult = comp["multiplier"]
    return {
        "npc_name": comp["npc_name"],
        "stage": comp["stage"],
        "tier": comp["tier"],
        "multiplier": mult,
        "trips_together": comp["trips_together"],
        "invited_scene": comp["invited_scene"],
        "shared_scenes": list(comp["shared_scenes"]),
        "fatigue_reduction": mult,
        "pollution_buffer": float(mult),
        "protection_summary": f"旅途疲劳 −{mult} · 污染防护 −{mult}",
        "summary": (
            f"{comp['npc_name']}（{comp['stage']} · {mult}x 同行）："
            f"旅途疲劳 −{mult}、污染防护 −{mult}"
        ),
    }


def companion_eligibility(
    character: Dict[str, Any],
    npc_name: str,
    *,
    present_names: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Check whether ``npc_name`` can currently be invited as a traveling companion."""
    name = canonical_npc_name(str(npc_name or "").strip())
    if not name:
        return {"eligible": False, "npc_name": "", "reason": "请指定要邀请同行的人物。"}
    bond = resolve_bond_bonuses(character, name)
    mult = int(bond.get("multiplier") or 0)
    if mult < 1:
        return {
            "eligible": False,
            "npc_name": name,
            "bond": bond,
            "reason": f"需先与{name}达到「挚友」（≥88）或「挚爱」（≥96）羁绊，方可邀请结伴同行。",
        }
    reason = _boundary_reason(character, name)
    if reason:
        return {"eligible": False, "npc_name": name, "bond": bond, "reason": reason}
    if _npc_is_unavailable(character, name):
        return {"eligible": False, "npc_name": name, "bond": bond, "reason": f"{name}此刻无法同行。"}
    if present_names is not None and name not in present_names:
        return {
            "eligible": False,
            "npc_name": name,
            "bond": bond,
            "reason": f"{name}此刻不在当前地点，请先找到她再当面邀请同行。",
        }
    return {"eligible": True, "npc_name": name, "bond": bond, "reason": ""}


def invite_companion(
    character: Dict[str, Any],
    npc_name: str,
    *,
    present_names: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Server-authoritatively set an eligible present high-bond NPC as the active companion."""
    status = character.get("status") or {}
    if status.get("is_dead"):
        raise ValueError("当前处于重伤昏迷状态，请先接受救护休养后再邀请同行。")
    if (character.get("active_duel") or {}).get("status") == "active":
        raise ValueError("当前正处于符卡对决中，请先结束对决再调整同行同伴。")

    here = str(status.get("current_scene") or "博丽神社")
    if present_names is None:
        from backend.services.world_economy_service import _scene_present_npc_names

        present_names = _scene_present_npc_names(character, here)

    check = companion_eligibility(character, npc_name, present_names=present_names)
    if not check["eligible"]:
        raise ValueError(check["reason"])

    name = check["npc_name"]
    bond = check["bond"]
    mult = int(bond["multiplier"])
    previous = get_active_companion(character)
    now = absolute_hour(character)

    if previous and previous["npc_name"] == name:
        return {
            "changed": False,
            "companion": companion_summary(character),
            "note": f"{name}（{bond['stage']}）已经在与你结伴同行。",
        }

    character["travel_companion"] = {
        "npc_name": name,
        "invited_at": now,
        "invited_scene": here,
        "trips_together": 0,
        "shared_scenes": [here],
    }
    swap_prefix = f"与{previous['npc_name']}暂别后，" if previous else ""
    tier_text = "双倍挚爱护持" if mult >= 2 else "挚友结伴护持"
    note = (
        f"〔结伴同行〕{swap_prefix}在{here}邀得{name}（{bond['stage']} · {mult}x）结伴同行。"
        f"{tier_text}生效：行旅疲劳 −{mult}、污染防护 −{mult}。"
    )
    return {
        "changed": True,
        "previous": previous["npc_name"] if previous else None,
        "companion": companion_summary(character),
        "note": note,
    }


def dismiss_companion(character: Dict[str, Any]) -> Dict[str, Any]:
    """Dismiss the currently active traveling companion (idempotent if none)."""
    previous = get_active_companion(character)
    had_raw = character.get("travel_companion") is not None
    character["travel_companion"] = None
    if not previous:
        return {
            "changed": had_raw,
            "previous": None,
            "companion": None,
            "note": "当前没有结伴同行的同伴。",
        }
    here = str((character.get("status") or {}).get("current_scene") or "博丽神社")
    return {
        "changed": True,
        "previous": previous["npc_name"],
        "companion": None,
        "note": f"〔暂别同行〕在{here}与{previous['npc_name']}挥手暂别，各自安顿行程。",
    }


def companion_waymark_links(character: Dict[str, Any], npc_name: str) -> Dict[str, List[str]]:
    """Inspect waymark shortcuts, sites, and tea tables associated with ``npc_name``."""
    info: Dict[str, List[str]] = {"roads": [], "scenes": [], "tables": []}
    try:
        from backend.services.waymarks import ledger, tables as wm_tables

        book = ledger.read(character)
    except Exception:
        return info
    for ref, rec in book.items():
        mark = ledger.KNOWN.get(ref)
        if not mark:
            continue
        road = ledger.route(mark, rec["pick"])
        if road.guest != npc_name:
            continue
        if "link" in rec:
            info["roads"].append(road.title)
            for sc in (mark.scene, road.destination):
                if sc not in info["scenes"]:
                    info["scenes"].append(sc)
        if "table" in rec:
            seat = wm_tables.sign(ref, rec)
            if seat["scene"] not in info["scenes"]:
                info["scenes"].append(seat["scene"])
            if seat.get("opened"):
                info["tables"].append(f"{seat['scene']}「{seat['name']}」")
    return info


def record_companion_arrival(
    character: Dict[str, Any],
    target: str,
    *,
    link: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Update companion travel memory on arrival and craft an exclusive 挚爱 echo when earned."""
    comp = get_active_companion(character)
    if not comp:
        return None
    raw = character.get("travel_companion")
    if not isinstance(raw, dict):
        return None

    name = comp["npc_name"]
    mult = comp["multiplier"]
    raw["trips_together"] = comp["trips_together"] + 1
    scenes = list(comp["shared_scenes"])
    if not scenes or scenes[-1] != target:
        scenes.append(target)
    raw["shared_scenes"] = scenes[-MAX_SHARED_SCENES:]

    beloved_echo = ""
    if mult >= 2:
        wm_info = companion_waymark_links(character, name)
        home = _npc_home_scene(character, name)
        if isinstance(link, dict) and link.get("guest") == name:
            beloved_echo = (
                f"并肩走过曾与{name}一同铺就的「{link['title']}」，"
                f"她轻轻挽住你的衣袖，笑着说这条路如今只为你们留着灯。"
            )
        elif target in wm_info["scenes"]:
            beloved_echo = (
                f"与{name}重回曾一起记下风物的{target}，"
                "旧日路牌旁的墨迹依旧温热，她低声约定下一次还要一起走更远。"
            )
        elif home and target == home:
            beloved_echo = (
                f"与{name}并肩回到{target}，檐下风铃轻响，"
                "她替你拂去衣角微尘，把这一程的风景都收进了心里。"
            )

    return {
        "npc_name": name,
        "stage": comp["stage"],
        "tier": comp["tier"],
        "multiplier": mult,
        "trips_together": raw["trips_together"],
        "beloved_echo": beloved_echo,
    }
