# backend/utils/json_utils.py
# JSON 处理工具函数

import json
import os
import tempfile
from pathlib import Path

from backend.utils.ai_json import clean_json_response, safe_json_loads  # noqa: F401


def _fallback(default):
    if default is not None:
        return default
    return {}


def load_json_file(file_path, default=None):
    """安全加载 JSON 文件"""
    path = Path(file_path)
    if not path.exists():
        return _fallback(default)

    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception as e:
        print(f"加载 JSON 文件失败 {file_path}: {e}")
        return _fallback(default)


def save_json_file(file_path, data):
    """原子安全保存 JSON 文件"""
    path = Path(file_path)
    tmp_name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        return True
    except Exception as e:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        print(f"保存 JSON 文件失败 {file_path}: {e}")
        return False
