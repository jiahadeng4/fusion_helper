from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List


def build_function_schemas(tools: Iterable[Any]) -> List[Dict[str, Any]]:
    """将 fastmcp 工具列表转为 LLM 函数描述。"""
    function_schemas: List[Dict[str, Any]] = []
    for tool in tools:
        if hasattr(tool, "model_json_schema"):
            parameters = tool.model_json_schema()
        else:
            parameters_attr = tool.schema
            parameters = parameters_attr() if callable(parameters_attr) else parameters_attr

        schema = {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": parameters,
        }
        function_schemas.append(schema)
    return function_schemas


def make_json_safe(value: Any) -> Any:
    """递归转换对象，保证可以被 json 序列化。"""
    try:
        json.dumps(value)
        return value
    except TypeError:
        if isinstance(value, dict):
            return {k: make_json_safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [make_json_safe(v) for v in value]
        return repr(value)


def stringify(value: Any) -> str:
    """将返回值转换为适合日志输出的字符串。"""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return repr(value)


