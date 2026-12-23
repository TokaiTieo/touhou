"""Producer-mode API isolated from ordinary player turn routes."""

import io
import copy
import json
import re
import zipfile
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from backend.config import DATA_DIR, DEFAULT_WORLD_ID, WORLDS_DIR
from backend.world_manager import load_character, save_character  # noqa: F401 - patched by legacy reliability tests
from backend.services.content_validation_service import (
    list_editable_content,
    read_editable_content,
    save_editable_content,
    list_content_backups,
    restore_content_backup,
    validate_editable_content,
)
from backend.services.relationship_service import ensure_relationship_progress, update_relationships
from backend.services import npc_memory_service as memory_runtime
from backend.services.turn_coordinator import turn_coordinator
from backend.services.turn_workflow import (
    get_checkpoint_metrics,
    get_workflow_diagnostic,
    workflow_enabled,
)
from backend.services.live_narrative_evaluation_service import run_live_evaluation
from backend.services.character_commands import execute_character_command
from backend.services.memory_maintenance_service import maintain_memories
from backend.services.runtime_diagnostics_service import (
    build_diagnostic_bundle,
    diagnostics_summary,
)
from backend.version import DISPLAY_VERSION
from backend.world_manager import load_tasks
from backend.world_manager import _atomic_json_write
from backend.services.storage_paths import contained_path, require_identifier
from backend.services.play_quality_service import apply_manual_reviews


router = APIRouter()


def _character(character_id: str):
    character = load_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    if not character.get("gm_mode", False):
        raise HTTPException(status_code=403, detail="需要高权限模式")
    return character


def _number(value, default=0):
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return default


@router.get("/producer_console/state")
async def state(character_id: str, memory_offset: int = 0, memory_limit: int = 8):
    character = _character(character_id)
    checkpoint_metrics = await get_checkpoint_metrics()
    memories = character.get("npc_memories", {})
    names = sorted(memories)
    offset, limit = max(0, memory_offset), max(1, min(30, memory_limit))
    selected = names[offset:offset + limit]
    return {
        "status": character.get("status", {}),
        "time": character.get("time", {}),
        "player_state": character.get("player_state", {}),
        "resources": character.get("resources", {}),
        "relationships": character.get("relationships_map", {}),
        "relationship_progress": character.get("relationship_progress", {}),
        "npc_memories": {name: memories[name][-30:] for name in selected},
        "npc_memory_summaries": {name: character.get("npc_memory_summaries", {}).get(name, "") for name in selected},
        "memory_page": {"offset": offset, "total": len(names), "limit": limit, "has_more": offset + limit < len(names)},
        "open_events": character.get("open_events", []),
        "current_goals": character.get("current_goals", []),
        "usage_stats": character.get("usage_stats", {}),
        "model_runtime": character.get("model_runtime", {}),
        "debug_last_ai": character.get("debug_last_ai", {}),
        "turn_runtime": {
            "langgraph_enabled": workflow_enabled(),
            "workflow": get_workflow_diagnostic(),
            "checkpoints": checkpoint_metrics,
            "recent_turns": turn_coordinator.recent_statuses(character_id),
        },
        "turn_diagnostics": diagnostics_summary(character),
        "memory_maintenance": character.get("memory_maintenance", {}),
    }


@router.get("/producer_console/content")
def get_content(character_id: str, path: str = ""):
    _character(character_id)
    world_root = WORLDS_DIR / DEFAULT_WORLD_ID
    if not path:
        return {"files": list_editable_content(world_root)}
    try:
        return read_editable_content(world_root, path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/producer_console/content/validate")
def validate_content(request: dict):
    _character(request.get("character_id"))
    try:
        result = validate_editable_content(
            WORLDS_DIR / DEFAULT_WORLD_ID, request.get("path"), request.get("content")
        )
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.post("/producer_console/content/save")
def save_content(request: dict):
    _character(request.get("character_id"))
    try:
        result = save_editable_content(
            WORLDS_DIR / DEFAULT_WORLD_ID,
            DATA_DIR / "content_backups" / DEFAULT_WORLD_ID,
            request.get("path"),
            request.get("content"),
        )
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result.get("saved"):
        raise HTTPException(status_code=422, detail={
            "message": "内容校验未通过，未写入文件",
            "errors": result.get("validation", {}).get("errors", []),
        })
    return result


@router.get("/producer_console/content/backups")
def content_backups(character_id: str, path: str):
    _character(character_id)
    try:
        backups = list_content_backups(
            DATA_DIR / "content_backups" / DEFAULT_WORLD_ID, path
        )
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"backups": backups}


@router.post("/producer_console/content/restore_backup")
def content_restore_backup(request: dict):
    _character(request.get("character_id"))
    try:
        result = restore_content_backup(
            WORLDS_DIR / DEFAULT_WORLD_ID,
            DATA_DIR / "content_backups" / DEFAULT_WORLD_ID,
            request.get("path"),
            request.get("backup_id"),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not result.get("restored"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/producer_console/evaluation/run")
async def run_evaluation(request: dict, http_request: Request = None):
    character = _character(request.get("character_id"))
    try:
        report = await run_live_evaluation(character, load_tasks(request.get("character_id")),
            **{key: request[key] for key in ("turn_count", "token_budget", "max_output_tokens", "price_per_million", "cost_budget") if key in request},
            cancelled=http_request.is_disconnected if http_request is not None else None)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    report["report_id"] = "live_" + uuid.uuid4().hex
    report["character_id"] = character["character_id"]
    path = DATA_DIR / "evaluations" / (report["report_id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_json_write(path, report)
    return report


@router.post("/producer_console/evaluation/review")
def review_evaluation(request: dict):
    character = _character(request.get("character_id"))
    try:
        path = contained_path(DATA_DIR / "evaluations", require_identifier(request.get("report_id")) + ".json")
    except ValueError as exc:
        raise HTTPException(422, "评测报告标识无效") from exc
    if not path.exists():
        raise HTTPException(404, "评测报告不存在")
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(422, "评测报告损坏，请重新运行隔离评测") from exc
    if not isinstance(report, dict) or not isinstance(report.get("results"), list):
        raise HTTPException(422, "评测报告格式无效")
    if report.get("character_id") != character["character_id"]:
        raise HTTPException(403, "评测报告不属于当前角色")
    try:
        apply_manual_reviews(report, request.get("reviews"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    _atomic_json_write(path, report)
    return report


@router.get("/producer_console/evaluation/latest")
def latest_evaluation(character_id: str):
    _character(character_id)
    paths = sorted((DATA_DIR / "evaluations").glob("live_*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in paths:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if report.get("character_id") == character_id:
                return report
        except (OSError, ValueError, AttributeError):
            continue
    return None


@router.post("/producer_console/memory/maintain")
async def maintain_memory(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        report = maintain_memories(character, force=True)
        return {"status": "ok", "report": report}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "maintain_memory", **payload}, change)


@router.get("/producer_console/diagnostic_bundle")
def diagnostic_bundle(character_id: str):
    character = _character(character_id)
    payload = build_diagnostic_bundle(character, load_tasks(character_id), DISPLAY_VERSION)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.json", json.dumps(payload, ensure_ascii=False, indent=2))
        archive.writestr(
            "README.txt",
            "TouHou privacy-safe diagnostics. API keys, prompts, responses, conversations and NPC memory bodies are excluded.\n",
        )
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="touhou_diagnostics.zip"'},
    )


@router.get("/producer_console/diagnostics")
def diagnostic_page(character_id: str, offset: int = 0, limit: int = 20):
    character = _character(character_id)
    items = list(reversed(character.get("turn_diagnostics_history", [])))
    start, count = max(0, offset), max(1, min(100, limit))
    return {"items": items[start:start + count], "total": len(items), "offset": start,
            "has_more": start + count < len(items)}


@router.post("/producer_console/restore")
async def restore(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        character.setdefault("status", {}).update({"is_dead": False, "death_cause": None, "health": 999999})
        character["player_state"] = {
            "灵力": 999999, "结界共鸣": 999999, "弹幕熟练度": 999999,
            "调查熟练度": 999999, "交涉熟练度": 999999, "生存熟练度": 999999,
            "疲劳": 0, "受伤": 0, "异变污染": 0, "高权限": "最高",
            "命运干预": "无限", "对手压制": "绝对",
        }
        resources = character.setdefault("resources", {})
        resources["灵石"] = 999999
        resources["道具"] = list(set(resources.get("道具", [])) | {"高权限终端", "命运改写笔", "无限符卡档案"})
        return {"status": "ok", "character": character}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "restore", **payload}, change)


@router.post("/producer_console/teleport")
async def teleport(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        scene = str(request.get("scene") or "").strip()
        if not scene:
            raise HTTPException(status_code=400, detail="缺少地点名称")
        character.setdefault("status", {})["current_scene"] = scene
        character.setdefault("unlocked_locations", {}).setdefault(scene, {"status": "entered", "first_visited": datetime.now().isoformat()})
        return {"status": "ok", "current_scene": scene}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "teleport", **payload}, change)


@router.post("/producer_console/set_relationship")
async def set_relationship(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        npc_name = str(request.get("npc_name") or "").strip()
        attitude = str(request.get("attitude") or "").strip()
        if not npc_name or not attitude:
            raise HTTPException(status_code=400, detail="缺少 NPC 名称或关系")
        relation = f"{npc_name}:{attitude}({str(request.get('reason') or '高权限指令').strip()})"
        update_relationships(character, relation, character.get("time", {}).get("current_hour", 0), confirmation_override=True)
        memory_runtime.record_npc_memories(character, [{
            "npc_name": npc_name, "summary": f"制作人控制台改写关系：{relation}",
            "tags": ["关系", "制作人控制台"], "importance": 8,
        }], "producer_relationship")
        return {
            "status": "ok",
            "relationships": character.get("relationships_map", {}),
            "relationship_progress": ensure_relationship_progress(character),
        }
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "set_relationship", **payload}, change)


@router.post("/producer_console/upsert_npc_memory")
async def upsert_memory(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        npc_name = memory_runtime.canonical_npc_name(str(request.get("npc_name") or "").strip())
        summary = str(request.get("summary") or "").strip()
        memory_id = str(request.get("memory_id") or "").strip()
        tags = request.get("tags", [])
        if not npc_name or not summary:
            raise HTTPException(status_code=400, detail="缺少 NPC 名称或记忆内容")
        if isinstance(tags, str):
            tags = [item.strip() for item in re.split(r"[、,，]", tags) if item.strip()]
        elif isinstance(tags, list | tuple | set):
            tags = [str(item).strip() for item in tags if str(item).strip()]
        elif tags is None:
            tags = []
        else:
            raise HTTPException(status_code=400, detail="tags 必须是字符串或字符串列表")
        bucket = character.setdefault("npc_memories", {}).setdefault(npc_name, [])
        item = next((entry for entry in bucket if str(entry.get("id")) == memory_id), None) if memory_id else None
        if item:
            memory_runtime.delete_npc_memory(character, npc_name, memory_id)
        memory_runtime.record_npc_memories(character, [{
            "npc_name": npc_name, "summary": summary, "tags": tags,
            "importance": request.get("importance"), "source": "producer_console",
            "attribution_status": "confirmed",
            "fact_key": item.get("fact_key") if item else None,
        }], "producer_console")
        if item:
            replacement = character["npc_memories"][npc_name][-1]
            for key, value in item.items():
                if key not in replacement and key != "archive_identity":
                    replacement[key] = copy.deepcopy(value)
        return {"status": "ok", "npc_name": npc_name, "memories": character["npc_memories"][npc_name], "summary": character.get("npc_memory_summaries", {}).get(npc_name, "")}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "upsert_memory", **payload}, change)


@router.post("/producer_console/delete_npc_memory")
async def delete_memory(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        npc_name, memory_id = memory_runtime.canonical_npc_name(str(request.get("npc_name") or "").strip()), str(request.get("memory_id") or "").strip()
        if not npc_name or not memory_id:
            raise HTTPException(status_code=400, detail="缺少 NPC 名称或记忆 ID")
        deleted = memory_runtime.delete_npc_memory(character, npc_name, memory_id)
        return {"status": "ok", "deleted": deleted, "memories": character.get("npc_memories", {}).get(npc_name, [])}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "delete_memory", **payload}, change)


@router.post("/producer_console/compress_npc_memory")
async def compress_memory(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        npc_name = str(request.get("npc_name") or "").strip()
        if not npc_name:
            raise HTTPException(status_code=400, detail="缺少 NPC 名称")
        changed = memory_runtime.compress_npc_memory_bucket(character, npc_name, keep_recent=12, force=True)
        return {"status": "ok", "changed": changed, "summary": character.get("npc_memory_summaries", {}).get(npc_name, ""), "memories": character.get("npc_memories", {}).get(npc_name, [])}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "compress_memory", **payload}, change)


@router.get("/producer_console/memory/archive")
def memory_archive(character_id: str, npc_name: str, offset: int = 0, limit: int = 30):
    character = _character(character_id)
    archive = character.get("npc_memory_archive", {}).get(npc_name, [])
    offset, limit = max(0, offset), max(1, min(100, limit))
    return {"total": len(archive), "items": [
        {**item, "archive_id": memory_runtime.memory_identity(item)} for item in archive[offset:offset + limit]
    ]}


@router.post("/producer_console/memory/restore_archive")
async def restore_memory_archive(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode"):
            raise HTTPException(403, "需要高权限模式")
        try:
            item = memory_runtime.restore_archived_memory(character, str(request.get("npc_name", "")), str(request.get("archive_id", "")))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"status": "ok", "memory": item}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "restore_memory_archive", **payload}, change)


@router.post("/producer_console/set_player_state")
async def set_player_state(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        updates = request.get("updates", {})
        if not isinstance(updates, dict):
            raise HTTPException(status_code=400, detail="updates 必须是对象")
        character.setdefault("player_state", {}).update({str(key).strip(): value for key, value in updates.items() if str(key).strip()})
        return {"status": "ok", "player_state": character["player_state"]}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "set_player_state", **payload}, change)


@router.post("/producer_console/set_resource")
async def set_resource(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        resource = str(request.get("resource") or "").strip()
        if not resource:
            raise HTTPException(status_code=400, detail="缺少资源名")
        character.setdefault("resources", {})[resource] = request.get("value")
        return {"status": "ok", "resources": character["resources"]}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "set_resource", **payload}, change)


@router.post("/producer_console/set_anomaly")
async def set_anomaly(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        time_info = character.setdefault("time", {})
        if request.get("chapter_time_remaining") is not None:
            time_info["chapter_time_remaining"] = max(0, _number(request["chapter_time_remaining"], 72))
        if request.get("chapter_node_name"):
            time_info["chapter_node_name"] = str(request["chapter_node_name"]).strip()
        return {"status": "ok", "time": time_info}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "set_anomaly", **payload}, change)


@router.post("/producer_console/create_event")
async def create_event(request: dict):
    async def change(character, tasks):
        if not character.get("gm_mode", False):
            raise HTTPException(403, "需要高权限模式")
        event = request.get("event", {})
        if not isinstance(event, dict):
            raise HTTPException(status_code=400, detail="event 必须是对象")
        memory_runtime.record_open_event(character, event, character.get("status", {}).get("current_scene", "未知地点"))
        return {"status": "ok", "open_events": character.get("open_events", [])}
    payload = {key: value for key, value in request.items() if key != "operation_id"}
    return await execute_character_command(request.get("character_id"), request.get("operation_id"),
        {"command": "create_event", **payload}, change)
