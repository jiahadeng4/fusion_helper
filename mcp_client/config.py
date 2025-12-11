from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class ClientSettings:
    """集中管理 MCP 客户端的运行配置。"""

    provider: str
    mcp_server_url: str
    system_prompt: str
    max_tool_iterations: int
    openai_api_key: Optional[str]
    openai_model: str
    openai_base_url: Optional[str]
    ollama_base_url: str
    ollama_model: str
    temperature: float
    # RAG 配置
    enable_rag: bool
    rag_persist_directory: str
    rag_collection_name: str
    rag_embedding_model: str
    rag_top_k: int
    rag_chunk_size: int
    rag_chunk_overlap: int

    @classmethod
    def from_env(cls) -> "ClientSettings":
        """从环境变量构建配置对象，便于后续注入与扩展。"""
        provider = os.getenv("LLM_PROVIDER", "openai").lower()
        return cls(
            provider=provider,
            mcp_server_url=os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8765/mcp"),
            system_prompt=os.getenv(
                "LLM_SYSTEM_PROMPT",
                "You are a CAD assistant for Fusion 360.\n\n"
                "Core Rules:\n"
                "1. Read tool descriptions carefully, follow parameter requirements strictly\n"
                "2. Parameter mapping (Chinese input → English params):\n"
                "   - '高度/高/厚度' → depth (Z-axis)\n"
                "   - '长度/长' → width (X-axis)\n"
                "   - '宽度/宽' → height (Y-axis)\n"
                "3. Use create_box for new entities, modify_body_dimensions for existing ones\n"
                "4. Use create_entity_relative for relative positioning (when user mentions '在实体X上方/下方/旁边')\n"
                "5. Check if required info (e.g., entity names) is available before calling tools\n"
                "6. Call get_document_content only once per task, reuse the results\n\n"
                "Output: Call tools only, no extra explanations. Use mm as unit.",
            ),
            max_tool_iterations=int(os.getenv("MAX_TOOL_CALL_ITERATIONS", "5")),
            openai_api_key=os.getenv("OPENAI_API_KEY"),  # OpenAI 或 Qwen API Key
            openai_model=os.getenv("OPENAI_MODEL", "qwen"),
            openai_base_url=os.getenv("OPENAI_BASE_URL"),  # 可选，用于 Qwen 等兼容 OpenAI 的 API
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:latest"),
            temperature=float(os.getenv("LLM_TEMPERATURE", "0.2")),
            # RAG 配置
            enable_rag=os.getenv("ENABLE_RAG", "false").lower() == "true",
            rag_persist_directory=os.getenv("RAG_PERSIST_DIRECTORY", "./.chroma_db"),
            rag_collection_name=os.getenv("RAG_COLLECTION_NAME", "documents"),
            rag_embedding_model=os.getenv("RAG_EMBEDDING_MODEL", "all-MiniLM-L6-v2"),
            rag_top_k=int(os.getenv("RAG_TOP_K", "5")),
            rag_chunk_size=int(os.getenv("RAG_CHUNK_SIZE", "1000")),
            rag_chunk_overlap=int(os.getenv("RAG_CHUNK_OVERLAP", "200")),
        )
    
    def with_provider(self, provider: str, **overrides) -> "ClientSettings":
        """创建新的配置对象，修改提供商和指定字段。
        
        Args:
            provider: 新的提供商名称 ("openai" 或 "ollama")
            **overrides: 要覆盖的字段值
        
        Returns:
            新的 ClientSettings 实例
        """
        # 获取当前所有字段的值
        current_values = {
            "provider": provider,
            "mcp_server_url": self.mcp_server_url,
            "system_prompt": self.system_prompt,
            "max_tool_iterations": self.max_tool_iterations,
            "openai_api_key": self.openai_api_key,
            "openai_model": self.openai_model,
            "openai_base_url": self.openai_base_url,
            "ollama_base_url": self.ollama_base_url,
            "ollama_model": self.ollama_model,
            "temperature": self.temperature,
            "enable_rag": self.enable_rag,
            "rag_persist_directory": self.rag_persist_directory,
            "rag_collection_name": self.rag_collection_name,
            "rag_embedding_model": self.rag_embedding_model,
            "rag_top_k": self.rag_top_k,
            "rag_chunk_size": self.rag_chunk_size,
            "rag_chunk_overlap": self.rag_chunk_overlap,
        }
        # 应用覆盖值
        current_values.update(overrides)
        return ClientSettings(**current_values)


