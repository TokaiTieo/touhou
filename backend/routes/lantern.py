"""Local story commands use the same queue, revision check and save as normal turns."""

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend import world_manager as storage
from backend.services.character_commands import execute_character_command
from backend.services.character_view_service import character_state
from backend.services.lantern import presentation
from backend.services.lantern.journey import OutdatedPage, settle
from backend.services.storage_paths import require_identifier

router = APIRouter()


class LanternCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character_id: str = Field(min_length=1, max_length=160)
    operation_id: str = Field(min_length=1, max_length=160)
    revision: StrictInt = Field(ge=0)
    save_revision: StrictInt = Field(ge=0)
    current: str = Field(min_length=1, max_length=200)
    epoch: str = Field(max_length=160)
    choice: str = Field(min_length=1, max_length=32)
    path: list[StrictInt] = Field(default_factory=list, max_length=36)


def _page(character_id):
    character = storage.load_character(require_identifier(character_id))
    if not character:
        raise HTTPException(404, "角色不存在")
    try:
        return character, presentation.view(character)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/lantern")
def read_lantern(character_id: str):
    return _page(character_id)[1]


@router.post("/lantern")
async def follow_lantern(request: LanternCommand):
    fields = request.model_dump(exclude={"character_id", "operation_id"})

    def change(character, tasks):
        try:
            return settle(character, tasks, **fields)
        except OutdatedPage as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    receipt = await execute_character_command(
        request.character_id, request.operation_id, {"command": "lantern", **fields}, change,
    )
    current, page = await asyncio.to_thread(_page, request.character_id)
    return {"receipt": receipt, "page": page, "character": character_state(current)}
