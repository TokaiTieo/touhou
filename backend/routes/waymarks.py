"""Authenticated travel stories. The client never specifies a reward, guest or destination."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, StrictInt

from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.waymarks import replay
from backend.services.waymarks.journey import StaleMark, settle
from backend.services.waymarks.presentation import view

router = APIRouter()


class WaymarkCommand(JournalCommand):
    key: str = Field(min_length=3, max_length=64)
    command: Literal["choose", "meet", "join", "visit", "wait", "pair", "stamp", "tea", "share", "sleep", "inn", "relay"]
    partner: str | None = Field(default=None, min_length=3, max_length=64)
    until: float | None = Field(default=None, ge=0, lt=1e12, strict=True, allow_inf_nan=False)
    folds: list[StrictInt] | None = Field(default=None, min_length=5, max_length=5)
    pick: StrictInt | None = Field(default=None, ge=0, le=1)


@router.get("/waymarks")
def read_places(character_id: str):
    return read_page(character_id, view)[1]


@router.get("/waymarks/branches")
def compare_points(character_id: str):
    return read_page(character_id, replay.view)[1]


@router.post("/waymarks")
async def record(request: WaymarkCommand):
    return await record_page(request, namespace="waymarks", view=view, settle=settle, conflict=StaleMark,
                             with_tasks=True)
