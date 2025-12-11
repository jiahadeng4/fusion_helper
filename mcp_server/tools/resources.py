"""
资源定义。
"""

from __future__ import annotations

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client, Fusion360ClientError


def register(app: FastMCP, client: Fusion360Client) -> None:
    """
    注册资源。
    """

    @app.resource("fusion360://document")
    async def document_resource() -> str:
        """
        Provides current Fusion 360 document information.
        """
        try:
            info = await client.request("/api/document/info", method="GET")
        except Fusion360ClientError as exc:
            return f"无法获取文档信息: {str(exc)}"

        name = info.get("name", "Unknown")
        path = info.get("path", "N/A")
        units = info.get("units", "N/A")
        return f"文档名称: {name}\n路径: {path}\n单位: {units}"

