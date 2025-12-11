"""
工具辅助函数和常量定义。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Tuple, Union

from mcp_server.clients import Fusion360Client, Fusion360ClientError


class EntityType(str, Enum):
    """实体类型枚举。"""
    BOX = "box"
    CYLINDER = "cylinder"
    SPHERE = "sphere"


class Direction(str, Enum):
    """相对方向枚举。"""
    ABOVE = "above"
    BELOW = "below"
    FRONT = "front"
    BACK = "back"
    RIGHT = "right"
    LEFT = "left"
    TOP = "top"
    BOTTOM = "bottom"
    PLUS_Z = "+Z"
    MINUS_Z = "-Z"
    PLUS_Y = "+Y"
    MINUS_Y = "-Y"
    PLUS_X = "+X"
    MINUS_X = "-X"


class ExtrusionDirection(str, Enum):
    """拉伸方向枚举。"""
    NORMAL = "Normal"
    TWO_SIDES = "TwoSides"
    SYMMETRIC = "Symmetric"


class BooleanOperation(str, Enum):
    """布尔运算类型枚举。"""
    NEW_BODY = "NewBody"
    JOIN = "Join"
    CUT = "Cut"
    INTERSECT = "Intersect"


def normalize_entity_type(
    entity_type: Optional[str],
    alias: Optional[str] = None,
) -> str:
    """
    规范化实体类型参数，处理别名。
    
    Args:
        entity_type: 实体类型
        alias: 别名（如 shape_type）
    
    Returns:
        规范化后的实体类型字符串
    
    Raises:
        ValueError: 如果实体类型无效或未提供
    """
    final_type = entity_type
    if final_type is None:
        if alias is not None:
            final_type = alias
        else:
            raise ValueError("必须提供 entity_type 或别名参数（必需参数）")
    
    if final_type is not None:
        final_type = final_type.lower().strip()
        valid_types = [e.value for e in EntityType]
        if final_type not in valid_types:
            raise ValueError(
                f"不支持的实体类型: {final_type}，支持的类型: {', '.join(valid_types)}"
            )
    
    return final_type


def resolve_alias(
    primary: Optional[Any],
    alias: Optional[Any],
    default: Optional[Any] = None,
) -> Any:
    """
    解析参数别名，优先使用主参数，如果主参数为None则使用别名。
    
    Args:
        primary: 主参数
        alias: 别名参数
        default: 默认值（如果两者都为None）
    
    Returns:
        解析后的参数值
    """
    if primary is not None:
        return primary
    if alias is not None:
        return alias
    return default


def parse_offset(
    offset: Optional[List[float]] = None,
    position_offset: Optional[List[float]] = None,
    offset_x: Optional[float] = None,
    offset_y: Optional[float] = None,
    offset_z: Optional[float] = None,
) -> Tuple[float, float, float]:
    """
    解析偏移量参数，支持多种格式。
    
    Args:
        offset: 偏移量列表 [x, y, z]
        position_offset: 位置偏移量列表（offset的别名）
        offset_x: X轴偏移量
        offset_y: Y轴偏移量
        offset_z: Z轴偏移量
    
    Returns:
        (x, y, z) 偏移量元组
    
    Raises:
        ValueError: 如果偏移量格式无效
    """
    # 处理别名
    final_offset = resolve_alias(offset, position_offset)
    
    # 默认值
    x = offset_x if offset_x is not None else 0.0
    y = offset_y if offset_y is not None else 0.0
    z = offset_z if offset_z is not None else 0.0
    
    # 如果提供了列表格式，覆盖单独的参数
    if final_offset is not None:
        if not isinstance(final_offset, list) or len(final_offset) != 3:
            raise ValueError("offset 或 position_offset 参数必须是包含3个元素的列表 [x, y, z]")
        x = float(final_offset[0])
        y = float(final_offset[1])
        z = float(final_offset[2])
    
    return (x, y, z)


DimensionsInput = Union[
    List[float],
    Dict[str, float],
]


def parse_box_dimensions(
    width: Optional[float] = None,
    height: Optional[float] = None,
    depth: Optional[float] = None,
    dimensions: Optional[DimensionsInput] = None,
    size: Optional[DimensionsInput] = None,
) -> Tuple[float, float, float]:
    """
    解析长方体尺寸参数，支持多种格式。
    
    Args:
        width: X轴尺寸（长度）
        height: Y轴尺寸（宽度）
        depth: Z轴尺寸（高度）
        dimensions: 尺寸列表或字典（size的别名）
        size: 尺寸列表或字典（dimensions的别名）
    
    Returns:
        (width, height, depth) 尺寸元组
    
    Raises:
        ValueError: 如果尺寸格式无效或缺失
    """
    # 处理别名
    final_dimensions = resolve_alias(dimensions, size)
    
    # 默认值
    final_width = width
    final_height = height
    final_depth = depth
    
    # 如果提供了 dimensions/size，解析它们
    if final_dimensions is not None:
        if isinstance(final_dimensions, list):
            # 列表格式：[width, height, depth]
            if len(final_dimensions) != 3:
                raise ValueError("dimensions 或 size 列表必须包含3个元素 [width, height, depth]")
            final_width = float(final_dimensions[0])
            final_height = float(final_dimensions[1])
            final_depth = float(final_dimensions[2])
        elif isinstance(final_dimensions, dict):
            # 字典格式支持两种：
            # 1. {"width": w, "height": h, "depth": d} - 直接对应
            # 2. {"length": l, "width": w, "height": h} - length->width(X), width->height(Y), height->depth(Z)
            dims = final_dimensions
            
            # 过滤掉 null/None 值
            valid_dims = {k: v for k, v in dims.items() if v is not None}
            
            # 判断是哪种格式（优先检查 length/width/height 格式）
            if "length" in valid_dims and "width" in valid_dims and "height" in valid_dims:
                # 格式2：{"length": l, "width": w, "height": h}
                # length -> width (X方向), width -> height (Y方向), height -> depth (Z方向，垂直方向)
                final_width = float(valid_dims["length"])
                final_height = float(valid_dims["width"])
                final_depth = float(valid_dims["height"])
            elif "width" in valid_dims and "height" in valid_dims and "depth" in valid_dims:
                # 格式1：{"width": w, "height": h, "depth": d}
                final_width = float(valid_dims["width"])
                final_height = float(valid_dims["height"])
                final_depth = float(valid_dims["depth"])
            else:
                raise ValueError(
                    "dimensions 或 size 字典格式不正确。"
                    "支持格式1: {'width': w, 'height': h, 'depth': d} "
                    "或格式2: {'length': l, 'width': w, 'height': h}。"
                    "注意：null/None 值会被自动忽略"
                )
        else:
            raise ValueError("dimensions 或 size 参数必须是列表 [width, height, depth] 或字典格式")
    
    return (final_width, final_height, final_depth)


def validate_box_dimensions(
    width: Optional[float],
    height: Optional[float],
    depth: Optional[float],
) -> None:
    """
    验证长方体尺寸参数。
    
    Args:
        width: X轴尺寸
        height: Y轴尺寸
        depth: Z轴尺寸
    
    Raises:
        ValueError: 如果尺寸无效
    """
    if width is None or height is None or depth is None:
        raise ValueError(
            f"创建长方体时需要提供 width、height 和 depth 参数，或提供 dimensions/size 列表/字典。"
            f"当前值: width={width}, height={height}, depth={depth}"
        )
    
    if width <= 0 or height <= 0 or depth <= 0:
        raise ValueError(
            f"长方体的尺寸必须大于 0。当前值: width={width}, height={height}, depth={depth}"
        )


def validate_cylinder_params(
    radius: Optional[float],
    cylinder_height: Optional[float],
) -> None:
    """
    验证圆柱体参数。
    
    Args:
        radius: 半径
        cylinder_height: 高度
    
    Raises:
        ValueError: 如果参数无效
    """
    if radius is None or cylinder_height is None:
        raise ValueError("创建圆柱体时需要提供 radius 和 cylinder_height 参数")
    
    if radius <= 0 or cylinder_height <= 0:
        raise ValueError(
            f"圆柱体的半径和高度必须大于 0。当前值: radius={radius}, height={cylinder_height}"
        )


async def handle_api_response(
    client: Fusion360Client,
    endpoint: str,
    payload: Dict[str, Any],
    method: str = "POST",
    default_message: Optional[str] = None,
    check_success: bool = True,
) -> str:
    """
    统一处理 API 响应，包括错误检查和消息提取。
    
    Args:
        client: Fusion 360 客户端
        endpoint: API 端点
        payload: 请求负载
        method: HTTP 方法（默认: POST）
        default_message: 默认成功消息（如果响应中没有message字段）
        check_success: 是否检查 success 字段（默认: True）
    
    Returns:
        成功消息字符串
    
    Raises:
        RuntimeError: 如果请求失败或响应表示失败
    """
    try:
        result = await client.request(endpoint, method=method, data=payload)
        
        # 检查后端返回的 success 字段
        if check_success and not result.get("success", False):
            error_msg = result.get("error", "未知错误")
            error_traceback = result.get("traceback", "")
            error_message = f"操作失败: {error_msg}"
            if error_traceback:
                error_message += f"\n详细错误信息:\n{error_traceback}"
            raise RuntimeError(error_message)
        
        # 返回消息
        return result.get("message", default_message or "操作完成")
    except Fusion360ClientError as exc:
        raise RuntimeError(str(exc)) from exc

