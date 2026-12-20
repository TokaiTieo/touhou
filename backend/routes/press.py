"""Authenticated field reports. The client cannot choose the task or reward."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, StrictInt

from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.press.journey import StaleEdition, after_commit, settle
from backend.services.press.presentation import view

router = APIRouter()


class PressCommand(JournalCommand):
    command: Literal["follow", "inspect", "interview", "prove", "issue"]
    key: str = Field(min_length=1, max_length=64)
    pick: StrictInt | None = Field(default=None, ge=0, le=1)
    order: list[StrictInt] | None = Field(default=None, min_length=1, max_length=3)


@router.get("/press")
def read_edition(character_id: str, assist: bool = False):
    return read_page(character_id, lambda character: view(character, assist=assist))[1]


@router.post("/press")
async def record(request: PressCommand):
    return await record_page(
        request, namespace="press", view=view, settle=settle, conflict=StaleEdition,
        with_tasks=True, after_commit=after_commit if request.command == "issue" else None,
    )
