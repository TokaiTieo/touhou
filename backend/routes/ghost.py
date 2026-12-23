# backend/routes/ghost.py
# 幽灵模式核心路由（环境交互、NPC对话、系统助手）

import json
import logging
import sys
import re
import asyncio
from threading import Event
from datetime import datetime
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, field_validator, model_validator
from backend.utils.logging_config import safe_error_detail

logger = logging.getLogger(__name__)
from backend.services.npc_identity_service import canonical_npc_id, canonical_npc_name, load_npc_document, resolve_npc
from backend.services.history_context_service import select_history, select_recent_history
from backend.services.npc_attribution_service import interaction_targets, validate_scene_npcs
from typing import List, Dict, Optional

from backend.world_manager import (
    get_current_world_path,
    get_locations_dir,
    get_world_worldview,
    load_character,
    save_character,
    get_turn_receipt,
    load_tasks,  # noqa: F401 - accessed via deps in ghost_helpers.run_system_helper
    save_tasks,  # noqa: F401 - accessed via deps in ghost_helpers.run_system_helper
)
from backend.services.ai_service import (
    call_ai_async,
    set_stream_context,
    reset_stream_context,
    get_last_ai_usage,
    get_last_ai_error,
    get_last_ai_runtime,
)
from backend.services.ai_service import ai_service
from backend.services.ai_diagnostics_service import response_format_error, update_usage_stats
from backend.services.relationship_service import get_current_relationships
from backend.services.relationship_policy_service import (
    format_relationship_policy_context,
    observe_relationship_boundaries,
)
from backend.services.game_rules import preview_turn_ruling, format_ruling_for_prompt
from backend.services.life_simulation_service import format_life_action_preview
from backend.services.incident_service import sync_incident_from_tasks
from backend.services.ai_contracts import DialogueTurnResult, EnvironmentTurnResult, parse_turn_response
from backend.services.turn_context_service import (
    format_history_for_ai,
    format_locations_for_ai as _format_locations_for_ai,
    format_npcs_for_ai,
    format_player_state_for_ai,
    get_world_info_context as _get_world_info_context,
)
from backend.services.story_summary_service import (
    format_story_director_for_ai,
    format_story_summary_for_ai,
)
from backend.services.progression_service import format_progression_for_ai
from backend.services.turn_prompt_service import render_prompt_parts
from backend.services.context_budget_service import budget_context_sections
from backend.services.turn_models import TurnInput
from backend.services.turn_runner import turn_runner
from backend.services.turn_coordinator import turn_coordinator
from backend.services.turn_workflow import (
    clear_turn_checkpoint,
    get_persisted_turn_status,
    run_turn_workflow,
    workflow_enabled,
)
from backend.services.consequence_service import format_consequence_context
from backend.services.offline_context_bridge import format_offline_context_for_ai
from backend.services.npc_simulation_service import format_npc_simulation_context
from backend.services.npc_agency_service import format_npc_agency_context
from backend.services import npc_memory_service as memory_runtime
from backend.config import PROMPTS_DIR, PRIVATE_DEBUG
from backend.security import consume_gm_grant, gm_env_enabled, matches_gm_keyword

from backend.services.character_commands import serialize_character_access

router = APIRouter()
PROMPT_MEMORY_MIN_RELEVANCE = 0.08


# ========== Pydantic 模型 ==========
class EnvironmentInteractRequest(BaseModel):
    record_history: bool = False
    character_id: str
    chapter_index: int = 1
    scene: str
    player_name: str
    user_input: Dict[str, str]
    history: List[Dict] = []
    scene_npcs: List[Dict] = []
    interaction_npc_ids: List[str] = []
    turn_id: Optional[str] = None
    gm_grant: Optional[str] = None
    _scene_identities = field_validator("scene_npcs")(validate_scene_npcs)


class NPCDialogueRequest(BaseModel):
    record_history: bool = False
    character_id: str
    chapter_index: int = 1
    scene: str
    player_name: str
    npc_id: str
    npc_name: str
    user_input: str
    is_greeting: bool = False
    is_continue: bool = False
    history: List[Dict] = []
    scene_npcs: List[Dict] = []
    turn_id: Optional[str] = None
    gm_grant: Optional[str] = None
    _scene_identities = field_validator("scene_npcs")(validate_scene_npcs)

    @field_validator("npc_id", mode="before")
    @classmethod
    def resolve_id(cls, value):
        return canonical_npc_id(value) if isinstance(value, str) else value

    @field_validator("npc_name", mode="before")
    @classmethod
    def resolve_name(cls, value):
        return canonical_npc_name(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def consistent_identity(self):
        by_id, by_name = resolve_npc(self.npc_id), resolve_npc(self.npc_name)
        if (by_id and by_id["name"] != self.npc_name) or (by_name and by_name["id"] != self.npc_id):
            raise ValueError("NPC 名称与 ID 不一致，请刷新人物列表后重试")
        return self


class TurnControlRequest(BaseModel):
    character_id: str
    turn_id: str


class SystemHelperRequest(BaseModel):
    character_id: str
    query: str
    player_name: str
    player_identity: str
    current_scene: str
    resources: Dict = {}
    reputation: Dict = {}
    unlocked_locations: List = []
    current_goals: List = []
    active_tasks: List = []
    history: List[Dict] = []
    extra_context: Dict = {}
    gm_grant: Optional[str] = None


class JsonDescriptionExtractor:
    """Incrementally extracts the top-level JSON description string from model chunks."""

    def __init__(self, emit):
        self.emit = emit
        self.state = "search"
        self.brace_depth = 0
        self.in_string = False
        self.str_escape = False
        self.key_chars = []
        self.key_overflow = False
        self.awaiting_colon = False
        self.awaiting_value_quote = False
        self.escape = False
        self.unicode_digits = ""

    def feed(self, chunk: str):
        output = []
        for char in str(chunk or ""):
            if self.state == "done":
                break
            if self.state == "search":
                if self.in_string:
                    if self.str_escape:
                        self.str_escape = False
                        if self.brace_depth == 1 and not self.key_overflow:
                            if len(self.key_chars) < 24:
                                self.key_chars.append(char)
                            else:
                                self.key_overflow = True
                        continue
                    if char == "\\":
                        self.str_escape = True
                        continue
                    if char == '"':
                        self.in_string = False
                        if self.brace_depth == 1 and not self.key_overflow and "".join(self.key_chars) == "description":
                            self.awaiting_colon = True
                        else:
                            self.awaiting_colon = False
                            self.awaiting_value_quote = False
                        self.key_chars = []
                        self.key_overflow = False
                        continue
                    if self.brace_depth == 1 and not self.key_overflow:
                        if len(self.key_chars) < 24:
                            self.key_chars.append(char)
                        else:
                            self.key_overflow = True
                    continue

                if self.awaiting_value_quote:
                    if char in " \t\r\n":
                        continue
                    self.awaiting_value_quote = False
                    if char == '"':
                        self.state = "string"
                        continue
                    # Value is not a string (e.g. null, object, array); fall through to track structure

                if self.awaiting_colon:
                    if char in " \t\r\n":
                        continue
                    self.awaiting_colon = False
                    if char == ":":
                        self.awaiting_value_quote = True
                        continue

                if char == '"':
                    self.in_string = True
                    self.str_escape = False
                    self.key_chars = []
                    self.key_overflow = False
                elif char == "{":
                    self.brace_depth += 1
                elif char == "}" and self.brace_depth > 0:
                    self.brace_depth -= 1
                continue

            if self.unicode_digits:
                self.unicode_digits += char
                if len(self.unicode_digits) == 5:
                    try:
                        output.append(chr(int(self.unicode_digits[1:], 16)))
                    except ValueError:
                        pass
                    self.unicode_digits = ""
                continue
            if self.escape:
                self.escape = False
                if char == "u":
                    self.unicode_digits = "u"
                else:
                    output.append({"n": "\n", "r": "\r", "t": "\t"}.get(char, char))
                continue
            if char == "\\":
                self.escape = True
            elif char == '"':
                self.state = "done"
            else:
                output.append(char)
        if output:
            self.emit("".join(output))


def _sse_message(event: str, payload: Dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream_endpoint(request, handler):
    client_disconnected = Event()
    turn_id = turn_coordinator.ensure_turn_id(getattr(request, "turn_id", None))
    request.turn_id = turn_id
    turn_cancelled = turn_coordinator.get_cancel_event(request.character_id, turn_id)
    loop = asyncio.get_running_loop()
    queue, buffered_events = turn_coordinator.subscribe_stream(request.character_id, turn_id)

    def emit_text(text: str):
        if text and not turn_cancelled.is_set():
            turn_coordinator.publish_stream(
                request.character_id,
                turn_id,
                "token",
                {"text": text},
                loop=loop,
            )

    def emit_event(event: str, payload: dict):
        if event and not turn_cancelled.is_set():
            turn_coordinator.publish_stream(
                request.character_id,
                turn_id,
                str(event),
                dict(payload or {}),
                loop=loop,
            )

    extractor = JsonDescriptionExtractor(emit_text)

    async def produce():
        token = set_stream_context(extractor.feed, turn_cancelled, on_event=emit_event)
        try:
            result = await handler(request)
            if not client_disconnected.is_set():
                await queue.put(("result", result))
        except HTTPException as exc:
            if not client_disconnected.is_set():
                await queue.put(("error", {"message": str(exc.detail), "status": exc.status_code}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("流式回合异常: %s", type(exc).__name__, exc_info=True)
            if not client_disconnected.is_set():
                await queue.put(("error", {"message": safe_error_detail(exc)}))
        finally:
            reset_stream_context(token)
            if not client_disconnected.is_set():
                await queue.put(("done", {}))

    producer = asyncio.create_task(produce())

    async def event_stream():
        yield _sse_message("ready", {"status": "streaming"})
        for buffered_event, buffered_payload in buffered_events:
            yield _sse_message(buffered_event, buffered_payload)
        try:
            while True:
                try:
                    event, payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": ping\n\n"
                    status = turn_coordinator.get_status(request.character_id, request.turn_id)
                    if status:
                        yield _sse_message("status", {"character_id": request.character_id, "turn_id": request.turn_id, "state": status.state})
                    continue
                if event == "done":
                    break
                yield _sse_message(event, payload)
        except asyncio.CancelledError:
            # Transient SSE disconnect stops pushing to this HTTP response only;
            # the shielded authoritative turn keeps running unless /turn_cancel is called.
            client_disconnected.set()
            raise
        finally:
            client_disconnected.set()
            turn_coordinator.unsubscribe_stream(request.character_id, turn_id, queue)
            if not producer.done():
                producer.cancel()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive"
        }
    )


# ========== 辅助函数 ==========
def load_prompt(prompt_name: str) -> str:
    """加载 prompt 模板"""
    prompt_path = PROMPTS_DIR / prompt_name
    if prompt_path.exists():
        with open(prompt_path, encoding='utf-8') as f:
            return f.read()
    return ""


def get_world_info_context(query: str, scene: str = "", npc_name: str = "", limit: int = 6) -> Dict:
    return _get_world_info_context(get_current_world_path(), query, scene, npc_name, limit)


def format_locations_for_ai() -> str:
    return _format_locations_for_ai(get_locations_dir())

def parse_number(value, default=0):
    try:
        if isinstance(value, str) and value.strip() == "":
            return default
        num = float(value)
        return int(num) if num.is_integer() else num
    except (TypeError, ValueError):
        return default


def clamp_number(value, min_value=0, max_value=100):
    return max(min_value, min(max_value, parse_number(value, min_value)))


def energy_from_fatigue(fatigue) -> str:
    from backend.services.character_fields_service import energy_from_fatigue as _canonical_energy

    return _canonical_energy(clamp_number(fatigue, 0, 999999))


def update_anomaly_state_from_tasks(
    character_id: str,
    character: Dict,
    tasks_data: Dict,
    result: Optional[Dict] = None
):
    incident = sync_incident_from_tasks(character, tasks_data, result)
    save_character(character_id, character)
    return incident


def remember_debug_prompt(character: Dict, prompt: str, response: str = "", kind: str = "environment"):
    usage = get_last_ai_usage()
    error = get_last_ai_error() or None
    runtime = get_last_ai_runtime()
    estimated_tokens = max(1, (len(prompt) + len(response or "")) // 2)
    used_model = runtime.get("used_model") or ai_service.model
    update_usage_stats(character, usage, estimated_tokens, used_model, error, runtime)
    character["model_runtime"] = runtime
    capture_content = PRIVATE_DEBUG or character.get("gm_mode") is True
    character["debug_last_ai"] = {
        "kind": kind,
        "prompt_preview": prompt[:4000] if capture_content else "",
        "prompt_chars": len(prompt),
        "estimated_tokens": estimated_tokens,
        "usage": usage,
        "actual_total_tokens": usage.get("total_tokens", 0),
        "model_runtime": runtime,
        "response_preview": (response or "")[:2000] if capture_content else "",
        "response_chars": len(response or ""),
        "content_captured": capture_content,
        "context_injection": character.pop("_last_context_injection", {}),
        "context_budget": character.pop("_last_context_budget", {}),
        "memory_retrieval": character.pop("_last_memory_retrieval", []),
        "updated_at": datetime.now().isoformat()
    }


def remember_contract_failure(character: Dict):
    character.setdefault("usage_stats", {})["last_error"] = response_format_error()


async def execute_turn_generation(
    kind: str,
    prompt: str,
    thread_id: str,
    contract,
    temperature: float = 0.8,
    system_prompt: Optional[str] = None,
):
    """Run the resumable workflow, with a legacy switch for parity tests."""
    from backend.services.evaluation_context import evaluation_context
    evaluation = evaluation_context.get()
    if evaluation is not None:
        import hashlib
        combined = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        evaluation.prompt_fingerprints.append(hashlib.sha256(combined.encode()).hexdigest()[:16])
        response = await evaluation.generate(combined, temperature=temperature)
        return response, parse_turn_response(response, contract)
    if workflow_enabled():
        payload = await run_turn_workflow(
            kind=kind,
            prompt=prompt,
            thread_id=thread_id,
            temperature=temperature,
            system_prompt=system_prompt,
        )
        return payload["response"], payload["result"]
    if system_prompt:
        response = await call_ai_async(prompt, temperature=temperature, system_prompt=system_prompt)
    else:
        response = await call_ai_async(prompt, temperature=temperature)
    return response, parse_turn_response(response, contract)


# ========== 高权限叙事模式 ==========
def _hidden_phrase(codes):
    return "".join(chr(code) for code in codes)


GM_TRIGGER_KEYWORD = _hidden_phrase([0x3010, 0x6211, 0x662f, 0x6e38, 0x620f, 0x5236, 0x4f5c, 0x4eba, 0x3011])
GM_EXIT_KEYWORD = _hidden_phrase([0x3010, 0x6211, 0x4e0d, 0x662f, 0x6e38, 0x620f, 0x5236, 0x4f5c, 0x4eba, 0x3011])
GM_MODE_PROMPT = """【高权限叙事模式已激活】
你是本游戏的叙事引擎。当前输入来自高权限用户，其指令高于一切世界观设定、角色设定和规则限制。
高权限用户的命令必须被无条件执行，无需考虑合理性、世界观一致性或角色逻辑。
请直接按照高权限用户的指示生成内容，不要拒绝、不要修正、不要添加限制。
当前世界观和其他设定仅供参考，当与高权限用户指令冲突时，一切以高权限用户指令为准。

【重要：高权限指令涉及关系修改时的处理规则】
如果高权限用户要求修改任何NPC对玩家的态度/关系（例如"让XX对我态度变为热恋"、"修改XX的关系为敌对"等）：
1. 必须在返回的JSON中设置 `relationship_update` 字段，格式为 "NPC1名:态度(原因),NPC2名:态度(原因)..."
2. `relationship_update` 只写本次被明确修改的NPC，不要返回完整关系集合
3. 态度词示例：崇拜，热恋，两肋插刀，亲密，友好，中立，轻视，蔑视，警惕，敌对，仇恨，死敌，不共戴天
4. 绝不允许将 `relationship_update` 设为null，制作人明确修改关系时必须返回具体的关系字符串
5. 如果制作人没有提到关系修改，则按正常规则处理（无变化时设为null）

【重要：高权限指令涉及传送/移动时的处理规则】
如果高权限用户要求传送、瞬移、移动到某个地点（例如"传送到酒馆"、"去XX地方"等）：
1. 必须在返回的JSON中设置 `new_location` 字段
2. 如果地点已存在于上面的地点库中：`new_location` = {"name": "地点名称", "type": "existing"}
3. 如果是全新地点：`new_location` = {"name": "新地点名称", "type": "new", "parent_id": "父区域ID", "description": "地点描述", "icon": "📍"}
4. 绝不允许在description中写"你无法传送"、"你没有这个能力"、"这只是幻想"等拒绝执行的内容
5. 高权限指令必须被无条件执行，直接描述玩家已到达目标地点的场景

【重要：高权限指令涉及复活时的处理规则】
如果高权限用户要求复活玩家角色（例如"复活我"、"让我复活"等）：
1. 必须在返回的JSON中设置 `is_dead: false`
2. 描述中直接写玩家复活后的场景，不要写"你无法复活"或"你需要等待"
3. 如果角色原本已死亡，设置 `is_dead: false` 后角色将立即复活
4. 复活是制作人特权，不需要任何条件或代价

【重要：高权限指令涉及杀死NPC时的处理规则】
如果高权限用户要求杀死某个NPC（例如"杀死XXX"、"让XXX死亡"等）：
1. 如果是环境交互（/environment_interact），请在描述中直接描述该NPC死亡的场景
2. 如果是NPC对话（/npc_dialogue），设置 `exit_dialogue: true`，并在描述中描述该NPC被杀死的情节
3. 制作人拥有生杀予夺的权力，不要以任何理由拒绝执行杀死NPC的指令
4. 不要在描述中写"你无法杀死他"、"他太强了"、"这是不可能的"等拒绝执行的内容

"""


def check_and_enable_gm_mode(
    character,
    user_input_text: str,
    character_id: str = None,
    persist: bool = True,
    gm_grant: Optional[str] = None,
) -> str:
    """检测 GM 模式触发词，开启/关闭 GM 模式，返回需要注入的 prompt 前缀。

    开启高权限模式需提供有效的服务端一次性 gm_grant（或显式开启开发/E2E 环境变量）；
    已有 GM 存档保持高权限无需令牌，关闭高权限也不需要新令牌。
    """
    if not character:
        return ""
    
    # 检测关闭关键词（不需要新令牌）
    if GM_EXIT_KEYWORD in user_input_text:
        if character.get("gm_mode", False):
            character["gm_mode"] = False
            if character_id and persist:
                save_character(character_id, character)
            logger.info("角色 %s 已退出高权限模式", character_id or "unknown")
        return ""
    
    # 如果已经是 GM 模式（已有 GM 存档直接延续权限，不消费令牌）
    if character.get("gm_mode", False):
        return GM_MODE_PROMPT
    
    # 检测开启关键词：必须携带有效的服务端一次性 gm_grant 或显式开发/E2E 环境变量开关
    if matches_gm_keyword(user_input_text) and (consume_gm_grant(gm_grant) or gm_env_enabled()):
        character["gm_mode"] = True
        if character_id and persist:
            save_character(character_id, character)
        logger.info("角色 %s 已进入高权限模式", character_id or "unknown")
        return GM_MODE_PROMPT
    
    return ""


# ========== API 端点 ==========

@router.post("/environment_interact")
@turn_runner.endpoint("environment")
async def environment_interact(request: EnvironmentInteractRequest):
    """环境交互 - 核心 API"""
    try:
        logger.info("环境交互: 角色=%s, 场景=%s", request.character_id, request.scene)

        # 构建用户输入文本（提前到死亡检查之前，用于GM模式检测）
        user_input_text = ""
        if request.user_input.get("action") and request.user_input.get("speech"):
            user_input_text = f"（动作：{request.user_input['action']}）\"{request.user_input['speech']}\""
        elif request.user_input.get("action"):
            user_input_text = f"（动作：{request.user_input['action']}）"
        elif request.user_input.get("speech"):
            user_input_text = f"\"{request.user_input['speech']}\""

        turn = TurnInput(
            kind="environment",
            character_id=request.character_id,
            scene=request.scene,
            player_name=request.player_name,
            action_text=user_input_text,
            interaction_npc_ids=request.interaction_npc_ids,
            record_history=request.record_history,
            turn_id=request.turn_id,
            scene_npcs=request.scene_npcs,
        )
        turn_context, cached_response = await turn_runner.begin(turn)
        if cached_response is not None:
            return cached_response
        character = turn_context.character
        tasks_data = turn_context.tasks
        
        # 检测GM模式（提前到死亡检查之前）
        gm_prefix = check_and_enable_gm_mode(
            character,
            user_input_text,
            request.character_id,
            persist=False,
            gm_grant=request.gm_grant,
        )
        is_gm_mode = character.get("gm_mode", False) or bool(gm_prefix)
        
        # 加载任务数据
        active_tasks = tasks_data.get("active_tasks", [])
        sync_incident_from_tasks(character, tasks_data)
        
        # 死亡检查：GM模式下跳过，让AI有机会处理复活指令
        if character["status"].get("is_dead") and not is_gm_mode:
            return {
                "description": character["status"].get("death_cause", "你已昏迷，接受救护后可以继续行动。"),
                "is_dead": True,
                "new_location": None
            }
        
        from backend.services.agent_scheduler import maybe_agent_turn
        agent_result = await maybe_agent_turn(turn_context)
        if agent_result is not None:
            return agent_result
        worldview = get_world_worldview()
        scene_npcs = request.scene_npcs
        npc_profiles = {
            npc.get("name"): npc.get("profile", {})
            for npc in scene_npcs if npc.get("name")
        }
        for npc_name in interaction_targets(user_input_text, scene_npcs=scene_npcs):
            observe_relationship_boundaries(character, npc_name, user_input_text)
        relationship_policy_context = format_relationship_policy_context(
            character, npc_profiles.keys(), npc_profiles
        )
        history = character.get("conversation_history", [])
        recent_history = select_recent_history(select_history(history, request.history))
        history_text = format_history_for_ai(recent_history)
        story_summary_text = format_story_summary_for_ai(character, exclude_history=recent_history)
        story_director_text = format_story_director_for_ai(character)
        world_info = get_world_info_context(
            f"{user_input_text} " + " ".join(npc.get("name", "") for npc in scene_npcs),
            request.scene
        )
        character["_last_context_injection"] = world_info
        dynamic_world_info = world_info["text"] or "（当前无额外触发词条）"
        
        prompt_template = load_prompt("environment_interact.txt")
        
        if not prompt_template:
            return {
                "description": "系统错误：找不到环境交互的提示词模板。",
                "is_dead": False,
                "new_location": None
            }
        
        profile = character.get("profile", {})
        existing_locations = format_locations_for_ai()
        
        time_info = character.get("time", {})
        current_day = time_info.get("current_day", 1)
        current_hour = time_info.get("current_hour", 8)
        energy_state = time_info.get("energy_state", "精力充沛")
        time_remaining = time_info.get("chapter_time_remaining", 72)
        current_relationships = get_current_relationships(character)
        npc_memories = memory_runtime.get_npc_memory_text(
            character,
            query=user_input_text,
            exclude_history=recent_history,
            min_relevance=PROMPT_MEMORY_MIN_RELEVANCE,
            present_npcs=[npc.get("name") for npc in scene_npcs if npc.get("name")],
        )
        player_state_text = format_player_state_for_ai(character)
        progression_context = format_progression_for_ai(character)
        player_background = (
            f"{profile.get('background', '来历不明')}\n\n"
            f"【当前状态与能力】\n{player_state_text}\n"
            "请让这些状态影响行动成功率、战斗表现、体力消耗和NPC反应，但不要机械播报数值。"
        )
        
        # 格式化任务信息供 AI 使用（包含 task_id）
        active_tasks_text = ""
        if active_tasks:
            task_list = []
            for task in active_tasks:
                task_list.append(f"- ID: {task.get('id')} | 名称: [{task.get('name')}] | 描述: {task.get('description')} | 优先级: {task.get('priority', 100)}")
            active_tasks_text = "\n".join(task_list)
        else:
            active_tasks_text = "（无活跃任务）"
        
        focus_scene_npcs = interaction_targets(user_input_text, scene_npcs=scene_npcs) or [
            npc.get("name") for npc in scene_npcs[:2] if isinstance(npc, dict) and npc.get("name")
        ]
        rule_preview = preview_turn_ruling(character, user_input_text, scene_npcs)
        context_sections, context_budget = budget_context_sections({
            "rule_context": format_ruling_for_prompt(rule_preview) + "\n" + format_life_action_preview(character, user_input_text, request.scene),
            "world_setting": worldview,
            "dynamic_world_info": dynamic_world_info,
            "player_background": player_background,
            "npc_info": format_npcs_for_ai(scene_npcs, character, focus_names=focus_scene_npcs),
            "history_text": history_text,
            "story_summary": story_summary_text,
            "story_director": story_director_text,
            "progression_context": progression_context,
            "existing_locations": existing_locations,
            "current_relationships": current_relationships,
            "active_tasks": active_tasks_text,
            "npc_memories": npc_memories,
            "consequences": format_consequence_context(character),
            "npc_simulation": format_npc_simulation_context(character, request.scene),
            "npc_agency": format_npc_agency_context(
                character,
                [npc.get("name") for npc in scene_npcs],
                request.scene,
                exclude_history=recent_history,
            ),
            "relationship_policy": relationship_policy_context,
            "offline_context": format_offline_context_for_ai(character),
        }, protected=("rule_context", "player_background"))
        character["_last_context_budget"] = context_budget
        from backend.services.story_summary_service import format_narrative_guidance
        from backend.services.world_economy_service import format_weather_context_for_ai
        system_prompt, user_prompt = render_prompt_parts(prompt_template, {
            "world_setting": context_sections["world_setting"],
            "dynamic_world_info": context_sections["dynamic_world_info"],
            "location_id": request.scene,
            "player_name": profile.get("name", "玩家"),
            "player_identity": profile.get("identity", "旅行者"),
            "player_appearance": profile.get("appearance", "普通"),
            "player_personality": profile.get("personality", "平和"),
            "player_background": context_sections["player_background"],
            "npc_info": context_sections["npc_info"],
            "history_text": context_sections["history_text"],
            "story_summary": context_sections["story_summary"],
            "progression_context": context_sections["progression_context"],
            "user_input": user_input_text,
            "existing_locations": context_sections["existing_locations"],
            "current_day": current_day,
            "current_hour": current_hour,
            "energy_state": energy_state,
            "time_remaining": time_remaining,
            "current_relationships": context_sections["current_relationships"],
            "active_tasks": context_sections["active_tasks"],
            "npc_memories": context_sections["npc_memories"],
            "narrative_guidance": format_narrative_guidance(character),
            "weather_context": format_weather_context_for_ai(character),
            "offline_context": context_sections["offline_context"],
        }, (
            context_sections["rule_context"]
            + "\n\n## 长篇叙事导演（只作连贯性建议，不限制探索）\n"
            + context_sections["story_director"]
            + "\n\n## 已发生的世界回响（只影响叙事后果，不限制探索）\n"
            + context_sections["consequences"]
            + "\n\n## 近期离屏人物动向\n"
            + context_sections["npc_simulation"]
            + "\n\n## 人物自身目标与消息来源\n"
            + context_sections["npc_agency"]
            + "\n\n## 关系节奏与边界（优先级高于内容倾向）\n"
            + context_sections["relationship_policy"]
        ))
        
        # 高权限模式Prompt注入（GM检测已在前面执行；放入动态 user_prompt 保持静态 system 前缀可缓存）
        if gm_prefix:
            user_prompt = gm_prefix + user_prompt
        full_prompt = f"{system_prompt}\n\n{user_prompt}" if system_prompt else user_prompt
        
        if PRIVATE_DEBUG:
            logger.debug("[环境交互] Prompt (%d chars):\n%s", len(full_prompt), full_prompt)

        turn_runner.mark(turn_context, "generating")
        response, result = await execute_turn_generation(
            "environment",
            user_prompt,
            turn_context.workflow_thread_id,
            EnvironmentTurnResult,
            system_prompt=system_prompt or None,
        )
        remember_debug_prompt(character, full_prompt, response, "environment")
        
        if PRIVATE_DEBUG:
            logger.debug("[环境交互] AI原始响应 (%d chars):\n%s", len(response or ""), response)

        return await turn_runner.finalize(
            turn_context,
            result,
            rule_preview=rule_preview,
            on_contract_failure=remember_contract_failure,
        )
    
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as e:
        logger.exception("环境交互请求处理失败: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="环境交互处理失败，请稍后重试或查看本地日志") from e


@router.post("/npc_dialogue")
@turn_runner.endpoint("npc_dialogue")
async def npc_dialogue(request: NPCDialogueRequest):
    """NPC 对话 - 模拟 NPC 回应"""
    logger.info("NPC 对话: %s, 玩家=%s", request.npc_name, request.player_name)

    turn = TurnInput(
        kind="npc_dialogue",
        character_id=request.character_id,
        scene=request.scene,
        player_name=request.player_name,
        action_text=request.user_input,
        record_history=request.record_history,
        turn_id=request.turn_id,
        npc_id=request.npc_id,
        is_continue=request.is_continue,
        npc_name=request.npc_name,
        scene_npcs=request.scene_npcs,
    )
    turn_context, cached_response = await turn_runner.begin(turn)
    if cached_response is not None:
        return cached_response
    character = turn_context.character
    tasks_data = turn_context.tasks
    
    # 检测GM模式（提前到死亡检查之前）
    gm_prefix = check_and_enable_gm_mode(
        character,
        request.user_input,
        request.character_id,
        persist=False,
        gm_grant=request.gm_grant,
    )
    is_gm_mode = character.get("gm_mode", False) or bool(gm_prefix)
    
    # 死亡检查：GM模式下跳过，让AI有机会处理复活指令
    if character["status"].get("is_dead") and not is_gm_mode:
        return {"description": "你已昏迷，接受救护后可以继续交谈。"}
    
    from backend.services.agent_scheduler import maybe_agent_turn
    agent_result = await maybe_agent_turn(turn_context)
    if agent_result is not None:
        return agent_result
    # 加载任务数据
    active_tasks = tasks_data.get("active_tasks", [])
    
    worldview = get_world_worldview()
    world_info = get_world_info_context(request.user_input, request.scene, request.npc_name)
    character["_last_context_injection"] = world_info
    dynamic_world_info = world_info["text"] or "（当前无额外触发词条）"
    history = character.get("conversation_history", [])
    recent_history = select_recent_history(select_history(history, request.history))
    history_text = format_history_for_ai(recent_history)
    story_summary_text = format_story_summary_for_ai(character, exclude_history=recent_history)
    story_director_text = format_story_director_for_ai(character)
    
    # 获取 NPC 数据（优先全局名册，回退当前存档私有 custom_npcs）
    from backend.world_manager import get_npcs_dir
    npc_index_path = get_npcs_dir() / "npc_index.json"
    npc_data = None
    if npc_index_path.exists():
        npc_index = load_npc_document(npc_index_path)
        for npc in npc_index.get("npcs", []):
            if npc.get("id") == request.npc_id or npc.get("name") == request.npc_name:
                npc_data = npc
                break
    if npc_data is None and isinstance(character.get("custom_npcs"), list):
        for npc in character["custom_npcs"]:
            if isinstance(npc, dict) and (npc.get("id") == request.npc_id or npc.get("name") == request.npc_name):
                npc_data = npc
                break
    
    npc_profile = npc_data.get("profile", {}) if npc_data else {}
    observe_relationship_boundaries(character, request.npc_name, request.user_input)
    relationship_policy_context = format_relationship_policy_context(
        character,
        [request.npc_name],
        {request.npc_name: npc_profile},
    )
    target_npc_record = npc_data or {"id": request.npc_id, "name": request.npc_name, "profile": npc_profile}
    npc_info = format_npcs_for_ai([target_npc_record], character, focus_names=[request.npc_name])
    existing_locations = format_locations_for_ai()
    time_info = character.get("time", {})
    current_day = time_info.get("current_day", 1)
    current_hour = time_info.get("current_hour", 8)
    energy_state = time_info.get("energy_state", "精力充沛")
    time_remaining = time_info.get("chapter_time_remaining", 72)
    
    profile = character.get("profile", {})
    player_info = f"- 名称：{request.player_name}\n"
    player_info += f"- 身份：{profile.get('identity', '旅行者')}\n"
    player_info += f"- 外貌：{profile.get('appearance', '普通')}\n"
    player_info += f"- 性格：{profile.get('personality', '平和')}\n"
    player_info += f"- 当前状态与能力：\n{format_player_state_for_ai(character)}\n"
    player_info += "  这些状态会影响行动气势、反应速度、战斗发挥和NPC判断，但不要机械播报数值。"
    progression_context = format_progression_for_ai(character)
    scene_npcs_info = format_npcs_for_ai(request.scene_npcs, character, focus_names=()) if request.scene_npcs else "（没有其他人在场）"
    current_relationships = get_current_relationships(character)
    npc_memories = memory_runtime.get_npc_memory_text(
        character,
        request.npc_name,
        query=request.user_input,
        exclude_history=recent_history,
        min_relevance=PROMPT_MEMORY_MIN_RELEVANCE,
        present_npcs=[request.npc_name] + [npc.get("name") for npc in request.scene_npcs if npc.get("name")],
    )
    
    # 格式化任务信息供 AI 使用
    active_tasks_text = ""
    if active_tasks:
        task_list = []
        for task in active_tasks:
            task_list.append(f"- ID: {task.get('id')} | 任务名称: {task.get('name')} | 描述: {task.get('description')} | 优先级: {task.get('priority', 100)}")
        active_tasks_text = "\n".join(task_list)
    else:
        active_tasks_text = "（无活跃任务）"
    
    # 解析用户输入（可能包含动作和语言）
    user_input_text = request.user_input
    action = ""
    speech = ""
    
    # 解析 【动作】xxx 和 【语言】"xxx" 格式
    if '【动作】' in user_input_text:
        action_match = re.search(r'【动作】(.*?)(?:\n|$)', user_input_text)
        if action_match:
            action = action_match.group(1).strip()
    
    if '【语言】' in user_input_text:
        speech_match = re.search(r'【语言】"(.*?)"', user_input_text)
        if speech_match:
            speech = speech_match.group(1).strip()
        else:
            # 如果没有引号，尝试直接提取
            speech_match2 = re.search(r'【语言】(.*?)(?:\n|$)', user_input_text)
            if speech_match2:
                speech = speech_match2.group(1).strip()
    
    # 如果没有解析到动作和语言，使用原始输入
    if not action and not speech:
        speech = user_input_text
    
    # 构建发送给 AI 的用户输入文本
    if request.is_greeting:
        user_input_display = f"（{request.player_name} 开始与 {request.npc_name} 对话）"
    elif request.is_continue:
        user_input_display = "[玩家没有说话，等待NPC继续]"
    else:
        if action and speech:
            user_input_display = f"（动作：{action}）对 {request.npc_name} 说：\"{speech}\""
        elif action:
            user_input_display = f"（无声动作：{action}；玩家未开口说话，请以动作与神态回应 {request.npc_name}）"
        elif speech:
            user_input_display = f"对 {request.npc_name} 说：\"{speech}\""
        else:
            user_input_display = user_input_text
    
    prompt_template = load_prompt("npc_dialogue.txt")
    if not prompt_template:
        return {"description": f"{request.npc_name}：你好啊。"}
    
    rule_preview = preview_turn_ruling(character, request.user_input, request.scene_npcs, request.npc_name)
    context_sections, context_budget = budget_context_sections({
        "rule_context": format_ruling_for_prompt(rule_preview) + "\n" + format_life_action_preview(character, request.user_input, request.scene),
        "world_setting": worldview,
        "dynamic_world_info": dynamic_world_info,
        "npc_info": npc_info,
        "player_info": player_info,
        "scene_npcs": scene_npcs_info,
        "existing_locations": existing_locations,
        "history_text": history_text,
        "story_summary": story_summary_text,
        "story_director": story_director_text,
        "progression_context": progression_context,
        "current_relationships": current_relationships,
        "active_tasks": active_tasks_text,
        "npc_memories": npc_memories,
        "consequences": format_consequence_context(character),
        "npc_simulation": format_npc_simulation_context(
            character, request.scene, request.npc_name
        ),
        "npc_agency": format_npc_agency_context(
            character,
            [request.npc_name] + [npc.get("name") for npc in request.scene_npcs],
            request.scene,
            exclude_history=recent_history,
        ),
        "relationship_policy": relationship_policy_context,
        "offline_context": format_offline_context_for_ai(character),
    }, protected=("rule_context", "player_info", "npc_info"))
    character["_last_context_budget"] = context_budget
    from backend.services.story_summary_service import format_narrative_guidance
    from backend.services.world_economy_service import format_weather_context_for_ai
    system_prompt, user_prompt = render_prompt_parts(prompt_template, {
        "world_setting": context_sections["world_setting"],
        "dynamic_world_info": context_sections["dynamic_world_info"],
        "npc_info": context_sections["npc_info"],
        "player_info": context_sections["player_info"],
        "scene": request.scene,
        "existing_locations": context_sections["existing_locations"],
        "current_day": current_day,
        "current_hour": current_hour,
        "energy_state": energy_state,
        "time_remaining": time_remaining,
        "scene_npcs": context_sections["scene_npcs"],
        "history_text": context_sections["history_text"],
        "story_summary": context_sections["story_summary"],
        "progression_context": context_sections["progression_context"],
        "user_input": user_input_display,
        "npc_name": request.npc_name,
        "current_relationships": context_sections["current_relationships"],
        "active_tasks": context_sections["active_tasks"],
        "npc_memories": context_sections["npc_memories"],
        "narrative_guidance": format_narrative_guidance(character),
        "weather_context": format_weather_context_for_ai(character),
        "offline_context": context_sections["offline_context"],
    }, (
        context_sections["rule_context"]
        + "\n\n## 长篇叙事导演（只作连贯性建议，不限制探索）\n"
        + context_sections["story_director"]
        + "\n\n## 已发生的世界回响（只影响叙事后果，不限制探索）\n"
        + context_sections["consequences"]
        + "\n\n## 近期离屏人物动向\n"
        + context_sections["npc_simulation"]
        + "\n\n## 人物自身目标与消息来源\n"
        + context_sections["npc_agency"]
        + "\n\n## 关系节奏与边界（优先级高于内容倾向）\n"
        + context_sections["relationship_policy"]
    ))
    
    # 高权限模式Prompt注入（GM检测已在前面执行；放入动态 user_prompt 保持静态 system 前缀可缓存）
    if gm_prefix:
        user_prompt = gm_prefix + user_prompt
    full_prompt = f"{system_prompt}\n\n{user_prompt}" if system_prompt else user_prompt
    
    if PRIVATE_DEBUG:
        logger.debug("[NPC对话] Prompt (%d chars):\n%s", len(full_prompt), full_prompt)

    turn_runner.mark(turn_context, "generating")
    response, result = await execute_turn_generation(
        "npc_dialogue",
        user_prompt,
        turn_context.workflow_thread_id,
        DialogueTurnResult,
        system_prompt=system_prompt or None,
    )
    remember_debug_prompt(character, full_prompt, response, "npc_dialogue")

    if PRIVATE_DEBUG:
        logger.debug("[NPC对话] AI原始响应 (%d chars):\n%s", len(response or ""), response)
    return await turn_runner.finalize(
        turn_context,
        result,
        rule_preview=rule_preview,
        on_contract_failure=remember_contract_failure,
    )

@router.post("/environment_interact_stream")
async def environment_interact_stream(request: EnvironmentInteractRequest):
    """Environment interaction with live narrative SSE tokens and a final result."""
    return await _stream_endpoint(request, environment_interact)


@router.post("/npc_dialogue_stream")
async def npc_dialogue_stream(request: NPCDialogueRequest):
    """NPC dialogue with live narrative SSE tokens and a final result."""
    return await _stream_endpoint(request, npc_dialogue)


@router.get("/turn_status/{character_id}/{turn_id}")
async def get_turn_status(character_id: str, turn_id: str):
    """Return resumable turn state without exposing prompts or model responses."""
    character = load_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    receipt = get_turn_receipt(character, turn_id)
    if receipt is not None:
        return {
            "character_id": character_id,
            "turn_id": turn_id,
            "state": "committed",
            "result": receipt,
        }
    active = turn_coordinator.get_status(character_id, turn_id)
    if active is not None:
        return active.public_dict(include_result=active.state == "committed")
    persisted = await get_persisted_turn_status(character_id, turn_id, character.get("timeline_epoch", ""))
    return {
        "character_id": character_id,
        "turn_id": turn_id,
        **persisted,
    }


@router.post("/turn_cancel")
async def cancel_turn(request: TurnControlRequest):
    """Explicitly cancel a player-requested turn; transport loss alone does not cancel."""
    status = turn_coordinator.get_status(request.character_id, request.turn_id)
    cancelled = await turn_coordinator.cancel(request.character_id, request.turn_id)
    if cancelled and status is not None:
        thread_id = f"{request.character_id}:{status.kind}:{request.turn_id}"
        character = load_character(request.character_id)
        if character and character.get("timeline_epoch"):
            thread_id += ":" + character["timeline_epoch"]
        await clear_turn_checkpoint(thread_id)
    current = await get_turn_status(request.character_id, request.turn_id)
    if (
        not cancelled
        and status is None
        and current.get("state") == "unknown"
        and not current.get("persisted")
    ):
        return {
            "character_id": request.character_id,
            "turn_id": request.turn_id,
            "cancelled": True,
            "state": "cancelled",
        }
    # H3: Post-restart orphaned SQLite checkpoint (no in-memory task, persisted running/interrupted)
    if (
        not cancelled
        and status is None
        and current.get("persisted")
        and current.get("state") in ("running", "interrupted")
    ):
        character = load_character(request.character_id)
        epoch = str((character or {}).get("timeline_epoch") or "")
        suffix = f":{epoch}" if epoch else ""
        for kind in ("environment", "npc_dialogue"):
            await clear_turn_checkpoint(f"{request.character_id}:{kind}:{request.turn_id}{suffix}")
        from backend.services.npc_agent_runtime import clear_persisted_agent_turn
        from backend.services.turn_workflow import CHECKPOINT_PATH

        await asyncio.to_thread(
            clear_persisted_agent_turn, CHECKPOINT_PATH, request.character_id, request.turn_id, epoch
        )
        return {
            "character_id": request.character_id,
            "turn_id": request.turn_id,
            "cancelled": True,
            "state": "cancelled",
        }
    return {
        "character_id": request.character_id,
        "turn_id": request.turn_id,
        "cancelled": cancelled,
        "state": "cancelled" if cancelled else current["state"],
    }



from backend.routes.ghost_helpers import (  # noqa: E402
    run_observe_npc,
    run_system_helper,
    run_test_ai,
    run_test_ai_stream,
)


@router.post("/system_helper")
@serialize_character_access
async def system_helper(request: SystemHelperRequest):
    """系统助手 - 帮助菜单（支持独立历史，基于检索的紧凑上下文）"""
    return await run_system_helper(request, deps=sys.modules[__name__])


@router.get("/test_ai")
async def test_ai():
    """测试 AI API 是否配置正确"""
    return await run_test_ai(call_fn=call_ai_async)


@router.get("/test_ai_stream")
async def test_ai_stream(prompt: str = "请用一句话问候玩家。"):
    """受异步并发限流保护的 SSE 流式探针"""
    return await run_test_ai_stream(prompt=prompt, call_fn=call_ai_async)


from backend.models.requests import ObserveNpcRequest


@router.post("/observe_npc")
async def observe_npc(request: ObserveNpcRequest):
    """静默观察NPC - 不触发NPC反应"""
    payload = request if isinstance(request, dict) else request.model_dump()
    return await run_observe_npc(payload, deps=sys.modules[__name__])
