"""The client chooses a tactic, never a result, cost, participant list or reward."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from backend.routes.journal_actions import JournalCommand, read_page, record_page
from backend.services.kites import meeting

router = APIRouter()


class KiteAction(JournalCommand):
    move: Literal["read_pattern", "graze", "switch_card", "ally_assist", "final", "peace", "leave", "deliver"]
    actor: str = Field(min_length=1, max_length=160)
    card: str | None = Field(default=None, min_length=1, max_length=160)
    thread: str | None = Field(default=None, min_length=1, max_length=80)


@router.get("/kites")
def read(character_id: str):
    return read_page(character_id, meeting.view)[1]


@router.post("/kites")
async def play(request: KiteAction):
    return await record_page(
        request, namespace="kites", view=meeting.view, settle=meeting.settle, conflict=meeting.StaleBout,
        with_tasks=True, after_commit=meeting.after_commit,
    )
