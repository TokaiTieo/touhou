"""Strict Pydantic request models for Phase 1/2 API endpoints."""

from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, Field, model_validator


class WorldServiceActionRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal[
        "shrine_donate",
        "buy_item",
        "eientei_purify",
        "eientei_brew",
        "npc_barter",
        "festival_activity",
    ]
    item_id: str = Field(default="", max_length=128)
    npc_name: str = Field(default="", max_length=128)
    amount: int = Field(default=10, ge=1, le=100)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class IncidentCommandRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["banquet", "start_next", "start_ng_plus", "enter_peace_mode"]
    travel_to_shrine: bool = False
    hard_mode: bool = False
    operation_id: Optional[str] = Field(default=None, max_length=128)


class AyaNewsReadRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class TravelRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    target_scene: Optional[str] = Field(default=None, max_length=128)
    scene: Optional[str] = Field(default=None, max_length=128)
    retreat_duel: bool = True
    operation_id: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def require_destination(self):
        dest = str(self.target_scene or self.scene or "").strip()
        if not dest:
            raise ValueError("缺少 target_scene")
        self.target_scene = dest
        return self


class AddNpcRequest(BaseModel):
    npc: Dict[str, Any]


class RecoverDefeatRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    destination: Literal["永远亭", "博丽神社"] = "永远亭"
    operation_id: Optional[str] = Field(default=None, max_length=128)
