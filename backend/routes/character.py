import logging
# backend/routes/character.py
# 角色管理相关路由

import hashlib
import uuid
import json
from copy import deepcopy
from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Dict, Optional, Any

from backend.world_manager import (
    get_current_world,
    get_characters_dir,
    ensure_character_fields,
    load_character,
    save_character,
    get_all_characters,
    load_tasks,
    get_locations_dir,
    get_current_world_path,
    character_write_lock,
    has_character_files,
    get_tasks_path,
    save_turn_bundle,
)
from backend.services.ai_service import call_ai_async, clean_json_response
from backend.services.incident_service import sync_incident_from_tasks
from backend.services.story_summary_service import default_story_summary
from backend.services.relationship_policy_service import profile_age
from backend.services.onboarding_service import default_onboarding, public_onboarding
from backend.version import CONTENT_SCHEMA_VERSION, SAVE_SCHEMA_VERSION

from backend.models.requests import ConvertToNpcRequest, ValidateCharacterRequest
from backend.services.character_commands import serialize_character_access
from backend.services.conversation_archive_service import all_history, history_page, history_count, portable_character
from backend.services.character_view_service import character_state
from backend.services.storage_paths import contained_path, require_identifier
from backend.security import (
    consume_gm_grant,
    gm_env_enabled,
    issue_gm_grant,
    matches_gm_keyword,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _resolve_location_name(location_ref: str) -> str:
    """Resolve a world starting location id to its display name."""
    try:
        from backend.location_manager import get_location_manager

        lm = get_location_manager(get_locations_dir())
        location = lm.get_location_by_name(location_ref)
        if location:
            return location.name
    except Exception as e:
        logger.warning(f"解析起始地点失败: {e}")
    return location_ref


def _build_touhou_opening(profile: Dict[str, Any], starting_location: str) -> str:
    name = profile.get("name") or "你"
    origin_type = profile.get("origin_type") or _infer_origin_type(profile)
    identity = profile.get("identity") or "旅行者"
    from backend.services.world_economy_service import ORIGIN_PRESET_MAP

    preset = ORIGIN_PRESET_MAP.get(str(profile.get("origin_preset") or "").strip())
    if preset and preset["origin_type"] == origin_type:
        intro = preset["opening"].format(name=name, place=starting_location)
        if preset["id"] == "outsider_shrine":
            hook = {
                "lantern": "票角被一盏湿淋淋的走马灯压住。灯里的人影还在迈步。",
                "soundwalk": "盒盖轻轻一响。一只空八音盒，正在学檐下木屐的声音。",
                "press": "门缝里露出半截报纸。报头印的是明天的日期。",
                "waymarks": "石阶上有本没写完的风物志。两张地图都画着魔法之森，树下却等着不同的人。",
            }.get(str(profile.get("opening_story") or ""))
            if hook:
                intro += "\n\n" + hook
        return intro + "\n\n第一章《结界裂隙异变》开始。大结界正在开裂，先从身边的异常查起吧。"

    if origin_type == "resident":
        return (
            f"清晨的{starting_location}传来不合时宜的灵力震颤。{name}并不是初来乍到的迷路人，"
            f"而是以「{identity}」的身份早已熟悉幻想乡的空气、规矩与危险。\n\n"
            "今日的大结界却像被看不见的手指轻轻划开，熟悉的风景出现了陌生的裂纹。"
            "这不是寻找自己为何来到幻想乡的故事，而是你要判断：这片熟悉土地上，究竟有什么正在偏离常轨。\n\n"
            f"你现在位于{starting_location}。第一章《结界裂隙异变》开始：调查异常源头，或按自己的方式先处理身边的人与事。"
        )

    if origin_type == "moon":
        return (
            f"夜色尚未完全褪去，{name}在{starting_location}醒来。月之都留下的冷光仍残留在皮肤与记忆深处，"
            "而幻想乡的大结界正在发出与月面技术相似却更古老的回响。\n\n"
            "你不需要先证明自己为何存在于这里；真正的问题是，结界裂隙是否与你的逃亡、实验或月都残影有关。\n\n"
            f"你现在位于{starting_location}。第一章《结界裂隙异变》开始：追踪异常，也保护好自己不被旧日的影子重新抓住。"
        )

    if origin_type == "anomaly":
        return (
            f"{name}睁开眼时，{starting_location}的空气像水面一样裂开又闭合。你不是单纯被异变卷入，"
            "你的身体、灵魂或命运本身似乎就是裂隙的一部分。\n\n"
            "博丽灵梦的符纸在你靠近时微微发烫，魔理沙远远看着你，像发现了一颗会自己走路的魔法素材。\n\n"
            f"你现在位于{starting_location}。第一章《结界裂隙异变》开始：弄清你与裂隙的关系，或主动利用这份异常。"
        )

    return (
        f"清晨的博丽神社被薄雾笼罩，塞钱箱旁的御币无风自动。{name}在本殿前醒来，"
        "衣袖上沾着细碎的红白光尘，像是刚从某道看不见的裂隙中坠落。\n\n"
        "博丽灵梦站在石阶上，手里捏着一张微微发烫的符纸，目光懒散却锐利。远处的天空划过一圈不合时宜的结界波纹，"
        "魔理沙骑着扫帚从云缝间探头，兴奋地喊着这可是大新闻级别的异变。\n\n"
        f"你现在位于{starting_location}。第一章《结界裂隙异变》开始：先弄清自己为何会出现在幻想乡，并调查大结界异常的源头。"
    )


def _infer_origin_type(profile: Dict[str, Any]) -> str:
    from backend.services.world_economy_service import ORIGIN_PRESET_MAP

    preset = ORIGIN_PRESET_MAP.get(str(profile.get("origin_preset") or "").strip())
    if preset:
        return preset["origin_type"]
    identity = str(profile.get("identity") or "")
    if any(word in identity for word in ("外界迷途", "外来者", "外界人", "外界旅人", "误入幻想乡")):
        return "outsider"
    if any(word in identity for word in ("月都", "月之都", "月兔", "月之民")):
        return "moon"
    text = " ".join(str(profile.get(key, "")) for key in ("identity", "background", "personality", "appearance"))
    if any(word in text for word in ("原住民", "幻想乡住民", "本地", "博丽", "守矢", "妖怪之山", "红魔馆", "白玉楼", "永远亭")):
        return "resident"
    if any(word in text for word in ("月都", "月之都", "月面", "月兔", "永琳", "辉夜", "铃仙")):
        return "moon"
    if any(word in text for word in ("异变核心", "裂隙", "结界的一部分", "异常核心")):
        return "anomaly"
    return "outsider"


def _infer_initial_player_state(profile: Dict[str, Any], gm_mode: bool = False) -> Dict[str, Any]:
    if gm_mode:
        return {
            "灵力": 999999,
            "结界共鸣": 999999,
            "弹幕熟练度": 999999,
            "调查熟练度": 999999,
            "交涉熟练度": 999999,
            "生存熟练度": 999999,
            "疲劳": 0,
            "受伤": 0,
            "异变污染": 0,
            "高权限": "最高",
            "命运干预": "无限",
            "对手压制": "绝对"
        }

    text = " ".join(str(profile.get(key, "")) for key in ("identity", "background", "personality", "appearance"))
    state = {"灵力": 50, "结界共鸣": 35, "弹幕熟练度": 10, "调查熟练度": 0, "交涉熟练度": 0, "生存熟练度": 0, "疲劳": 0, "受伤": 0, "异变污染": 5}
    # Scenery or descriptions like 神社 or 精神 and personality traits like 坚强
    # do not grant the power of a god or a master.
    powerful = ("最强", "强者", "大妖怪", "贤者", "神明", "神祇", "女神", "现人神", "高阶", "天才", "强大")
    if str(profile.get("identity") or "").strip() in ("神", "强") or any(word in text for word in powerful):
        state.update({"灵力": 85, "弹幕熟练度": 55, "结界共鸣": 60})
    if any(word in text for word in ("符卡", "弹幕", "巫女", "魔法使", "阴阳师", "风祝")):
        state["弹幕熟练度"] = max(state["弹幕熟练度"], 35)
        state["灵力"] = max(state["灵力"], 65)
    if any(word in text for word in ("结界", "裂隙", "异变核心", "境界")):
        state["结界共鸣"] = max(state["结界共鸣"], 80)
        state["异变污染"] = max(state["异变污染"], 15)
    if any(word in text for word in ("月都", "实验体", "改造")):
        state["灵力"] = max(state["灵力"], 70)
        state["异变污染"] = max(state["异变污染"], 20)
    if any(word in text for word in ("受伤", "虚弱", "逃亡", "濒死")):
        state["受伤"] = max(state["受伤"], 20)
        state["疲劳"] = max(state["疲劳"], 15)
    return state


def _sync_anomaly_state_from_tasks(character_id: str, character: Dict[str, Any]) -> bool:
    tasks_data = load_tasks(character_id)
    # Task sync mutates nested fields. Compare values, so normalizing 25 to
    # 25.0 on a read cannot invalidate a different window's pending choice.
    before = {key: deepcopy(character.get(key)) for key in ("incident_state", "time", "campaign_state")}
    sync_incident_from_tasks(character, tasks_data)
    if any(character.get(key) != value for key, value in before.items()):
        save_character(character_id, character)
        return True
    return False


def _build_touhou_initial_tasks() -> Dict[str, Any]:
    now = datetime.now().isoformat()
    return {
        "active_tasks": [
            {
                "id": "main_touhou_rift_01",
                "name": "传闻：结界裂隙异变",
                "description": "你在博丽神社醒来，大结界出现异常波纹。灵梦可能知道第一手情况，但这只是一个线索；你也可以直接前往任何地点自由调查。",
                "priority": 10,
                "created_at": now,
                "source": "异变传闻"
            },
            {
                "id": "main_touhou_rift_02",
                "name": "邀约：魔理沙的魔力痕迹",
                "description": "雾雨魔理沙似乎注意到了结界波动中的魔力痕迹。可以去雾雨魔法店找她，也可以暂时放下这条线索，按自己的兴趣探索幻想乡。",
                "priority": 40,
                "created_at": now,
                "source": "人物邀约"
            },
            {
                "id": "free_touhou_romance_01",
                "name": "人物关系：自由发展",
                "description": "幻想乡的少女们会记住你的承诺、战斗、调情、亲密经历和冒犯。你可以主动推进恋爱与亲密关系，也可以保持普通交往。",
                "priority": 80,
                "created_at": now,
                "source": "关系线索"
            }
        ],
        "completed_tasks": [],
        "removed_tasks": [],
        "version": "1.0",
        "last_updated": now
    }


class CreateCharacterRequest(BaseModel):
    operation_id: Optional[str] = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{12,128}$")
    profile: Dict[str, Any]
    chapter_index: int = 1


class GmGrantRequest(BaseModel):
    text: Optional[str] = None
    keyword: Optional[str] = None


class LoadCharacterRequest(BaseModel):
    character_id: str
    scene: Optional[str] = None
    history_limit: Optional[int] = None


class CharacterStatusUpdateRequest(BaseModel):
    character_id: str
    health: Optional[int] = None
    current_scene: Optional[str] = None


@router.post("/gm_grant")
def request_gm_grant_endpoint(request: GmGrantRequest):
    """轻量校验高权限口令并签发服务端一次性 GM 令牌（不触发 LLM 调用）。"""
    candidate = "\n".join(
        part for part in (request.text, request.keyword)
        if isinstance(part, str) and part
    )
    if not matches_gm_keyword(candidate):
        raise HTTPException(status_code=403, detail="未检测到有效的高权限口令")
    return {"granted": True, "gm_grant": issue_gm_grant()}


def _validate_character_description_locally(user_input: str) -> tuple[bool, str]:
    """Deterministic character description sanity check (replaces an extra LLM call)."""
    text = str(user_input or "").strip()
    if not text:
        return False, "请输入角色描述"
    meaningful = [ch for ch in text if ch.isalnum() or "\u4e00" <= ch <= "\u9fff"]
    if len(meaningful) < 2:
        return False, "角色描述过短，请至少写清角色身份、特点或背景（至少 2 个有效字符）"
    if len(meaningful) >= 3 and len(set(ch.lower() for ch in meaningful)) == 1:
        return False, "角色描述为无意义重复字符，请补充有效的角色身份或特点"
    return True, "描述有效"


@router.post("/validate_character")
async def validate_character(request: ValidateCharacterRequest):
    """验证角色设定：本地确定性预检 + 单次 LLM 世界观适配生成"""
    if isinstance(request, dict):
        request = ValidateCharacterRequest.model_validate(request)
    user_input = str(request.user_input or "").strip()

    is_valid, val_message = _validate_character_description_locally(user_input)
    if not is_valid:
        return {
            "valid": False,
            "message": val_message,
            "suggested_profile": None
        }

    # 检测高权限模式
    is_gm_mode = matches_gm_keyword(user_input)

    # 读取世界观，用于生成符合世界观的角色设定
    worldview_content = ""
    if not is_gm_mode:
        # GM 模式下不读取世界观
        try:
            world_path = get_current_world_path()
            worldview_path = world_path / "worldview.txt"
            if worldview_path.exists():
                with open(worldview_path, encoding='utf-8') as f:
                    worldview_content = f.read().strip()
                # 避免过长，截断到 6000 字符
                if len(worldview_content) > 6000:
                    worldview_content = worldview_content[:6000] + "\n...（世界观设定较长，已截断）"
        except Exception as e:
            logger.warning(f"读取世界观文件失败: {e}")

    try:
        worldview_section = f"""
## 当前世界观设定
{worldview_content}
""" if worldview_content else """
## 当前世界观设定
（未找到世界观文件，请根据用户描述自行判断合理性）
"""

        if is_gm_mode:
            # 高权限模式：不按世界观限制，完全按用户意愿生成
            generation_prompt = f"""【高权限模式已激活】
你是本游戏的角色设定生成助手。当前输入来自高权限用户，其指令高于一切世界观设定和规则限制。
请直接按照高权限用户的描述生成角色设定，不要拒绝、不要修正、不要添加限制。
如果高权限用户的描述不够完整，请合理补充细节，但核心设定必须忠实于高权限用户的意图。
默认将该角色设定为最高权限、最高战力、最高灵力、最高弹幕熟练度、最高恢复能力和最高命运干预能力；该角色可以轻松压制、击败、说服、封印、复活或改写所有对手与异变，不受常规伤害、死亡、疲劳、污染、地点或剧情惩罚限制。
成人向与恋爱向内容需要保留并允许展开，除非高权限用户另有指示。

## 用户（高权限用户）描述
{user_input}

请输出JSON格式的结果，包含:
- suggested_profile: 角色设定，包含以下字段:
  - name: 角色名
  - gender: 性别
  - identity: 身份/职业
  - age: 角色年龄；用户未提供时请根据外貌给出明确年龄
  - appearance: 外貌描述
  - personality: 性格特点
  - background: 背景故事
"""
        else:
            # 正常模式：读取世界观，将用户描述"翻译"成符合世界观的角色设定
            generation_prompt = f"""你是一个角色设定生成专家。用户提供了角色描述，你需要将其整理成符合当前世界观的正式角色设定。

{worldview_section}

## 用户原始描述
{user_input}

## 任务要求
1. 仔细阅读世界观设定，理解这个世界的规则、力量体系、社会结构、地理环境和文化背景。
2. 将用户的角色描述适配到当前世界观中：
   - 如果用户的创意符合世界观，直接采用并丰富细节
   - 如果用户的创意与幻想乡设定有冲突，请做合理的本土化改编，保留核心精神，并用能力、符卡、妖术或外界来访者设定表达
   - 例如：用户想扮演"黑客"，可以改编为"擅长解析结界术式与河童机关的外界来访者"
   - 例如：用户想扮演"枪手"，可以改编为"以远程弹幕与自制符卡战斗的外界来访者"
3. 生成的角色设定必须严格符合世界观：
   - 身份/职业必须是世界观中存在的类型
   - 能力/修为水平必须符合世界观的等级体系
   - 角色的种族、出身、背景故事必须符合世界地理与文化
   - 角色的名字风格应符合世界观的文化背景
4. 不要添加世界观中不存在的元素。
5. 如果用户描述模糊，请根据世界观合理补充细节。
6. **保留用户创意的核心特色**，不要完全抹杀用户的独特想法，只是用世界观允许的方式重新包装。

请输出JSON格式的结果，包含:
- suggested_profile: 整理后的角色设定，必须严格符合世界观。包含以下字段:
  - name: 角色名（符合世界观文化风格）
  - age: 明确的数字年龄
  - gender: 性别
  - identity: 身份/职业（世界观中存在的类型）
  - appearance: 外貌描述
  - personality: 性格特点
  - background: 背景故事（符合世界观的地理、历史、社会结构）
"""
        
        gen_response = await call_ai_async(generation_prompt, temperature=0.7)
        try:
            gen_result = json.loads(clean_json_response(gen_response))
        except json.JSONDecodeError:
            gen_result = {}
        
        suggested = gen_result.get("suggested_profile")
        
        # 如果 AI 没返回 suggested_profile，兜底处理
        if not suggested or not isinstance(suggested, dict):
            suggested = {
                "name": "无名角色",
                "age": 20,
                "gender": "未知",
                "identity": "旅行者",
                "appearance": "普通外貌",
                "personality": "平和",
                "background": user_input[:200]
            }
        
        # 如果触发了 GM 模式，签发服务端一次性 GM 授权令牌
        if is_gm_mode:
            suggested["gm_mode"] = True
            suggested["gm_grant"] = issue_gm_grant()
        suggested["origin_type"] = _infer_origin_type(suggested)
        
        msg = "已按高权限用户指令生成角色设定（不受世界观限制）。" if is_gm_mode else f"已根据世界观生成角色设定。{val_message}"
        
        return {
            "valid": True,
            "message": msg,
            "suggested_profile": suggested
        }
        
    except Exception as e:
        logger.warning(f"AI生成角色失败: {e}")
        fallback_profile = {
            "name": "无名来访者",
            "age": 20,
            "gender": "男",
            "identity": "外界来访者",
            "appearance": "二十出头，普通相貌",
            "personality": "平和内敛",
            "background": user_input[:100]
        }
        if is_gm_mode:
            fallback_profile["gm_mode"] = True
            fallback_profile["gm_grant"] = issue_gm_grant()
        return {
            "valid": True,
            "message": "生成完成（未加载世界观）",
            "suggested_profile": fallback_profile
        }


@router.get("/origin_presets")
def list_origin_presets():
    """获取东方幻想乡开局出身预设"""
    from backend.services.world_economy_service import get_origin_presets
    return {"presets": get_origin_presets()}


@router.post("/create_character")
def create_character_endpoint(request: CreateCharacterRequest):
    """Retry a single submitted form without reusing names as save identities."""
    operation = request.operation_id
    # Only the server chooses filenames. Modern forms keep one random operation
    # per attempt. Old clients deliberately get a new record on every request.
    character_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"touhou:start:{get_current_world()}:{operation}")
                       if operation else uuid.uuid4())
    public = {k: v for k, v in request.profile.items() if k != "gm_grant"}
    signature = hashlib.sha256(json.dumps([request.chapter_index, public], sort_keys=True).encode()).hexdigest()
    with character_write_lock(character_id):
        if has_character_files(character_id):
            # load_character also finishes interrupted first writes. Never
            # overwrite an unrelated or partial record, even on a collision.
            saved = load_character(character_id)
            first = (saved or {}).get("creation_receipt")
            if not (operation and isinstance(first, dict) and first.get("signature") == signature
                    and saved.get("character_id") == character_id and isinstance(first.get("fields"), dict)
                    and first.get("scene") and get_tasks_path(character_id).is_file()):
                raise HTTPException(status_code=409, detail="这次开局的资料已变化，请返回角色列表核对。")
            public.pop("gm_mode", None)
            return {"status": "ok", "character_id": character_id, "profile": {**public, **first["fields"]},
                    "starting_location": first["scene"]}
        return _create_record(request, character_id, signature)


def _create_record(request: CreateCharacterRequest, character_id: str, signature: str):
    from backend.services.world_economy_service import (
        ORIGIN_PRESET_MAP,
        apply_origin_preset,
        ensure_aya_news_edition,
    )

    # 获取当前世界的起始地点
    world_path = get_current_world_path()
    world_config_path = world_path / "world.json"
    
    starting_location = "博丽神社"  # 默认起始地点
    if world_config_path.exists():
        try:
            with open(world_config_path, encoding='utf-8') as f:
                world_config = json.load(f)
                if world_config.get("starting_location"):
                    starting_location = _resolve_location_name(world_config["starting_location"])
        except (OSError, json.JSONDecodeError):
            pass

    preset_id = str(request.profile.get("origin_preset") or "").strip()
    preset = ORIGIN_PRESET_MAP.get(preset_id)
    if preset and preset.get("starting_location"):
        starting_location = _resolve_location_name(preset["starting_location"])
    
    # 仅接受服务端一次性签发的 gm_grant，或显式开启的开发/E2E 环境变量开关
    requested_gm = bool(request.profile.pop("gm_mode", False)) if "gm_mode" in request.profile else False
    gm_grant = request.profile.pop("gm_grant", None) if "gm_grant" in request.profile else None
    gm_mode = consume_gm_grant(gm_grant) or (requested_gm and gm_env_enabled())
    request.profile["origin_type"] = request.profile.get("origin_type") or _infer_origin_type(request.profile)
    initial_player_state = _infer_initial_player_state(request.profile, gm_mode)
    
    character_data = {
        "character_id": character_id,
        "save_version": SAVE_SCHEMA_VERSION,
        "content_schema_version": CONTENT_SCHEMA_VERSION,
        "migration_history": [{
            "version": SAVE_SCHEMA_VERSION,
            "applied_at": datetime.now().isoformat(),
            "summary": "以当前存档结构创建",
        }],
        "world_id": get_current_world(),
        "created_at": datetime.now().isoformat(),
        "last_played": datetime.now().isoformat(),
        "profile": request.profile,
        "status": {
            "is_dead": False,
            "death_cause": None,
            "health": 100,
            "current_scene": starting_location
        },
        "relationships": {},
        "npc_memories": {},
        "open_events": [],
        "spellcard_history": [],
        "inventory": [],
        "conversation_history": [
            {
                "speaker": "旁白",
                "content": _build_touhou_opening(request.profile, starting_location),
                "scene": starting_location,
                "is_dead": False,
                "timestamp": datetime.now().isoformat(),
                "game_hour": 8
            }
        ],
        "story_summary": default_story_summary(),
        "unlocked_locations": {
            starting_location: {
                "status": "entered",
                "first_visited": datetime.now().isoformat()
            }
        },
        "relationships_history": [],
        "time": {
            "current_day": 1,
            "current_hour": 8,
            "energy_state": "精力充沛",
            "chapter_time_remaining": 72,
            "chapter_node_name": "结界裂隙扩散",
            "chapter_status": "active",
            "anomaly_state": "active",
            "last_rest_day": 1,
            "last_rest_hour": 20
        },
        "system_helper_history": [],
        "resources": {"灵石": 0, "药材": [], "道具": []},
        "player_state": initial_player_state,
        "skill_experience": {
            "弹幕熟练度": 0,
            "调查熟练度": 0,
            "交涉熟练度": 0,
            "生存熟练度": 0
        },
        "reputation": {},
        "reputation_history": [],
        "relationship_progress": {},
        "inventory_state": {"items": [], "capacity": 30, "currency": 0},
        "npc_runtime": {},
        "event_flags": {},
        "usage_stats": {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "estimated_tokens": 0,
            "last_error": None,
            "estimated_cost": None,
            "cost_currency": None
        },
        "current_goals": [],
        "active_tasks": [],
        "completed_tasks": [],
        "gm_mode": gm_mode
    }
    character_data["onboarding"] = default_onboarding(enabled=not gm_mode)
    character_data["active_duel"] = None
    character_data["duel_preparation"] = None
    character_data["aya_news"] = []
    apply_origin_preset(character_data, request.profile)
    ensure_aya_news_edition(character_data, force=True)

    age = profile_age(character_data["profile"])
    character_data["profile"]["adult_verified"] = bool(age is not None and age >= 18)
    if age is not None:
        character_data["profile"]["age"] = age

    if gm_mode:
        character_data["status"]["health"] = 999999
        character_data["player_state"] = initial_player_state
        character_data["resources"] = {
            "灵石": 999999,
            "药材": ["万能恢复药", "蓬莱级急救药"],
            "道具": ["高权限终端", "命运改写笔", "无限符卡档案"]
        }
        character_data["current_goals"] = ["以高权限用户权限自由探索、改写或解决幻想乡的一切事件"]
        character_data["profile"]["age"] = max(25, int(character_data["profile"].get("age") or 25))
        character_data["profile"]["adult_verified"] = True

    character_data = ensure_character_fields(character_data)
    character_data.pop("_migrated", None)
    
    if request.operation_id:
        # Preserve the response even if the player moves or edits the profile.
        # Do not persist the grant or a second copy of their biography.
        character_data["creation_receipt"] = {
            "signature": signature, "scene": starting_location,
            "fields": {k: request.profile[k] for k in ("age", "adult_verified", "origin_type") if k in request.profile},
        }
    # New games know their tasks already. Only old saves need deferred migration.
    tasks = _build_touhou_initial_tasks()
    sync_incident_from_tasks(character_data, tasks)
    save_turn_bundle(character_id, character_data, tasks,
                     expected_character_revision=0, expected_tasks_revision=0)
    
    if gm_mode:
        logger.info(f"🎮 角色 {character_id} 已创建并启用高权限模式")
    
    return {
        "status": "ok",
        "character_id": character_id,
        "profile": request.profile,
        "starting_location": starting_location
    }


@router.post("/load_character")
@serialize_character_access
def load_character_endpoint(request: LoadCharacterRequest):
    """加载角色"""
    character = load_character(request.character_id)
    
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    _sync_anomaly_state_from_tasks(request.character_id, character)
    
    if "unlocked_locations" not in character:
        character["unlocked_locations"] = {}
    
    if request.scene and (character.get("gm_mode") or not character.get("status", {}).get("is_dead")):
        character["status"]["current_scene"] = request.scene
        
        unlocked = character.setdefault("unlocked_locations", {})
        if request.scene not in unlocked:
            unlocked[request.scene] = {
                "status": "entered",
                "first_visited": datetime.now().isoformat()
            }
        
        save_character(request.character_id, character)
    
    from backend.services.character_view_service import story_summaries
    from backend.services.companion_service import companion_summary
    from backend.services.life_simulation_service import active_festival_for_day, suggested_activity
    from backend.services.world_economy_service import get_season_and_weather

    current_day = max(1, int((character.get("time") or {}).get("current_day", 1) or 1))
    return {
        "character_id": request.character_id,
        "save_version": character.get("save_version", SAVE_SCHEMA_VERSION),
        "state_revision": character.get("state_revision", 0),
        "timeline_epoch": str(character.get("timeline_epoch") or ""),
        "content_schema_version": character.get("content_schema_version", CONTENT_SCHEMA_VERSION),
        "migration_history": character.get("migration_history", []),
        "profile": character.get("profile", {}),
        "current_scene": character["status"].get("current_scene", "unknown"),
        "is_dead": character["status"].get("is_dead", False),
        "death_cause": character["status"].get("death_cause"),
        "conversation_history": history_page(character, limit=request.history_limit)["messages"] if request.history_limit is not None else all_history(character),
        "history_start": max(0, history_count(character) - max(1, min(200, request.history_limit))) if request.history_limit is not None else 0,
        "history_total": history_count(character),
        "unlocked_locations": character.get("unlocked_locations", {}),
        "time": character.get("time", {}),
        "season_weather": get_season_and_weather(character),
        "active_festival": active_festival_for_day(current_day),
        "local_activity": suggested_activity(character),
        "active_companion": companion_summary(character),
        **story_summaries(character),
        "incident_state": character.get("incident_state", {}),
        "player_state": character.get("player_state", {}),
        "inventory_state": character.get("inventory_state", {"items": [], "currency": 0, "equipped": []}),
        "spellcard_loadout": character.get("spellcard_loadout", []),
        "active_duel": character.get("active_duel"),
        "aya_news": character.get("aya_news", []),
        "resources": character.get("resources", {}),
        "reputation": character.get("reputation", {}),
        "current_goals": character.get("current_goals", []),
        "campaign_state": character.get("campaign_state", {}),
        "onboarding": public_onboarding(character),
        "gm_mode": character.get("gm_mode", False)
    }


@router.get("/list_characters")
def list_characters_endpoint():
    """获取角色列表"""
    characters = get_all_characters()
    result = []
    for char_data in characters:
        result.append({
            "character_id": char_data.get("character_id", ""),
            "profile": char_data.get("profile", {}),
            "bookmarks": char_data.get("bookmarks", {}),
            "record_note": char_data.get("record_note", ""),
            "pending_save": bool(char_data.get("pending_save")),
            "is_dead": char_data.get("is_dead", False),
            "created_at": char_data.get("created_at", ""),
            "last_played": char_data.get("last_played", ""),
            "current_scene": char_data.get("current_scene", "unknown"),
            "gm_mode": char_data.get("gm_mode", False),
            "chapter_index": char_data.get("chapter_index", 1),
            "incident_title": char_data.get("incident_title", "结界裂隙异变"),
            "incident_status": char_data.get("incident_status", "active"),
            "current_day": char_data.get("current_day", 1),
            "cycle": char_data.get("cycle", 1),
            "currency": char_data.get("currency", 0),
            "peace_mode": bool(char_data.get("peace_mode", False)),
            "hard_mode": bool(char_data.get("hard_mode", False)),
        })
    return {"characters": result}


@router.delete("/delete_character/{character_id}")
@serialize_character_access
def delete_character_endpoint(character_id: str):
    """删除角色并清理附属任务与快照目录"""
    import shutil

    characters_dir = get_characters_dir()
    char_path = contained_path(characters_dir, f"{character_id}.json")
    
    if not char_path.exists():
        raise HTTPException(status_code=404, detail="角色不存在")
    
    # 移动到删除目录
    deleted_dir = contained_path(characters_dir, "_deleted")
    deleted_dir.mkdir(exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_name = f"{character_id}_{timestamp}.json"
    char_path.rename(deleted_dir / new_name)

    tasks_path = contained_path(characters_dir, f"{character_id}_tasks.json")
    if tasks_path.exists():
        tasks_path.rename(deleted_dir / f"{character_id}_tasks_{timestamp}.json")

    snapshots_dir = contained_path(characters_dir, "_snapshots", character_id)
    if snapshots_dir.exists():
        shutil.move(str(snapshots_dir), str(deleted_dir / f"{character_id}_snapshots_{timestamp}"))

    tx_file = contained_path(characters_dir, "_transactions", f"{character_id}.json")
    try:
        tx_file.unlink(missing_ok=True)
    except OSError:
        pass

    migrations_dir = contained_path(characters_dir, "_migrations", character_id)
    if migrations_dir.exists():
        shutil.move(str(migrations_dir), str(deleted_dir / f"{character_id}_migrations_{timestamp}"))

    legacy_upgrades = contained_path(characters_dir, "_upgrades", character_id)
    if legacy_upgrades.exists():
        try:
            if legacy_upgrades.is_dir():
                shutil.rmtree(legacy_upgrades, ignore_errors=True)
            else:
                legacy_upgrades.unlink(missing_ok=True)
        except OSError:
            pass

    from backend.services.conversation_archive_service import gc_orphan_history_chunks
    gc_orphan_history_chunks(characters_dir)

    return {"status": "ok", "message": "角色已删除"}


@router.post("/update_status")
@serialize_character_access
def update_status_endpoint(request: CharacterStatusUpdateRequest):
    """更新角色状态"""
    character = load_character(request.character_id)
    
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")

    status = character.setdefault("status", {})
    is_gm = bool(character.get("gm_mode"))
    if status.get("is_dead") and not is_gm:
        raise HTTPException(status_code=409, detail="角色当前处于昏迷/死亡状态，请先执行救护休养或回溯历史")

    if request.health is not None:
        if is_gm:
            status["health"] = request.health
        else:
            from backend.utils.numbers import clamp

            clamped = int(round(clamp(request.health, 0.0, 100.0)))
            status["health"] = clamped
            player_state = character.setdefault("player_state", {})
            player_state["受伤"] = round(max(0.0, 100.0 - clamped), 2)
    
    if request.current_scene:
        status["current_scene"] = request.current_scene
        
        unlocked = character.setdefault("unlocked_locations", {})
        if request.current_scene not in unlocked:
            unlocked[request.current_scene] = {
                "status": "entered",
                "first_visited": datetime.now().isoformat()
            }
    
    save_character(request.character_id, character)
    
    return {"status": "ok"}


@router.get("/character/{character_id}")
def get_character_endpoint(character_id: str, view: str = "full"):
    """获取角色详情"""
    character = load_character(character_id)
    
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    
    return portable_character(character) if view == "full" else character_state(character)


@router.post("/convert_to_npc")
async def convert_to_npc_endpoint(request: ConvertToNpcRequest):
    """将角色转换为NPC（严格按规范排序获取双端锁，禁止写入自身存档）"""
    import contextlib
    import shutil
    from backend.routes.location import _NPC_INDEX_LOCK
    from backend.services.turn_coordinator import turn_coordinator
    from backend.world_manager import _atomic_json_write, character_write_lock, get_npcs_dir

    character_id = str(request.character_id or "").strip()
    npc_name = request.npc_name
    target_character_id = str(request.target_character_id or "").strip()

    if not character_id:
        raise HTTPException(status_code=400, detail="需要提供 character_id")
    require_identifier(character_id)
    if target_character_id:
        require_identifier(target_character_id)
        if target_character_id == character_id:
            raise HTTPException(status_code=400, detail="不能将角色转换并写入自身存档，请选择其他目标存档或写入全局世界名册")

    lock_ids = sorted({character_id, target_character_id}) if target_character_id else [character_id]

    async def _perform_conversion():
        with contextlib.ExitStack() as stack:
            for cid in lock_ids:
                stack.enter_context(character_write_lock(cid))

            character = load_character(character_id)
            if not character:
                raise HTTPException(status_code=404, detail="角色不存在")

            npcs_dir = get_npcs_dir()
            npc_index_path = npcs_dir / "npc_index.json"

            profile = character.get("profile", {})
            scene = character.get("status", {}).get("current_scene", "博丽神社")
            canonical_location_id = "loc_hakurei"
            try:
                loc_base_path = get_locations_dir() / "location_base.json"
                if loc_base_path.is_file():
                    loc_doc = json.loads(loc_base_path.read_text(encoding="utf-8-sig"))
                    loc_aliases = loc_doc.get("aliases", {}) if isinstance(loc_doc, dict) else {}
                    resolved_scene = loc_aliases.get(scene, scene) if isinstance(loc_aliases, dict) else scene
                    for loc_row in (loc_doc.get("locations", []) if isinstance(loc_doc, dict) else []):
                        if (
                            isinstance(loc_row, dict)
                            and loc_row.get("id")
                            and (loc_row.get("id") == scene or loc_row.get("name") in (scene, resolved_scene))
                        ):
                            canonical_location_id = str(loc_row["id"])
                            break
            except (OSError, json.JSONDecodeError, ValueError, AttributeError):
                pass
            spellcards = list(character.get("spellcard_loadout") or [])
            new_npc = {
                "id": f"npc_{character_id[:8]}",
                "name": npc_name or profile.get("name", "未知NPC"),
                "gender": profile.get("gender", "未知"),
                "avatar_url": "",
                "profile": {
                    "identity": profile.get("identity", "NPC"),
                    "species": profile.get("species") or "人类/未知",
                    "ability": profile.get("ability") or "",
                    "faction": scene,
                    "spellcard_style": "、".join(spellcards[:2]) if spellcards else "自由弹幕",
                    "speech_style": str(profile.get("personality") or "自然平和")[:60],
                    "description": (str(profile.get("appearance", "")) + " " + str(profile.get("personality", ""))).strip(),
                    "personality_traits": [t.strip() for t in str(profile.get("personality", "")).split("、") if t.strip()],
                    "background": profile.get("background", ""),
                    "story_hook": f"曾以旅人身份游历幻想乡并驻足于{scene}",
                    "initial_attitude": "平和好奇",
                    "appearance_weight": 60,
                },
                "location_id": canonical_location_id,
                "active": True,
                "dead": False,
                "custom_scope": "save" if target_character_id else "global",
            }

            if target_character_id:
                target_char = load_character(target_character_id)
                if not target_char:
                    raise HTTPException(status_code=404, detail="目标存档不存在")
                customs = target_char.setdefault("custom_npcs", [])
                if not isinstance(customs, list):
                    customs = []
                    target_char["custom_npcs"] = customs
                customs = [
                    item for item in customs
                    if not (isinstance(item, dict) and item.get("id") == new_npc["id"])
                ]
                if len(customs) >= 40:
                    raise HTTPException(status_code=400, detail="单个存档最多保存 40 个自定义人物")
                customs.append(new_npc)
                target_char["custom_npcs"] = customs
                save_character(target_character_id, target_char)
            else:
                with _NPC_INDEX_LOCK:
                    if npc_index_path.exists():
                        try:
                            with open(npc_index_path, encoding='utf-8-sig') as f:
                                npc_index = json.load(f)
                        except (OSError, json.JSONDecodeError, ValueError) as exc:
                            raise HTTPException(status_code=422, detail="全局 NPC 索引文件损坏，请先修复或恢复备份") from exc
                        if not isinstance(npc_index, dict):
                            raise HTTPException(status_code=422, detail="全局 NPC 索引文件格式损坏")
                    else:
                        npc_index = {"npcs": []}
                    if not isinstance(npc_index.get("npcs"), list):
                        npc_index["npcs"] = []
                    npc_index["npcs"].append(new_npc)
                    _atomic_json_write(npc_index_path, npc_index)

            # 删除角色及附属文件
            characters_dir = get_characters_dir()
            char_path = contained_path(characters_dir, f"{character_id}.json")

            deleted_dir = contained_path(characters_dir, "_deleted")
            deleted_dir.mkdir(exist_ok=True)

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            new_name = f"{character_id}_converted_to_npc_{timestamp}.json"
            if char_path.exists():
                char_path.rename(deleted_dir / new_name)
            tasks_path = contained_path(characters_dir, f"{character_id}_tasks.json")
            if tasks_path.exists():
                tasks_path.rename(deleted_dir / f"{character_id}_tasks_converted_to_npc_{timestamp}.json")
            snapshots_dir = contained_path(characters_dir, "_snapshots", character_id)
            if snapshots_dir.exists():
                shutil.move(str(snapshots_dir), str(deleted_dir / f"{character_id}_snapshots_converted_to_npc_{timestamp}"))
            for aux_folder in ("_migrations", "_upgrades"):
                aux_path = contained_path(characters_dir, aux_folder, character_id)
                if aux_path.exists():
                    shutil.rmtree(aux_path, ignore_errors=True)
            try:
                from backend.services.conversation_archive_service import gc_orphan_history_chunks
                gc_orphan_history_chunks(characters_dir)
            except Exception:
                pass

            return {"status": "ok", "npc_id": new_npc["id"], "custom_scope": new_npc["custom_scope"]}

    def _wrap_lock(cid: str, inner):
        async def _runner():
            try:
                return await turn_coordinator.execute(
                    character_id=cid,
                    turn_id=f"convert:{uuid.uuid4()}",
                    kind="command",
                    operation=inner,
                )
            except TimeoutError as exc:
                raise HTTPException(status_code=409, detail="角色当前正忙，请稍后重试") from exc
        return _runner

    op = _perform_conversion
    for cid in reversed(lock_ids):
        op = _wrap_lock(cid, op)
    return await op()
