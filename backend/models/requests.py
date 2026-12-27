"""Strict Pydantic request models for Phase 1/2 and Round 2 API endpoints."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator


class WorldServiceActionRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal[
        "shrine_donate",
        "buy_item",
        "eientei_purify",
        "eientei_brew",
        "npc_barter",
        "festival_activity",
        "scarlet_tea_service",
        "myoren_sutra",
        "kappa_workshop",
        "engrave_spellcard",
        "host_tea_banquet",
        "custom_gift",
        "buy_ability_card",
    ]
    item_id: str = Field(default="", max_length=128)
    npc_name: str = Field(default="", max_length=128)
    amount: int = Field(default=10, ge=1, le=100)
    spellcard_name: str = Field(default="", max_length=128)
    trait: str = Field(default="", max_length=32)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class SaveCursor(BaseModel):
    revision: int = Field(ge=0, strict=True)
    epoch: str = Field(max_length=160)

    def matches(self, character: Dict) -> bool:
        return (self.revision == character.get("state_revision", 0)
                and self.epoch == str(character.get("timeline_epoch") or ""))


class IncidentCommandRequest(BaseModel):
    plan: Optional[SaveCursor] = None
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["banquet", "start_next", "start_ng_plus", "enter_peace_mode"]
    travel_to_shrine: bool = False
    hard_mode: bool = False
    operation_id: Optional[str] = Field(default=None, max_length=128)


class AyaNewsReadRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class TravelPlan(SaveCursor):
    """Save revision behind a displayed travel preview."""


class TravelRequest(BaseModel):
    plan: Optional[TravelPlan] = None
    waymark: Optional[str] = Field(default=None, min_length=3, max_length=64)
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
        if self.waymark is not None and (not self.plan or not self.operation_id or not self.operation_id.strip()):
            raise ValueError("请先看过新路的费用和抵达时间。")
        return self


class AddNpcRequest(BaseModel):
    npc: Dict[str, Any]
    character_id: Optional[str] = Field(default=None, max_length=128)
    scope: Optional[Literal["save", "global"]] = None


class CustomNpcManageRequest(BaseModel):
    character_id: str = Field(..., min_length=1, max_length=128)
    action: Literal["upsert", "delete", "import"] = "upsert"
    npc_id: str = Field(default="", max_length=128)
    npc: Optional[Dict[str, Any]] = None
    npcs: List[Dict[str, Any]] = Field(default_factory=list)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class RecoverDefeatRequest(BaseModel):
    plan: Optional[SaveCursor] = None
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
    plan: Optional[SaveCursor] = None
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


class SetProviderRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    base_url: Optional[str] = Field(default="", max_length=512)
    models: List[str] = Field(default_factory=list)
    model: Optional[str] = Field(default="", max_length=128)


class SetModelRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: Optional[str] = Field(default=None, max_length=128)


class TestAiWithKeyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    api_key: Optional[str] = Field(default="", max_length=512)
    use_stored_key: bool = False
    model: Optional[str] = Field(default=None, max_length=128)
    base_url: Optional[str] = Field(default=None, max_length=512)
    models: Optional[List[str]] = None


class UpdateApiKeyRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    api_key: Optional[str] = Field(default="", max_length=512)
    base_url: Optional[str] = Field(default=None, max_length=512)


class AddTaskRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    task: Dict[str, Any] = Field(default_factory=dict)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class DeleteTaskRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    task_id: Optional[str] = Field(default=None, max_length=128)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class RepairSaveRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)


class ImportCharacterRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_data: Any = None
    gm_grant: Optional[str] = Field(default=None, max_length=256)


class ArchiveCharacterRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)


class EndSessionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    operation_id: Optional[str] = Field(default=None, max_length=128)


class UpdateSceneRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    scene: Optional[str] = Field(default=None, max_length=128)


class SelectWorldRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    world_id: Optional[str] = Field(default=None, max_length=128)


class ValidateCharacterRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    user_input: Optional[str] = Field(default="", max_length=8000)


class ConvertToNpcRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    npc_name: Optional[str] = Field(default=None, max_length=64)
    target_character_id: Optional[str] = Field(default=None, max_length=128)


class ObserveNpcRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    character_id: Optional[str] = Field(default=None, max_length=128)
    npc_id: Optional[str] = Field(default=None, max_length=128)
    npc_name: Optional[str] = Field(default=None, max_length=128)
    scene: Optional[str] = Field(default=None, max_length=128)
