# backend/routes/location.py
# 地点管理相关路由

import json
import logging
import re
import threading
from typing import Optional
from fastapi import APIRouter, HTTPException
from backend.world_manager import (
    _atomic_json_write,
    get_locations_dir,
    get_npcs_dir,
)
from backend.location_manager import get_location_manager

from backend.routes.journal_actions import JournalCommand, record_page
from backend.services.character_commands import serialize_character_access
from backend.services.npc_identity_service import load_npc_document

router = APIRouter()
logger = logging.getLogger(__name__)
_NPC_INDEX_LOCK = threading.Lock()
_SAFE_NPC_ID_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,80}$")


@router.get("/locations/tree")  # 移除 /ghost 前缀
def get_locations_tree(character_id: str, chapter_index: int = 1):
    """获取地点树。所有地点自由开放，unlocked_locations 仅作为到访记录。"""
    from backend.routes.character import load_character
    
    character = load_character(character_id)
    unlocked_locations = character.get("unlocked_locations", {}) if character else {}
    
    unlocked_names = list(unlocked_locations.keys())
    logger.info(f"已到访地点名称: {unlocked_names}")
    
    lm = get_location_manager(get_locations_dir())
    all_locations = lm.get_all_locations()
    
    location_info = {}
    for loc_id, loc in all_locations.items():
        if hasattr(loc, 'name'):
            name = loc.name
            loc_type = loc.type
            parent = loc.parent
            icon = loc.icon
            description = loc.description
        else:
            name = loc.get('name')
            loc_type = loc.get('type')
            parent = loc.get('parent')
            icon = loc.get('icon', '📍')
            description = loc.get('description', '')
        
        location_info[name] = {
            "id": loc_id,
            "type": loc_type,
            "parent": parent,
            "icon": icon,
            "description": description,
            "danger_level": getattr(loc, "metadata", {}).get("danger_level", "未知") if hasattr(loc, "metadata") else loc.get("danger_level", "未知"),
            "danger_note": getattr(loc, "metadata", {}).get("danger_note", "") if hasattr(loc, "metadata") else loc.get("danger_note", ""),
            "main_rewards": getattr(loc, "metadata", {}).get("main_rewards", "") if hasattr(loc, "metadata") else loc.get("main_rewards", "")
        }

    # 合并当前存档私有的动态探索地点（不污染其他存档与全局 location_dynamic.json）
    for custom in (character.get("custom_locations") or [] if isinstance(character, dict) else []):
        if not isinstance(custom, dict):
            continue
        cname = str(custom.get("name") or "").strip()
        if not cname or cname in location_info:
            continue
        location_info[cname] = {
            "id": str(custom.get("id") or cname),
            "type": "scene",
            "parent": custom.get("parent"),
            "icon": custom.get("icon", "📍"),
            "description": custom.get("description", ""),
            "danger_level": custom.get("danger_level", "未知"),
            "danger_note": custom.get("danger_note", ""),
            "main_rewards": custom.get("main_rewards", ""),
        }
    
    regions = {}
    for name, info in location_info.items():
        if info["type"] == "region":
            regions[name] = info
    
    if not regions:
        regions = {"可探索区域": {"id": "default", "icon": "📍"}}
    
    tree = []
    placed_scenes = set()
    for region_name, region_info in regions.items():
        region_tree = {
            "id": region_info.get("id"),
            "name": region_name,
            "icon": region_info.get("icon", "📁"),
            "locations": []
        }
        
        for loc_name, loc_info in location_info.items():
            if loc_info["type"] != "scene":
                continue
            
            parent_name = loc_info.get("parent")
            if parent_name == region_name or (parent_name and parent_name == region_info.get("id")):
                visit_record = unlocked_locations.get(loc_name, {})
                region_tree["locations"].append({
                    "id": loc_info["id"],
                    "name": loc_name,
                    "description": loc_info.get("description", ""),
                    "icon": loc_info.get("icon", "📍"),
                    "danger_level": loc_info.get("danger_level", "未知"),
                    "danger_note": loc_info.get("danger_note", ""),
                    "main_rewards": loc_info.get("main_rewards", ""),
                    "visited": loc_name in unlocked_locations,
                    "unlock_status": visit_record.get("status", "open")
                })
                placed_scenes.add(loc_name)
        
        if region_tree["locations"]:
            tree.append(region_tree)

    orphan_locations = []
    for loc_name, loc_info in location_info.items():
        if loc_info["type"] == "scene" and loc_name not in placed_scenes:
            visit_record = unlocked_locations.get(loc_name, {})
            orphan_locations.append({
                "id": loc_info["id"],
                "name": loc_name,
                "description": loc_info.get("description", ""),
                "icon": loc_info.get("icon", "📍"),
                "danger_level": loc_info.get("danger_level", "未知"),
                "danger_note": loc_info.get("danger_note", ""),
                "main_rewards": loc_info.get("main_rewards", ""),
                "visited": loc_name in unlocked_locations,
                "unlock_status": visit_record.get("status", "open"),
            })
    if orphan_locations:
        tree.append({
            "id": "custom_discovered",
            "name": "探索发现",
            "icon": "🧭",
            "locations": orphan_locations,
        })
    
    logger.info(f"📍 返回地点树: {len(tree)} 个区域")
    return {"tree": tree}


@router.get("/locations/all")  # 移除 /ghost 前缀
def get_all_locations_endpoint(character_id: Optional[str] = None):
    """获取所有地点（用于前端构建地点树；传入 character_id 时合并存档私有探索地点）"""
    from backend.routes.character import load_character

    return _location_catalog(load_character(character_id) if character_id else None)


@router.get("/locations/atlas")
def get_travel_atlas(character_id: str):
    from backend.routes.character import load_character
    from backend.services.storage_paths import require_identifier
    from backend.services.travel_atlas import travel_atlas

    character = load_character(require_identifier(character_id))
    if not character:
        raise HTTPException(404, detail="角色不存在")
    return travel_atlas(character, _location_catalog(character))


@router.post("/locations/wait")
async def wait_at_current_scene(request: JournalCommand):
    import uuid
    from datetime import datetime
    from backend.services.travel_atlas import travel_atlas
    from backend.services.world_economy_service import wait_in_place

    class StaleMap(ValueError):
        pass

    def settle(character, *, revision, epoch, tasks):
        if revision != character.get("state_revision", 0) or epoch != str(character.get("timeline_epoch") or ""):
            raise StaleMap("行程已变化，请核对时刻后再等候。")
        note = wait_in_place(character, tasks)
        line = {
            "message_id": uuid.uuid4().hex, "role": "system", "speaker": "行旅记", "content": note,
            "scene": (character.get("status") or {}).get("current_scene") or "博丽神社",
            "timestamp": datetime.now().isoformat(), "is_dead": False,
        }
        character.setdefault("conversation_history", []).append(line)
        return {"revision": revision + 1, "entry": line, "note": note}

    return await record_page(
        request, namespace="atlas_wait", view=lambda c: travel_atlas(c, _location_catalog(c)),
        settle=settle, with_tasks=True, conflict=StaleMap,
    )


def _location_catalog(character):
    lm = get_location_manager(get_locations_dir())
    all_locations = lm.get_all_locations()

    regions = []
    scenes = []
    region_ids = set()
    scene_names = set()

    for loc_id, loc in all_locations.items():
        if hasattr(loc, 'type'):
            loc_type = loc.type
            name = loc.name
            parent = loc.parent
            icon = loc.icon
            description = loc.description
        else:
            loc_type = loc.get('type')
            name = loc.get('name')
            parent = loc.get('parent')
            icon = loc.get('icon', '📍')
            description = loc.get('description', '')

        if loc_type == 'region':
            region_ids.add(loc_id)
            regions.append({
                "id": loc_id,
                "name": name,
                "icon": icon,
                "description": description
            })
        else:
            scene_names.add(name)
            scenes.append({
                "id": loc_id,
                "name": name,
                "parent": parent,
                "icon": icon,
                "description": description,
                "danger_level": loc.metadata.get("danger_level", "未知") if hasattr(loc, "metadata") else loc.get("danger_level", "未知"),
                "danger_note": loc.metadata.get("danger_note", "") if hasattr(loc, "metadata") else loc.get("danger_note", ""),
                "main_rewards": loc.metadata.get("main_rewards", "") if hasattr(loc, "metadata") else loc.get("main_rewards", "")
            })

    if isinstance(character, dict):
        custom_list = character.get("custom_locations") or []
        added_orphan = False
        for custom in custom_list:
            if not isinstance(custom, dict):
                continue
            cname = str(custom.get("name") or "").strip()
            if not cname or cname in scene_names:
                continue
            parent_id = custom.get("parent")
            if not parent_id or parent_id not in region_ids:
                parent_id = "custom_discovered"
                added_orphan = True
            scene_names.add(cname)
            scenes.append({
                "id": str(custom.get("id") or cname),
                "name": cname,
                "parent": parent_id,
                "icon": custom.get("icon", "📍"),
                "description": custom.get("description", ""),
                "danger_level": custom.get("danger_level", "未知"),
                "danger_note": custom.get("danger_note", ""),
                "main_rewards": custom.get("main_rewards", ""),
            })
        if added_orphan and "custom_discovered" not in region_ids:
            regions.append({
                "id": "custom_discovered",
                "name": "探索发现",
                "icon": "🧭",
                "description": "探索途中发现的隐秘去处",
            })

    return {"regions": regions, "locations": scenes}


@router.get("/locations/by_name/{location_name}")  # 移除 /ghost 前缀
def get_location_by_name(location_name: str):
    """根据名称获取地点信息"""
    logger.info(f"🔍 获取地点信息: {location_name}")
    
    lm = get_location_manager(get_locations_dir())
    location = lm.get_location_by_name(location_name)
    if location:
        if hasattr(location, 'id'):
            return {
                "id": location.id,
                "name": location.name,
                "description": location.description,
                "icon": location.icon,
                "parent": location.parent,
                "danger_level": location.metadata.get("danger_level", "未知"),
                "danger_note": location.metadata.get("danger_note", ""),
                "main_rewards": location.metadata.get("main_rewards", "")
            }
        return {
            "id": location.get("id"),
            "name": location.get("name"),
            "description": location.get("description", ""),
            "icon": location.get("icon", "📍"),
            "parent": location.get("parent"),
            "danger_level": location.get("danger_level", "未知"),
            "danger_note": location.get("danger_note", ""),
            "main_rewards": location.get("main_rewards", "")
        }
    
    return {
        "id": location_name,
        "name": location_name,
        "description": f"在{location_name}发现的地点",
        "icon": "📍",
        "parent": None
    }


from backend.models.requests import AddNpcRequest, CustomNpcManageRequest, TravelRequest, UpdateSceneRequest


def _sanitize_avatar_url(raw_url) -> str:
    if raw_url is None:
        return ""
    url = str(raw_url).strip()
    if not url:
        return ""
    if len(url) > 512:
        raise HTTPException(status_code=400, detail="头像地址过长")
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise HTTPException(status_code=400, detail="头像地址包含非法空白或控制字符")
    if url.startswith("/"):
        if url.startswith("//") or ".." in url or "\\" in url:
            raise HTTPException(status_code=400, detail="头像地址格式无效")
        return url
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return url
    raise HTTPException(status_code=400, detail="头像地址仅允许站内相对路径或 http(s) 链接")


def _normalize_custom_npc_entry(raw_npc: dict, *, scope: str = "save") -> dict:
    if not isinstance(raw_npc, dict):
        raise HTTPException(status_code=400, detail="缺少有效的 npc 数据")
    name = str(raw_npc.get("name") or "").strip()
    if not name or len(name) > 60:
        raise HTTPException(status_code=400, detail="NPC 名称不能为空且不超过 60 字")
    npc_id = str(raw_npc.get("id") or f"npc_custom_{name}").strip()
    if ".." in npc_id or "/" in npc_id or "\\" in npc_id or not _SAFE_NPC_ID_RE.match(npc_id):
        raise HTTPException(status_code=400, detail="NPC 标识包含非法字符")

    raw_profile = raw_npc.get("profile") if isinstance(raw_npc.get("profile"), dict) else {}
    lm = get_location_manager(get_locations_dir())
    requested_loc = str(raw_npc.get("location_id") or "博丽神社").strip()
    resolved_loc = lm.get_location_by_name(requested_loc)
    location_id = resolved_loc.id if resolved_loc and hasattr(resolved_loc, "id") else (requested_loc or "loc_hakurei")

    traits = raw_profile.get("personality_traits")
    if isinstance(traits, str):
        traits = [part.strip() for part in re.split(r"[，,、]", traits) if part.strip()]
    elif not isinstance(traits, list):
        traits = []

    profile = {
        "identity": str(raw_profile.get("identity") or "幻想乡住民").strip()[:80],
        "species": str(raw_profile.get("species") or "人类/未知").strip()[:40],
        "ability": str(raw_profile.get("ability") or "").strip()[:120],
        "faction": str(raw_profile.get("faction") or requested_loc or "博丽神社").strip()[:60],
        "spellcard_style": str(raw_profile.get("spellcard_style") or "自由弹幕").strip()[:80],
        "speech_style": str(raw_profile.get("speech_style") or "自然平和").strip()[:80],
        "description": str(raw_profile.get("description") or "").strip()[:800],
        "personality": str(raw_profile.get("personality") or "").strip()[:300],
        "personality_traits": [str(item).strip()[:30] for item in traits if str(item).strip()][:12],
        "background": str(raw_profile.get("background") or "").strip()[:1000],
        "story_hook": str(raw_profile.get("story_hook") or "").strip()[:300],
        "initial_attitude": str(raw_profile.get("initial_attitude") or "中立好奇").strip()[:80],
    }
    if raw_profile.get("imported_from"):
        profile["imported_from"] = str(raw_profile["imported_from"])[:80]
    if raw_profile.get("imported_at"):
        profile["imported_at"] = str(raw_profile["imported_at"])[:40]
    return {
        "id": npc_id,
        "name": name,
        "gender": str(raw_npc.get("gender") or "未知").strip()[:20],
        "avatar_url": _sanitize_avatar_url(raw_npc.get("avatar_url")),
        "profile": profile,
        "location_id": location_id,
        "active": bool(raw_npc.get("active", True)),
        "dead": bool(raw_npc.get("dead", False)),
        "custom_scope": scope,
    }


@router.post("/travel")
async def travel_to_location(request: TravelRequest):
    """无阻塞地点移动：轻耗时与疲劳结算、对决撤离处理及世界/异变状态同步"""
    from backend.services.character_commands import execute_character_command
    from backend.services.world_economy_service import perform_travel

    character_id = request.character_id.strip()
    target_scene = str(request.target_scene or "").strip()
    fingerprint = {"command": "travel", "character_id": character_id, "target_scene": target_scene}
    if request.waymark is not None:
        fingerprint["waymark"] = request.waymark
    if request.plan:
        fingerprint.update(plan=request.plan.model_dump(), retreat_duel=request.retreat_duel)
    elif not request.retreat_duel:
        fingerprint["retreat_duel"] = False

    def change(character, tasks):
        from datetime import datetime
        import uuid

        if request.plan and not request.plan.matches(character):
            raise HTTPException(409, detail="旅途有变，请看过最新的地点与费用后再动身。")
        try:
            travel_result = perform_travel(
                character,
                target_scene,
                tasks_data=tasks,
                retreat_duel=request.retreat_duel,
                waymark=request.waymark,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if travel_result.get("moved"):
            travel_lines = [travel_result.get("travel_note") or f"〔足迹〕行至：{target_scene}"]
            sw = travel_result.get("season_weather") or {}
            if sw.get("weather"):
                travel_lines.append(f"时令天象：{sw.get('season', '')} · {sw.get('weather', '')}（{sw.get('note', '')}）")
            if travel_result.get("danger_note"):
                travel_lines.append(str(travel_result["danger_note"]))
            travel_result["message_id"] = uuid.uuid4().hex
            character.setdefault("conversation_history", []).append({
                "message_id": travel_result["message_id"],
                "role": "system",
                "speaker": "系统",
                "content": "\n".join(travel_lines),
                "scene": target_scene,
                "timestamp": datetime.now().isoformat(),
                "is_dead": False,
            })
        return {"status": "ok", "travel": travel_result, "character": character}

    return await execute_character_command(
        character_id,
        request.operation_id,
        fingerprint,
        change,
        create_snapshot=False,
    )


@router.get("/npcs/all")
def get_all_npcs(character_id: str = None):
    """获取当前世界的所有 NPC 列表（含当前存档专属自定义 NPC，严格跨存档隔离）"""
    npc_index_path = get_npcs_dir() / "npc_index.json"
    result_npcs = []
    if npc_index_path.exists():
        try:
            npc_index = load_npc_document(npc_index_path)
            npcs_list = npc_index.get("npcs", []) if isinstance(npc_index, dict) else []
            if isinstance(npcs_list, list):
                result_npcs.extend(item for item in npcs_list if isinstance(item, dict))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read all NPCs: %s", type(exc).__name__)
    if character_id:
        from backend.world_manager import load_character
        character = load_character(character_id)
        if isinstance(character, dict):
            seen = {item.get("name") for item in result_npcs}
            for custom in (character.get("custom_npcs") or []):
                if isinstance(custom, dict) and custom.get("name") and custom.get("name") not in seen:
                    result_npcs.append(custom)
                    seen.add(custom.get("name"))
    return {"npcs": result_npcs}


@router.post("/add_npc")
async def add_npc_endpoint(request: AddNpcRequest):
    """添加自定义 NPC：提供 character_id 时写入存档私有 custom_npcs；显式请求 save 且缺 character_id 时拒绝，禁止静默污染全局名册"""
    if request.scope == "save" and not (request.character_id or "").strip():
        raise HTTPException(
            status_code=400,
            detail="保存为存档专属人物前请先选择目标存档，或显式选择写入全局世界名册",
        )
    use_save_scope = bool((request.character_id or "").strip() and request.scope != "global")
    new_npc = _normalize_custom_npc_entry(request.npc, scope="save" if use_save_scope else "global")

    if use_save_scope:
        from backend.services.character_commands import execute_character_command

        def change(character, tasks):
            customs = character.setdefault("custom_npcs", [])
            if any(isinstance(item, dict) and (item.get("id") == new_npc["id"] or item.get("name") == new_npc["name"]) for item in customs):
                raise HTTPException(status_code=409, detail=f"人物「{new_npc['name']}」已在本存档名册中")
            if len(customs) >= 40:
                raise HTTPException(status_code=400, detail="单个存档最多保留 40 名自定义 NPC")
            customs.append(new_npc)
            return {"status": "ok", "scope": "save", "npc": new_npc, "custom_npcs": customs}

        return await execute_character_command(
            request.character_id,
            None,
            {"command": "add_npc", "npc_id": new_npc["id"], "name": new_npc["name"]},
            change,
        )

    npc_index_path = get_npcs_dir() / "npc_index.json"
    with _NPC_INDEX_LOCK:
        if npc_index_path.exists():
            try:
                npc_index = load_npc_document(npc_index_path)
            except (OSError, json.JSONDecodeError):
                npc_index = {"npcs": []}
        else:
            npc_index = {"npcs": []}
        npcs_list = npc_index.setdefault("npcs", [])
        if any(isinstance(item, dict) and (item.get("id") == new_npc["id"] or item.get("name") == new_npc["name"]) for item in npcs_list):
            raise HTTPException(status_code=409, detail=f"人物「{new_npc['name']}」已在名册中")
        npcs_list.append(new_npc)
        _atomic_json_write(npc_index_path, npc_index)
    return {"status": "ok", "scope": "global", "npc": new_npc}


@router.post("/custom_npcs")
async def manage_custom_npcs(request: CustomNpcManageRequest):
    """管理存档级自定义 NPC（新增/编辑/删除/批量导入，严格隔离于当前存档）"""
    from backend.services.character_commands import execute_character_command

    def change(character, tasks):
        customs = character.setdefault("custom_npcs", [])
        if not isinstance(customs, list):
            customs = []
            character["custom_npcs"] = customs
        if request.action == "delete":
            target_id = str(request.npc_id or "").strip()
            removed = [
                item for item in customs
                if isinstance(item, dict) and (item.get("id") == target_id or item.get("name") == target_id)
            ]
            if not removed:
                raise HTTPException(status_code=404, detail="未找到该自定义人物")
            character["custom_npcs"] = [
                item for item in customs
                if not (isinstance(item, dict) and (item.get("id") == target_id or item.get("name") == target_id))
            ]
            from backend.services.npc_identity_service import canonical_npc_name

            removed_names = {
                canonical_npc_name(str(item.get("name") or "").strip())
                for item in removed
                if item.get("name")
            }
            comp = character.get("travel_companion")
            if isinstance(comp, dict):
                comp_name = canonical_npc_name(str(comp.get("npc_name") or "").strip())
                if comp_name and comp_name in removed_names:
                    from backend.services.companion_service import get_active_companion

                    if get_active_companion(character) is None:
                        character["travel_companion"] = None
            return {"status": "ok", "custom_npcs": character["custom_npcs"]}

        if request.action == "import":
            imported = 0
            for raw in request.npcs[:20]:
                entry = _normalize_custom_npc_entry(raw, scope="save")
                idx = next((i for i, item in enumerate(customs) if isinstance(item, dict) and (item.get("id") == entry["id"] or item.get("name") == entry["name"])), None)
                if idx is not None:
                    customs[idx] = entry
                elif len(customs) < 40:
                    customs.append(entry)
                imported += 1
            return {"status": "ok", "imported": imported, "custom_npcs": customs}

        if not request.npc:
            raise HTTPException(status_code=400, detail="缺少 npc 数据")
        entry = _normalize_custom_npc_entry(request.npc, scope="save")
        idx = next((i for i, item in enumerate(customs) if isinstance(item, dict) and (item.get("id") == entry["id"] or item.get("name") == entry["name"])), None)
        if idx is not None:
            customs[idx] = entry
        else:
            if len(customs) >= 40:
                raise HTTPException(status_code=400, detail="单个存档最多保留 40 名自定义 NPC")
            customs.append(entry)
        return {"status": "ok", "npc": entry, "custom_npcs": customs}

    return await execute_character_command(
        request.character_id,
        request.operation_id,
        request.model_dump(exclude={"operation_id"}),
        change,
    )


@router.get("/npcs/by_scene/{scene_name}")  # 移除 /ghost 前缀
def get_npcs_by_scene(scene_name: str, character_id: str = None):
    """获取指定场景的 NPC 列表（含当前存档专属 custom_npcs）"""
    logger.debug("Loading NPCs for scene %s", scene_name)
    
    lm = get_location_manager(get_locations_dir())
    location = lm.get_location_by_name(scene_name)
    location_id = location.id if location and hasattr(location, 'id') else scene_name
    candidate_location_ids = {scene_name, location_id}
    all_locations = lm.get_all_locations()
    for loc_id, loc in all_locations.items():
        loc_name = loc.name if hasattr(loc, 'name') else loc.get("name")
        loc_parent = loc.parent if hasattr(loc, 'parent') else loc.get("parent")
        loc_type = loc.type if hasattr(loc, 'type') else loc.get("type")
        if loc_name == scene_name or loc_id == scene_name:
            candidate_location_ids.add(loc_id)
            candidate_location_ids.add(loc_name)
            if loc_type == "region":
                for child_id, child in all_locations.items():
                    child_parent = child.parent if hasattr(child, 'parent') else child.get("parent")
                    if child_parent == loc_id:
                        candidate_location_ids.add(child_id)
        if loc_parent == scene_name:
            candidate_location_ids.add(loc_id)
    
    from backend.world_manager import get_npcs_dir
    npc_index_path = get_npcs_dir() / "npc_index.json"
    npcs = []
    
    if npc_index_path.exists():
        try:
            npc_index = load_npc_document(npc_index_path)
            
            if not isinstance(npc_index, dict):
                logger.warning("NPC index is not an object")
                return {"npcs": []}
            
            npcs_list = list(npc_index.get("npcs", []) if isinstance(npc_index.get("npcs", []), list) else [])
            character = None
            if character_id:
                from backend.world_manager import load_character
                character = load_character(character_id)
                if isinstance(character, dict):
                    seen_names = {item.get("name") for item in npcs_list if isinstance(item, dict)}
                    for custom in (character.get("custom_npcs") or []):
                        if isinstance(custom, dict) and custom.get("name") not in seen_names:
                            npcs_list.append(custom)
                            seen_names.add(custom.get("name"))
            
            for idx, npc in enumerate(npcs_list):
                try:
                    if not isinstance(npc, dict):
                        logger.debug("Skipping malformed NPC at index %s", idx)
                        continue
                    
                    npc_loc_id = npc.get("location_id")
                    match = False
                    if npc_loc_id in candidate_location_ids or location and hasattr(location, 'parent') and npc_loc_id == location.parent:
                        match = True
                    
                    if match:
                        npcs.append(npc)
                except Exception as e:
                    logger.warning("Failed to process NPC at index %s: %s", idx, type(e).__name__)
            
            if character_id:
                from backend.services.companion_service import companion_eligibility, get_active_companion
                from backend.services.npc_schedule_service import place_scheduled_npcs
                hour = (character or {}).get("time", {}).get("current_hour", 8)
                npcs = place_scheduled_npcs(npcs_list, scene_name, hour, npcs, character, scene_ids=candidate_location_ids)
                from backend.services.outings.presentation import NAMES
                active_comp = get_active_companion(character)
                active_comp_name = active_comp["npc_name"] if active_comp else ""
                for person in npcs:
                    pname = person.get("name")
                    if pname in NAMES:
                        person["can_walk"] = True
                    if isinstance(character, dict) and pname:
                        elig = companion_eligibility(character, pname)
                        bond = elig.get("bond") or {}
                        person["can_companion"] = bool(elig.get("eligible"))
                        person["companion_tier"] = str(bond.get("tier") or "none")
                        person["companion_multiplier"] = int(bond.get("multiplier") or 0)
                        person["companion_stage"] = str(bond.get("stage") or "")
                        person["is_active_companion"] = bool(active_comp_name and pname == active_comp_name)
            npcs.sort(key=lambda n: n.get("profile", {}).get("appearance_weight", 0), reverse=True)
            logger.debug("Matched %s NPCs for %s", len(npcs), scene_name)
        except json.JSONDecodeError:
            logger.error("NPC index JSON is invalid")
            return {"npcs": []}
        except Exception:
            logger.exception("Failed to load NPC index")
            return {"npcs": []}
    else:
        logger.warning("NPC index does not exist: %s", npc_index_path)
    
    return {"npcs": npcs}


@router.post("/update_scene")  # 移除 /ghost 前缀
@serialize_character_access
def update_scene(request: UpdateSceneRequest):
    """更新角色场景"""
    from backend.routes.character import load_character, save_character
    from datetime import datetime
    
    character_id = request.character_id
    scene = request.scene
    
    if not character_id or not scene:
        raise HTTPException(status_code=400, detail="需要提供 character_id 和 scene")
    
    character = load_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    if (character.get("status") or {}).get("is_dead") is True:
        raise HTTPException(
            status_code=409,
            detail="角色当前处于重伤昏迷状态，无法切换场景，请先接受救护休养",
        )
    
    old_scene = character["status"].get("current_scene")
    character["status"]["current_scene"] = scene
    character["last_played"] = datetime.now().isoformat()
    
    unlocked = character.setdefault("unlocked_locations", {})
    if scene not in unlocked:
        unlocked[scene] = {
            "status": "entered",
            "first_visited": datetime.now().isoformat()
        }
    
    save_character(character_id, character)
    
    return {"status": "ok", "current_scene": scene, "old_scene": old_scene}
