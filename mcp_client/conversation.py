from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from fastmcp import Client as MCPClient

from .providers import BaseLLMProvider, LLMResponse, ToolCall
from .rag import RAGRetriever
from .tooling import stringify
from .logger import get_default_logger

logger = get_default_logger()


@dataclass
class ConversationState:
    """封装当前对话上下文，便于在不同层之间传递。"""

    messages: List[Dict[str, Any]]

    def append(self, message: Dict[str, Any]) -> None:
        self.messages.append(message)


class ConversationEngine:
    """负责管理与大模型交互以及工具调用流程。"""

    def __init__(
        self,
        provider: BaseLLMProvider,
        mcp_client: MCPClient,
        max_tool_iterations: int,
        rag_retriever: Optional[RAGRetriever] = None,
    ) -> None:
        self.provider = provider
        self.mcp_client = mcp_client
        self.max_tool_iterations = max_tool_iterations
        self.rag_retriever = rag_retriever

    async def process_turn(
        self,
        conversation: ConversationState,
        function_defs: Sequence[Dict[str, Any]],
    ) -> LLMResponse:
        """执行一次 LLM 回合，必要时循环处理工具调用并返回最终响应。"""
        seen_signatures: set[str] = set()  # 完全相同的调用（工具名+参数）
        seen_tool_names: set[str] = set()  # 已调用的工具名称（用于防止同一工具重复调用）

        # 如果启用了 RAG，在第一次调用前检索相关文档
        # 检查是否已经添加了RAG上下文（避免重复添加）
        has_rag_context = any(
            msg.get("role") == "system" and "相关文档上下文" in str(msg.get("content", ""))
            for msg in conversation.messages
        )

        if self.rag_retriever and conversation.messages and not has_rag_context:
            last_user_message = None
            for msg in reversed(conversation.messages):
                if msg.get("role") == "user":
                    last_user_message = msg.get("content", "")
                    break

            if last_user_message:
                try:
                    # 检索相关文档
                    results = self.rag_retriever.retrieve(
                        query=last_user_message,
                        top_k=5,  # 默认返回5个最相关的文档
                    )
                    if results:
                        context = self.rag_retriever.format_context(results)
                        if context:
                            # 在系统提示后添加检索到的上下文
                            rag_context_msg = {
                                "role": "system",
                                "content": f"相关文档上下文：\n{context}\n\n请基于以上上下文信息回答用户问题。",
                            }
                            # 找到系统消息的位置并插入RAG上下文
                            messages_with_context = []
                            system_added = False
                            for msg in conversation.messages:
                                if msg.get("role") == "system" and not system_added:
                                    messages_with_context.append(msg)
                                    messages_with_context.append(rag_context_msg)
                                    system_added = True
                                else:
                                    messages_with_context.append(msg)
                            if not system_added:
                                # 如果没有系统消息，在开头添加
                                messages_with_context.insert(0, rag_context_msg)
                            conversation.messages = messages_with_context
                            logger.info(f"[RAG] 检索到 {len(results)} 个相关文档片段")
                except Exception as e:
                    logger.error(f"[RAG] 检索文档时出错: {e}", exc_info=True)

        for _ in range(self.max_tool_iterations):
            response = self.provider.call(conversation.messages, list(function_defs))
            tool_calls = self.provider.extract_tool_calls(response)

            if not tool_calls:
                return response

            # 先将包含 tool_calls 的 assistant 消息添加到对话历史
            assistant_message, tool_call_id_map = self._build_assistant_message_with_tool_calls(response, tool_calls)
            conversation.append(assistant_message)

            for call in tool_calls:
                # 获取对应的 tool_call_id
                tool_call_id = tool_call_id_map.get(id(call), None)
                await self._handle_tool_call(conversation, call, seen_signatures, seen_tool_names, tool_call_id)

        raise RuntimeError(
            f"工具调用次数超过限制（{self.max_tool_iterations} 次），可能存在循环调用。"
        )

    def _convert_tool_call_to_dict(self, tool_call: Any) -> Dict[str, Any]:
        """将 tool_call 对象转换为字典格式（支持序列化）。
        
        注意：对于 Ollama，arguments 应该是对象格式；对于 OpenAI，arguments 可以是字符串格式。
        """
        if isinstance(tool_call, dict):
            # 如果是字典，检查是否需要转换 arguments 格式
            tool_call = tool_call.copy()
            if "function" in tool_call and isinstance(tool_call["function"], dict):
                function = tool_call["function"].copy()
                arguments = function.get("arguments")
                
                # 如果 arguments 是字符串，尝试解析为对象（用于 Ollama）
                if isinstance(arguments, str) and self.provider.settings.provider == "ollama":
                    try:
                        arguments = json.loads(arguments)
                        function["arguments"] = arguments
                        tool_call["function"] = function
                    except (json.JSONDecodeError, TypeError):
                        # 解析失败，保持原样
                        pass
                
            return tool_call
        
        # 如果是对象，提取属性
        result = {
            "id": getattr(tool_call, "id", None),
            "type": getattr(tool_call, "type", "function"),
        }
        
        # 提取 function 信息
        function = getattr(tool_call, "function", None)
        if function:
            if isinstance(function, dict):
                result["function"] = function.copy()
                # 对于 Ollama，确保 arguments 是对象格式
                if self.provider.settings.provider == "ollama":
                    arguments = result["function"].get("arguments")
                    if isinstance(arguments, str):
                        try:
                            result["function"]["arguments"] = json.loads(arguments)
                        except (json.JSONDecodeError, TypeError):
                            # 解析失败，设为空字典
                            result["function"]["arguments"] = {}
            else:
                arguments = getattr(function, "arguments", "")
                # 对于 Ollama，如果 arguments 是字符串，尝试解析
                if self.provider.settings.provider == "ollama" and isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except (json.JSONDecodeError, TypeError):
                        arguments = {}
                
                result["function"] = {
                    "name": getattr(function, "name", ""),
                    "arguments": arguments,
                }
        else:
            result["function"] = {}
        
        return result

    def _build_assistant_message_with_tool_calls(
        self, response: LLMResponse, tool_calls: List[ToolCall]
    ) -> tuple[Dict[str, Any], Dict[int, str]]:
        """构建包含 tool_calls 的 assistant 消息。
        
        Returns:
            (assistant_message, tool_call_id_map): assistant 消息和 ToolCall 对象 ID 到 tool_call_id 的映射
        """
        # 尝试从响应中提取原始的 tool_calls 格式（包含 ID）
        raw = response.payload
        tool_calls_payload = []
        tool_call_id_map: Dict[int, str] = {}  # 映射 ToolCall 对象 ID 到 tool_call_id
        
        # 对于 Ollama，响应格式是 {"message": {"tool_calls": [...]}}
        is_ollama = self.provider.settings.provider == "ollama"
        if is_ollama and isinstance(raw, dict):
            message = raw.get("message", {})
            raw_tool_calls = message.get("tool_calls", [])
            if raw_tool_calls:
                for raw_call in raw_tool_calls:
                    tool_call_dict = self._convert_tool_call_to_dict(raw_call)
                    tool_calls_payload.append(tool_call_dict)
                    
                    # 建立映射
                    call_id = tool_call_dict.get("id")
                    if call_id:
                        function_name = tool_call_dict.get("function", {}).get("name") if isinstance(tool_call_dict.get("function"), dict) else None
                        if function_name:
                            for call in tool_calls:
                                if call.name == function_name and id(call) not in tool_call_id_map:
                                    tool_call_id_map[id(call)] = call_id
                                    break
        
        # 尝试从 Responses API 格式中提取
        if not tool_calls_payload:
            for block in getattr(raw, "output", []):
                if getattr(block, "type", None) != "message":
                    continue
                for item in block.content:
                    if item.get("type") != "tool_call":
                        continue
                    tool_call = item.get("tool_call", {})
                    if tool_call:
                        # 转换为字典格式
                        tool_call_dict = self._convert_tool_call_to_dict(tool_call)
                        tool_calls_payload.append(tool_call_dict)
                        # 尝试匹配到对应的 ToolCall 对象
                        tool_call_id = tool_call_dict.get("id")
                        if tool_call_id:
                            # 通过函数名匹配（简单匹配，可能不够精确，但通常足够）
                            function_name = tool_call_dict.get("function", {}).get("name") if isinstance(tool_call_dict.get("function"), dict) else None
                            if not function_name and tool_call_dict.get("function"):
                                func = tool_call_dict.get("function")
                                function_name = getattr(func, "name", None) if hasattr(func, "name") else None
                            
                            if function_name:
                                for call in tool_calls:
                                    if call.name == function_name:
                                        tool_call_id_map[id(call)] = tool_call_id
                                        break
                        break
                if tool_calls_payload:
                    break
        
        # 如果从 Responses API 中提取失败，尝试从 Chat Completions 格式中提取
        if not tool_calls_payload:
            choices = getattr(raw, "choices", None) or []
            for choice in choices:
                message = None
                if isinstance(choice, dict):
                    message = choice.get("message")
                else:
                    message = getattr(choice, "message", None)
                if message:
                    raw_tool_calls = None
                    if isinstance(message, dict):
                        raw_tool_calls = message.get("tool_calls") or []
                    else:
                        raw_tool_calls = getattr(message, "tool_calls", None) or []
                    if raw_tool_calls:
                        # 转换为字典格式
                        for raw_call in raw_tool_calls:
                            tool_call_dict = self._convert_tool_call_to_dict(raw_call)
                            tool_calls_payload.append(tool_call_dict)
                            
                            # 建立映射
                            call_id = tool_call_dict.get("id")
                            if call_id:
                                # 通过函数名匹配
                                function_name = tool_call_dict.get("function", {}).get("name") if isinstance(tool_call_dict.get("function"), dict) else None
                                if not function_name and tool_call_dict.get("function"):
                                    func = tool_call_dict.get("function")
                                    function_name = getattr(func, "name", None) if hasattr(func, "name") else None
                                
                                if function_name:
                                    for call in tool_calls:
                                        if call.name == function_name and id(call) not in tool_call_id_map:
                                            tool_call_id_map[id(call)] = call_id
                                            break
                        break
        
        # 如果仍然没有找到，手动构建（使用提取的 tool_calls）
        if not tool_calls_payload:
            # 检查 provider 类型，决定 arguments 格式
            # Ollama 需要对象格式，OpenAI 需要字符串格式
            is_ollama = self.provider.settings.provider == "ollama"
            
            for idx, call in enumerate(tool_calls):
                call_id = f"call_{call.name}_{idx}_{id(call)}"
                
                # 根据 provider 决定 arguments 格式
                if is_ollama:
                    # Ollama 需要对象格式
                    arguments = call.arguments if isinstance(call.arguments, dict) else {}
                else:
                    # OpenAI 需要字符串格式
                    arguments = json.dumps(call.arguments, ensure_ascii=False) if isinstance(call.arguments, dict) else str(call.arguments)
                
                tool_calls_payload.append({
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": arguments
                    }
                })
                tool_call_id_map[id(call)] = call_id
        
        message = {
            "role": "assistant",
            "tool_calls": tool_calls_payload
        }
        
        # 如果有文本内容，也包含进去
        text_content = self.provider.render_text(response)
        if text_content and text_content != "[无文本回复]":
            message["content"] = text_content
        else:
            message["content"] = None
        
        return message, tool_call_id_map

    async def _handle_tool_call(
        self,
        conversation: ConversationState,
        call: ToolCall,
        seen_signatures: set[str],
        seen_tool_names: set[str],
        tool_call_id: Optional[str] = None,
    ) -> None:
        signature = call.signature
        
            # 检查是否是完全相同的调用（工具名+参数完全相同）
        if signature in seen_signatures:
            if call.name == "get_document_content":
                warning_msg = (
                    f"工具 {call.name} 已经调用过，文档内容未变化。"
                    f"请使用之前获取的实体信息，不要重复调用此工具。"
                    f"如果之前获取到了实体列表，请直接使用其中的实体名称调用 create_entity_relative 等工具。"
                )
            else:
                warning_msg = f"工具 {call.name} 已经以相同参数调用过，跳过重复执行。请使用之前的调用结果。"
            logger.warning(f"[ToolSkip] {warning_msg}")
            tool_msg = {
                "role": "tool",
                "name": call.name,
                "content": json.dumps({"warning": warning_msg}, ensure_ascii=False),
            }
            if tool_call_id:
                tool_msg["tool_call_id"] = tool_call_id
            conversation.append(tool_msg)
            return
        
        # 检查是否 create_box/create_cylinder/create_sphere 已经成功调用
        # 如果已经成功调用，阻止调用 create_sketch、extrude、create_entity_relative 等工具
        has_created_entity = "create_box" in seen_tool_names or "create_cylinder" in seen_tool_names or "create_sphere" in seen_tool_names
        
        if has_created_entity:
            if call.name in ["create_sketch", "extrude", "revolve", "sweep", "loft"]:
                warning_msg = (
                    f"工具 create_box/create_cylinder/create_sphere 已经成功调用，任务已完成。"
                    f"这些工具直接创建实体，不需要草图或拉伸操作。"
                    f"请直接返回成功消息，告诉用户实体已创建。"
                    f"不要调用 {call.name} 工具。"
                )
                logger.warning(f"[ToolSkip] {warning_msg}")
                tool_msg = {
                    "role": "tool",
                    "name": call.name,
                    "content": json.dumps({"warning": warning_msg}, ensure_ascii=False),
                }
                if tool_call_id:
                    tool_msg["tool_call_id"] = tool_call_id
                conversation.append(tool_msg)
                return
            elif call.name == "create_entity_relative":
                warning_msg = (
                    f"工具 create_box/create_cylinder/create_sphere 已经成功调用，任务已完成。"
                    f"create_entity_relative 仅用于在现有实体上方/下方/旁边创建新实体。"
                    f"如果用户只是要求创建一个简单的长方体，使用 create_box 就足够了，无需再调用 create_entity_relative。"
                    f"请直接返回成功消息，告诉用户实体已创建。"
                )
                logger.warning(f"[ToolSkip] {warning_msg}")
                tool_msg = {
                    "role": "tool",
                    "name": call.name,
                    "content": json.dumps({"warning": warning_msg}, ensure_ascii=False),
                }
                if tool_call_id:
                    tool_msg["tool_call_id"] = tool_call_id
                conversation.append(tool_msg)
                return
        
        # 检查是否是同一工具的不同参数调用（防止同一工具在单次回合中多次成功调用）
        if call.name in seen_tool_names:
            if call.name == "get_document_content":
                warning_msg = (
                    f"工具 {call.name} 在本回合中已经成功调用过。"
                    f"请使用之前获取的实体信息，不要重复调用此工具。"
                    f"如果之前获取到了实体列表，请直接使用其中的实体名称（从'名称:'字段中提取）调用 create_entity_relative 等工具。"
                )
            elif call.name == "create_entity_relative":
                # 检查是否 create_box 已经成功调用
                has_create_box = "create_box" in seen_tool_names
                if has_create_box:
                    warning_msg = (
                        f"工具 create_box 已经成功调用，任务已完成。"
                        f"create_entity_relative 仅用于在现有实体上方/下方/旁边创建新实体。"
                        f"如果用户只是要求创建一个简单的长方体，使用 create_box 就足够了，无需再调用 create_entity_relative。"
                        f"请直接返回成功消息，告诉用户长方体已创建。"
                    )
                else:
                    warning_msg = (
                        f"工具 {call.name} 在本回合中已经成功调用过，跳过重复调用（参数不同：{stringify(call.arguments)}）。"
                        f"请使用之前的调用结果，或检查是否需要调用其他工具。"
                    )
            elif call.name == "create_box" or call.name == "create_cylinder" or call.name == "create_sphere":
                warning_msg = (
                    f"工具 {call.name} 在本回合中已经成功调用过，任务已完成。"
                    f"如果用户只是要求创建一个实体，一次调用就足够了，无需重复调用。"
                    f"请直接返回成功消息，告诉用户实体已创建。"
                )
            else:
                warning_msg = (
                    f"工具 {call.name} 在本回合中已经成功调用过，跳过重复调用（参数不同：{stringify(call.arguments)}）。"
                    f"请使用之前的调用结果，或检查是否需要调用其他工具。"
                )
            logger.warning(f"[ToolSkip] {warning_msg}")
            tool_msg = {
                "role": "tool",
                "name": call.name,
                "content": json.dumps({"warning": warning_msg}, ensure_ascii=False),
            }
            if tool_call_id:
                tool_msg["tool_call_id"] = tool_call_id
            conversation.append(tool_msg)
            return

        seen_signatures.add(signature)

        if call.parse_error:
            logger.warning(
                f"[ToolCall] {call.name} 参数解析存在问题：{call.parse_error}。使用空字典继续。"
            )

        logger.info(f"[ToolCall] {call.name} -> {stringify(call.arguments)}")

        try:
            tool_result = await self._invoke_tool(call.name, call.arguments)
        except Exception as exc:
            error_payload = {"error": str(exc)}
            logger.error(f"[ToolError] {call.name}: {exc}", exc_info=True)
            tool_msg = {
                "role": "tool",
                "name": call.name,
                "content": json.dumps(error_payload, ensure_ascii=False),
            }
            if tool_call_id:
                tool_msg["tool_call_id"] = tool_call_id
            conversation.append(tool_msg)
            # 调用失败时不标记为已调用，允许重试
        else:
            # 只有调用成功后才标记为已调用，防止同一工具重复成功调用
            seen_tool_names.add(call.name)
            logger.debug(f"[ToolResult] {call.name}: {stringify(tool_result)}")
            tool_msg = {
                "role": "tool",
                "name": call.name,
                "content": json.dumps(tool_result, ensure_ascii=False),
            }
            if tool_call_id:
                tool_msg["tool_call_id"] = tool_call_id
            conversation.append(tool_msg)

    async def _invoke_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
        async def _call() -> Any:
            result = await self.mcp_client.call_tool(name, arguments)
            return result.data or result.content

        if self.mcp_client.is_connected():
            return await _call()

        async with self.mcp_client:
            return await _call()


