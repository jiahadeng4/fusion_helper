"""RAG 检索器模块。"""

from __future__ import annotations

from typing import List, Optional

from .document_loader import DocumentLoader, DocumentChunk
from .vector_store import VectorStore


class RAGRetriever:
    """RAG 检索器，整合文档加载和向量检索功能。"""

    def __init__(
        self,
        vector_store: VectorStore,
        document_loader: Optional[DocumentLoader] = None,
    ):
        """
        初始化 RAG 检索器。

        Args:
            vector_store: 向量数据库实例
            document_loader: 文档加载器（可选）
        """
        self.vector_store = vector_store
        self.document_loader = document_loader or DocumentLoader()

    def add_documents_from_file(self, file_path: str) -> int:
        """
        从文件加载文档并添加到向量数据库。

        Args:
            file_path: 文件路径

        Returns:
            添加的文档块数量
        """
        chunks = self.document_loader.load_file(file_path)
        if chunks:
            self.vector_store.add_documents(chunks)
        return len(chunks)

    def add_documents_from_directory(
        self, directory: str, glob_pattern: str = "**/*", recursive: bool = True
    ) -> int:
        """
        从目录加载文档并添加到向量数据库。

        Args:
            directory: 目录路径
            glob_pattern: 文件匹配模式
            recursive: 是否递归加载

        Returns:
            添加的文档块数量
        """
        chunks = self.document_loader.load_directory(directory, glob_pattern, recursive)
        if chunks:
            self.vector_store.add_documents(chunks)
        return len(chunks)

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filter_metadata: Optional[dict] = None,
        min_score: Optional[float] = None,
    ) -> List[dict]:
        """
        检索相关文档。

        Args:
            query: 查询文本
            top_k: 返回的文档数量
            filter_metadata: 元数据过滤条件
            min_score: 最小相似度分数（距离越小分数越高，cosine距离范围0-2）

        Returns:
            检索结果列表
        """
        results = self.vector_store.search(
            query=query,
            n_results=top_k,
            filter_metadata=filter_metadata,
        )

        # 如果设置了最小分数，进行过滤
        if min_score is not None:
            # ChromaDB 使用 cosine 距离，距离越小越相似
            # 将距离转换为相似度分数：similarity = 1 - (distance / 2)
            filtered_results = []
            for result in results:
                distance = result.get("distance", 2.0)
                similarity = 1 - (distance / 2.0)
                if similarity >= min_score:
                    filtered_results.append(result)
            return filtered_results

        return results

    def format_context(self, results: List[dict], max_length: int = 2000) -> str:
        """
        将检索结果格式化为上下文文本。

        Args:
            results: 检索结果列表
            max_length: 最大上下文长度

        Returns:
            格式化后的上下文文本
        """
        context_parts = []
        current_length = 0

        for i, result in enumerate(results):
            content = result.get("content", "")
            metadata = result.get("metadata", {})
            source = metadata.get("source", "未知来源")

            # 添加来源信息
            chunk_text = f"[来源: {source}]\n{content}\n\n"
            chunk_length = len(chunk_text)

            if current_length + chunk_length > max_length:
                break

            context_parts.append(chunk_text)
            current_length += chunk_length

        return "".join(context_parts).strip()

