"""Choose and recall outings with characters who are actually here."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, StrictInt

from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.outings.journey import StaleWalk, settle
from backend.services.outings.puzzle import MAX_MOVES
from backend.services.outings.presentation import view

router = APIRouter()


class OutingCommand(JournalCommand):
    command: Literal["invite", "leave", "draw", "answer", "meet", "restore"]
    key: str = Field(min_length=1, max_length=24)
    answer: StrictInt | None = Field(default=None, ge=0, le=1)
    ink: Literal["", "pencil", "lamp", "music"] = ""
    swaps: list[StrictInt] = Field(default_factory=list, max_length=2 * MAX_MOVES)


@router.get("/outings")
def outings(character_id: str):
    return read_page(character_id, view)[1]


@router.post("/outings")
async def walk(request: OutingCommand):
    return await record_page(
        request, namespace="outings", view=view, settle=settle, conflict=StaleWalk,
        create_snapshot=request.command != "leave",
    )
