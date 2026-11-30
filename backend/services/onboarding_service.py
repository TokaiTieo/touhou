"""Optional, save-resident onboarding that adapts to the player's current scene and never gates exploration."""

from datetime import datetime
from typing import Dict


STEPS = (
    {
        "id": "first_action",
        "title": "环顾当前地点",
        "description": "从观察、调查或一次随意行动开始。所有地点始终可以自由前往。",
        "action": "观察{scene}周围的异变征兆与来往人物",
    },
    {
        "id": "first_dialogue",
        "title": "与在场人物交谈",
        "description": "点击侧栏人物卡片开始对话。对话、关系与线索都不会限制通行。",
        "action": "",
    },
    {
        "id": "check_news_or_incident",
        "title": "翻阅文文。新闻与异变手账",
        "description": "查看幻想乡最新异变传闻、线索进度与各方势力动向。",
        "action": "",
    },
    {
        "id": "try_world_service",
        "title": "体验日常服务或符卡演练",
        "description": "在「日常」页签体验商店、神社参拜或切磋演练，积累铜钱与符卡熟练度。",
        "action": "",
    },
    {
        "id": "open_journal",
        "title": "翻阅角色档案与时序分支",
        "description": "档案集中记录行囊、声望、约定账本与自定义符卡，随时可记下分支快照。",
        "action": "",
    },
)


def default_onboarding(*, enabled: bool = False) -> Dict:
    return {
        "version": 2,
        "enabled": bool(enabled),
        "dismissed": not enabled,
        "completed_steps": [],
        "current_step": STEPS[0]["id"] if enabled else None,
        "updated_at": None,
    }


def ensure_onboarding(character: Dict) -> Dict:
    state = character.get("onboarding")
    if not isinstance(state, dict):
        state = default_onboarding(enabled=False)
        character["onboarding"] = state
    defaults = default_onboarding(enabled=False)
    for key, value in defaults.items():
        state.setdefault(key, value)
    completed = state.get("completed_steps")
    if not isinstance(completed, list):
        completed = []
        state["completed_steps"] = completed
    _refresh_current_step(state)
    return state


def _refresh_current_step(state: Dict) -> None:
    if state.get("dismissed") or not state.get("enabled"):
        state["current_step"] = None
        return
    completed = set(state.get("completed_steps", []))
    state["current_step"] = next(
        (item["id"] for item in STEPS if item["id"] not in completed),
        None,
    )
    if state["current_step"] is None:
        state["enabled"] = False


def advance_onboarding(character: Dict, event: str) -> Dict:
    state = ensure_onboarding(character)
    if state.get("dismissed") or not state.get("enabled"):
        return state
    mapping = {
        "turn": "first_action",
        "dialogue": "first_dialogue",
        "news": "check_news_or_incident",
        "incident": "check_news_or_incident",
        "service": "try_world_service",
        "duel": "try_world_service",
        "journal": "open_journal",
    }
    step = mapping.get(str(event or ""))
    if step and step not in state["completed_steps"]:
        state["completed_steps"].append(step)
        state["updated_at"] = datetime.now().isoformat()
    _refresh_current_step(state)
    return state


def dismiss_onboarding(character: Dict) -> Dict:
    state = ensure_onboarding(character)
    state.update({
        "enabled": False,
        "dismissed": True,
        "current_step": None,
        "updated_at": datetime.now().isoformat(),
    })
    return state


def public_onboarding(character: Dict) -> Dict:
    state = ensure_onboarding(character)
    scene = str((character.get("status") or {}).get("current_scene") or "博丽神社").strip()
    if not scene or scene == "unknown":
        scene = "博丽神社"
    raw_step = next((item for item in STEPS if item["id"] == state.get("current_step")), None)
    current = None
    if raw_step is not None:
        current = dict(raw_step)
        if current.get("action"):
            current["action"] = current["action"].replace("{scene}", scene)
        if current["id"] == "first_action":
            current["title"] = f"先看看{scene}四周"
    return {**state, "step": current, "total_steps": len(STEPS)}
