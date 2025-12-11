"""
其他操作工具。

包含：fillet, chamfer, shell, combine, delete_body
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client
from mcp_server.tools.helpers import handle_api_response

__all__ = ["register"]


def register(app: FastMCP, client: Fusion360Client) -> None:
    """注册其他操作工具。"""

    @app.tool()
    async def fillet(
        body_name: str,
        radius: float,
        edge_indices: Optional[List[int]] = None,
    ) -> str:
        """
        Apply fillet (rounded corner) to edges of existing entity.
        
        [Usage - When to Use]
        - User says "添加圆角" / "倒圆角" / "实体X的边倒圆角" → use this tool
        - Applies rounded corners to edges of EXISTING entity
        - Entity must already exist, requires exact entity name (from get_document_content)
        
        [Don't Use When]
        - ❌ Entity doesn't exist yet → first create entity with create_box/create_cylinder
        - ❌ User wants to create new entity → use create_box/create_cylinder instead
        
        [Required Params]:
        - body_name: Entity name (must exist, get from get_document_content)
        - radius: Fillet radius (must be > 0, CN: "半径")
        
        [Optional Params]:
        - edge_indices: List of edge indices to fillet (if omitted, fillets all edges)
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2":
        1. Call get_document_content ONCE
        2. Find matching entity name (check "名称:" field)
        3. Use exact name as body_name
        4. Don't call get_document_content again! Reuse the results.
        
        [Examples]
        ✅ "为实体1添加圆角，半径5mm" → fillet(body_name="实体1", radius=5)
        
        [Note]
        - Modifies existing entity, not creates new one
        - Unit: mm
        """
        # 验证参数
        if radius <= 0:
            raise ValueError(f"圆角半径必须大于 0。当前值: radius={radius}")

        payload: Dict[str, Any] = {
            "body_name": body_name,
            "radius": radius,
            "edge_indices": edge_indices,
        }

        return await handle_api_response(
            client,
            "/api/feature/fillet",
            payload,
            default_message=f"已为 {body_name} 添加圆角",
            check_success=False,
        )

    @app.tool()
    async def chamfer(
        body_name: str,
        distance: float,
        edge_indices: Optional[List[int]] = None,
    ) -> str:
        """
        Apply chamfer (beveled corner) to edges of existing entity.
        
        [Usage - When to Use]
        - User says "添加倒角" / "倒角" / "实体X的边倒角" → use this tool
        - Applies beveled corners to edges of EXISTING entity
        - Entity must already exist, requires exact entity name (from get_document_content)
        
        [Don't Use When]
        - ❌ Entity doesn't exist yet → first create entity with create_box/create_cylinder
        - ❌ User wants to create new entity → use create_box/create_cylinder instead
        
        [Required Params]:
        - body_name: Entity name (must exist, get from get_document_content)
        - distance: Chamfer distance (must be > 0, CN: "距离")
        
        [Optional Params]:
        - edge_indices: List of edge indices to chamfer (if omitted, chamfers all edges)
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2":
        1. Call get_document_content ONCE
        2. Find matching entity name (check "名称:" field)
        3. Use exact name as body_name
        4. Don't call get_document_content again! Reuse the results.
        
        [Examples]
        ✅ "为实体1添加倒角，距离3mm" → chamfer(body_name="实体1", distance=3)
        
        [Note]
        - Modifies existing entity, not creates new one
        - Unit: mm
        """
        # 验证参数
        if distance <= 0:
            raise ValueError(f"倒角距离必须大于 0。当前值: distance={distance}")

        payload: Dict[str, Any] = {
            "body_name": body_name,
            "distance": distance,
            "edge_indices": edge_indices,
        }

        return await handle_api_response(
            client,
            "/api/feature/chamfer",
            payload,
            default_message=f"已为 {body_name} 添加倒角",
            check_success=False,
        )

    @app.tool()
    async def shell(
        body_name: str,
        thickness: float,
        face_indices: Optional[List[int]] = None,
    ) -> str:
        """
        Shell existing entity to create thin-walled structure (hollow inside).
        
        [Usage - When to Use]
        - User says "抽壳" / "实体X抽壳" / "创建薄壁结构" → use this tool
        - Creates hollow structure from solid entity
        - Entity must already exist, requires exact entity name (from get_document_content)
        
        [Don't Use When]
        - ❌ Entity doesn't exist yet → first create entity with create_box/create_cylinder
        - ❌ User wants to create new solid entity → use create_box/create_cylinder instead
        
        [Required Params]:
        - body_name: Entity name (must exist, get from get_document_content)
        - thickness: Wall thickness (must be > 0, CN: "厚度/壁厚")
        
        [Optional Params]:
        - face_indices: List of face indices to remove (openings, if omitted creates closed shell)
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2":
        1. Call get_document_content ONCE
        2. Find matching entity name (check "名称:" field)
        3. Use exact name as body_name
        4. Don't call get_document_content again! Reuse the results.
        
        [Examples]
        ✅ "对实体1抽壳，厚度2mm" → shell(body_name="实体1", thickness=2)
        
        [Note]
        - Modifies existing entity, not creates new one
        - Creates hollow structure with specified wall thickness
        - Unit: mm
        """
        # 验证参数
        if thickness <= 0:
            raise ValueError(f"抽壳厚度必须大于 0。当前值: thickness={thickness}")

        payload: Dict[str, Any] = {
            "body_name": body_name,
            "thickness": thickness,
            "face_indices": face_indices,
        }

        return await handle_api_response(
            client,
            "/api/feature/shell",
            payload,
            default_message=f"已对 {body_name} 执行抽壳",
            check_success=False,
        )

    @app.tool()
    async def combine(
        target_body: str,
        tool_bodies: List[str],
        operation: str = "Cut",
        keep_tools: bool = False,
    ) -> str:
        """
        Perform boolean operations on existing entities (merge, cut, intersect).
        
        [Usage - When to Use]
        - User says "合并实体" / "实体1减去实体2" / "实体1和实体2求交" → use this tool
        - Performs boolean operations (union, subtraction, intersection) on EXISTING entities
        - All entities must already exist, requires exact entity names (from get_document_content)
        
        [Don't Use When]
        - ❌ Entities don't exist yet → first create entities with create_box/create_cylinder
        - ❌ User wants to create new entity → use create_box/create_cylinder instead
        
        [Required Params]:
        - target_body: Target entity name (must exist, get from get_document_content)
        - tool_bodies: List of tool entity names (must exist, get from get_document_content)
          → Example: ["实体1", "实体2"]
        
        [Optional Params]:
        - operation: Boolean operation type (default: "Cut")
          Values: "Cut" (subtract), "Join" (merge), "Intersect" (intersection)
        - keep_tools: Keep tool entities after operation (default: False)
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2":
        1. Call get_document_content ONCE
        2. Find matching entity names (check "名称:" field)
        3. Use exact names for target_body and tool_bodies
        4. Don't call get_document_content again! Reuse the results.
        
        [Examples]
        ✅ "实体1减去实体2" → combine(target_body="实体1", tool_bodies=["实体2"], operation="Cut")
        ✅ "合并实体1和实体2" → combine(target_body="实体1", tool_bodies=["实体2"], operation="Join")
        
        [Note]
        - Performs boolean operations on existing entities, not creates new ones
        - Create entities first with create_box/create_cylinder, then use this tool
        - Unit: mm
        """
        payload: Dict[str, Any] = {
            "target_body": target_body,
            "tool_bodies": tool_bodies,
            "operation": operation,
            "keep_tools": keep_tools,
        }

        return await handle_api_response(
            client,
            "/api/feature/combine",
            payload,
            default_message=f"布尔运算 {operation} 已完成",
            check_success=False,
        )

    @app.tool()
    async def delete_body(body_name: str) -> str:
        """
        Delete specified entity.
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2" / "实体X":
        1. Call get_document_content ONCE to get entity list
        2. Find matching entity from results
        3. Use exact entity name as body_name, call this tool immediately
        4. Don't call get_document_content again! Reuse the results.
        
        [Required Params]
        - body_name: Entity name to delete (must exist)
        
        [Name Matching]
        - User says "实体1" → find name containing "1" or index 1 (from "名称: 实体1" field)
        - User says "第一个实体" → use index 1
        - User says "最后一个实体" → use last entity
        
        [Examples]
        Ex1: Delete "实体1" → Call get_document_content ONCE, find name "实体1" → delete_body(body_name="实体1")
        Ex2: Delete "Box1" → delete_body(body_name="Box1")
        
        [Note]
        - Deletion is irreversible
        - If entity doesn't exist, throws error
        - Entity will be permanently removed from document
        """
        if not body_name or not body_name.strip():
            raise ValueError("body_name 参数不能为空")
        
        payload: Dict[str, Any] = {
            "body_name": body_name.strip(),
        }

        return await handle_api_response(
            client,
            "/api/feature/delete_body",
            payload,
            default_message=f"已成功删除实体 '{body_name}'",
            check_success=True,
        )

