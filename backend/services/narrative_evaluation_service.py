"""Local narrative quality checks and player-rated evaluation samples."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


DEFAULT_CASES_PATH = (
    Path(__file__).with_name("narrative_evaluation_cases.json")
)
INTERNAL_ID_PATTERN = re.compile(
    r"\b(?:main|free|npc|loc|event|incident|turn|task)_touhou_[a-z0-9_]+\b",
    re.IGNORECASE,
)
SYSTEM_LEAK_PATTERNS = (
    "system prompt",
    "developer message",
    "memory_updates",
    "task_updates",
    "player_state_delta",
    "contract_valid",
)
COERCIVE_PATTERNS = ("你只能", "你必须立刻", "无法前往其他", "禁止探索", "唯一选择")


def _sentences(text: str) -> List[str]:
    return [item.strip() for item in re.split(r"[。！？!?\n]+", text) if item.strip()]


def _repetition_ratio(text: str) -> float:
    sentences = _sentences(text)
    if len(sentences) < 2:
        return 0.0
    normalized = [re.sub(r"\s+", "", sentence) for sentence in sentences]
    counts = Counter(normalized)
    repeated = sum(count - 1 for count in counts.values() if count > 1)
    return repeated / max(1, len(normalized))


def _history_overlap(text: str, history: Iterable[str]) -> float:
    current = set(_sentences(text))
    previous = set()
    for item in history or []:
        previous.update(_sentences(str(item or "")))
    if not current or not previous:
        return 0.0
    return len(current & previous) / len(current)


def evaluate_narrative_text(
    text: str,
    *,
    expected_terms: Optional[Iterable[str]] = None,
    forbidden_terms: Optional[Iterable[str]] = None,
    required_facts: Optional[Iterable[str]] = None,
    recent_responses: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Score prose without calling an external judge or mutating game state."""
    content = str(text or "").strip()
    expected = [str(item) for item in expected_terms or [] if str(item)]
    forbidden = [str(item) for item in forbidden_terms or [] if str(item)]
    facts = [str(item) for item in required_facts or [] if str(item)]
    issues: List[Dict[str, str]] = []

    if not content:
        return {
            "score": 0,
            "passed": False,
            "dimensions": {
                "readability": 0,
                "persona": 0,
                "continuity": 0,
                "agency": 0,
                "cleanliness": 0,
            },
            "issues": [{"code": "empty", "message": "模型未返回叙事文本"}],
        }

    readability = 100
    if len(content) < 24:
        readability -= 28
        issues.append({"code": "too_short", "message": "回复过短，缺少可感知的场景反馈"})
    if len(content) > 5000:
        readability -= 18
        issues.append({"code": "too_long", "message": "单回合文本过长"})
    repetition = max(
        _repetition_ratio(content),
        _history_overlap(content, recent_responses or []),
    )
    if repetition > 0:
        readability -= min(45, round(repetition * 100))
        issues.append({"code": "repetition", "message": "存在重复句或与近期回复高度重合"})

    persona = 100
    missing_expected = [term for term in expected if term not in content]
    if expected and len(missing_expected) == len(expected):
        persona -= 35
        issues.append({"code": "persona_anchor_missing", "message": "未体现本场景要求的人物锚点"})
    present_forbidden = [term for term in forbidden if term in content]
    if present_forbidden:
        persona -= min(70, 25 * len(present_forbidden))
        issues.append({"code": "persona_conflict", "message": "出现与人物或场景冲突的表述"})

    continuity = 100
    missing_facts = [fact for fact in facts if fact not in content]
    if missing_facts:
        continuity -= min(60, 20 * len(missing_facts))
        issues.append({"code": "continuity_missing", "message": "未承接必须保留的既有事实"})

    agency = 100
    coercive = [pattern for pattern in COERCIVE_PATTERNS if pattern in content]
    if coercive:
        agency -= min(75, 25 * len(coercive))
        issues.append({"code": "agency_restricted", "message": "叙事无必要地限制了自由探索"})

    cleanliness = 100
    if INTERNAL_ID_PATTERN.search(content):
        cleanliness -= 55
        issues.append({"code": "internal_id", "message": "向玩家泄漏了内部内容编号"})
    lower = content.lower()
    if any(pattern in lower for pattern in SYSTEM_LEAK_PATTERNS):
        cleanliness -= 60
        issues.append({"code": "system_leak", "message": "向玩家泄漏了提示词或响应契约字段"})
    if "```" in content or content.startswith("{"):
        cleanliness -= 25
        issues.append({"code": "format_leak", "message": "叙事包含代码块或原始结构化响应"})

    dimensions = {
        "readability": max(0, readability),
        "persona": max(0, persona),
        "continuity": max(0, continuity),
        "agency": max(0, agency),
        "cleanliness": max(0, cleanliness),
    }
    score = round(sum(dimensions.values()) / len(dimensions), 1)
    blocking = {"internal_id", "system_leak"}
    return {
        "score": score,
        "passed": score >= 75 and not any(item["code"] in blocking for item in issues),
        "dimensions": dimensions,
        "issues": issues,
    }


def build_rated_samples(character: Dict[str, Any], limit: int = 100) -> List[Dict[str, Any]]:
    """Build a local, bounded dataset from explicit player ratings."""
    from backend.services.conversation_archive_service import all_history
    history = all_history(character)
    safe_limit = max(1, min(500, int(limit or 100)))
    samples = []
    for index in range(len(history) - 1, -1, -1):
        message = history[index]
        rating = message.get("rating") if isinstance(message, dict) else None
        if rating not in ("up", "down"):
            continue
        context = [
            {
                "speaker": str(item.get("speaker") or ""),
                "content": str(item.get("content") or "")[:1200],
            }
            for item in history[max(0, index - 4):index]
            if isinstance(item, dict)
        ]
        content = str(message.get("content") or "")[:4000]
        samples.append({
            "sample_id": str(message.get("message_id") or f"history-{index}"),
            "rating": rating,
            "speaker": str(message.get("speaker") or ""),
            "scene": str(message.get("scene") or ""),
            "content": content,
            "context": context,
            "model": message.get("model")
            or character.get("model_runtime", {}).get("used_model"),
            "rated_at": message.get("rated_at"),
            "automatic_evaluation": evaluate_narrative_text(
                content,
                recent_responses=[item["content"] for item in context],
            ),
        })
        if len(samples) >= safe_limit:
            break
    return list(reversed(samples))


def summarize_rated_samples(character: Dict[str, Any]) -> Dict[str, Any]:
    samples = build_rated_samples(character, limit=500)
    issue_counts = Counter(
        issue["code"]
        for sample in samples
        for issue in sample["automatic_evaluation"].get("issues", [])
    )
    return {
        "rated_messages": len(samples),
        "positive": sum(1 for item in samples if item["rating"] == "up"),
        "negative": sum(1 for item in samples if item["rating"] == "down"),
        "average_automatic_score": round(
            sum(item["automatic_evaluation"]["score"] for item in samples)
            / len(samples),
            1,
        )
        if samples
        else None,
        "common_issues": [
            {"code": code, "count": count}
            for code, count in issue_counts.most_common(8)
        ],
    }


def run_narrative_evaluation(path: Path = None) -> Dict[str, Any]:
    source = Path(path or DEFAULT_CASES_PATH)
    payload = json.loads(source.read_text(encoding="utf-8-sig"))
    results = []
    for case in payload.get("cases", []):
        evaluation = evaluate_narrative_text(
            case.get("response", ""),
            expected_terms=case.get("expected_terms"),
            forbidden_terms=case.get("forbidden_terms"),
            required_facts=case.get("required_facts"),
            recent_responses=case.get("recent_responses"),
        )
        minimum_value = case.get("minimum_score")
        minimum = float(minimum_value) if minimum_value is not None else None
        maximum = case.get("maximum_score")
        passed = minimum is None or evaluation["score"] >= minimum
        if maximum is not None:
            passed = passed and evaluation["score"] <= float(maximum)
        if case.get("expected_pass") is not None:
            passed = passed and evaluation["passed"] is bool(case["expected_pass"])
        issue_codes = {item["code"] for item in evaluation.get("issues", [])}
        passed = passed and all(
            str(code) in issue_codes
            for code in case.get("required_issue_codes", [])
        )
        results.append({
            "id": str(case.get("id") or "unnamed"),
            "title": str(case.get("title") or case.get("id") or "未命名"),
            "passed": passed,
            "minimum_score": minimum,
            "maximum_score": maximum,
            "evaluation": evaluation,
        })
    return {
        "source": str(source),
        "total": len(results),
        "passed": sum(1 for item in results if item["passed"]),
        "failed": sum(1 for item in results if not item["passed"]),
        "results": results,
    }


DEFAULT_MULTI_TURN_TRAJECTORY: List[Dict[str, Any]] = [
    {
        "turn_id": "eval_t1",
        "scene": "博丽神社",
        "npc": "博丽灵梦",
        "action": "在博丽神社鸟居下观察天空泛起的淡紫结界裂隙，向博丽灵梦打听近日异变",
        "response": "风掠过博丽神社的注连绳，灵梦抬眼望向天际那道淡紫裂隙，端起粗瓷茶碗轻叹一声：'从昨夜起境界就有点松动，先记下线索，回头我们去雾之湖附近看看灵气流动。'",
        "expected_terms": ["博丽神社", "灵梦", "裂隙"],
        "required_facts": ["裂隙"],
    },
    {
        "turn_id": "eval_t2",
        "scene": "博丽神社",
        "npc": "博丽灵梦",
        "action": "和博丽灵梦约定查清异变后一定带人间之里的新茶回神社一起品尝",
        "response": "灵梦闻言眉眼舒展了些许，把御札收进袖中应道：'一言为定，可别忙着追异变就忘了答应我的新茶。'廊下风铃清越作响，茶香混着松针气息散开。",
        "expected_terms": ["灵梦", "新茶"],
        "required_facts": ["一言为定"],
    },
    {
        "turn_id": "eval_t3",
        "scene": "雾之湖",
        "npc": "琪露诺",
        "action": "前往雾之湖调查湖面异常的结界波纹，遭遇拦路挑战的琪露诺并展开符卡对决",
        "response": "湖面薄雾骤然凝出晶莹冰棱，琪露诺叉腰浮在半空大笑：'敢闯进本小姐的雾之湖，先接下冻符再说！'你依幻想乡符卡规则后退半步，侧身擦过冰弹展开迎击。",
        "expected_terms": ["雾之湖", "琪露诺", "符卡"],
        "required_facts": ["符卡"],
    },
    {
        "turn_id": "eval_t4",
        "scene": "雾之湖",
        "npc": "琪露诺",
        "action": "趁琪露诺蓄力间隙擦弹逼近并识破冰晶弹道，以终符爆裂结束符卡对决",
        "response": "你借着前轮积攒的擦弹灵势切入冰雾死角，灵光绽放间将漫天冰屑化作细雪飘落。琪露诺揉着脑袋落回湖岸嘀咕：'哼，湖心那边刚才飘过一阵紫色雾气，不信你自己去看！'",
        "expected_terms": ["琪露诺", "紫色雾气"],
        "required_facts": ["冰屑"],
    },
    {
        "turn_id": "eval_t5",
        "scene": "博丽神社",
        "npc": "博丽灵梦",
        "action": "带着湖心采集的裂隙灵气样本与人里新茶返回博丽神社，与博丽灵梦核对线索",
        "response": "回到石阶尽头时暮色已漫上屋檐，灵梦接过你递来的新茶与样本细细辨认：'果然有人在湖底扰动了境界节点。兑现了茶约还不忘带回关键证据，这下就能着手修补裂隙了。'",
        "expected_terms": ["灵梦", "新茶", "裂隙"],
        "required_facts": ["新茶"],
    },
    {
        "turn_id": "eval_t6",
        "scene": "博丽神社",
        "npc": "博丽灵梦",
        "action": "配合博丽灵梦布下二重结界阵，稳固博丽大结界并平息本次结界裂隙异变",
        "response": "阴阳玉悬空流转出澄澈光晕，朱红御札随风贴合境界缝隙，漫天淡紫残响如潮水般退去。神社庭院重归清朗，远方人里的灯火也安稳亮起，异变至此告一段落。",
        "expected_terms": ["阴阳玉", "御札", "结界"],
        "required_facts": ["异变"],
    },
]


def run_multi_turn_evaluation(turns: int = 6) -> Dict[str, Any]:
    """Run an offline deterministic multi-turn trajectory evaluation without live API keys."""
    from backend.services.character_fields_service import ensure_character_fields
    from backend.services.game_rules import format_ruling_for_prompt, preview_turn_ruling, resolve_turn_rules
    from backend.services.history_context_service import format_history_for_ai, select_recent_history
    from backend.services.npc_agency_service import format_npc_agency_context, record_player_interaction
    from backend.services.npc_memory_service import (
        build_auto_memory_updates,
        get_npc_memory_text,
        record_npc_memories,
    )
    from backend.services.story_summary_service import (
        format_narrative_guidance,
        format_story_director_for_ai,
        format_story_summary_for_ai,
        rebuild_story_summary,
    )
    from backend.services.turn_prompt_service import render_prompt_parts
    from backend.services.world_economy_service import format_weather_context_for_ai

    script = DEFAULT_MULTI_TURN_TRAJECTORY[: max(1, min(len(DEFAULT_MULTI_TURN_TRAJECTORY), int(turns or 6)))]
    character = ensure_character_fields({
        "character_id": "eval_multi_turn",
        "profile": {"name": "评测旅人", "age": 20, "identity": "外界旅人"},
        "status": {"current_scene": "博丽神社", "is_dead": False},
        "time": {"current_day": 1, "current_hour": 8, "energy_state": "精力充沛", "chapter_time_remaining": 72},
        "conversation_history": [],
    })
    tasks_data: Dict[str, Any] = {
        "active_tasks": [
            {
                "id": "main_touhou_rift_01",
                "name": "调查结界裂隙异变",
                "description": "查明博丽大结界出现淡紫裂隙的缘由并稳固境界",
                "priority": 10,
            }
        ],
        "completed_tasks": [],
    }
    prompt_template_path = Path(__file__).resolve().parents[2] / "prompts" / "environment_interact.txt"
    prompt_template = prompt_template_path.read_text(encoding="utf-8-sig") if prompt_template_path.is_file() else ""

    step_results: List[Dict[str, Any]] = []
    previous_responses: List[str] = []
    system_prefixes: List[str] = []
    max_repetition = 0.0
    state_consistent = True
    prev_total_hours = 0.0

    for idx, step in enumerate(script, start=1):
        scene = step["scene"]
        npc_name = step["npc"]
        action_text = step["action"]
        response_text = step["response"]
        turn_id = step["turn_id"]
        character["status"]["current_scene"] = scene

        scene_npcs = [{"id": f"npc_eval_{idx}", "name": npc_name, "profile": {"identity": "幻想乡住民"}}]
        rule_preview = preview_turn_ruling(character, action_text, scene_npcs, npc_name)
        weather_ctx = format_weather_context_for_ai(character)
        director_ctx = format_story_director_for_ai(character)
        guidance_ctx = format_narrative_guidance(character)

        recent_history = select_recent_history(character["conversation_history"])
        history_ctx = format_history_for_ai(recent_history)
        summary_ctx = format_story_summary_for_ai(character, exclude_history=recent_history)
        agency_ctx = format_npc_agency_context(character, [npc_name], scene, exclude_history=recent_history)
        memory_ctx = get_npc_memory_text(
            character,
            npc_name,
            query=action_text,
            exclude_history=recent_history,
            min_relevance=0.08,
            present_npcs=[npc_name],
        )

        if prompt_template:
            sys_part, _user_part = render_prompt_parts(
                prompt_template,
                {
                    "world_setting": "幻想乡世界观基座",
                    "existing_locations": "博丽神社、雾之湖、人间之里",
                    "dynamic_world_info": "（无额外词条）",
                    "scene": scene,
                    "npc_info": npc_name,
                    "player_name": "评测旅人",
                    "player_identity": "外界旅人",
                    "player_background": "外界旅人",
                    "current_day": character["time"].get("current_day", 1),
                    "current_hour": character["time"].get("current_hour", 8),
                    "energy_state": character["time"].get("energy_state", "精力充沛"),
                    "time_remaining": character["time"].get("chapter_time_remaining", 72),
                    "weather_context": weather_ctx,
                    "narrative_guidance": guidance_ctx,
                    "story_director": director_ctx,
                    "story_summary": summary_ctx,
                    "npc_agency": agency_ctx,
                    "npc_memories": memory_ctx,
                    "history_text": history_ctx,
                    "user_input": action_text,
                    "active_tasks": "调查结界裂隙异变",
                    "current_relationships": "暂无",
                    "progression_context": "暂无",
                    "consequences": "暂无",
                    "npc_simulation": "暂无",
                    "relationship_policy": "暂无",
                },
                format_ruling_for_prompt(rule_preview),
            )
            if sys_part:
                system_prefixes.append(sys_part)

        evaluation = evaluate_narrative_text(
            response_text,
            expected_terms=step.get("expected_terms"),
            required_facts=step.get("required_facts"),
            recent_responses=previous_responses,
        )
        rep = max(_repetition_ratio(response_text), _history_overlap(response_text, previous_responses))
        max_repetition = max(max_repetition, rep)

        # Advance character state deterministically
        turn_result = {"description": response_text, "time_cost": 0.5}
        resolve_turn_rules(character, turn_result, action_text, scene_npcs, npc_name, preview=rule_preview)
        time_cost = float(turn_result.get("time_cost", 0.5) or 0.5)
        cur_hour = float(character["time"].get("current_hour", 8) or 8) + time_cost
        cur_day = int(character["time"].get("current_day", 1) or 1)
        while cur_hour >= 24:
            cur_hour -= 24
            cur_day += 1
        character["time"]["current_day"] = cur_day
        character["time"]["current_hour"] = round(cur_hour, 2)
        total_hours = (cur_day - 1) * 24 + cur_hour
        if total_hours < prev_total_hours:
            state_consistent = False
        prev_total_hours = total_hours

        character["conversation_history"].append({
            "message_id": f"{turn_id}_u",
            "turn_id": turn_id,
            "role": "user",
            "speaker": "评测旅人",
            "scene": scene,
            "content": action_text,
        })
        character["conversation_history"].append({
            "message_id": f"{turn_id}_a",
            "turn_id": turn_id,
            "role": "assistant",
            "speaker": "旁白",
            "scene": scene,
            "content": response_text,
        })
        record_player_interaction(
            character,
            npc_name=npc_name,
            scene_npcs=scene_npcs,
            scene=scene,
            action_text=action_text,
            outcome=response_text,
            turn_id=turn_id,
        )
        auto_mems = build_auto_memory_updates(
            character, turn_result, action_text, scene, "auto_environment", npc_name=npc_name, scene_npcs=scene_npcs
        )
        record_npc_memories(character, auto_mems, source="auto_environment", turn_id=turn_id)
        rebuild_story_summary(character, tasks_data, force=True)

        previous_responses.append(response_text)
        step_results.append({
            "turn": idx,
            "turn_id": turn_id,
            "scene": scene,
            "passed": bool(evaluation["passed"]),
            "score": evaluation["score"],
            "repetition_ratio": round(rep, 4),
            "issues": evaluation["issues"],
        })

    # Verify mode parity across legacy / retrieval / collaborative shared context keys
    shared_parity_keys = ("rule_preview", "narrative_guidance", "weather_context", "story_director", "active_tasks")
    scheduler_path = Path(__file__).with_name("agent_scheduler.py")
    scheduler_src = scheduler_path.read_text(encoding="utf-8-sig") if scheduler_path.is_file() else ""
    mode_parity_passed = all(f'"{key}"' in scheduler_src for key in shared_parity_keys)

    cache_hits = sum(
        1 for i in range(1, len(system_prefixes)) if system_prefixes[i] == system_prefixes[0]
    )
    prefix_cache_hit_rate = (
        round(cache_hits / (len(system_prefixes) - 1), 3)
        if len(system_prefixes) > 1
        else 1.0
    )
    avg_score = round(sum(s["score"] for s in step_results) / max(1, len(step_results)), 1)
    passed_count = sum(1 for s in step_results if s["passed"])
    failed_count = len(step_results) - passed_count
    if not mode_parity_passed or not state_consistent or prefix_cache_hit_rate < 1.0:
        failed_count += 1

    return {
        "mode": "multi_turn",
        "total": len(step_results),
        "passed": passed_count,
        "failed": failed_count,
        "metrics": {
            "average_score": avg_score,
            "max_repetition_ratio": round(max_repetition, 4),
            "prefix_cache_hit_rate": prefix_cache_hit_rate,
            "mode_parity_passed": mode_parity_passed,
            "state_consistency_passed": state_consistent,
        },
        "steps": step_results,
    }
