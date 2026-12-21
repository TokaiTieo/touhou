"""AI model and encrypted local credential settings."""

import asyncio
import logging
import os
import tempfile
import time
from typing import Literal, Optional
from pydantic import BaseModel

from fastapi import APIRouter, HTTPException

from backend.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_API_KEY_SOURCE,
    ENV_PATH,
    SECRET_PATH,
)
from backend.models.requests import (
    SetModelRequest,
    SetProviderRequest,
    TestAiWithKeyRequest,
    UpdateApiKeyRequest,
)
from backend.services.ai_service import ai_service, build_openai_client
from backend.services.ai_provider_service import (
    format_origin_url,
    is_keyless_local_url,
    list_provider_presets,
    provider_descriptor,
    url_origin_key,
)
from backend.services.ai_diagnostics_service import (
    classify_ai_error,
    public_usage_summary,
)
from backend.utils.runtime_diagnostics import get_diagnostics_snapshot
from backend.services.memory_retrieval import semantic_backend_status
from backend.services.turn_workflow import (
    clear_all_turn_checkpoints,
    get_checkpoint_metrics,
)
from backend.utils.secret_store import load_secret, save_secret
from backend.world_manager import load_character


router = APIRouter()
logger = logging.getLogger(__name__)


class AgentModeRequest(BaseModel):
    character_id: str
    mode: Literal["legacy", "retrieval", "collaborative"]
    operation_id: Optional[str] = None


def public_agent_state(character):
    from backend.services.agent_contracts import default_agent_state
    from backend.services.agent_context_service import catalogue
    state = character.get("agent_state") or default_agent_state()
    records = catalogue(character)
    pending = []
    for event in state.get("events", []):
        if event.get("status") == "pending" and event.get("target_id") == "@player":
            pending.append({"id": event["id"], "kind": event["kind"], "npc_name": records.get(event.get("actor_id"), {}).get("name", "人物"),
                            "text": event.get("text", ""), "hour": event.get("hour"), "scene": event.get("scene"),
                            "item": event.get("item"), "quantity": event.get("quantity")})
    return {"mode": state.get("mode", "legacy"), "pending": pending, "last_turn": state.get("last_turn", {})}


@router.get("/agent_mode")
def get_agent_mode(character_id: str):
    character = load_character(character_id)
    if not character:
        raise HTTPException(404, "角色不存在")
    return public_agent_state(character)


@router.post("/agent_mode")
async def set_agent_mode(request: AgentModeRequest):
    from backend.services.agent_contracts import default_agent_state
    from backend.services.character_commands import execute_character_command
    def change(character, tasks):
        state = character.setdefault("agent_state", default_agent_state())
        state["mode"] = request.mode
        state["permission_version"] = int(state.get("permission_version", 1)) + 1
        return public_agent_state(character)
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "agent_mode", "mode": request.mode}, change)


class AgentResponseRequest(BaseModel):
    character_id: str
    event_id: str
    choice: Literal["accept", "reject"]
    operation_id: Optional[str] = None


@router.post("/agent_response")
async def respond_agent_event(request: AgentResponseRequest):
    from backend.services.character_commands import execute_character_command
    from backend.services.agent_context_service import catalogue
    from backend.services.agent_rules_service import ProposalMerger
    from backend.services.agent_scheduler import server_presence
    def change(character, tasks):
        records = catalogue(character)
        scene = character.get("status", {}).get("current_scene", "")
        merger = ProposalMerger(character, records, "response:" + request.event_id + ":" + request.choice,
                                scene, server_presence(character, records, scene))
        results = merger.merge("@player", {"commands": [{"kind": request.choice, "event_id": request.event_id}]})
        if results and results[0]["status"] == "rejected":
            raise HTTPException(409, results[0]["reason"])
        return public_agent_state(character)
    return await execute_character_command(request.character_id, request.operation_id,
        {"command": "agent_response", "event_id": request.event_id, "choice": request.choice}, change)


def _atomic_write_env(lines: list[str]) -> None:
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(ENV_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, ENV_PATH)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_env_setting(name: str) -> str:
    if not ENV_PATH.exists():
        return ""
    prefix = f"{name}="
    for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith(prefix):
            return line[len(prefix):].strip().strip("\"'")
    return ""


def _save_env_settings(updates: dict) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8-sig").splitlines() if ENV_PATH.exists() else []
    names = set(updates)
    lines = [line for line in lines if not any(line.startswith(f"{name}=") for name in names)]
    lines.extend(f"{name}={value}" for name, value in updates.items())
    _atomic_write_env(lines)


@router.get("/get_model")
def get_model():
    return {"current_model": ai_service.model, "available_models": ai_service.available_models}


@router.get("/provider/presets")
def get_provider_presets():
    return {
        "presets": list_provider_presets(),
        "current": ai_service.provider,
        "ai_ready": ai_service.is_ready,
        "auth_mode": ai_service.auth_mode,
    }


@router.get("/provider")
def get_provider():
    return {
        **ai_service.provider,
        "ai_ready": ai_service.is_ready,
        "auth_mode": ai_service.auth_mode,
    }


@router.post("/provider")
def set_provider(request: SetProviderRequest):
    base_url = str(request.base_url or "").strip()
    models = request.models or []
    model = str(request.model or "").strip()
    previous_url = ai_service.base_url
    try:
        descriptor = provider_descriptor(base_url, models, model)
        ai_service.set_provider(
            descriptor["base_url"], descriptor["models"], descriptor["current_model"]
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    env_updates = {
        "DEEPSEEK_BASE_URL": descriptor["base_url"],
        "DEEPSEEK_MODEL": descriptor["current_model"],
        "TOUHOU_AI_MODELS": ",".join(descriptor["models"]),
    }
    has_persisted_key = bool(ai_service._has_key or load_secret(SECRET_PATH))
    if has_persisted_key and not _read_env_setting("TOUHOU_API_KEY_ORIGIN"):
        bound_origin = ai_service.key_origin
        if bound_origin is None:
            try:
                bound_origin = url_origin_key(previous_url)
            except ValueError:
                bound_origin = None
        if bound_origin is not None:
            env_updates["TOUHOU_API_KEY_ORIGIN"] = format_origin_url(bound_origin)
    elif not has_persisted_key and _read_env_setting("TOUHOU_API_KEY_ORIGIN"):
        env_updates["TOUHOU_API_KEY_ORIGIN"] = ""
    _save_env_settings(env_updates)
    return {
        "status": "ok",
        **descriptor,
        "ai_ready": ai_service.is_ready,
        "auth_mode": ai_service.auth_mode,
    }


@router.get("/diagnostics")
def diagnostics(character_id: str = ""):
    if not character_id:
        return {
            "usage": None,
            "message": "进入角色后将显示本存档的 AI 用量。",
            "suppressed_errors": get_diagnostics_snapshot(),
        }
    character = load_character(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    result = {
        "usage": public_usage_summary(character),
        "message": "费用仅在开发者配置本地计费单价后估算。",
        "suppressed_errors": get_diagnostics_snapshot(),
    }
    if character.get("gm_mode") is True:
        result["memory_backend"] = semantic_backend_status()
    return result


@router.get("/turn_recovery")
async def turn_recovery():
    """Expose only local cache counts; prompts and responses are never returned."""
    return await get_checkpoint_metrics()


@router.post("/clear_turn_recovery")
async def clear_turn_recovery():
    result = await clear_all_turn_checkpoints()
    return {
        "status": "ok",
        **result,
        "message": "本地回合恢复数据已清除，角色存档未受影响。",
    }


@router.post("/set_model")
def set_model(request: SetModelRequest):
    model_name = request.model
    if not model_name:
        raise HTTPException(status_code=400, detail="缺少 model 参数")
    if model_name not in ai_service.available_models:
        raise HTTPException(status_code=400, detail=f"不支持的模型: {model_name}")
    if not ai_service.set_model(model_name):
        raise HTTPException(status_code=500, detail="模型切换失败")
    _save_env_settings({"DEEPSEEK_MODEL": model_name})
    return {"status": "ok", "model": model_name, "message": f"已切换到 {model_name}"}


@router.post("/test_ai_with_key")
async def test_ai_with_key(request: TestAiWithKeyRequest):
    provided_key = str(request.api_key or "").strip()
    model = request.model or ai_service.model
    base_url = str(request.base_url or ai_service.base_url).strip()
    requested_models = request.models or [model]
    try:
        descriptor = provider_descriptor(base_url, requested_models, model)
        resolved_model = descriptor["current_model"]
        configured_origin = url_origin_key(ai_service.base_url)
        target_origin = url_origin_key(descriptor["base_url"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    allowed_origin = ai_service.key_origin or configured_origin
    keyless_local = is_keyless_local_url(descriptor["base_url"])
    using_stored_key = False
    api_key = provided_key
    if not api_key and request.use_stored_key:
        if keyless_local:
            # Never forward a stored cloud key to a keyless local HTTP endpoint on another origin,
            # nor reuse a cloud key that is not bound to this local origin.
            if target_origin == allowed_origin and ai_service._effective_api_key():
                api_key = ai_service._effective_api_key()
                using_stored_key = True
        else:
            api_key = str(load_secret(SECRET_PATH) or DEEPSEEK_API_KEY or "").strip()
            using_stored_key = bool(api_key)

    if not api_key and not keyless_local:
        return {
            "success": False,
            "error_code": "missing_key",
            "message": "未提供 API Key",
            "model": resolved_model,
            "preset_id": descriptor["preset_id"],
            "keyless_local": False,
        }

    if using_stored_key and target_origin != allowed_origin:
        raise HTTPException(
            status_code=400,
            detail="使用已保存密钥测试连接时，接口地址必须与当前已配置服务商一致；更换服务商地址请重新输入 API Key",
        )

    started_at = time.perf_counter()
    try:

        def _probe():
            client = build_openai_client(
                api_key=api_key,
                base_url=descriptor["base_url"],
                timeout=30,
                max_retries=1,
                async_mode=False,
            )
            try:
                response = client.chat.completions.create(
                    model=resolved_model,
                    messages=[{"role": "user", "content": "请回复：OK"}],
                    temperature=0.2,
                )
                choices = getattr(response, "choices", None) or []
                message = getattr(choices[0], "message", None) if choices else None
                return bool(message and getattr(message, "content", None))
            finally:
                closer = getattr(client, "close", None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass

        success = await asyncio.to_thread(_probe)
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        return {
            "success": success,
            "error_code": "" if success else "response_format",
            "message": "连接成功" if success else "API 返回异常",
            "model": resolved_model,
            "latency_ms": latency_ms,
            "preset_id": descriptor["preset_id"],
            "keyless_local": keyless_local,
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        classified = classify_ai_error(exc, is_local=keyless_local)
        logger.warning(
            "Provider connection test failed: preset=%s code=%s exc=%s",
            descriptor["preset_id"],
            classified["code"],
            type(exc).__name__,
        )
        return {
            "success": False,
            "error_code": classified["code"],
            "message": classified["message"],
            "model": resolved_model,
            "latency_ms": latency_ms,
            "preset_id": descriptor["preset_id"],
            "keyless_local": keyless_local,
        }


_API_KEY_ENV_LINE_RE = __import__("re").compile(r"^\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=")


@router.get("/get_api_key")
def get_api_key():
    encrypted_key = load_secret(SECRET_PATH)
    api_key = encrypted_key or DEEPSEEK_API_KEY or ""
    key_source = "encrypted_store" if encrypted_key else DEEPSEEK_API_KEY_SOURCE
    if not api_key and ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
            if _API_KEY_ENV_LINE_RE.match(line):
                api_key = line.split("=", 1)[1].strip().strip("\"'")
                break
    if len(api_key) > 15:
        masked = api_key[:6] + "..." + api_key[-4:]
    elif api_key:
        masked = api_key[:3] + "***"
    else:
        masked = ""
    has_key = bool(api_key)
    keyless_local = ai_service.is_keyless_local
    origin_mismatch = ai_service._has_origin_mismatch()
    key_usable = bool(has_key and not origin_mismatch)
    ai_ready = bool(key_usable or keyless_local)
    auth_mode = ai_service.auth_mode if keyless_local else ("api_key" if key_usable else "unconfigured")
    return {
        "has_key": has_key,
        "ai_ready": ai_ready,
        "keyless_local": keyless_local,
        "origin_mismatch": origin_mismatch,
        "auth_mode": auth_mode,
        "masked_key": masked,
        "key_source": key_source if api_key else "none",
        "model": ai_service.model,
    }


@router.post("/update_api_key")
def update_api_key(request: UpdateApiKeyRequest):
    new_api_key = str(request.api_key or "").strip()
    if not new_api_key:
        raise HTTPException(status_code=400, detail="缺少 API Key")
    save_secret(SECRET_PATH, new_api_key)
    origin_url = str(request.base_url or "").strip() or None
    ai_service.set_api_key(new_api_key, origin_url=origin_url)
    persisted_origin = format_origin_url(ai_service.key_origin) if ai_service.key_origin else ""
    lines = ENV_PATH.read_text(encoding="utf-8-sig").splitlines() if ENV_PATH.exists() else []
    lines = [
        line for line in lines
        if not _API_KEY_ENV_LINE_RE.match(line)
        and not line.startswith("TOUHOU_API_KEY_ORIGIN=")
    ]
    lines.insert(0, "DEEPSEEK_API_KEY=")
    if persisted_origin:
        lines.append(f"TOUHOU_API_KEY_ORIGIN={persisted_origin}")
    _atomic_write_env(lines)
    logger.info("Encrypted API Key updated")
    return {"status": "ok", "message": "API Key 已加密保存并生效"}
