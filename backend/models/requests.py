"""Strict Pydantic request models for Phase 1/2 and Round 2 API endpoints."""

from typing import Any, Dict, List, Literal, Optional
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
    character_id: Optional[str] = Field(default=None, max_length=128)
    scope: Literal["save", "global"] = "save"


class CustomNpcManageRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["upsert", "delete", "import"] = "upsert"
    npc_id: str = Field(default="", max_length=128)
    npc: Optional[Dict[str, Any]] = None
    npcs: List[Dict[str, Any]] = Field(default_factory=list)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class RecoverDefeatRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    destination: Literal["永远亭", "博丽神社"] = "永远亭"
    operation_id: Optional[str] = Field(default=None, max_length=128)


class PromiseLedgerRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["add", "complete", "dismiss", "pin", "unpin", "resolve", "reopen", "delete"]
    promise_id: str = Field(default="", max_length=128)
    entry_id: str = Field(default="", max_length=128)
    text: str = Field(default="", max_length=200)
    npc_name: str = Field(default="", max_length=64)
    npc: str = Field(default="", max_length=64)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class NarrativePreferencesRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    style: Optional[Literal["balanced", "light", "epic", "slice_of_life", "lighthearted", "serious", "literary"]] = None
    length: Optional[Literal["concise", "medium", "detailed", "balanced"]] = None
    npc_initiative: Optional[Literal["restrained", "normal", "proactive", "low", "medium", "high"]] = None
    operation_id: Optional[str] = Field(default=None, max_length=128)


class CreateSnapshotRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    label: str = Field(default="手动分支", max_length=80)


class CustomSpellcardRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["create", "delete"] = "create"
    name: str = Field(..., min_length=1, max_length=40)
    trait: Literal["homing", "spread", "laser", "barrier"] = "homing"
    description: str = Field(default="", max_length=120)
    equip_now: bool = True
    operation_id: Optional[str] = Field(default=None, max_length=128)


class BondTrackRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    npc_name: str = Field(..., min_length=1, max_length=64)
    archetype: Literal["confidant", "danmaku_rival", "faction_ally", "romance"]
    operation_id: Optional[str] = Field(default=None, max_length=128)
