"""Authenticated travel stories. The client never specifies a reward, guest or destination."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, StrictInt

from backend import world_manager as storage
from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.waymarks import parallel, replay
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


@router.get("/waymarks/parallel")
def compare_journeys(character_id: str, other_id: str):
    if character_id == other_id:
        raise HTTPException(400, detail="请选择另一份记录。")
    try:
        ours = storage.read_character_preview(character_id)
        theirs = storage.read_character_preview(other_id)
    except PermissionError as exc:
        raise HTTPException(503, detail="记录正在使用中，请稍后再翻。") from exc
    if not ours or not theirs or ours.get("world_id") != theirs.get("world_id"):
        raise HTTPException(404, detail="找不到两份相同世界的记录，请刷新后重选。")
    try:
        return parallel.compare(ours, theirs)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        raise HTTPException(422, detail="有一份记录的风物对不上，请先核对存档。") from exc


@router.post("/waymarks")
async def record(request: WaymarkCommand):
    return await record_page(request, namespace="waymarks", view=view, settle=settle, conflict=StaleMark,
                             with_tasks=True)
