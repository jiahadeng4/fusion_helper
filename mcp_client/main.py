"""
LLM 控制 Fusion 360 的 MCP 客户端示例。

运行前请确认：
- MCP 服务器已通过 HTTP/StreamableHTTP 方式启动（示例端口 8765）；
- 环境变量中设置了 `MCP_SERVER_URL`（可选）与对应 LLM 所需的密钥。
"""

from __future__ import annotations

import asyncio
from typing import Optional

from fastmcp import Client as MCPClient

from mcp_client.config import ClientSettings
from mcp_client.conversation import ConversationEngine, ConversationState
from mcp_client.providers import create_provider
from mcp_client.rag import DocumentLoader, RAGRetriever, VectorStore
from mcp_client.tooling import build_function_schemas
from mcp_client.logger import get_default_logger

logger = get_default_logger()


async def _get_user_input(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


def _select_provider() -> Optional[str]:
    """交互式选择 LLM 提供商。"""
    print("\n=== 选择 LLM 提供商 ===")
    print("1. 本地 LLM (Ollama) - 无需 API key，使用本地模型")
    print("2. 云端 API (OpenAI/Qwen) - 需要 API key，使用云端模型")
    print("3. 使用环境变量配置 (默认)")
    print()
    
    while True:
        try:
            choice = input("请选择 (1/2/3，直接回车使用环境变量): ").strip()
            if not choice:
                return None  # 使用环境变量
            if choice == "1":
                return "ollama"
            elif choice == "2":
                return "openai"
            elif choice == "3":
                return None  # 使用环境变量
            else:
                print("无效选择，请输入 1、2 或 3（或直接回车）")
        except (EOFError, KeyboardInterrupt):
            logger.info("使用环境变量配置")
            return None


def _configure_provider(provider: str, settings: ClientSettings) -> ClientSettings:
    """根据选择的提供商配置设置。如果环境变量中已有配置，直接使用，无需输入。"""
    if provider == "ollama":
        # 使用本地 Ollama
        print("\n=== 配置本地 LLM (Ollama) ===")
        print(f"Ollama 服务地址: {settings.ollama_base_url}")
        print(f"Ollama 模型名称: {settings.ollama_model}")
        
        # 直接使用环境变量中的配置，无需询问
        print("✓ 使用环境变量中的配置")
        logger.info(f"使用 Ollama 配置: {settings.ollama_base_url}, 模型: {settings.ollama_model}")
        return settings.with_provider("ollama")
    
    elif provider == "openai":
        # 使用云端 API
        print("\n=== 配置云端 API (OpenAI/Qwen) ===")
        print(f"模型名称: {settings.openai_model}")
        if settings.openai_base_url:
            print(f"API 地址: {settings.openai_base_url}")
        else:
            print("API 地址: 使用默认地址")
        
        if settings.openai_api_key:
            # 显示部分 API Key（保护隐私）
            masked_key = settings.openai_api_key[:8] + "..." + settings.openai_api_key[-4:] if len(settings.openai_api_key) > 12 else "***"
            print(f"API Key: {masked_key} (已配置)")
            # 如果 API Key 已配置，直接使用
            print("✓ 使用环境变量中的配置")
            logger.info(f"使用 OpenAI 配置: 模型={settings.openai_model}, base_url={settings.openai_base_url}")
            return settings.with_provider("openai")
        else:
            # API Key 未配置，需要用户输入
            print("API Key: 未配置（需要设置）")
            api_key = input("请输入 API Key: ").strip()
            if not api_key:
                logger.warning("未设置 API Key，请确保环境变量 OPENAI_API_KEY 已配置")
                api_key = None
            
            model = input(f"模型名称 (默认: {settings.openai_model}): ").strip()
            if not model:
                model = settings.openai_model
            
            base_url = input(f"API 地址 (留空使用默认，或输入自定义地址如 https://api.openai.com/v1): ").strip()
            if not base_url:
                base_url = settings.openai_base_url
            
            return settings.with_provider(
                "openai",
                openai_api_key=api_key,
                openai_model=model,
                openai_base_url=base_url,
            )
    
    return settings


async def run_agent(settings: Optional[ClientSettings] = None, interactive_config: bool = True) -> None:
    """以交互式对话的方式让 LLM 控制 Fusion 360。
    
    Args:
        settings: 可选的客户端设置，如果为 None 则从环境变量加载
        interactive_config: 是否启用交互式配置选择（默认 True）
    """
    base_settings = settings or ClientSettings.from_env()
    
    # 如果启用交互式配置，让用户选择提供商
    if interactive_config:
        selected_provider = _select_provider()
        if selected_provider:
            settings = _configure_provider(selected_provider, base_settings)
        else:
            settings = base_settings
    else:
        settings = base_settings

    print("=== Fusion 360 LLM 客户端 ===")
    print(f"MCP 服务器: {settings.mcp_server_url}")
    print(f"LLM 提供商: {settings.provider}")
    if settings.provider == "openai":
        print(f"OpenAI 模型: {settings.openai_model}")
        if settings.openai_base_url:
            print(f"API 地址: {settings.openai_base_url}")
    elif settings.provider == "ollama":
        print(f"Ollama 模型: {settings.ollama_model}")
        print(f"Ollama 地址: {settings.ollama_base_url}")
    print(f"温度参数: {settings.temperature}")
    if settings.enable_rag:
        print(f"RAG 嵌入模型: {settings.rag_embedding_model}")
    print("命令：/tools 查看工具，/reload 刷新工具，/reset 重置对话，/exit 退出。")
    
    logger.info(f"客户端启动 - MCP服务器: {settings.mcp_server_url}, 提供商: {settings.provider}")

    provider = create_provider(settings)
    mcp_client = MCPClient(settings.mcp_server_url, name="FusionLLMAgent")
    conversation = ConversationState(
        [{"role": "system", "content": settings.system_prompt}]
    )

    # 初始化 RAG（如果启用）
    rag_retriever = None
    if settings.enable_rag:
        try:
            logger.info("[RAG] 初始化 RAG 系统...")
            vector_store = VectorStore(
                persist_directory=settings.rag_persist_directory,
                collection_name=settings.rag_collection_name,
                embedding_model=settings.rag_embedding_model,
            )
            document_loader = DocumentLoader(
                chunk_size=settings.rag_chunk_size,
                chunk_overlap=settings.rag_chunk_overlap,
            )
            rag_retriever = RAGRetriever(vector_store, document_loader)
            info = vector_store.get_collection_info()
            logger.info(f"[RAG] RAG 系统已初始化，向量库中有 {info['count']} 个文档块")
            print("命令：/rag-load <文件路径> 加载文档，/rag-load-dir <目录路径> 加载目录，/rag-info 查看RAG信息")
        except Exception as e:
            logger.error(f"[RAG] 初始化失败: {e}，将禁用 RAG 功能", exc_info=True)

    engine = ConversationEngine(provider, mcp_client, settings.max_tool_iterations, rag_retriever)

    async with mcp_client:
        tools = await mcp_client.list_tools()
        function_defs = build_function_schemas(tools)
        if tools:
            tool_names = ", ".join(tool.name for tool in tools)
            print(f"已加载 {len(tools)} 个工具：{tool_names}")
            logger.info(f"已加载 {len(tools)} 个工具：{tool_names}")
        else:
            logger.warning("当前 MCP 服务器未暴露任何工具。")
            print("警告：当前 MCP 服务器未暴露任何工具。")

        while True:
            try:
                user_input = (await _get_user_input("用户> ")).strip()
            except (EOFError, KeyboardInterrupt):
                print("\n助手> 会话结束，再见！")
                break

            if not user_input:
                continue

            normalized = user_input.lower()
            if normalized in {"exit", "quit", "/exit", "/quit"}:
                print("助手> 会话结束，再见！")
                break

            if normalized == "/reset":
                conversation = ConversationState(
                    [{"role": "system", "content": settings.system_prompt}]
                )
                print("助手> 对话已重置。")
                continue

            if normalized in {"/tools", "/tool"}:
                if tools:
                    print("工具列表：", ", ".join(sorted(tool.name for tool in tools)))
                else:
                    print("助手> 暂无可用工具。")
                continue

            if normalized in {"/reload", "/reload-tools"}:
                tools = await mcp_client.list_tools()
                function_defs = build_function_schemas(tools)
                if tools:
                    print(
                        f"助手> 工具列表已刷新，共 {len(tools)} 个："
                        f"{', '.join(tool.name for tool in tools)}"
                    )
                else:
                    print("助手> 工具列表为空，请检查服务器。")
                continue

            # RAG 相关命令
            if rag_retriever:
                if user_input.startswith("/rag-load "):
                    file_path = user_input[len("/rag-load "):].strip()
                    try:
                        count = rag_retriever.add_documents_from_file(file_path)
                        print(f"助手> 已加载 {count} 个文档块到向量库")
                        logger.info(f"已加载 {count} 个文档块到向量库: {file_path}")
                    except Exception as e:
                        logger.error(f"加载文档失败: {e}", exc_info=True)
                        print(f"助手> 加载文档失败: {e}")
                    continue

                if user_input.startswith("/rag-load-dir "):
                    dir_path = user_input[len("/rag-load-dir "):].strip()
                    try:
                        count = rag_retriever.add_documents_from_directory(dir_path)
                        print(f"助手> 已加载 {count} 个文档块到向量库")
                        logger.info(f"已加载 {count} 个文档块到向量库: {dir_path}")
                    except Exception as e:
                        logger.error(f"加载目录失败: {e}", exc_info=True)
                        print(f"助手> 加载目录失败: {e}")
                    continue

                if normalized == "/rag-info":
                    info = rag_retriever.vector_store.get_collection_info()
                    print(f"助手> RAG 信息：")
                    print(f"  - 集合名称: {info['name']}")
                    print(f"  - 文档块数量: {info['count']}")
                    print(f"  - 嵌入模型: {info.get('embedding_model', 'unknown')}")
                    print(f"  - 存储目录: {info['persist_directory']}")
                    continue

            conversation.append({"role": "user", "content": user_input})

            try:
                response = await engine.process_turn(conversation, function_defs)
            except Exception as exc:
                error_text = f"处理失败：{exc}"
                logger.error(f"[LLMError] {error_text}", exc_info=True)
                conversation.append({"role": "assistant", "content": error_text})
                continue

            reply_text = provider.render_text(response) or "[无文本回复]"
            print(f"助手> {reply_text}")
            conversation.append({"role": "assistant", "content": reply_text})


def main() -> None:
    """主入口函数，支持命令行参数。"""
    import sys
    
    # 检查是否有命令行参数来跳过交互式配置
    skip_interactive = "--no-interactive" in sys.argv or "-n" in sys.argv
    
    asyncio.run(run_agent(interactive_config=not skip_interactive))


if __name__ == "__main__":
    main()

