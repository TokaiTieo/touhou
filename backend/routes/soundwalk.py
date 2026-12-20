"""Optional field recordings. No model request and no client-specified destination."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend import world_manager as storage
from backend.services.character_commands import execute_character_command
from backend.services.character_view_service import character_state
from backend.services.soundwalk import presentation
from backend.services.soundwalk.journey import StaleScore, settle
from backend.services.storage_paths import require_identifier

router = APIRouter()


class SoundwalkCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character_id: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=1, max_length=128)
    revision: StrictInt = Field(ge=0)
    epoch: str = Field(max_length=160)
    command: Literal["listen", "collect", "release", "meet", "switch", "perform"]
    voice: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=8, pattern=r"^[1-5]*$")


def _page(character_id):
    character = storage.load_character(require_identifier(character_id))
    if not character:
        raise HTTPException(404, detail="角色不存在")
    try:
        return character, presentation.view(character)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.get("/soundwalk")
def read_songbook(character_id: str):
    return _page(character_id)[1]


@router.post("/soundwalk")
async def record(request: SoundwalkCommand):
    fields = request.model_dump(exclude={"character_id", "operation_id"})

    def change(character, tasks):
        try:
            return settle(character, **fields)
        except StaleScore as exc:
            raise HTTPException(409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, detail=str(exc)) from exc

    receipt = await execute_character_command(
        request.character_id, request.operation_id, {"soundwalk": fields}, change,
        create_snapshot=request.command in ("listen", "collect", "perform", "meet"),
    )
    current, page = _page(request.character_id)
    return {"receipt": receipt, "page": page, "character": character_state(current)}
