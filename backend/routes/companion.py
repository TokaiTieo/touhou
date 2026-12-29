"""Authenticated traveling companion API (strict schema, optimistic locking, idempotent)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend import world_manager as storage
from backend.services.character_commands import execute_character_command
from backend.services.companion_service import (
    companion_summary,
    dismiss_companion,
    invite_companion,
)
from backend.services.storage_paths import require_identifier

router = APIRouter()


class StrictSaveCursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)
    epoch: str = Field(max_length=160)

    def matches(self, character: dict) -> bool:
        return (
            self.revision == character.get("state_revision", 0)
            and self.epoch == str(character.get("timeline_epoch") or "")
        )


class CompanionCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["invite", "dismiss"]
    npc_name: str = Field(default="", max_length=64)
    plan: Optional[StrictSaveCursor] = None
    operation_id: Optional[str] = Field(default=None, max_length=128)


@router.get("/companion")
def get_companion_status(character_id: str):
    character = storage.load_character(require_identifier(character_id))
    if not character:
        raise HTTPException(404, detail="角色不存在")
    summary = companion_summary(character)
    return {
        "character_id": character_id,
        "companion": summary,
        "active_companion": summary,
        "revision": character.get("state_revision", 0),
        "state_revision": character.get("state_revision", 0),
        "epoch": str(character.get("timeline_epoch") or ""),
    }


@router.post("/companion")
async def manage_companion(request: CompanionCommandRequest):
    character_id = request.character_id.strip()
    fingerprint = {
        "command": "companion",
        "character_id": character_id,
        "action": request.action,
        "npc_name": request.npc_name.strip(),
    }
    if request.plan is not None:
        fingerprint["plan"] = request.plan.model_dump()

    def change(character, _tasks):
        if request.plan is not None and not request.plan.matches(character):
            raise HTTPException(409, detail="行程或人物状态已有变化，请刷新后再试。")
        try:
            if request.action == "invite":
                outcome = invite_companion(character, request.npc_name)
            else:
                outcome = dismiss_companion(character)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        entry = None
        if outcome.get("changed") and outcome.get("note"):
            here = str((character.get("status") or {}).get("current_scene") or "博丽神社")
            entry = {
                "message_id": uuid4().hex,
                "role": "system",
                "speaker": "系统",
                "scene": here,
                "content": outcome["note"],
                "timestamp": datetime.now().isoformat(),
                "is_dead": False,
            }
            character.setdefault("conversation_history", []).append(entry)

        return {
            "status": "ok",
            "action": request.action,
            "changed": bool(outcome.get("changed")),
            "previous": outcome.get("previous"),
            "companion": outcome.get("companion"),
            "active_companion": outcome.get("companion"),
            "state_revision": int(character.get("state_revision", 0) or 0) + 1,
            "note": outcome.get("note") or "",
            "entry": entry,
            "character": character,
        }

    return await execute_character_command(
        character_id,
        request.operation_id,
        fingerprint,
        change,
        create_snapshot=False,
    )
