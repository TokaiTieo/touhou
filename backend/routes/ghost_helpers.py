"""Extracted helper/diagnostic route logic for ghost.py (E-P1-2).

Keeps system_helper, observe_npc, test_ai, and async rate-limited test_ai_stream
out of the main turn route module while delegating via ghost.py to preserve
all existing route paths and test monkeypatch targets.
"""

import asyncio
from datetime import datetime
import json
import logging
import re
from threading import Event
from typing import Dict, List

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from backend.location_manager import get_location_manager
from backend.services.ai_service import (
    call_ai_async,
    reset_stream_context,
    set_stream_context,
)
from backend.services.npc_identity_service import canonical_npc_name, load_npc_document
from backend.services.relationship_service import get_current_relationships
from backend.utils.json_utils import clean_json_response
from backend.utils.logging_config import safe_error_detail

logger = logging.getLogger(__name__)


def _extract_helper_keywords(text: str) -> List[str]:
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    tokens = []
    for segment in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_]{2,}", cleaned):
        if segment not in tokens:
            tokens.append(segment)
        if re.fullmatch(r"[\u4e00-\u9fff]{4,}", segment):
            for idx in range(0, min(len(segment) - 1, 8), 2):
                chunk = segment[idx:idx + 2]
                if len(chunk) == 2 and chunk not in tokens:
                    tokens.append(chunk)
    return tokens[:24]


def select_compact_helper_context(
    query: str,
    current_scene: str,
    locations_data,
    npcs_data,
    active_tasks: List[Dict],
    current_relationships: str,
) -> tuple[List[Dict], List[Dict]]:
    """Retrieve compact Top-5 locations and Top-8 NPC cards relevant to the query."""
    query_tokens = _extract_helper_keywords(query)
    task_text = " ".join(f"{t.get('name', '')} {t.get('description', '')}" for t in (active_tasks or []))
    context_tokens = _extract_helper_keywords(f"{current_scene} {task_text} {current_relationships}")
    query_lower = str(query or "").lower()
    scene_str = str(current_scene or "").strip()

    if isinstance(locations_data, dict):
        loc_list = locations_data.get("locations") or []
    elif isinstance(locations_data, list):
        loc_list = locations_data
    else:
        loc_list = []

    scored_locs = []
    current_connected = set()
    for loc in loc_list:
        if not isinstance(loc, dict):
            continue
        name = str(loc.get("name") or "")
        if scene_str and (name == scene_str or scene_str in name):
            for adj in loc.get("connected_locations") or []:
                current_connected.add(str(adj))
    for idx, loc in enumerate(loc_list):
        if not isinstance(loc, dict):
            continue
        name = str(loc.get("name") or "")
        loc_id = str(loc.get("id") or "")
        region = str(loc.get("region") or loc.get("parent") or "")
        desc = str(loc.get("description") or "")
        haystack = f"{name} {loc_id} {region} {desc}".lower()
        score = 0
        if scene_str and (name == scene_str or scene_str in name):
            score += 100
        if name in current_connected or loc_id in current_connected:
            score += 20
        if name and name.lower() in query_lower:
            score += 80
        for tok in query_tokens:
            if tok.lower() in haystack:
                score += 12 if tok.lower() in name.lower() else 4
        for tok in context_tokens:
            if tok.lower() in name.lower():
                score += 3
        scored_locs.append((score, -idx, {
            "id": loc_id,
            "name": name,
            "region": region,
            "description": desc[:100],
            "connected_locations": list(loc.get("connected_locations") or [])[:6],
        }))
    scored_locs.sort(key=lambda item: (item[0], item[1]), reverse=True)
    compact_locations = [item[2] for item in scored_locs[:5]]

    npc_list = npcs_data if isinstance(npcs_data, list) else []
    scored_npcs = []
    for idx, npc in enumerate(npc_list):
        if not isinstance(npc, dict):
            continue
        name = str(npc.get("name") or "")
        npc_id = str(npc.get("id") or "")
        profile = npc.get("profile") if isinstance(npc.get("profile"), dict) else {}
        location = str(npc.get("location") or npc.get("location_name") or npc.get("location_id") or "")
        species = str(profile.get("species") or npc.get("species") or "")
        ability = str(profile.get("ability") or npc.get("ability") or "")
        faction = str(profile.get("faction") or npc.get("faction") or "")
        desc = str(
            profile.get("description")
            or profile.get("personality")
            or profile.get("identity")
            or npc.get("description")
            or npc.get("personality")
            or ""
        )
        haystack = f"{name} {npc_id} {location} {species} {ability} {faction} {desc}".lower()
        score = 0
        if name and name.lower() in query_lower:
            score += 120
        if scene_str and location and (location == scene_str or scene_str in location):
            score += 45
        if name and name in str(current_relationships or ""):
            score += 25
        if name and name in task_text:
            score += 35
        for tok in query_tokens:
            tl = tok.lower()
            if tl in name.lower():
                score += 30
            elif tl in haystack:
                score += 6
        for tok in context_tokens:
            if tok.lower() in name.lower():
                score += 5
        card = {
            "id": npc_id,
            "name": name,
            "location": location,
            "species": species,
            "ability": ability[:60],
            "faction": faction,
        }
        if not ability and desc:
            card["summary"] = desc[:60]
        scored_npcs.append((score, -idx, card))
    scored_npcs.sort(key=lambda item: (item[0], item[1]), reverse=True)
    compact_npcs = [item[2] for item in scored_npcs[:8]]
    return compact_locations, compact_npcs


def format_locations_for_api(all_locations: Dict) -> Dict:
    """将 Location 对象格式化为 API 可返回的字典"""
    regions = []
    scenes = []
    for loc_id, loc in all_locations.items():
        if hasattr(loc, "type"):
            loc_type = loc.type
            name = loc.name
            parent = loc.parent
            icon = loc.icon
            description = loc.description
        else:
            loc_type = loc.get("type")
            name = loc.get("name")
            parent = loc.get("parent")
            icon = loc.get("icon", "📍")
            description = loc.get("description", "")
        if loc_type == "region":
            regions.append({"id": loc_id, "name": name, "icon": icon, "description": description})
        else:
            scenes.append({
                "id": loc_id,
                "name": name,
                "parent": parent,
                "icon": icon,
                "description": description,
            })
    return {"regions": regions, "locations": scenes}


def format_system_helper_history(history: List[Dict], max_count: int = 5) -> str:
    """格式化系统助手历史供 AI 使用"""
    if not history:
        return "（无历史记录）"
    lines = []
    for entry in history[-max_count * 2:]:
        role = "用户" if entry.get("role") == "user" else "助手"
        content = entry.get("content", "")
        lines.append(f"{role}：{content}")
    return "\n".join(lines)


async def run_system_helper(request, *, deps) -> Dict:
    """执行系统助手逻辑（通过 deps 委托以保持测试 patch 兼容）"""
    try:
        logger.info("系统助手查询: %s", str(request.query or "")[:80])
        character = deps.load_character(request.character_id) if request.character_id else None
        character_id = request.character_id

        tasks_data = {}
        active_tasks = []
        if character_id:
            tasks_data = deps.load_tasks(character_id)
            active_tasks = tasks_data.get("active_tasks", [])

        worldview = request.extra_context.get("worldview") if request.extra_context else None
        if not worldview:
            worldview = deps.get_world_worldview()
        if isinstance(worldview, str) and len(worldview) > 1600:
            worldview = worldview[:1600] + "\n...（世界观节选）"

        locations_data = request.extra_context.get("locations") if request.extra_context else None
        if not locations_data:
            lm = get_location_manager(deps.get_locations_dir())
            all_locations = lm.get_all_locations()
            locations_data = format_locations_for_api(all_locations)

        npcs_data = request.extra_context.get("npcs") if request.extra_context else None
        if not npcs_data:
            from backend.world_manager import get_npcs_dir
            npc_index_path = get_npcs_dir() / "npc_index.json"
            if npc_index_path.exists():
                npc_index = load_npc_document(npc_index_path)
                npcs_data = list(npc_index.get("npcs", []))
            else:
                npcs_data = []
            if character and isinstance(character.get("custom_npcs"), list):
                npcs_data = list(npcs_data) + [
                    n for n in character["custom_npcs"] if isinstance(n, dict)
                ]

        system_history = character.get("system_helper_history", []) if (character_id and character) else []
        history_text = format_system_helper_history(system_history[-10:] if system_history else [])
        current_relationships = get_current_relationships(character) if character else ""

        if active_tasks:
            active_tasks_text = "\n".join(
                f"- ID: {task.get('id')} | 名称: [{task.get('name')}] | 描述: {task.get('description')} | 优先级: {task.get('priority', 100)}"
                for task in active_tasks
            )
        else:
            active_tasks_text = "（无活跃任务）"

        compact_locations, compact_npcs = select_compact_helper_context(
            request.query,
            request.current_scene,
            locations_data,
            npcs_data,
            active_tasks,
            current_relationships,
        )
        sanitized_extra = {
            k: v
            for k, v in (request.extra_context or {}).items()
            if k not in ("worldview", "locations", "npcs")
        }
        all_info = {
            "name": request.player_name,
            "identity": request.player_identity,
            "current_scene": request.current_scene,
            "resources": request.resources,
            "reputation": request.reputation,
            "unlocked_locations": (request.unlocked_locations or [])[:20],
            "current_goals": request.current_goals,
            "active_tasks": active_tasks_text,
            "relationships": current_relationships,
            "extra": sanitized_extra,
        }
        prompt_template = deps.load_prompt("system_helper.txt") or "你是系统助手。{query}"

        from backend.services.turn_prompt_service import substitute_placeholders
        prompt = substitute_placeholders(prompt_template, {
            "world_setting": worldview or "",
            "all_info": json.dumps(all_info, ensure_ascii=False),
            "locations_info": json.dumps(compact_locations, ensure_ascii=False),
            "npcs_info": json.dumps(compact_npcs, ensure_ascii=False),
            "history_text": history_text,
            "query": request.query,
        })

        gm_prefix = deps.check_and_enable_gm_mode(
            character,
            request.query,
            request.character_id,
            gm_grant=request.gm_grant,
        )
        if gm_prefix:
            prompt = gm_prefix + prompt

        response = await deps.call_ai_async(prompt, temperature=0.7)
        if not response or not response.strip():
            return {
                "description": "系统助手暂时无法处理你的请求，请稍后重试。",
                "task_generated": False,
                "task": None,
                "task_data": None,
            }

        cleaned = clean_json_response(response)
        task_generated = False
        new_task = None
        try:
            result = json.loads(cleaned)
            if not isinstance(result, dict):
                description = response
            else:
                description = result.get("description", "系统助手成功处理了你的请求")
                raw_task = result.get("task") if isinstance(result.get("task"), dict) else result.get("task_data")
                if result.get("task_generated") and isinstance(raw_task, dict):
                    task_id = f"task_{datetime.now().strftime('%Y%m%d%H%M%S')}"
                    new_task = {
                        "id": task_id,
                        "name": raw_task.get("name", "未命名任务"),
                        "description": raw_task.get("description", ""),
                        "priority": deps.parse_number(raw_task.get("priority"), 100),
                        "created_at": datetime.now().isoformat(),
                    }
                    if character_id:
                        tasks_data.setdefault("active_tasks", []).append(new_task)
                        deps.save_tasks(character_id, tasks_data)
                    task_generated = True
        except json.JSONDecodeError:
            description = response

        if character_id and character:
            if "system_helper_history" not in character:
                character["system_helper_history"] = []
            character["system_helper_history"].append({
                "role": "user",
                "content": request.query,
                "timestamp": datetime.now().isoformat(),
            })
            character["system_helper_history"].append({
                "role": "assistant",
                "content": description,
                "timestamp": datetime.now().isoformat(),
            })
            if len(character["system_helper_history"]) > 40:
                character["system_helper_history"] = character["system_helper_history"][-40:]
            deps.save_character(character_id, character)

        return {
            "description": description,
            "task_generated": task_generated,
            "task": new_task,
            "task_data": new_task,
            "gm_mode": bool(character.get("gm_mode", False)) if character else False,
        }
    except Exception as exc:
        logger.warning("系统助手异常: %s", type(exc).__name__, exc_info=True)
        return {
            "description": f"系统助手遇到错误: {safe_error_detail(exc)}",
            "task_generated": False,
            "task": None,
            "task_data": None,
        }


async def run_test_ai(call_fn=call_ai_async) -> Dict:
    try:
        response = await call_fn("请回复：OK", temperature=0.5)
        if response and response.startswith("【AI调用失败】"):
            return {"success": False, "message": response}
        if response:
            return {
                "success": True,
                "message": "AI API 正常工作",
                "response_preview": response[:100],
            }
        return {"success": False, "message": "AI API 返回空响应"}
    except Exception as exc:
        logger.warning("test_ai 失败: %s", type(exc).__name__)
        return {"success": False, "message": f"AI API 调用失败: {safe_error_detail(exc)}"}


async def run_test_ai_stream(prompt: str = "请用一句话问候玩家。", call_fn=call_ai_async) -> StreamingResponse:
    """Async capacity-limited SSE probe using call_ai_async + _AI_CAPACITY."""
    queue: asyncio.Queue = asyncio.Queue()
    cancelled = Event()
    loop = asyncio.get_running_loop()

    def on_chunk(text: str):
        if text and not cancelled.is_set():
            loop.call_soon_threadsafe(queue.put_nowait, ("data", str(text)))

    async def produce():
        token = set_stream_context(on_chunk, cancelled)
        try:
            result = await call_fn(prompt, temperature=0.5, allow_stream=True)
            if result and result.startswith("【AI调用失败】"):
                await queue.put(("data", result))
        except Exception as exc:
            logger.warning("test_ai_stream 失败: %s", type(exc).__name__)
            await queue.put(("data", f"【AI调用失败】{safe_error_detail(exc)}"))
        finally:
            reset_stream_context(token)
            await queue.put(("done", ""))

    producer = asyncio.create_task(produce())

    async def event_stream():
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "done":
                    break
                safe = str(payload).replace("\r", "").replace("\n", "\\n")
                yield f"data: {safe}\n\n"
            yield "event: done\ndata: [DONE]\n\n"
        finally:
            cancelled.set()
            if not producer.done():
                producer.cancel()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


async def run_observe_npc(request: dict, *, deps) -> Dict:
    character_id = request.get("character_id")
    npc_name = canonical_npc_name(request.get("npc_name"))
    scene = request.get("scene")
    if not character_id or not npc_name:
        raise HTTPException(status_code=400, detail="缺少必要参数")

    character = deps.load_character(character_id)
    current_relationships = get_current_relationships(character) if character else ""
    worldview = deps.get_world_worldview()

    from backend.world_manager import get_npcs_dir
    npc_index_path = get_npcs_dir() / "npc_index.json"
    npc_info = ""
    candidates = []
    if npc_index_path.exists():
        npc_index = load_npc_document(npc_index_path)
        candidates.extend(npc_index.get("npcs", []))
    if character and isinstance(character.get("custom_npcs"), list):
        candidates.extend(n for n in character["custom_npcs"] if isinstance(n, dict))
    for npc in candidates:
        if npc.get("name") == npc_name or npc.get("id") == npc_name:
            profile = npc.get("profile", {}) if isinstance(npc.get("profile"), dict) else {}
            npc_info = f"- 名称：{npc.get('name')}\n"
            npc_info += f"- 身份：{profile.get('identity') or npc.get('identity') or '未知'}\n"
            npc_info += f"- 描述：{profile.get('description') or npc.get('description') or '暂无详细描述'}"
            break

    prompt_template = deps.load_prompt("observe_npc.txt") or (
        '请用 JSON 输出对 {npc_name} 的观察：{"description": "你静静地观察着{npc_name}，但没有发现什么特别之处。"}'
    )
    from backend.services.turn_prompt_service import substitute_placeholders
    prompt = substitute_placeholders(prompt_template, {
        "world_setting": worldview or "",
        "scene": scene or "",
        "npc_info": npc_info if npc_info else "（没有其他人在场）",
        "current_relationships": current_relationships if current_relationships else "（无特殊关系）",
        "npc_name": npc_name,
    })

    response = await deps.call_ai_async(prompt, temperature=0.5)
    cleaned = clean_json_response(response)
    try:
        result = json.loads(cleaned)
        if isinstance(result, dict):
            description = result.get("description", f"你静静地观察着{npc_name}，但没有发现什么特别之处。")
        else:
            description = f"你静静地观察着{npc_name}，但没有发现什么特别之处。"
    except json.JSONDecodeError:
        description = f"你静静地观察着{npc_name}，但没有发现什么特别之处。"
    return {"description": description}
