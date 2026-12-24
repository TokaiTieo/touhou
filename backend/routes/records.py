"""Save records, tasks, snapshots, relationships, and feedback routes."""

import io
import json
import threading
import zipfile
import uuid
from datetime import datetime
from typing import Optional, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.services.ai_service import call_ai_async, get_last_ai_runtime
from backend.services.conversation_archive_service import hydrate_history, history_page, history_count, portable_character
from backend.services.character_commands import execute_character_command
from backend.services.incident_service import sync_incident_from_tasks
from backend.services.narrative_evaluation_service import (
    build_rated_samples,
    summarize_rated_samples,
)
from backend.services.progression_service import (
    ensure_progression_profile,
    perform_inventory_action,
    reputation_profile,
)
from backend.services.onboarding_service import (
    advance_onboarding,
    dismiss_onboarding,
    public_onboarding,
)
from backend.services.runtime_diagnostics_service import diagnostics_summary
from backend.services.relationship_service import get_current_relationships
from backend.services.save_health_service import (
    inspect_character_file,
    inspect_character_payload,
    repair_character_payload_types,
)
from backend.services.story_summary_service import rebuild_story_summary
from backend.services.history_context_service import format_history_for_ai, format_history_record
from backend.services.npc_attribution_service import ATTRIBUTION_RULES
from backend.utils.ai_json import safe_json_loads
from backend.version import DISPLAY_VERSION
from backend.services.storage_paths import safe_identifier, require_identifier, contained_path
from backend.services.save_upgrade_service import write_upgrade_artifacts
from backend.world_manager import (
    StaleTurnError,
    character_write_lock,
    create_character_snapshot,
    ensure_character_fields,
    get_characters_dir,
    get_default_tasks,
    list_character_snapshots,
    inspect_character_snapshots,
    load_character,
    load_tasks,
    restore_character_snapshot,
    save_character,
    save_turn_bundle,
)

from backend.models.requests import (
    AddTaskRequest,
    ArchiveCharacterRequest,
    DeleteTaskRequest,
    EndSessionRequest,
    ImportCharacterRequest,
    RepairSaveRequest,
)
from backend.services.character_commands import serialize_character_access

router = APIRouter()


class CommandRequest(BaseModel):
    operation_id: Optional[str] = None


class AppendConversationRequest(CommandRequest):
    character_id: str
    speaker: str
    content: str
    scene: str
    is_dead: bool = False


class DeleteHistoryRequest(CommandRequest):
    character_id: str
    from_index: Optional[int] = None
    message_id: Optional[str] = None


class RateMessageRequest(CommandRequest):
    character_id: str
    message_index: Optional[int] = None
    message_id: Optional[str] = None
    rating: Optional[str] = None


class RewriteMessageRequest(CommandRequest):
    character_id: str
    message_id: Optional[str] = None
    message_index: Optional[int] = None
    instruction: Optional[str] = None


class RestoreSnapshotRequest(BaseModel):
    operation_id: Optional[str] = Field(default=None, max_length=128)
    character_id: str
    snapshot_id: str
    branch: bool = False
    branch_name: Optional[str] = None


class SpellcardLoadoutRequest(CommandRequest):
    character_id: str
    spellcards: list[str]


class InventoryActionRequest(BaseModel):
    character_id: str
    action: str
    item_name: str
    npc_name: Optional[str] = None
    operation_id: Optional[str] = None


class OnboardingRequest(CommandRequest):
    character_id: str
    action: str


class LifeCommandRequest(CommandRequest):
    character_id: str
    command: Literal["activity", "event", "relationship", "propose_vow", "appointment", "appointment_update"]
    target: str = Field(default="", max_length=200)
    choice: str = Field(default="", max_length=40)
    day: int = Field(default=1, ge=1, le=1000000)
    hour: float = Field(default=12, ge=0, lt=24, allow_inf_nan=False)
    scene: str = Field(default="", max_length=200)


def _require_character(character_id: str):
    character = load_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    return character


@router.post("/append_conversation")
async def append_conversation(request: AppendConversationRequest):
    async def change(character, tasks):
        current_hour = character.get("time", {}).get("current_hour", 0)
        history = character.setdefault("conversation_history", [])
        message = {
            "message_id": f"msg_{datetime.now().timestamp()}_{len(history)}",
            "speaker": request.speaker,
            "content": request.content,
            "scene": request.scene,
            "is_dead": request.is_dead,
            "timestamp": datetime.now().isoformat(),
            "game_hour": current_hour,
            "rating": None,
            "reroll_of": None,
            "rewrite_candidates": [],
        }
        history.append(message)
        rebuild_story_summary(character, tasks)
        return {
            "status": "ok",
            "message_id": message["message_id"],
            "message_index": history_count(character) - 1,
            "rewrite_candidates": [],
        }
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "append_conversation", **payload}, change)


@router.post("/rewrite_message")
async def rewrite_message(request: RewriteMessageRequest):
    async def change(character, tasks):
        """Create a prose-only alternative without replaying game state."""
        history = hydrate_history(character)
        target_index = None
        if request.message_id:
            target_index = next(
                (index for index, item in enumerate(history) if item.get("message_id") == request.message_id),
                None,
            )
        if target_index is None and request.message_index is not None:
            target_index = request.message_index
        if target_index is None or target_index < 0 or target_index >= len(history):
            raise HTTPException(status_code=400, detail="消息索引无效")

        target = history[target_index]
        if target.get("canonical_decision"):
            raise HTTPException(409, "人物决定原文保留；可继续对话，不对已结算决定进行重写")
        player_name = character.get("profile", {}).get("name", "玩家")
        if target.get("speaker") in (player_name, "系统"):
            raise HTTPException(status_code=400, detail="仅可改写叙事或 NPC 回复")

        context_start = max(0, target_index - 5)
        context_text = format_history_for_ai(history[context_start:target_index])
        instruction = (request.instruction or "改善文风、节奏和角色语气").strip()[:500]
        prompt = f"""你是《东方异变录》的文字润色器。请为下方原回复生成一个不同措辞的候选版本。

    硬性规则：
    1. 只能改写叙事表达，不得改变已经发生的事实、胜负、伤势、物品、时间、地点、任务、关系、记忆或世界状态。
    2. 不得增加新的行动结果、任务进度、奖励、惩罚或数值变化。
    3. 保持原角色身份与语气，不要输出分析、标题、Markdown 代码块或 JSON。
    4. 直接输出一段可替换原回复的完整中文文本。

    改写偏好：{instruction}
    最近上下文：
    {context_text}

    原回复：
    {format_history_record(target)}
    {ATTRIBUTION_RULES}
    """
        rewritten = (await call_ai_async(prompt, temperature=0.85)).strip()
        parsed = safe_json_loads(rewritten, rewritten)
        if isinstance(parsed, dict):
            rewritten = str(parsed.get("description") or parsed.get("message") or "").strip()
        if not rewritten or rewritten.startswith(("【AI调用失败】", "【系统提示】")):
            raise HTTPException(status_code=502, detail=rewritten or "模型未返回有效改写")

        runtime = get_last_ai_runtime()
        candidate = {
            "candidate_id": f"rewrite_{datetime.now().timestamp()}_{len(target.get('rewrite_candidates', []))}",
            "content": rewritten,
            "created_at": datetime.now().isoformat(),
            "model": runtime.get("used_model") or runtime.get("requested_model"),
        }
        candidates = target.setdefault("rewrite_candidates", [])
        candidates.append(candidate)
        target["rewrite_candidates"] = candidates[-4:]
        character["model_runtime"] = runtime
        return {
            "status": "ok",
            "message_id": target.get("message_id"),
            "message_index": target_index,
            "original": target.get("content", ""),
            "rewrite_candidates": target["rewrite_candidates"],
            "active_candidate": len(target["rewrite_candidates"]) - 1,
            "model_runtime": runtime,
        }
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "rewrite_message", **payload}, change)


@router.post("/delete_history")
async def delete_history(request: DeleteHistoryRequest):
    async def change(character, tasks):
        history = hydrate_history(character)
        index = request.from_index
        if request.message_id:
            index = next((i for i, item in enumerate(history) if item.get("message_id") == request.message_id), -1)
        if index is None or index < 0 or index > len(history):
            raise HTTPException(status_code=400, detail="无效的索引")
        deleted_slice = history[index:]
        deleted_count = len(deleted_slice)
        remaining = history[:index]
        character["conversation_history"] = remaining

        status = character.setdefault("status", {})
        player_state = character.setdefault("player_state", {})
        still_dead_in_history = any(isinstance(msg, dict) and msg.get("is_dead") is True for msg in remaining)
        removed_death = any(isinstance(msg, dict) and msg.get("is_dead") is True for msg in deleted_slice)
        if deleted_count > 0 and status.get("is_dead") and (removed_death or not still_dead_in_history):
            status["is_dead"] = False
            status["death_cause"] = None
            if float(status.get("health", 0) or 0) <= 0:
                status["health"] = 35
            if float(player_state.get("受伤", 0) or 0) >= 100:
                player_state["受伤"] = 85

        rebuild_story_summary(character, tasks, force=True)
        return {
            "status": "ok",
            "deleted_count": deleted_count,
            "is_dead": bool(status.get("is_dead", False)),
            "player_state": dict(player_state),
        }
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "delete_history", **payload}, change)


@router.get("/tasks")
def get_tasks(character_id: str):
    tasks_data = load_tasks(character_id)
    character = load_character(character_id)
    if character:
        sync_incident_from_tasks(character, tasks_data)
    return {
        "active_tasks": tasks_data.get("active_tasks", []),
        "completed_tasks": tasks_data.get("completed_tasks", []),
    }


@router.post("/add_task")
async def add_task(request: AddTaskRequest):
    if isinstance(request, dict):
        request = AddTaskRequest.model_validate(request)
    req_dict = request.model_dump()
    async def change(character, tasks):
        character_id = request.character_id
        task_info = request.task or {}
        if not character_id or not task_info:
            raise HTTPException(status_code=400, detail="缺少必要参数")
        tasks_data = tasks
        active_tasks = tasks_data.get("active_tasks", [])
        raw_priority = task_info.get("priority", 100)
        if isinstance(raw_priority, bool):
            raise HTTPException(status_code=400, detail="priority 必须是数字")
        try:
            priority_num = int(raw_priority)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="priority 必须是数字") from exc
        priority = max(1, min(1000, priority_num))
        new_task = {
            "id": f"task_{int(datetime.now().timestamp())}_{len(active_tasks)}",
            "name": task_info.get("name", "新任务"),
            "description": task_info.get("description", ""),
            "priority": priority,
            "created_at": datetime.now().isoformat(),
            "source": task_info.get("source", "system_helper"),
        }
        active_tasks.append(new_task)
        active_tasks.sort(
            key=lambda item: float(item.get("priority"))
            if isinstance(item, dict) and isinstance(item.get("priority"), int | float) and not isinstance(item.get("priority"), bool)
            else 100.0
        )
        tasks_data["active_tasks"] = active_tasks
        return {"status": "ok", "task": new_task}
    payload = {key: value for key, value in req_dict.items() if key != "operation_id"}
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "add_task", **payload}, change)


@router.post("/delete_task")
async def delete_task(request: DeleteTaskRequest):
    if isinstance(request, dict):
        request = DeleteTaskRequest.model_validate(request)
    req_dict = request.model_dump()
    async def change(character, tasks):
        character_id = request.character_id
        task_id = request.task_id
        if not character_id or not task_id:
            raise HTTPException(status_code=400, detail="缺少必要参数")
        tasks_data = tasks
        active_tasks = tasks_data.get("active_tasks", [])
        removed_tasks = tasks_data.get("removed_tasks", [])
        removed_task = next((item for item in active_tasks if item.get("id") == task_id), None)
        if not removed_task:
            raise HTTPException(status_code=404, detail="任务不存在")
        active_tasks.remove(removed_task)
        removed_task["removed_at"] = datetime.now().isoformat()
        removed_task["removed_reason"] = "user_deleted"
        removed_tasks.append(removed_task)
        tasks_data["active_tasks"] = active_tasks
        tasks_data["removed_tasks"] = removed_tasks
        return {"status": "ok", "message": "任务已删除"}
    payload = {key: value for key, value in req_dict.items() if key != "operation_id"}
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "delete_task", **payload}, change)


@router.get("/relationships")
def get_relationships(character_id: str):
    character = _require_character(character_id)
    get_current_relationships(character)
    return {
        "relationships": character.get("relationships_map", {}),
        "progress": character.get("relationship_progress", {}),
        "history": character.get("relationships_history", []),
    }


@router.post("/spellcard_loadout")
async def set_spellcard_loadout(request: SpellcardLoadoutRequest):
    async def change(character, tasks):
        spellcards = list(dict.fromkeys(str(name).strip() for name in request.spellcards if str(name).strip()))
        if len(spellcards) > 6:
            raise HTTPException(status_code=400, detail="符卡栏最多配置 6 张")
        if any(len(name) > 160 for name in spellcards):
            raise HTTPException(status_code=400, detail="符卡名称过长")
        character["spellcard_loadout"] = spellcards
        ensure_progression_profile(character)
        return {"status": "ok", "spellcard_loadout": character["spellcard_loadout"], "exploration_restricted": False}
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "set_spellcard_loadout", **payload}, change)


@router.get("/life")
def get_life_state(character_id: str):
    from backend.services.life_simulation_service import life_view
    return life_view(_require_character(character_id))


@router.post("/life_command")
async def life_command(request: LifeCommandRequest):
    from backend.services.life_simulation_service import (
        life_view, life_content, change_event, create_appointment, update_appointment, record_experience, sync_event_task,
    )
    from backend.services.relationship_dynamics_service import initiate_vow_proposal, respond_relationship
    from backend.services.turn_resolution_service import apply_turn_resolution
    from backend.services.npc_identity_service import npc_registry
    from backend.services.npc_schedule_service import place_scheduled_npcs

    def change(character, tasks):
        if character.get("status", {}).get("is_dead"):
            raise HTTPException(400, "角色已退场，无法进行日常活动")
        scene = character.get("status", {}).get("current_scene", "")
        message = "记录已更新"
        try:
            if request.command == "activity":
                activity = next((item for item in life_content()["activities"] if item["id"] == request.target), None)
                if not activity or activity["scene"] != scene:
                    raise ValueError("请先到达活动地点")
                from backend.services.life_simulation_service import activity_preview
                preview = activity_preview(character, activity["title"], scene)
                if not preview["available"]:
                    raise ValueError(preview["reason"])
                result = {"description": "", "contract_valid": True}
                npcs = place_scheduled_npcs(list(npc_registry()[0].values()), scene, character.get("time", {}).get("current_hour", 8), character=character)
                apply_turn_resolution(character, result, activity["title"], scene, tasks, npcs,
                                      turn_id="life:" + str(request.operation_id or uuid.uuid4()))
                message = result["description"]
            elif request.command == "event":
                event = change_event(character, request.target, request.choice)
                if request.choice == "participate" and not event.get("task_id"):
                    event["task_id"] = "life_event_" + uuid.uuid4().hex
                    tasks.setdefault("active_tasks", []).append({"id": event["task_id"], "name": event["title"],
                        "description": event.get("description", ""), "priority": 100, "source": "optional_event"})
                sync_event_task(event, tasks)
            elif request.command == "relationship":
                proposal = respond_relationship(character, request.target, request.choice)
                if proposal.get("kind") == "vow" and request.choice == "accept":
                    message = f"你与{proposal['npc_name']}缔结「终极誓约」，正式结为「挚爱」！"
                else:
                    message = f"已回应{proposal['npc_name']}的心意"
                record_experience(character, proposal["id"] + ":response", message, [proposal["npc_name"]], scene, request.choice, bond=False)
            elif request.command == "propose_vow":
                proposal = initiate_vow_proposal(character, request.target)
                message = f"已向{proposal['npc_name']}许下「终极誓约」，等待对方回应"
            elif request.command == "appointment":
                create_appointment(character, request.target, request.day, request.hour, request.scene)
                message = "已送出邀约，等待对方回应"
            else:
                update_appointment(character, request.target, request.choice, request.day, request.hour)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"message": message, "life": life_view(character), "character": character}

    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "life_command", **request.model_dump(exclude={"operation_id"})}, change)


@router.post("/inventory_action")
async def inventory_action(request: InventoryActionRequest):
    def change(character, tasks):
        try:
            result = perform_inventory_action(character, action=request.action,
                item_name=request.item_name, npc_name=request.npc_name or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        from backend.services.life_simulation_service import suggested_activity
        from backend.services.relationship_service import ensure_relationship_progress
        return {"status": "ok", "result": result, "inventory": character.get("inventory_state", {}),
                "local_activity": suggested_activity(character),
                "relationships": character.get("relationships_map", {}),
                "relationship_progress": ensure_relationship_progress(character),
                "player_state": character.get("player_state", {})}
    return await execute_character_command(request.character_id, request.operation_id,
        request.model_dump(exclude={"operation_id"}), change)


@router.post("/onboarding")
async def update_onboarding(request: OnboardingRequest):
    async def change(character, tasks):
        if request.action == "dismiss":
            dismiss_onboarding(character)
        elif request.action in ("turn", "dialogue", "news", "incident", "service", "duel", "journal"):
            advance_onboarding(character, request.action)
        else:
            raise HTTPException(status_code=400, detail="不支持的引导操作")
        return {"status": "ok", "onboarding": public_onboarding(character), "exploration_restricted": False}
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "update_onboarding", **payload}, change)


@router.get("/character_journal")
def get_character_journal(character_id: str, view: str = "full"):
    from backend.services.progression_service import SPELLCARD_TRAITS, get_active_faction_perks
    from backend.services.relationship_dynamics_service import BOND_ARCHETYPES, get_bond_summary
    from backend.services.story_summary_service import ensure_narrative_preferences, ensure_promises_ledger
    from backend.services.world_economy_service import get_season_and_weather

    character = _require_character(character_id)
    ensure_progression_profile(character)
    promises_ledger = ensure_promises_ledger(character)
    narrative_prefs = ensure_narrative_preferences(character)
    rel_names = list(dict.fromkeys(
        list((character.get("relationships_map") or {}).keys())
        + list((character.get("relationship_progress") or {}).keys())
        + list((character.get("relationship_dimensions") or {}).keys())
    ))
    bond_tracks = {name: get_bond_summary(character, name) for name in rel_names}
    result = {
        "profile": character.get("profile", {}),
        "status": character.get("status", {}),
        "player_state": character.get("player_state", {}),
        "resources": character.get("resources", {}),
        "inventory": character.get("inventory_state", {}),
        "reputation": character.get("reputation", {}),
        "reputation_profile": reputation_profile(character),
        "reputation_history": character.get("reputation_history", []),
        "faction_perks": get_active_faction_perks(character),
        "season_weather": get_season_and_weather(character),
        "relationships": character.get("relationships_map", {}),
        "relationship_progress": character.get("relationship_progress", {}),
        "relationship_boundaries": character.get("relationship_boundaries", {}),
        "bond_archetypes": BOND_ARCHETYPES,
        "bond_tracks": bond_tracks,
        "story_summary": character.get("story_summary", {}),
        "promises_ledger": promises_ledger,
        "narrative_preferences": narrative_prefs,
        "story_director": character.get("story_director", {}),
        "campaign_state": character.get("campaign_state", {}),
        "incident_history": character.get("incident_history", []),
        "usage": character.get("usage_stats", {}),
        "npc_memories": character.get("npc_memories", {}),
        "npc_memory_summaries": character.get("npc_memory_summaries", {}),
        "open_events": character.get("open_events", []),
        "spellcard_history": character.get("spellcard_history", []),
        "spellcard_mastery": character.get("spellcard_mastery", {}),
        "spellcard_loadout": character.get("spellcard_loadout", []),
        "custom_spellcards": character.get("custom_spellcards", []),
        "learned_spellcards": character.get("learned_spellcards", []),
        "spellcard_traits": SPELLCARD_TRAITS,
        "custom_npcs": character.get("custom_npcs", []),
        "progression_milestones": character.get("progression_milestones", {}),
        "opponent_adaptation": character.get("opponent_adaptation", {}),
        "world_state": character.get("world_state", {}),
        "consequence_log": character.get("consequence_log", []),
        "deferred_consequences": character.get("deferred_consequences", []),
        "npc_simulation": character.get("npc_simulation", {}),
        "npc_agency": character.get("npc_agency", {}),
        "memory_maintenance": character.get("memory_maintenance", {}),
        "turn_diagnostics": diagnostics_summary(character),
        "onboarding": public_onboarding(character),
        "narrative_feedback": summarize_rated_samples(character),
        "gm_mode": character.get("gm_mode", False),
    }
    if view == "summary":
        for key in ("npc_memories", "npc_memory_summaries", "turn_diagnostics", "memory_maintenance", "npc_agency", "world_state"):
            result.pop(key, None)
        for key in ("open_events", "spellcard_history", "consequence_log", "reputation_history", "incident_history"):
            result[key] = result[key][-20:]
    return result


@router.get("/snapshots")
def get_character_snapshots(character_id: str):
    _require_character(character_id)
    snapshots = list_character_snapshots(character_id)
    return {"snapshots": snapshots}


@router.post("/snapshots/restore")
@serialize_character_access
def restore_snapshot(request: RestoreSnapshotRequest):
    _require_character(request.character_id)
    try:
        return restore_character_snapshot(
            request.character_id,
            request.snapshot_id,
            branch=request.branch,
            branch_name=request.branch_name,
            operation_id=request.operation_id,
        )
    except StaleTurnError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=f"存档快照已损坏，无法恢复：{exc}") from exc


@router.get("/save_health")
def get_save_health(character_id: str):
    characters_dir = get_characters_dir()
    report = inspect_character_file(contained_path(characters_dir, f"{require_identifier(character_id)}.json"))
    snapshots = inspect_character_snapshots(character_id)
    report["snapshot_count"] = len(snapshots)
    report["recoverable_snapshot_count"] = sum(item["recoverable"] for item in snapshots)
    report["snapshot_health"] = snapshots
    report["repairable"] = not report.get("read_only", False) and bool(report.get("repairable") or report["recoverable_snapshot_count"])
    report.pop("payload", None)
    return report


@router.post("/save_health/repair")
@serialize_character_access
def repair_save(request: RepairSaveRequest):
    character_id = str(request.character_id or "").strip()
    if not character_id:
        raise HTTPException(status_code=400, detail="缺少 character_id")
    characters_dir = get_characters_dir()
    report = inspect_character_file(contained_path(characters_dir, f"{require_identifier(character_id)}.json"))
    if report.get("read_only"):
        raise HTTPException(409, "请使用更新版本的程序读取此存档；原文件未修改")
    if report.get("status") == "critical":
        snapshots = [item for item in inspect_character_snapshots(character_id) if item["recoverable"]]
        if not snapshots:
            raise HTTPException(status_code=422, detail="主存档损坏且没有可用快照，无法自动修复")
        restored = restore_character_snapshot(character_id, snapshots[0]["snapshot_id"])
        repaired = inspect_character_file(characters_dir / f"{character_id}.json")
        repaired.pop("payload", None)
        return {"status": "restored_snapshot", "restored": restored, "health": repaired}
    character = report.get("payload") or {}
    repaired_fields = []
    if report.get("tasks_status") == "corrupt":
        from backend.world_manager import repair_corrupt_tasks
        repair_corrupt_tasks(character_id)
        repaired_fields.append("tasks")
    create_character_snapshot(character_id, character, label="健康修复前", force=True)
    repair_result = repair_character_payload_types(character)
    repaired_fields = list(repair_result["repaired_fields"]) + repaired_fields
    character = ensure_character_fields(repair_result["payload"])
    character.pop("_migrated", None)
    save_character(character_id, character)
    repaired = inspect_character_file(characters_dir / f"{character_id}.json")
    repaired.pop("payload", None)
    return {"status": "repaired", "health": repaired, "repaired_fields": repaired_fields}


@router.get("/export_character/{character_id}")
def export_character(character_id: str):
    character = _require_character(character_id)
    exported = portable_character(character)
    exported["tasks_export"] = load_tasks(character_id)
    exported["export_metadata"] = {
        "app_version": DISPLAY_VERSION,
        "exported_at": datetime.now().isoformat(),
        "format": "touhou_character_v2",
    }
    return exported


_IMPORT_LOCK = threading.Lock()


def _is_task_sidecar_file(path) -> bool:
    if not path.stem.endswith("_tasks"):
        return False
    base_stem = path.stem[:-6]
    if base_stem and (path.parent / f"{base_stem}.json").exists():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return True
    return isinstance(data, dict) and "character_id" not in data and "profile" not in data


def _sanitize_imported_tasks(raw_tasks) -> dict:
    """Validate and normalize tasks_export during character import so malformed fields cannot poison _tasks.json."""
    if raw_tasks is None:
        return get_default_tasks()
    if not isinstance(raw_tasks, dict):
        raise HTTPException(status_code=422, detail="tasks_export 格式无效，必须是 JSON 对象")
    base = get_default_tasks()
    for list_key in ("active_tasks", "completed_tasks", "removed_tasks", "suspended_tasks"):
        if list_key not in raw_tasks:
            continue
        raw_list = raw_tasks.get(list_key)
        if not isinstance(raw_list, list):
            raise HTTPException(status_code=422, detail=f"tasks_export.{list_key} 必须是列表")
        cleaned = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                raise HTTPException(status_code=422, detail=f"tasks_export.{list_key}[{idx}] 必须是对象")
            entry = dict(item)
            raw_priority = entry.get("priority")
            try:
                prio_val = float(raw_priority) if raw_priority is not None else 100.0
                if prio_val != prio_val or prio_val in (float("inf"), float("-inf")):
                    prio_val = 100.0
            except (TypeError, ValueError):
                prio_val = 100.0
            entry["priority"] = max(1, min(1000, int(round(prio_val))))
            cleaned.append(entry)
        base[list_key] = cleaned
    for extra_key, extra_val in raw_tasks.items():
        if extra_key not in base:
            base[extra_key] = extra_val
    return base


@router.post("/import_character")
def import_character(request: ImportCharacterRequest):
    if isinstance(request, dict):
        request = ImportCharacterRequest.model_validate(request)
    payload = request.character_data
    report = inspect_character_payload(payload)
    if report.get("status") == "critical":
        raise HTTPException(status_code=422, detail={
            "message": "角色存档预检未通过", "errors": report.get("errors", [])
        })
    character = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    if character.get("conversation_archive", {}).get("chunks"):
        raise HTTPException(422, "该文件引用外部剧情档案，请在原游戏中使用导出角色后重新导入")
    characters_dir = get_characters_dir()
    source_id = str(character.get("character_id") or "")
    from backend.security import consume_gm_grant, gm_env_enabled

    gm_grant = getattr(request, "gm_grant", None)
    if not gm_grant:
        gm_grant = character.pop("gm_grant", None)
    else:
        character.pop("gm_grant", None)
    profile_obj = character.get("profile")
    if isinstance(profile_obj, dict):
        if not gm_grant:
            gm_grant = profile_obj.pop("gm_grant", None)
        else:
            profile_obj.pop("gm_grant", None)
    requested_gm = bool(character.get("gm_mode")) or (
        isinstance(profile_obj, dict) and bool(profile_obj.get("gm_mode"))
    )
    allow_gm = bool(consume_gm_grant(gm_grant) or (requested_gm and gm_env_enabled()))
    character["gm_mode"] = allow_gm
    if isinstance(profile_obj, dict) and "gm_mode" in profile_obj:
        profile_obj["gm_mode"] = allow_gm

    with _IMPORT_LOCK:
        target_id = source_id if safe_identifier(source_id) else str(uuid.uuid4())
        reason = "invalid_id" if target_id != source_id else None
        if contained_path(characters_dir, f"{target_id}.json").exists() or contained_path(characters_dir, f"{target_id}_tasks.json").exists():
            target_id = str(uuid.uuid4())
            reason = "id_conflict"
        if reason:
            if not isinstance(character.get("import_origin_history", []), list):
                character.setdefault("recovered_invalid_fields", {})["import_origin_history"] = character["import_origin_history"]
                character["import_origin_history"] = []
            character.setdefault("import_origin_history", []).append({"character_id": source_id, "reason": reason})
            character.setdefault("import_origin", {"character_id": source_id, "reason": reason})
        character["character_id"] = target_id
        character["world_id"] = "world_touhou"
        character["imported_at"] = datetime.now().isoformat()
        character = ensure_character_fields(repair_character_payload_types(character)["payload"])
        character.pop("_migrated", None)
        tasks = _sanitize_imported_tasks(character.get("tasks_export"))
        write_upgrade_artifacts(characters_dir, target_id, payload, character)
        try:
            save_turn_bundle(target_id, character, tasks, expected_character_revision=0, expected_tasks_revision=0)
        except StaleTurnError:
            target_id = str(uuid.uuid4())
            character["character_id"] = target_id
            character.setdefault("import_origin_history", []).append({"character_id": source_id, "reason": "id_conflict"})
            character.setdefault("import_origin", {"character_id": source_id, "reason": "id_conflict"})
            write_upgrade_artifacts(characters_dir, target_id, payload, character)
            save_turn_bundle(target_id, character, tasks, expected_character_revision=0, expected_tasks_revision=0)
    return {"status": "ok", "character_id": target_id, "profile": character.get("profile", {}), "preflight": report}


@router.get("/storage_info")
def storage_info():
    characters_dir = get_characters_dir()
    files = [path for path in characters_dir.rglob("*") if path.is_file()]
    return {
        "character_count": len([path for path in characters_dir.glob("*.json") if not _is_task_sidecar_file(path)]),
        "file_count": len(files),
        "size_bytes": sum(path.stat().st_size for path in files),
    }


@router.post("/archive_character")
@serialize_character_access
def archive_character(request: ArchiveCharacterRequest):
    import shutil

    character_id = str(request.character_id or "").strip()
    _require_character(character_id)
    characters_dir = get_characters_dir()
    archive_dir = contained_path(characters_dir, "_archived", f"{character_id}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}")
    archive_dir.mkdir(parents=True, exist_ok=True)
    moved = []
    for path in (contained_path(characters_dir, f"{character_id}.json"), contained_path(characters_dir, f"{character_id}_tasks.json")):
        if path.exists():
            destination = archive_dir / path.name
            path.replace(destination)
            moved.append(destination.name)
    snapshots_dir = contained_path(characters_dir, "_snapshots", character_id)
    if snapshots_dir.exists():
        destination = archive_dir / "_snapshots"
        shutil.move(str(snapshots_dir), str(destination))
        moved.append("_snapshots")
    tx_file = contained_path(characters_dir, "_transactions", f"{character_id}.json")
    try:
        tx_file.unlink(missing_ok=True)
    except OSError:
        pass
    migrations_dir = contained_path(characters_dir, "_migrations", character_id)
    if migrations_dir.exists():
        destination = archive_dir / "_migrations"
        shutil.move(str(migrations_dir), str(destination))
        moved.append("_migrations")
    legacy_upgrades = contained_path(characters_dir, "_upgrades", character_id)
    if legacy_upgrades.exists():
        try:
            if legacy_upgrades.is_dir():
                shutil.rmtree(legacy_upgrades, ignore_errors=True)
            else:
                legacy_upgrades.unlink(missing_ok=True)
        except OSError:
            pass
    from backend.services.conversation_archive_service import gc_orphan_history_chunks
    gc_orphan_history_chunks(characters_dir)
    return {"status": "ok", "archived_files": moved}


@router.get("/npc_memories")
def get_npc_memories(character_id: str, npc_name: Optional[str] = None, offset: int = 0, limit: Optional[int] = None):
    character = _require_character(character_id)
    memories = character.get("npc_memories", {})
    summaries = character.get("npc_memory_summaries", {})
    if npc_name:
        from backend.services.npc_identity_service import canonical_npc_name
        npc_name = canonical_npc_name(npc_name)
        items = memories.get(npc_name, [])
        start = max(0, offset)
        count = len(items) if limit is None else max(1, min(200, limit))
        return {
            "npc_name": npc_name,
            "summary": summaries.get(npc_name, ""),
            "memories": list(reversed(items))[start:start + count],
            "total": len(items), "offset": start, "has_more": start + count < len(items),
        }
    return {"memories": memories, "summaries": summaries}


@router.get("/conversation_history")
def conversation_page(character_id: str, before_id: Optional[str] = None, limit: int = 80, query: str = ""):
    character = _require_character(character_id)
    try:
        return history_page(character, before_id, limit, query)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/export_feedback")
def export_feedback(character_id: str):
    character = portable_character(_require_character(character_id))
    tasks = load_tasks(character_id)
    payload = {
        "exported_at": datetime.now().isoformat(),
        "app_version": DISPLAY_VERSION,
        "character_id": character_id,
        "profile": character.get("profile", {}),
        "status": character.get("status", {}),
        "time": character.get("time", {}),
        "player_state": character.get("player_state", {}),
        "debug_last_ai": character.get("debug_last_ai", {}),
        "recent_conversation": character.get("conversation_history", [])[-30:],
        "tasks": tasks,
        "relationships": character.get("relationships_map", {}),
        "open_events": character.get("open_events", [])[-20:],
        "spellcard_history": character.get("spellcard_history", [])[-20:],
        "narrative_feedback": summarize_rated_samples(character),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("feedback.json", json.dumps(payload, ensure_ascii=False, indent=2))
        archive.writestr("character_snapshot.json", json.dumps(character, ensure_ascii=False, indent=2))
        archive.writestr("tasks.json", json.dumps(tasks, ensure_ascii=False, indent=2))
        archive.writestr(
            "narrative_evaluation.json",
            json.dumps(
                {
                    "summary": summarize_rated_samples(character),
                    "samples": build_rated_samples(character),
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        archive.writestr(
            "README.txt",
            "TouHou feedback package. It may contain save data and recent AI debug context.\n",
        )
    buffer.seek(0)
    import re
    from urllib.parse import quote
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    ascii_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(character_id or "")[:16]).strip("_") or "character"
    utf8_id = re.sub(r'[\r\n"/\\;]+', "_", str(character_id or "")[:16]).strip("_") or "character"
    ascii_filename = f"touhou_feedback_{ascii_id[:8]}_{stamp}.zip"
    utf8_filename = f"touhou_feedback_{utf8_id}_{stamp}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_filename}"; '
                f"filename*=UTF-8''{quote(utf8_filename)}"
            )
        },
    )


from backend.models.requests import (
    AyaNewsReadRequest,
    BondTrackRequest,
    CreateSnapshotRequest,
    CustomSpellcardRequest,
    IncidentCommandRequest,
    NarrativePreferencesRequest,
    PromiseLedgerRequest,
    RecoverDefeatRequest,
    WorldServiceActionRequest,
)


@router.post("/snapshots/create")
@serialize_character_access
def create_named_snapshot(request: CreateSnapshotRequest):
    """创建命名的故事分支快照，支持随时回退或创建平行世界线"""
    with character_write_lock(request.character_id):
        character = _require_character(request.character_id)
        if request.plan and not request.plan.matches(character):
            raise HTTPException(409, detail="存档已有变化，请重新打开当前故事，确认要保存的选择点。")
        try:
            snap = create_character_snapshot(
                request.character_id, character, label=request.label.strip() or "手动分支", force=True, manual=True,
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(422, detail="未能保留节点，请检查存档并重试。") from exc
    return {
        "status": "ok",
        "snapshot": snap,
        "snapshots": list_character_snapshots(request.character_id),
    }


@router.post("/promises")
async def manage_promises(request: PromiseLedgerRequest):
    """管理约定/伏笔清单（新增、标为已兑现或移除）"""
    from backend.services.story_summary_service import manage_promise_entry

    def change(character, tasks):
        try:
            res = manage_promise_entry(
                character,
                action=request.action,
                promise_id=request.promise_id,
                entry_id=request.entry_id,
                text=request.text,
                npc_name=request.npc_name,
                npc=request.npc,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "ok", "entry": res["entry"], "promises_ledger": res["promises"]}

    return await execute_character_command(
        request.character_id,
        request.operation_id,
        request.model_dump(exclude={"operation_id"}),
        change,
    )


@router.post("/narrative_preferences")
async def update_narrative_preferences(request: NarrativePreferencesRequest):
    """保存叙事风格、篇幅与 NPC 主动性偏好"""
    from backend.services.story_summary_service import (
        update_narrative_preferences as apply_narrative_preferences,
    )

    def change(character, tasks):
        updates = request.model_dump(exclude={"character_id", "operation_id"}, exclude_none=True)
        prefs = apply_narrative_preferences(character, **updates)
        return {"status": "ok", "narrative_preferences": prefs}

    return await execute_character_command(
        request.character_id,
        request.operation_id,
        request.model_dump(exclude={"operation_id"}),
        change,
    )


@router.post("/spellcard/custom")
async def manage_custom_spellcard(request: CustomSpellcardRequest):
    """自创符卡工坊：创建或删除个人自创符卡"""
    from backend.services.progression_service import (
        create_custom_spellcard,
        delete_custom_spellcard,
    )

    def change(character, tasks):
        try:
            if request.action == "create":
                card = create_custom_spellcard(
                    character,
                    name=request.name,
                    trait=request.trait,
                    description=request.description,
                    equip_now=request.equip_now,
                )
                return {
                    "status": "ok",
                    "card": card,
                    "custom_spellcards": character.get("custom_spellcards", []),
                    "spellcard_loadout": character.get("spellcard_loadout", []),
                }
            removed = delete_custom_spellcard(character, request.name)
            if not removed:
                raise ValueError(f"未找到自创符卡「{request.name}」")
            return {
                "status": "ok",
                "removed": request.name,
                "custom_spellcards": character.get("custom_spellcards", []),
                "spellcard_loadout": character.get("spellcard_loadout", []),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return await execute_character_command(
        request.character_id,
        request.operation_id,
        request.model_dump(exclude={"operation_id"}),
        change,
    )


@router.post("/bond_track")
async def choose_bond_track(request: BondTrackRequest):
    """确立多轨羁绊路线（知己 / 弹幕宿敌 / 势力盟友 / 恋心）"""
    from backend.services.relationship_dynamics_service import set_bond_archetype

    def change(character, tasks):
        try:
            bond = set_bond_archetype(character, request.npc_name, request.archetype)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "ok", "bond": bond}

    return await execute_character_command(
        request.character_id,
        request.operation_id,
        request.model_dump(exclude={"operation_id"}),
        change,
    )


@router.get("/codex")
def get_gensokyo_codex(character_id: Optional[str] = None):
    """获取跨存档幻想乡图鉴（若提供 character_id 则先同步当前存档 Canonical 成就）"""
    from backend.services.codex_service import codex_summary, sync_character_to_codex

    if character_id:
        character = load_character(character_id)
        if character:
            sync_character_to_codex(character)
    return codex_summary()


@router.get("/world_services")
def get_world_services(character_id: str):
    """获取当前地点的商店、神社赛钱祈愿、NPC以物易物、节庆与文文。新闻"""
    from backend.services.world_economy_service import get_world_services_view
    character = _require_character(character_id)
    return get_world_services_view(character)


@router.post("/world_service_action")
async def world_service_action(request: WorldServiceActionRequest):
    """执行零AI消耗的地点交互：神社祈愿、商店购买、永远亭诊治/炼药、NPC交换、节庆活动"""
    from backend.services.world_economy_service import (
        get_world_services_view,
        perform_world_service_action,
    )
    character_id = request.character_id.strip()
    action = request.action.strip()

    def change(character, tasks):
        try:
            outcome = perform_world_service_action(
                character,
                action=action,
                item_id=request.item_id.strip(),
                npc_name=request.npc_name.strip(),
                amount=request.amount,
                spellcard_name=request.spellcard_name.strip(),
                trait=request.trait.strip(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        advance_onboarding(character, "service")
        return {
            "status": "ok",
            "result": outcome,
            "services": get_world_services_view(character),
            "onboarding": public_onboarding(character),
            "character": character,
        }

    return await execute_character_command(
        character_id,
        request.operation_id,
        {
            "command": "world_service_action",
            "character_id": character_id,
            "action": action,
            "item_id": request.item_id,
            "npc_name": request.npc_name,
            "amount": request.amount,
            "spellcard_name": request.spellcard_name.strip(),
            "trait": request.trait.strip(),
        },
        change,
        create_snapshot=False,
    )


@router.post("/recover_defeat")
async def recover_defeat(request: RecoverDefeatRequest):
    """东方风昏迷救护：被救回永远亭或博丽神社休养并恢复行动能力"""
    from backend.services.world_economy_service import recover_from_defeat

    character_id = request.character_id.strip()

    def change(character, tasks):
        if request.plan and not request.plan.matches(character):
            raise HTTPException(409, detail="救护记录已有变化，请核对最新状态后再决定。")
        try:
            recovery = recover_from_defeat(character, destination=request.destination)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "ok", "recovery": recovery, "character": character}

    return await execute_character_command(
        character_id,
        request.operation_id,
        {
            "command": "recover_defeat", "character_id": character_id, "destination": request.destination,
            **({"plan": request.plan.model_dump()} if request.plan else {}),
        },
        change,
    )


def _record_chapter_change(character, result):
    """Persist the same line for the command receipt, reloads and history pages."""
    if "banquet" in result:
        if result["banquet"].get("already_held"):
            return result
        speaker, detail = "博丽神社庆功宴", result["banquet"]["summary"]
    elif "peace_mode" in result:
        speaker, detail = "和平日常", result["peace_mode"]["summary"]
    else:
        speaker = "新异变传闻"
        issue = result["new_incident"]
        label = "新章启幕"
        if issue.get("cycle"):
            mode = "（高难）" if issue.get("hard_mode") else ""
            label = f"第 {issue['cycle']} 周目{mode}启幕"
        detail = f"〔{label}〕{issue['title']}　{issue.get('rumor') or '新的异变传闻在幻想乡各处浮现。'}"
    line = {
        "message_id": uuid.uuid4().hex, "role": "system", "speaker": speaker, "content": detail,
        "scene": (character.get("status") or {}).get("current_scene"),
        "timestamp": datetime.now().isoformat(), "is_dead": False,
    }
    character.setdefault("conversation_history", []).append(line)
    result["entry"] = line
    return result


@router.post("/incident_command")
async def incident_command(request: IncidentCommandRequest):
    """执行异变章节操作：举办博丽神社庆功宴、开启下一章、开启二周目（NG+）或进入和平日常模式"""
    from backend.services.campaign_service import (
        _start_repeat_cycle,
        enter_peace_mode,
        finalize_incident_history,
    )
    from backend.services.incident_service import (
        ensure_incident_state,
        hold_incident_banquet,
        load_incident_definitions,
        start_next_incident,
    )
    from backend.services.world_economy_service import ensure_aya_news_edition

    character_id = request.character_id.strip()
    action = request.action

    def transition(character, tasks):
        if request.plan and not request.plan.matches(character):
            raise HTTPException(status_code=409, detail="存档已有变化，请核对当前异变后再决定。")
        if (character.get("status") or {}).get("is_dead") is True:
            raise HTTPException(
                status_code=409,
                detail="角色当前处于重伤昏迷状态，无法执行异变指令，请先接受救护休养",
            )
        advance_onboarding(character, "incident")
        is_gm = bool(character.get("gm_mode"))
        incident = ensure_incident_state(character, tasks)
        definitions = load_incident_definitions()
        is_final_resolved = (
            incident.get("status") == "resolved"
            and int(incident.get("sequence_index", 0) or 0) >= max(0, len(definitions) - 1)
        )
        in_peace_mode = bool(
            incident.get("peace_mode") or (character.get("campaign_state") or {}).get("peace_mode")
        )
        if action == "banquet":
            try:
                banquet_res = hold_incident_banquet(
                    character, tasks, travel_to_shrine=request.travel_to_shrine
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {
                "status": "ok",
                "banquet": banquet_res,
                "incident_state": character.get("incident_state"),
                "current_scene": (character.get("status") or {}).get("current_scene"),
                "character": character,
            }
        if action == "start_ng_plus":
            if not is_gm and not (is_final_resolved or in_peace_mode):
                raise HTTPException(
                    status_code=400,
                    detail="需先解决终章（第 12 章）异变或处于和平日常模式，才可开启二周目（NG+）",
                )
            finalize_incident_history(character)
            next_def = _start_repeat_cycle(character, tasks, hard_mode=request.hard_mode)
            ensure_aya_news_edition(character, force=True)
            return {
                "status": "ok",
                "new_incident": {
                    "id": next_def["id"],
                    "title": next_def["title"],
                    "rumor": next_def.get("rumor", ""),
                    "cycle": (character.get("campaign_state") or {}).get("cycle", 2),
                    "hard_mode": bool(request.hard_mode),
                },
                "incident_state": character.get("incident_state"),
                "campaign_state": character.get("campaign_state"),
                "character": character,
            }
        if action == "enter_peace_mode":
            if not is_gm and not is_final_resolved:
                raise HTTPException(
                    status_code=400,
                    detail="需先解决终章（第 12 章）异变，才可进入和平日常模式",
                )
            try:
                peace = enter_peace_mode(character)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {
                "status": "ok",
                "peace_mode": peace,
                "incident_state": character.get("incident_state"),
                "campaign_state": character.get("campaign_state"),
                "character": character,
            }
        if not is_gm and incident.get("status") != "resolved":
            raise HTTPException(
                status_code=400,
                detail="当前异变尚未解决，无法开启下一章异变",
            )
        try:
            next_def = start_next_incident(character, tasks)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not next_def:
            raise HTTPException(
                status_code=400,
                detail="已通关全部 12 章异变，可选择「开启二周目（NG+）」或「留在和平日常模式」",
            )
        ensure_aya_news_edition(character, force=True)
        return {
            "status": "ok",
            "new_incident": {"id": next_def["id"], "title": next_def["title"], "rumor": next_def.get("rumor", "")},
            "incident_state": character.get("incident_state"),
            "character": character,
        }

    def change(character, tasks):
        return _record_chapter_change(character, transition(character, tasks))

    return await execute_character_command(
        character_id,
        request.operation_id,
        {
            "command": "incident_command",
            **({"plan": request.plan.model_dump()} if request.plan else {}),
            "character_id": character_id,
            "action": action,
            "travel_to_shrine": request.travel_to_shrine,
            "hard_mode": request.hard_mode,
        },
        change,
    )


@router.post("/aya_news/read")
async def mark_aya_news_read(request: AyaNewsReadRequest):
    """将《文文。新闻》全部标为已读"""
    character_id = request.character_id.strip()

    def change(character, tasks):
        for item in character.get("aya_news") or []:
            if isinstance(item, dict):
                item["read"] = True
        advance_onboarding(character, "news")
        return {
            "status": "ok",
            "aya_news": character.get("aya_news") or [],
            "onboarding": public_onboarding(character),
        }

    return await execute_character_command(
        character_id,
        request.operation_id,
        {"command": "aya_news_read", "character_id": character_id},
        change,
    )


@router.post("/end_session")
async def end_session(request: EndSessionRequest):
    if isinstance(request, dict):
        request = EndSessionRequest.model_validate(request)
    req_dict = request.model_dump()
    async def change(character, tasks):
        character_id = request.character_id
        if not character_id:
            raise HTTPException(status_code=400, detail="缺少 character_id")
        character["last_played"] = datetime.now().isoformat()
        return {"status": "ok", "message": "会话已结束，数据已保存"}
    payload = {key: value for key, value in req_dict.items() if key != "operation_id"}
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "end_session", **payload}, change)


@router.post("/rate_message")
async def rate_message(request: RateMessageRequest):
    async def change(character, tasks):
        history = hydrate_history(character)
        index = request.message_index
        if request.message_id:
            index = next((i for i, item in enumerate(history) if item.get("message_id") == request.message_id), -1)
        if index is None or index < 0 or index >= len(history):
            raise HTTPException(status_code=400, detail="消息索引无效")
        history[index]["rating"] = request.rating
        history[index]["rated_at"] = datetime.now().isoformat()
        character["narrative_feedback_summary"] = summarize_rated_samples(character)
        return {
            "status": "ok",
            "summary": character["narrative_feedback_summary"],
        }
    payload = request.model_dump(exclude={"operation_id"})
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "rate_message", **payload}, change)
