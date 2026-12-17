"""Server-bound identities and a deliberately small NPC command vocabulary."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


PERMISSION_VERSION = 1
MAX_PARTICIPANTS = 6


class Reader(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    save_id: str
    epoch: str
    npc_id: str
    task_id: str
    permission_version: int = PERMISSION_VERSION


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["speak", "invite", "accept", "reject", "reschedule", "wait", "plan", "investigate", "use", "offer", "transfer", "relationship"]
    text: str = Field(default="", max_length=1800)
    target_id: str = Field(default="", max_length=120)
    event_id: str = Field(default="", max_length=160)
    item: str = Field(default="", max_length=100)
    quantity: int = Field(default=1, ge=1, le=100)
    hour: float | int | None = Field(default=None, ge=0, le=1000000)
    scene: str = Field(default="", max_length=120)
    relationship_kind: Literal["invitation", "confession", "deepen"] = "invitation"
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def domain_fields(self):
        required = {
            "speak": ("text",), "invite": ("target_id", "scene"),
            "accept": ("event_id",), "reject": ("event_id",),
            "reschedule": ("event_id", "scene"), "plan": ("text",),
            "investigate": ("target_id",), "use": ("item",),
            "offer": ("item", "target_id"), "transfer": ("item", "target_id"),
            "relationship": ("text",),
        }
        for name in required.get(self.kind, ()):
            if not getattr(self, name).strip():
                raise ValueError(f"{self.kind} requires {name}")
        if self.kind in ("invite", "reschedule") and self.hour is None:
            raise ValueError("Appointments require an absolute game hour")
        allowed = {
            "speak": {"text", "target_id", "evidence_ids"},
            "invite": {"target_id", "hour", "scene", "text"},
            "accept": {"event_id"}, "reject": {"event_id", "text"},
            "reschedule": {"event_id", "hour", "scene", "text"},
            "wait": {"text"}, "plan": {"text"},
            "investigate": {"target_id", "evidence_ids"},
            "use": {"item", "quantity"}, "offer": {"item", "quantity", "target_id"},
            "transfer": {"item", "quantity", "target_id"},
            "relationship": {"text", "relationship_kind"},
        }
        defaults = {key: field.get_default(call_default_factory=True) for key, field in type(self).model_fields.items()}
        for key in self.model_fields_set - allowed[self.kind] - {"kind"}:
            if getattr(self, key) != defaults[key]:
                raise ValueError(f"{key} is not permitted for {self.kind}")
        return self


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    commands: list[Command] = Field(min_length=1, max_length=4)


class HostNarration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    description: str = Field(min_length=1, max_length=6000)
    cited_event_ids: list[str] = Field(default_factory=list, max_length=60)
    task_updates: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    new_location: dict[str, Any] | None = None
    open_event: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_nullable_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if normalized.get("task_updates") is None and "task_updates" in normalized:
            normalized["task_updates"] = []
        if normalized.get("cited_event_ids") is None and "cited_event_ids" in normalized:
            normalized["cited_event_ids"] = []
        if isinstance(normalized.get("new_location"), str):
            loc_name = normalized["new_location"].strip()
            normalized["new_location"] = {"name": loc_name, "type": "existing"} if loc_name else None
        return normalized


def proposal_schema():
    """Expose the domain-field validator to the model instead of a loose union."""
    schema = Proposal.model_json_schema()
    properties = schema["$defs"]["Command"]["properties"]
    fields = {
        "speak": (["text"], ["target_id", "evidence_ids"]),
        "invite": (["target_id", "hour", "scene"], ["text"]),
        "accept": (["event_id"], []), "reject": (["event_id"], ["text"]),
        "reschedule": (["event_id", "hour", "scene"], ["text"]),
        "wait": ([], ["text"]), "plan": (["text"], []),
        "investigate": (["target_id"], ["evidence_ids"]),
        "use": (["item"], ["quantity"]),
        "offer": (["item", "target_id"], ["quantity"]),
        "transfer": (["item", "target_id"], ["quantity"]),
        "relationship": (["text"], ["relationship_kind"]),
    }
    schema["$defs"]["Command"] = {"oneOf": [
        {"type": "object", "additionalProperties": False,
         "properties": {"kind": {"const": kind}, **{key: properties[key] for key in required + optional}},
         "required": ["kind", *required]} for kind, (required, optional) in fields.items()]}
    return schema


def compact_proposal_schema() -> dict:
    """Compact deterministic command schema for LLM prompts (full Pydantic validation still runs)."""
    return {
        "root": {"commands": "array(1..4) of command objects (no extra/null keys)"},
        "kinds": {
            "speak": {"required": ["text"], "optional": ["target_id", "evidence_ids"]},
            "invite": {"required": ["target_id", "hour", "scene"], "optional": ["text"]},
            "accept": {"required": ["event_id"]},
            "reject": {"required": ["event_id"], "optional": ["text"]},
            "reschedule": {"required": ["event_id", "hour", "scene"], "optional": ["text"]},
            "wait": {"optional": ["text"]},
            "plan": {"required": ["text"]},
            "investigate": {"required": ["target_id"], "optional": ["evidence_ids"]},
            "use": {"required": ["item"], "optional": ["quantity"]},
            "offer": {"required": ["item", "target_id"], "optional": ["quantity"]},
            "transfer": {"required": ["item", "target_id"], "optional": ["quantity"]},
            "relationship": {"required": ["text"], "optional": ["relationship_kind(invitation|confession|deepen)"]},
        },
    }


def compact_host_schema(allowed_event_ids: list[str]) -> dict:
    cited_prop = (
        {"type": "array", "items": {"type": "string", "enum": list(allowed_event_ids)}}
        if allowed_event_ids
        else {"type": "array", "maxItems": 0}
    )
    return {
        "type": "object",
        "properties": {
            "description": {"type": "string"},
            "cited_event_ids": cited_prop,
            "task_updates": {"type": ["array", "null"]},
            "new_location": {"type": ["object", "null"]},
            "open_event": {"type": ["object", "null"]},
        },
        "required": ["description", "cited_event_ids"],
        "additionalProperties": False,
    }


def compact_retrieval_schema(kind: str = "environment") -> dict:
    schema = {
        "description": "string scene & dialogue narration",
        "time_cost": "number(0..12)",
        "is_dead": "boolean",
        "new_location": "null or {name, type}",
        "relationship_update": "null or 'NPC:态度(原因)'",
        "task_updates": "array of {action, task_id, name?, info, priority?}",
        "memory_updates": "array of {npc_name, summary, tags, importance, emotion}",
        "open_event": "null or event object",
        "spellcard_result": "null or spellcard object",
        "player_state_delta": "object",
    }
    if kind == "npc_dialogue":
        schema["exit_dialogue"] = "boolean"
    return schema


class AgentLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concurrency: int = Field(default=3, ge=1, le=3)
    max_requests: int = Field(default=10, ge=1, le=20)
    max_tokens: int = Field(default=500000, ge=1000, le=1000000)
    max_output_tokens: int = Field(default=1800, ge=128, le=4096)
    timeout_seconds: int = Field(default=240, ge=30, le=600)


def default_agent_state():
    return {"version": 1, "mode": "legacy", "permission_version": PERMISSION_VERSION,
            "events": [], "consumed_events": [], "last_turn": {}}
