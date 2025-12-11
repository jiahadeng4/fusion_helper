from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx
import os

from .config import ClientSettings
from .tooling import make_json_safe, stringify


@dataclass(frozen=True)
class LLMResponse:
    """统一的 LLM 响应封装。"""

    provider: str
    payload: Any


@dataclass(frozen=True)
class ToolCall:
    """LLM 请求执行的 MCP 工具调用。"""

    name: str
    arguments: Dict[str, Any]
    raw_arguments: Any
    parse_error: Optional[str] = None

    @property
    def signature(self) -> str:
        """生成可用于去重的调用签名。"""
        return json.dumps(
            {"name": self.name, "arguments": self.arguments},
            ensure_ascii=False,
            sort_keys=True,
        )


class BaseLLMProvider(ABC):
    """统一大模型调用接口，方便后续扩展其他供应商。"""

    def __init__(self, settings: ClientSettings):
        self.settings = settings

    @abstractmethod
    def call(self, messages: List[Dict[str, Any]], functions: List[Dict[str, Any]]) -> LLMResponse:
        ...

    @abstractmethod
    def extract_tool_calls(self, response: LLMResponse) -> List[ToolCall]:
        ...

    @abstractmethod
    def render_text(self, response: LLMResponse) -> str:
        ...


def _parse_json_arguments(raw_arguments: Any) -> tuple[Dict[str, Any], Optional[str]]:
    if isinstance(raw_arguments, str):
        try:
            parsed = json.loads(raw_arguments or "{}")
            if isinstance(parsed, dict):
                return parsed, None
            return {}, "解析后参数不是对象类型，已回退为空字典。"
        except json.JSONDecodeError as exc:
            return {}, f"参数解析失败：{exc}"
    if isinstance(raw_arguments, dict):
        return raw_arguments, None
    return {}, "参数格式未知，已回退为空字典。"


class OpenAIProvider(BaseLLMProvider):
    """OpenAI Responses API 的封装。"""

    def call(
        self,
        messages: List[Dict[str, Any]],
        functions: List[Dict[str, Any]],
    ) -> LLMResponse:
        def build_tools_payload() -> List[Dict[str, Any]]:
            return [
                {
                    "type": "function",
                    "function": {
                        "name": fn["name"],
                        "description": fn.get("description", ""),
                        "parameters": make_json_safe(fn.get("parameters", {})),
                    },
                }
                for fn in functions
            ]

        try:
            from openai import OpenAI  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("缺少 openai 依赖，请先执行 `pip install openai`.") from exc

        api_key = self.settings.openai_api_key
        if not api_key:
            raise RuntimeError("请在环境变量 OPENAI_API_KEY 中配置 OpenAI Key。")


        # 支持自定义 base_url（用于 Qwen 等兼容 OpenAI 的 API）
        client_kwargs = {"api_key": api_key}
        if self.settings.openai_base_url:
            client_kwargs["base_url"] = self.settings.openai_base_url

        client = OpenAI(**client_kwargs)
        tools_payload = build_tools_payload()

        response_kwargs: Dict[str, Any] = {
            "model": self.settings.openai_model,
            "input": messages,
            "temperature": self.settings.temperature,
        }
        if tools_payload:
            response_kwargs["tools"] = tools_payload

        try:
            response = client.responses.create(**response_kwargs)
        except Exception as exc:
            if not self._is_not_found_error(exc):
                raise

            # 回退到 Chat Completions 兼容接口（部分代理或旧版服务仅支持该端点）
            chat_kwargs: Dict[str, Any] = {
                "model": self.settings.openai_model,
                "messages": messages,
                "temperature": self.settings.temperature,
            }
            if tools_payload:
                chat_kwargs["tools"] = tools_payload

            response = client.chat.completions.create(**chat_kwargs)

        return LLMResponse(provider="openai", payload=response)

    def extract_tool_calls(self, response: LLMResponse) -> List[ToolCall]:
        tool_calls: List[ToolCall] = []
        raw = response.payload
        for block in getattr(raw, "output", []):
            if getattr(block, "type", None) != "message":
                continue
            for item in block.content:
                if item.get("type") != "tool_call":
                    continue
                tool_call = item["tool_call"]
                function = tool_call.get("function") or {}
                name = function.get("name")
                if not name:
                    continue
                raw_arguments = function.get("arguments", {})
                arguments, error = _parse_json_arguments(raw_arguments)
                tool_calls.append(
                    ToolCall(
                        name=name,
                        arguments=arguments,
                        raw_arguments=raw_arguments,
                        parse_error=error,
                    )
                )
        if tool_calls:
            return tool_calls

        # Chat Completions 响应
        choices = getattr(raw, "choices", None) or []
        for choice in choices:
            message = None
            if isinstance(choice, dict):
                message = choice.get("message")
            else:
                message = getattr(choice, "message", None)
            if not message:
                continue

            raw_tool_calls = None
            if isinstance(message, dict):
                raw_tool_calls = message.get("tool_calls") or []
            else:
                raw_tool_calls = getattr(message, "tool_calls", None) or []

            for call in raw_tool_calls:
                function = None
                if isinstance(call, dict):
                    function = call.get("function") or {}
                else:
                    function = getattr(call, "function", None) or {}

                name = None
                if isinstance(function, dict):
                    name = function.get("name")
                else:
                    name = getattr(function, "name", None)
                if not name:
                    continue

                raw_arguments: Any
                if isinstance(function, dict):
                    raw_arguments = function.get("arguments", {})
                else:
                    raw_arguments = getattr(function, "arguments", {})

                arguments, error = _parse_json_arguments(raw_arguments)
                tool_calls.append(
                    ToolCall(
                        name=name,
                        arguments=arguments,
                        raw_arguments=raw_arguments,
                        parse_error=error,
                    )
                )
        return tool_calls

    def render_text(self, response: LLMResponse) -> str:
        text = getattr(response.payload, "output_text", None)
        if text:
            return str(text).strip()

        # Chat Completions 响应
        choices = getattr(response.payload, "choices", None)
        if choices:
            for choice in choices:
                message = getattr(choice, "message", None)
                if not message:
                    continue
                content = getattr(message, "content", None)
                extracted = self._extract_message_text(content)
                if extracted:
                    return extracted
                
                # 检查是否有工具调用
                tool_calls = getattr(message, "tool_calls", None)
                if tool_calls:
                    # 如果有工具调用但内容为空，说明模型只进行了工具调用
                    return ""

        # 如果没有找到任何文本内容，返回空字符串而不是整个对象
        # main.py 中会处理空字符串并显示 "[无文本回复]"
        return ""

    @staticmethod
    def _is_not_found_error(exc: Exception) -> bool:
        status_code = getattr(exc, "status_code", None)
        if status_code == 404:
            return True

        response = getattr(exc, "response", None)
        if response is not None and getattr(response, "status_code", None) == 404:
            return True

        message = str(exc).lower()
        return "404" in message and ("not found" in message or "page not found" in message)

    @staticmethod
    def _extract_message_text(content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return content.strip()

        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                text = ""
                if isinstance(item, dict):
                    text = str(item.get("text", "") or "")
                else:
                    text = str(getattr(item, "text", "") or "")
                if text:
                    parts.append(text)
            return "".join(parts).strip()

        return str(content).strip()


class OllamaProvider(BaseLLMProvider):
    """Ollama Chat API 的封装。"""

    def call(
        self,
        messages: List[Dict[str, Any]],
        functions: List[Dict[str, Any]],
    ) -> LLMResponse:
        tools_payload = [
            {
                "type": "function",
                "function": {
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "parameters": make_json_safe(fn.get("parameters", {})),
                },
            }
            for fn in functions
        ]

        payload = {
            "model": self.settings.ollama_model,
            "messages": messages,
            "tools": tools_payload,
            "stream": False,
        }

        base_url = self.settings.ollama_base_url.rstrip("/")
        try:
            response = httpx.post(
                f"{base_url}/api/chat",
                json=payload,
                timeout=120.0,
            )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"无法连接到 Ollama 服务 {base_url}: {exc}") from exc

        if response.status_code != 200:
            raise RuntimeError(
                f"Ollama 返回错误状态码 {response.status_code}: {response.text}"
            )

        return LLMResponse(provider="ollama", payload=response.json())

    def extract_tool_calls(self, response: LLMResponse) -> List[ToolCall]:
        message = response.payload.get("message") or {}
        calls = message.get("tool_calls") or []
        result: List[ToolCall] = []
        for call in calls:
            function = call.get("function") or {}
            name = function.get("name")
            if not name:
                continue
            raw_arguments = function.get("arguments", {})
            
            # Ollama 返回的 arguments 可能是对象格式，需要保持原样
            # 如果已经是字典，直接使用；如果是字符串，尝试解析
            if isinstance(raw_arguments, dict):
                # 已经是对象格式，直接使用
                arguments = raw_arguments
                error = None
            else:
                # 尝试解析字符串格式
                arguments, error = _parse_json_arguments(raw_arguments)
            
            result.append(
                ToolCall(
                    name=name,
                    arguments=arguments,
                    raw_arguments=raw_arguments,
                    parse_error=error,
                )
            )
        return result

    def render_text(self, response: LLMResponse) -> str:
        message = response.payload.get("message") or {}
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        return stringify(message)


def create_provider(settings: ClientSettings) -> BaseLLMProvider:
    """根据配置创建对应的大模型适配器。"""
    provider = settings.provider
    if provider == "openai":
        return OpenAIProvider(settings)
    if provider == "ollama":
        return OllamaProvider(settings)
    raise NotImplementedError(f"暂未实现对 LLM_PROVIDER={provider!r} 的适配，请自行扩展。")


