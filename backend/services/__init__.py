# backend/services/__init__.py
# 服务层模块（PEP 562 惰性导出，避免纯标准库脚本触发 AI SDK 导入）

import importlib

_LAZY_EXPORTS = {
    "AIService": ("backend.services.ai_service", "AIService"),
    "ai_service": ("backend.services.ai_service", "ai_service"),
    "call_ai": ("backend.services.ai_service", "call_ai"),
    "call_ai_json": ("backend.services.ai_service", "call_ai_json"),
    "clean_json_response": ("backend.services.ai_service", "clean_json_response"),
    "get_current_relationships": ("backend.services.relationship_service", "get_current_relationships"),
    "update_relationships": ("backend.services.relationship_service", "update_relationships"),
    "rollback_relationships_to_hour": ("backend.services.relationship_service", "rollback_relationships_to_hour"),
}

__all__ = list(_LAZY_EXPORTS.keys())


def __getattr__(name: str):
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        module = importlib.import_module(module_name)
        value = getattr(module, attr_name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
