"""
草图相关工具。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client, Fusion360ClientError


def register(app: FastMCP, client: Fusion360Client) -> None:
    """
    注册草图相关工具。
    """

    @app.tool()
    async def create_sketch(
        plane: str = "XY",
        name: Optional[str] = None,
    ) -> str:
        """
        Create a new sketch plane in Fusion 360 for 2D profiles.
        
        [Usage - When to Use]
        - User says "创建草图" / "新建草图" / "在XY平面创建草图" → use this tool
        - Creates 2D sketch plane for drawing profiles (rectangles, circles, etc.)
        - This is the FIRST step in sketch-based modeling workflow
        - After creating sketch, draw shapes, then use extrude/revolve to create 3D
        
        [Don't Use When]
        - ❌ User says "创建一个长方体" / "创建一个圆柱体" → use create_box/create_cylinder instead (no sketch needed)
        - ❌ User wants to create simple 3D shape → use create_box/create_cylinder/create_sphere (direct creation)
        - ❌ create_box/create_cylinder already succeeded → task is complete, don't call this tool
        - ❌ After create_box succeeds → DO NOT call this tool, create_box already created the box without sketch
        
        [Params]
        - plane: Sketch plane (default: "XY"). Values: "XY", "XZ", "YZ", "Top", "Front", "Right"
        - name: Sketch name (optional, auto-generated if omitted)
        
        [Workflow]
        1. Create sketch: create_sketch(plane="XY")
        2. Draw shapes in sketch (rectangles, circles, etc.) - use sketch drawing tools
        3. Create 3D: extrude(profile_name="Sketch1", distance=10) or revolve(profile_name="Sketch1", angle_degrees=360)
        
        [Examples]
        ✅ "创建草图" → create_sketch(plane="XY")
        ✅ "在XY平面创建草图" → create_sketch(plane="XY")
        
        [Note]
        - Creates 2D sketch plane, not 3D entity
        - For simple shapes, use create_box/create_cylinder instead (no sketch needed)
        - Sketch-based workflow: create_sketch → draw shapes → extrude/revolve
        """

        payload: Dict[str, Any] = {"plane": plane}
        if name:
            payload["name"] = name

        try:
            result = await client.request("/api/sketch/create", data=payload)
            return result.get("message", "草图创建成功")
        except Fusion360ClientError as exc:
            raise RuntimeError(str(exc)) from exc

    @app.tool()
    async def delete_sketch(sketch_name: str) -> str:
        """
        Delete specified sketch.
        
        [Get Sketch Name Steps] (Must follow strictly)
        When user mentions "草图1" / "草图2" / "草图X":
        1. Call get_document_content ONCE to get sketch list
        2. Find matching sketch from results (user's "草图1" may be "Sketch1" or "草图1" in doc)
        3. Use exact sketch name as sketch_name, call this tool immediately
        4. Don't call get_document_content again! Reuse the results.
        
        [Required Params]
        - sketch_name: Sketch name to delete (must exist)
        
        [Name Matching]
        - User says "草图1" → find name containing "1" or index 1 (from "名称: 草图1" field)
        - User says "第一个草图" → use index 1
        - User says "最后一个草图" → use last sketch
        
        [Examples]
        Ex1: Delete "草图1" → Call get_document_content ONCE, find name "草图1" → delete_sketch(sketch_name="草图1")
        Ex2: Delete "Sketch1" → delete_sketch(sketch_name="Sketch1")
        
        [Note]
        - Deletion is irreversible
        - If sketch is used by other features (extrude, revolve, etc.), deletion may affect them
        """
        if not sketch_name or not sketch_name.strip():
            raise ValueError("sketch_name 参数不能为空")
        
        payload: Dict[str, Any] = {
            "sketch_name": sketch_name.strip(),
        }

        try:
            result = await client.request("/api/sketch/delete", data=payload)
            
            # 检查后端返回的 success 字段
            if not result.get("success", False):
                error_msg = result.get("error", "未知错误")
                error_traceback = result.get("traceback", "")
                raise RuntimeError(
                    f"删除草图失败: {error_msg}"
                    + (f"\n详细错误信息:\n{error_traceback}" if error_traceback else "")
                )
            
            # 成功时返回消息
            return result.get("message", f"已成功删除草图 '{sketch_name}'")
        except Fusion360ClientError as exc:
            raise RuntimeError(str(exc)) from exc

