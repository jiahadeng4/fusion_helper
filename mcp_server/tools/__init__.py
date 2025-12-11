"""
工具注册入口。
"""

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client

from . import features, resources, sketch

__all__ = ["register_tools"]


def register_tools(app: FastMCP, client: Fusion360Client) -> None:
    """
    注册所有工具与资源。

    Args:
        app: FastMCP 应用实例
        client: Fusion 360 HTTP 客户端
    """

    sketch.register(app, client)
    features.register(app, client)
    resources.register(app, client)

