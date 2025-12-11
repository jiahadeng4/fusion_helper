"""向量数据库管理模块。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

try:
    import chromadb
    from chromadb.config import Settings
    from chromadb.utils import embedding_functions
except ImportError:
    chromadb = None
    Settings = None
    embedding_functions = None

from .document_loader import DocumentChunk


class VectorStore:
    """向量数据库管理器，使用 ChromaDB 作为后端。"""

    def __init__(
        self,
        persist_directory: str = "./.chroma_db",
        collection_name: str = "documents",
        embedding_model: str = "all-MiniLM-L6-v2",
    ):
        """
        初始化向量数据库。

        Args:
            persist_directory: 持久化目录
            collection_name: 集合名称
            embedding_model: 嵌入模型名称（使用 sentence-transformers）
        """
        if chromadb is None:
            raise ImportError(
                "缺少 chromadb 依赖，请执行: pip install chromadb sentence-transformers"
            )

        self.persist_directory = Path(persist_directory)
        self.persist_directory.mkdir(parents=True, exist_ok=True)

        # 初始化 ChromaDB 客户端
        self.client = chromadb.PersistentClient(
            path=str(self.persist_directory),
            settings=Settings(
                anonymized_telemetry=False,
                allow_reset=True,
            ),
        )

        # 创建或获取集合
        embedding_function = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=embedding_model
        )

        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            embedding_function=embedding_function,
            metadata={"hnsw:space": "cosine"},
        )

    def add_documents(self, chunks: List[DocumentChunk]) -> None:
        """
        添加文档块到向量数据库。

        Args:
            chunks: 文档块列表
        """
        if not chunks:
            return

        ids = []
        documents = []
        metadatas = []

        for chunk in chunks:
            chunk_id = chunk.chunk_id or f"chunk_{len(ids)}"
            ids.append(chunk_id)
            documents.append(chunk.content)
            metadatas.append(chunk.metadata)

        self.collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
        )

    def search(
        self,
        query: str,
        n_results: int = 5,
        filter_metadata: Optional[dict] = None,
    ) -> List[dict]:
        """
        搜索相似文档。

        Args:
            query: 查询文本
            n_results: 返回结果数量
            filter_metadata: 元数据过滤条件

        Returns:
            搜索结果列表，每个结果包含 content, metadata, distance
        """
        where = filter_metadata if filter_metadata else None

        results = self.collection.query(
            query_texts=[query],
            n_results=n_results,
            where=where,
        )

        # 格式化结果
        formatted_results = []
        if results["ids"] and len(results["ids"][0]) > 0:
            for i in range(len(results["ids"][0])):
                formatted_results.append(
                    {
                        "content": results["documents"][0][i],
                        "metadata": results["metadatas"][0][i],
                        "distance": results["distances"][0][i] if "distances" in results else None,
                        "id": results["ids"][0][i],
                    }
                )

        return formatted_results

    def delete_collection(self) -> None:
        """删除当前集合。"""
        self.client.delete_collection(name=self.collection.name)
        self.collection = self.client.get_or_create_collection(
            name=self.collection.name,
            embedding_function=self.collection._embedding_function,
        )

    def get_collection_info(self) -> dict:
        """获取集合信息。"""
        count = self.collection.count()
        # 获取嵌入模型名称
        embedding_model = "unknown"
        if hasattr(self.collection, "_embedding_function"):
            ef = self.collection._embedding_function
            if hasattr(ef, "model_name"):
                embedding_model = ef.model_name
            elif hasattr(ef, "__class__"):
                embedding_model = ef.__class__.__name__
        return {
            "name": self.collection.name,
            "count": count,
            "persist_directory": str(self.persist_directory),
            "embedding_model": embedding_model,
        }

