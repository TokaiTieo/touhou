"""Authenticated field reports. The client cannot choose the task or reward."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, StrictInt

from backend import world_manager as storage
from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.press import photography
from backend.services.press.journey import StaleEdition, after_commit, settle
from backend.services.press.presentation import view

router = APIRouter()


class PressCommand(JournalCommand):
    command: Literal["follow", "inspect", "interview", "prove", "issue", "recover"]
    key: str = Field(min_length=1, max_length=64)
    pick: StrictInt | None = Field(default=None, ge=0, le=1)
    order: list[StrictInt] | None = Field(default=None, min_length=1, max_length=3)


def current_page(character, assist=False):
    tasks = storage.load_tasks(character["character_id"])
    return view(character, tasks=tasks, assist=assist)


@router.get("/press")
def read_edition(character_id: str, assist: bool = False):
    return read_page(character_id, lambda character: current_page(character, assist=assist))[1]


@router.post("/press")
async def record(request: PressCommand):
    return await record_page(
        request, namespace="press", view=current_page, settle=settle, conflict=StaleEdition,
        with_tasks=True, after_commit=after_commit if request.command == "issue" else None,
    )


class ExposureCommand(JournalCommand):
    plate_id: str = Field(min_length=1, max_length=80)
    path: str = Field(min_length=12, max_length=18, pattern=r"^[0-6]+$")


@router.get("/press/photo")
def read_photo(character_id: str, plate_id: str):
    return read_page(character_id, lambda character: photography.view(character, plate_id))[1]


@router.post("/press/photo")
async def expose(request: ExposureCommand):
    return await record_page(
        request, namespace="press_photo", view=lambda character: photography.view(character, request.plate_id),
        settle=photography.settle, conflict=StaleEdition,
    )
