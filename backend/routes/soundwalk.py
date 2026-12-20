"""Optional field recordings. No model request and no client-specified destination."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.soundwalk.journey import StaleScore, settle
from backend.services.soundwalk.presentation import view

router = APIRouter()


class SoundwalkCommand(JournalCommand):
    command: Literal["listen", "collect", "release", "meet", "switch", "perform"]
    voice: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=8, pattern=r"^[1-5]*$")


@router.get("/soundwalk")
def read_songbook(character_id: str):
    return read_page(character_id, view)[1]


@router.post("/soundwalk")
async def record(request: SoundwalkCommand):
    return await record_page(
        request, namespace="soundwalk", view=view, settle=settle, conflict=StaleScore,
        create_snapshot=request.command in ("listen", "collect", "perform", "meet"),
    )
