"""文档加载和分块模块。"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import List, Optional

try:
    from langchain.text_splitter import RecursiveCharacterTextSplitter
    from langchain_community.document_loaders import (
        DirectoryLoader,
        PyPDFLoader,
        TextLoader,
        UnstructuredMarkdownLoader,
    )
except ImportError:
    RecursiveCharacterTextSplitter = None
    DirectoryLoader = None
    PyPDFLoader = None
    TextLoader = None
    UnstructuredMarkdownLoader = None


class ChunkStrategy(str, Enum):
    """文档分块策略。"""

    FIXED_SIZE = "fixed_size"  # 固定大小分块
    SENTENCE = "sentence"  # 按句子分块
    PARAGRAPH = "paragraph"  # 按段落分块


@dataclass
class DocumentChunk:
    """文档块。"""

    content: str
    metadata: dict
    chunk_id: Optional[str] = None


class DocumentLoader:
    """文档加载器，支持多种文件格式和分块策略。"""

    def __init__(
        self,
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
        chunk_strategy: ChunkStrategy = ChunkStrategy.FIXED_SIZE,
    ):
        """
        初始化文档加载器。

        Args:
            chunk_size: 每个块的大小（字符数）
            chunk_overlap: 块之间的重叠大小
            chunk_strategy: 分块策略
        """
        if RecursiveCharacterTextSplitter is None:
            raise ImportError(
                "缺少 langchain 依赖，请执行: pip install langchain langchain-community"
            )

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.chunk_strategy = chunk_strategy
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            length_function=len,
            separators=["\n\n", "\n", "。", "！", "？", ". ", "! ", "? ", " ", ""],
        )

    def load_file(self, file_path: str) -> List[DocumentChunk]:
        """
        加载单个文件并分块。

        Args:
            file_path: 文件路径

        Returns:
            文档块列表
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        # 根据文件类型选择加载器
        loader = self._get_loader(file_path)
        if loader is None:
            # 尝试作为纯文本加载
            loader = TextLoader(file_path, encoding="utf-8")

        try:
            documents = loader.load()
        except Exception as e:
            # 如果加载失败，尝试用文本加载器
            try:
                loader = TextLoader(file_path, encoding="utf-8")
                documents = loader.load()
            except Exception:
                raise RuntimeError(f"无法加载文件 {file_path}: {e}") from e

        # 分块
        chunks = []
        for i, doc in enumerate(documents):
            text_chunks = self.text_splitter.split_text(doc.page_content)
            for j, chunk_text in enumerate(text_chunks):
                chunk_id = f"{path.stem}_{i}_{j}"
                chunks.append(
                    DocumentChunk(
                        content=chunk_text,
                        metadata={
                            **doc.metadata,
                            "source": str(file_path),
                            "chunk_index": j,
                        },
                        chunk_id=chunk_id,
                    )
                )

        return chunks

    def load_directory(
        self, directory: str, glob_pattern: str = "**/*", recursive: bool = True
    ) -> List[DocumentChunk]:
        """
        加载目录中的所有文件。

        Args:
            directory: 目录路径
            glob_pattern: 文件匹配模式
            recursive: 是否递归加载子目录

        Returns:
            文档块列表
        """
        if DirectoryLoader is None:
            raise ImportError("缺少 langchain-community 依赖")

        path = Path(directory)
        if not path.exists():
            raise FileNotFoundError(f"目录不存在: {directory}")

        # 支持的文档类型
        supported_extensions = {
            ".txt": TextLoader,
            ".md": UnstructuredMarkdownLoader if UnstructuredMarkdownLoader else TextLoader,
            ".pdf": PyPDFLoader if PyPDFLoader else None,
        }

        all_chunks = []
        for ext, loader_class in supported_extensions.items():
            if loader_class is None:
                continue

            pattern = f"{glob_pattern}{ext}" if not glob_pattern.endswith("*") else f"{glob_pattern}{ext}"
            loader = DirectoryLoader(
                str(directory),
                glob=pattern,
                loader_cls=loader_class,
                recursive=recursive,
            )

            try:
                documents = loader.load()
                for doc in documents:
                    text_chunks = self.text_splitter.split_text(doc.page_content)
                    for j, chunk_text in enumerate(text_chunks):
                        source = doc.metadata.get("source", "unknown")
                        chunk_id = f"{Path(source).stem}_{j}"
                        all_chunks.append(
                            DocumentChunk(
                                content=chunk_text,
                                metadata={
                                    **doc.metadata,
                                    "source": source,
                                    "chunk_index": j,
                                },
                                chunk_id=chunk_id,
                            )
                        )
            except Exception as e:
                # 使用logging而不是print
                import logging
                logger = logging.getLogger("Fusion360MCPClient")
                logger.warning(f"加载 {ext} 文件时出错: {e}")

        return all_chunks

    def _get_loader(self, file_path: str):
        """根据文件扩展名获取合适的加载器。"""
        ext = Path(file_path).suffix.lower()

        if ext == ".pdf" and PyPDFLoader:
            return PyPDFLoader(file_path)
        elif ext == ".md" and UnstructuredMarkdownLoader:
            return UnstructuredMarkdownLoader(file_path)
        elif ext in {".txt", ".py", ".js", ".ts", ".json", ".yaml", ".yml"}:
            return TextLoader(file_path, encoding="utf-8")

        return None

