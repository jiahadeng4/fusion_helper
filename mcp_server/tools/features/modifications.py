"""
修改操作工具。

包含：modify_body_dimensions, rotate_body
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client
from mcp_server.tools.helpers import (
    EntityType,
    handle_api_response,
    normalize_entity_type,
    parse_box_dimensions,
    validate_box_dimensions,
    validate_cylinder_params,
)

__all__ = ["register"]


def register(app: FastMCP, client: Fusion360Client) -> None:
    """注册修改操作工具。"""

    @app.tool()
    async def modify_body_dimensions(
        body_name: str,
        entity_type: str,
        # Box 参数
        width: Optional[float] = None,
        height: Optional[float] = None,
        depth: Optional[float] = None,
        # 支持列表或字典格式的尺寸（如果提供，将覆盖 width/height/depth）
        dimensions: Optional[Any] = None,  # 可以是 List[float] 或 Dict[str, float]
        size: Optional[Any] = None,  # 作为 dimensions 的别名
        # Cylinder 参数
        radius: Optional[float] = None,
        cylinder_height: Optional[float] = None,
        cylinder_axis: str = "Z",
    ) -> str:
        """
        Modify dimensions of existing entity.
        
        [Usage - When to Use]
        - User says "修改..." / "改变..." / "调整..." / "将实体X改为..." → use this tool
        - User says "修改实体1的尺寸" / "改变长方体的大小" → use this tool
        - Entity must already exist, requires exact entity name (from get_document_content)
        - This MODIFIES existing entity, keeping same center position
        
        [Don't Use When - Common Mistakes]
        - ❌ User says "创建一个..." / "新建一个..." / "生成一个..."
          → Use create_box/create_cylinder/create_sphere instead (creating new entity)
        - ❌ Entity doesn't exist yet → first create entity with create_box/create_cylinder
        - ❌ User wants to create new entity → use create_box/create_cylinder, NOT this tool
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2" / "实体X":
        1. Call get_document_content ONCE to get entity list
        2. Find matching entity from results (check "名称:" field)
        3. Use exact entity name as body_name, call this tool immediately
        4. Don't call get_document_content again! Reuse the results.
        
        [Required Params]
        - body_name: Entity name to modify (must exist, get from get_document_content)
        - entity_type: "box" or "cylinder"
        
        [Box Params] (when entity_type="box", mm):
        - width: X-axis size (CN: "长度/长")
        - height: Y-axis size (CN: "宽度/宽")
        - depth: Z-axis size (CN: "高度/高/厚度")
        - dimensions or size: [width, height, depth] or {"width":w, "height":h, "depth":d} or {"length":l, "width":w, "height":h}
          Note: "length" in dict maps to width (X-axis)
        
        [Cylinder Params] (when entity_type="cylinder", mm):
        - radius: Cylinder radius
        - cylinder_height: Cylinder height
        - cylinder_axis: "X"/"Y"/"Z" (default: "Z")
        
        [Parameter Mapping - Chinese Input] (For box, must follow strictly)
        "高度/高/厚度" → depth (Z-axis)
        "长度/长" → width (X-axis)
        "宽度/宽" → height (Y-axis)
        Note: No 'length' parameter! Map "长度" to width.
        
        [How It Works]
        1. Find specified entity
        2. Get entity center position
        3. Delete old entity
        4. Create new entity with new dimensions at same position
        
        [Examples - Correct Usage]
        ✅ "修改实体1的尺寸为长10mm、宽10mm、高1mm"
          → Call get_document_content ONCE, find "实体1"
          → modify_body_dimensions(body_name="实体1", entity_type="box", width=10, height=10, depth=1)
        
        ✅ "将长方体改为高10mm长20mm宽20mm"
          → Call get_document_content ONCE, find entity name
          → modify_body_dimensions(body_name="找到的实体名称", entity_type="box", width=20, height=20, depth=10)
        
        [Examples - Wrong Usage (Don't Use This Tool)]
        ❌ "创建一个高10mm长20mm宽20mm的长方体"
          → Use create_box instead (creating new entity)
          → create_box(width=20, height=20, depth=10)
        
        [Note]
        - Modifies existing entity, not creates new one
        - Entity center position remains unchanged
        - Unit: mm
        - All dimensions must be > 0
        """
        # 规范化 entity_type
        final_entity_type = normalize_entity_type(entity_type)
        
        # 处理 box 尺寸参数
        final_width, final_height, final_depth = parse_box_dimensions(
            width, height, depth, dimensions, size
        )
        
        payload: Dict[str, Any] = {
            "body_name": body_name,
            "entity_type": final_entity_type,
        }
        
        # 根据实体类型添加相应参数并验证
        if final_entity_type == EntityType.BOX.value:
            validate_box_dimensions(final_width, final_height, final_depth)
            payload["width"] = final_width
            payload["height"] = final_height
            payload["depth"] = final_depth
        elif final_entity_type == EntityType.CYLINDER.value:
            validate_cylinder_params(radius, cylinder_height)
            payload["radius"] = radius
            payload["cylinder_height"] = cylinder_height
            payload["cylinder_axis"] = cylinder_axis
        else:
            raise ValueError(f"不支持的实体类型: {final_entity_type}，支持的类型: {EntityType.BOX.value}/{EntityType.CYLINDER.value}")

        return await handle_api_response(
            client,
            "/api/feature/modify_body_dimensions",
            payload,
            default_message=f"已成功修改实体 '{body_name}' 的维度",
            check_success=True,
        )

    @app.tool()
    async def rotate_body(
        body_name: str,
        angle_degrees: float,
        axis: str = "Z",
        center_x: float = 0.0,
        center_y: float = 0.0,
        center_z: float = 0.0,
    ) -> str:
        """
        Rotate existing 3D entity (box, cylinder, etc.).
        
        [Usage - When to Use]
        - User says "旋转实体X" / "旋转长方体" / "将实体1旋转X度" → use this tool
        - Rotates an EXISTING 3D entity around an axis
        - Entity must already exist, requires exact entity name (from get_document_content)
        
        [Don't Use When - Common Mistakes]
        - ❌ User says "旋转草图" / "旋转轮廓" → use revolve tool instead (revolves 2D sketch profile)
        - ❌ User wants to create 3D shape by rotating 2D profile → use revolve tool
        - ❌ Entity doesn't exist yet → first create entity with create_box/create_cylinder
        
        [Required Params]:
        - body_name: Entity name (must exist, get from get_document_content)
        - angle_degrees: Rotation angle in degrees (CN: "角度/度")
          Positive = counterclockwise, negative = clockwise
        
        [Optional Params]:
        - axis: Rotation axis "X"/"Y"/"Z" (default: "Z")
        - center_x/y/z: Rotation center coordinates (default: 0.0)
        
        [Get Entity Name Steps] (Must follow strictly)
        When user mentions "实体1" / "实体2":
        1. Call get_document_content ONCE
        2. Find matching entity name (check "名称:" field)
        3. Use exact name as body_name
        4. Don't call get_document_content again! Reuse the results.
        
        [Examples - Correct Usage]
        ✅ "旋转实体1，角度30度" → rotate_body(body_name="实体1", angle_degrees=30)
        ✅ "将长方体绕Z轴旋转45度" → rotate_body(body_name="找到的实体名称", angle_degrees=45, axis="Z")
        
        [Examples - Wrong Usage (Don't Use This Tool)]
        ❌ "旋转草图1创建圆柱体" → use revolve tool (revolves 2D sketch to create 3D shape)
        
        [Note]
        - Rotates existing 3D entity, not sketch profile
        - To revolve sketch profile to create 3D shape, use revolve tool
        - This rotates existing shape, revolve creates new shape from 2D profile
        - Unit: mm, degrees
        """
        payload: Dict[str, Any] = {
            "body_name": body_name,
            "angle_degrees": angle_degrees,
            "axis": axis,
            "center_x": center_x,
            "center_y": center_y,
            "center_z": center_z,
        }

        return await handle_api_response(
            client,
            "/api/feature/rotate_body",
            payload,
            default_message=f"已将实体 {body_name} 旋转 {angle_degrees}°",
            check_success=False,
        )

