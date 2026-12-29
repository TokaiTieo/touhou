"""Compare a traveller's own manual points with their current public itinerary.

No character data, private dialogue, NPC notes or unchosen routes go to the
browser. Read this index only when the player asks for another path.
"""

from collections import OrderedDict
import copy
import threading

from backend import world_manager as storage
from backend.services.snapshot_service import load_snapshot, snapshot_signature
from backend.services.storage_paths import require_supported_save
from backend.services.turn_service import get_current_day, get_current_hour
from backend.services.waymarks import folding, ledger, marks, relay, tables
from backend.services.waymarks.places import APPROACHES

STEPS = {"seek": "已留路牌", "fold": "收到草图", "ride": "等你试走", "open": "已走过", "kept": "已重逢"}
_SNAPSHOT_CACHE_MAX = 256
_SNAPSHOT_CACHE: OrderedDict = OrderedDict()
_SNAPSHOT_CACHE_LOCK = threading.Lock()


def clear_snapshot_cache() -> None:
    with _SNAPSHOT_CACHE_LOCK:
        _SNAPSHOT_CACHE.clear()


def _label(ref, book, teams):
    record = book.get(ref)
    if not record:
        return "还没留路牌"
    road = ledger.route(ledger.KNOWN[ref], record["pick"])
    parts = [road.guest, road.title, STEPS[ledger.stage(record)]]
    if "link" in record:
        parts.insert(2, folding.MODES[record["link"]["mode"]]["label"])
    if "table" in record:
        table = tables.sign(ref, record)
        parts.append(table["scene"] + "的" + table["name"] + ("已开张" if table["opened"] else "待送"))
    if "relay" in record:
        sign = relay.arrow(ref, record)
        parts.append(sign["guest"] + "的顺风签 " + sign["start"] + "→" + sign["end"]
                     + (" 已抵达" if sign["used"] else " 待试走"))
    if ref in teams:
        first = teams[ref]
        stall = book[first]["stall"]
        other = first if first != ref else stall["partner"]
        partner = ledger.route(ledger.KNOWN[other], book[other]["pick"]).guest
        parts.append("和" + partner + ("收了合印" if "stamp" in stall else "约好合摊"))
    return " · ".join(parts)


def _outline(character):
    book = ledger.read(character)
    teams = ledger.teams(book)
    places = marks.places(character, book)
    stops = {}
    for ref, place in ledger.index(character, book, places).items():
        detail = _label(ref, book, teams)
        if place.pair:
            detail += " · 双面路牌"
        if place.scene not in stops:
            stops[place.scene] = {"id": ref, "title": place.view.title, "detail": detail}
        else:
            stops[place.scene]["detail"] += "。旧景 · " + detail
    return stops


def _compare(before, now):
    result = []
    for scene in dict.fromkeys([*now, *before]):
        a, b = before.get(scene), now.get(scene)
        if a == b:
            continue
        row = {"scene": scene, "before": a, "now": b}
        if not a:
            place = ledger.KNOWN[b["id"]]
            if place.key in APPROACHES:
                other = APPROACHES[place.key][1 - place.face]
                row["hint"] = "这次试试从" + other + "走普通路去" + scene + "。"
        result.append(row)
    return sorted(result, key=lambda r: "hint" not in r)


def _load_cached_point(path, owner):
    resolved = str(path.resolve())
    stat = path.stat()
    cache_key = (resolved, stat.st_mtime_ns, stat.st_size)
    with _SNAPSHOT_CACHE_LOCK:
        cached = _SNAPSHOT_CACHE.get(cache_key)
        if cached is not None:
            _SNAPSHOT_CACHE.move_to_end(cache_key)
            if cached["owner"] != owner:
                raise ValueError("节点与存档不符")
            return cached

    payload = load_snapshot(path.parent, path.stem)
    meta, old = payload["metadata"], payload["character"]
    if (meta.get("manual") is not True or meta.get("snapshot_id") != path.stem
            or meta.get("character_id") != owner or old.get("character_id") != owner
            or meta.get("signature") != snapshot_signature(old, payload.get("tasks"))):
        raise ValueError("节点与存档不符")
    require_supported_save(old)
    summary = {
        "owner": str(meta["character_id"]),
        "id": path.stem,
        "label": str(meta["label"])[:80],
        "created": str(meta["created_at"])[:32],
        "scene": str(old["status"]["current_scene"])[:128],
        "day": get_current_day(old),
        "hour": get_current_hour(old),
        "outline": _outline(old),
    }
    with _SNAPSHOT_CACHE_LOCK:
        stale_keys = [key for key in _SNAPSHOT_CACHE if key[0] == resolved and key != cache_key]
        for key in stale_keys:
            _SNAPSHOT_CACHE.pop(key, None)
        _SNAPSHOT_CACHE[cache_key] = summary
        _SNAPSHOT_CACHE.move_to_end(cache_key)
        while len(_SNAPSHOT_CACHE) > _SNAPSHOT_CACHE_MAX:
            _SNAPSHOT_CACHE.popitem(last=False)
    return summary


def _point(path, owner, now):
    summary = _load_cached_point(path, owner)
    return {
        "id": summary["id"],
        "label": summary["label"],
        "created": summary["created"],
        "scene": summary["scene"],
        "day": summary["day"],
        "hour": summary["hour"],
        "changes": _compare(copy.deepcopy(summary["outline"]), copy.deepcopy(now)),
    }


def _evict_deleted_snapshots(folder, live_resolved_paths):
    try:
        folder_prefix = str(folder.resolve())
    except OSError:
        return
    with _SNAPSHOT_CACHE_LOCK:
        removed = [
            key
            for key in _SNAPSHOT_CACHE
            if (key[0].startswith(folder_prefix + "/") or key[0].startswith(folder_prefix + "\\"))
            and key[0] not in live_resolved_paths
        ]
        for key in removed:
            _SNAPSHOT_CACHE.pop(key, None)


def view(character):
    owner = character["character_id"]
    folder = storage.get_character_snapshots_dir(owner, create=False)
    now = _outline(character)
    points, skipped = [], 0
    paths = list(folder.glob("manual-*.json")) if folder.exists() else []
    live_resolved = set()
    for path in paths:
        try:
            live_resolved.add(str(path.resolve()))
            points.append(_point(path, owner, now))
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
            skipped += 1
    _evict_deleted_snapshots(folder, live_resolved)
    return {"epoch": str(character.get("timeline_epoch") or ""), "revision": character.get("state_revision", 0),
            "current": character["status"]["current_scene"], "skipped": skipped,
            "points": sorted(points, key=lambda point: point["created"], reverse=True)}
