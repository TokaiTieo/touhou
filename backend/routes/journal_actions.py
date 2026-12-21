"""Shared, retry-safe transport for optional activities kept in the current save."""

import asyncio

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend import world_manager as storage
from backend.services.character_commands import execute_character_command
from backend.services.character_view_service import character_state
from backend.services.storage_paths import require_identifier


class JournalCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character_id: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=1, max_length=128)
    revision: StrictInt = Field(ge=0)
    epoch: str = Field(max_length=160)


def read_page(character_id, view):
    character = storage.load_character(require_identifier(character_id))
    if not character:
        raise HTTPException(404, detail="角色不存在")
    try:
        return character, view(character)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


async def record_page(request, *, namespace, view, settle, conflict, create_snapshot=True,
                      with_tasks=False, after_commit=None):
    fields = request.model_dump(exclude={"character_id", "operation_id"})

    def change(character, tasks):
        try:
            if with_tasks:
                return settle(character, tasks=tasks, **fields)
            return settle(character, **fields)
        except conflict as exc:
            raise HTTPException(409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc)) from exc

    receipt = await execute_character_command(
        request.character_id, request.operation_id, {namespace: fields}, change,
        create_snapshot=create_snapshot, after_commit=after_commit,
    )
    # Return the latest book even if a delayed retry found an older receipt.
    current, page = await asyncio.to_thread(read_page, request.character_id, view)
    return {"receipt": receipt, "page": page, "character": character_state(current)}
