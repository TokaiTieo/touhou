"""Durable, idempotent character commands sharing the player turn queue."""

import asyncio
import hashlib
import inspect
import json
import uuid
from functools import wraps

from fastapi import HTTPException
from backend.services.turn_coordinator import turn_coordinator
from backend.services.storage_paths import require_identifier
from backend.services.character_view_service import command_result


def serialize_character_access(handler):
    """Queue one existing lifecycle handler without changing its storage logic.

    Sync ``def`` handlers are offloaded via ``asyncio.to_thread`` so file/SQLite
    I/O never blocks the FastAPI event loop while still respecting the per-character lock.
    """
    is_async = inspect.iscoroutinefunction(handler)

    async def _invoke(*args, **kwargs):
        if is_async:
            return await handler(*args, **kwargs)
        return await asyncio.to_thread(handler, *args, **kwargs)

    @wraps(handler)
    async def wrapped(*args, **kwargs):
        request = args[0] if args else kwargs.get("request", kwargs.get("character_id"))
        owner = request.get("character_id") if isinstance(request, dict) else getattr(request, "character_id", request if isinstance(request, str) else None)
        if not owner:
            return await _invoke(*args, **kwargs)
        require_identifier(owner)
        try:
            return await turn_coordinator.execute(
                character_id=str(owner),
                turn_id=f"access:{uuid.uuid4()}",
                kind="command",
                operation=lambda: _invoke(*args, **kwargs),
            )
        except TimeoutError as exc:
            raise HTTPException(status_code=409, detail="角色当前正忙，请稍后重试") from exc
    return wrapped


async def execute_character_command(character_id, operation_id, payload, change, *, create_snapshot: bool = True, after_commit=None):
    require_identifier(character_id)
    from backend import world_manager as storage

    identity = str(operation_id or uuid.uuid4())
    if len(identity) > 160:
        raise HTTPException(400, "操作标识过长")
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

    async def execute():
        character = storage.load_character(character_id)
        if not character:
            raise HTTPException(404, "角色不存在")
        for item in character.get("command_receipts", []):
            if item["id"] == identity:
                if item["fingerprint"] != fingerprint:
                    raise HTTPException(409, "操作标识已用于其他内容，请刷新后重试")
                return command_result(item["result"])
        tasks = storage.load_tasks(character_id)
        char_revision, task_revision = character.get("state_revision", 0), tasks.get("state_revision", 0)
        result = change(character, tasks)
        if inspect.isawaitable(result):
            result = await result
        result = command_result(result)
        if isinstance(result.get("character"), dict) and result["character"].get("character_id") == character_id:
            # This receipt and the state below are committed atomically. A
            # stale write aborts both, so the response names the new revision.
            committed_revision = char_revision + 1
            result["character"]["state_revision"] = committed_revision
            if "state_revision" in result:
                result["state_revision"] = committed_revision
        receipts = character.setdefault("command_receipts", [])
        receipts.append({"id": identity, "fingerprint": fingerprint, "result": result})
        character["command_receipts"] = receipts[-60:]
        try:
            storage.save_turn_bundle(character_id, character, tasks,
                                     expected_character_revision=char_revision,
                                     expected_tasks_revision=task_revision,
                                     create_snapshot=create_snapshot)
        except storage.StaleTurnError as exc:
            raise HTTPException(409, "存档已更新，本次操作未覆盖新状态，请刷新后重试") from exc
        if after_commit is not None:
            after_commit(character)
        return result

    try:
        return await turn_coordinator.execute(character_id=character_id,
            turn_id=f"command:{uuid.uuid4()}", kind="command", operation=execute)
    except TimeoutError as exc:
        raise HTTPException(409, "上一操作仍在执行，请稍后以原操作标识重试") from exc
