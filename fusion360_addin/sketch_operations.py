"""
草图操作模块

实现草图相关的 Fusion 360 API 操作。
"""

import adsk.core
import adsk.fusion
import traceback
from typing import Optional

from .logger import get_default_logger

logger = get_default_logger()


def create_sketch(plane: str = "XY", name: Optional[str] = None) -> str:
    """
    创建新草图
    
    Args:
        plane: 草图平面 ("XY", "XZ", "YZ", "Top", "Front", "Right")
        name: 草图名称（可选）
    
    Returns:
        操作结果消息
    """
    try:
        app = adsk.core.Application.get()
        design = adsk.fusion.Design.cast(app.activeProduct)
        
        if not design:
            raise Exception("没有活动的 Fusion 360 文档")
        
        rootComp = design.rootComponent
        
        # 获取草图平面
        sketch_plane = _get_sketch_plane(rootComp, plane)
        if not sketch_plane:
            raise Exception(f"无法找到平面: {plane}")
        
        # 创建草图
        sketches = rootComp.sketches
        sketch = sketches.add(sketch_plane)
        
        # 设置草图名称
        if name:
            sketch.name = name
        
        return f"草图 '{sketch.name}' 创建成功"
    
    except Exception as e:
        error_msg = f"创建草图失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def delete_sketch(sketch_name: str) -> str:
    """
    删除指定的草图
    
    Args:
        sketch_name: 要删除的草图名称
    
    Returns:
        操作结果消息
    """
    try:
        app = adsk.core.Application.get()
        design = adsk.fusion.Design.cast(app.activeProduct)
        
        if not design:
            raise Exception("没有活动的 Fusion 360 文档")
        
        rootComp = design.rootComponent
        
        # 查找要删除的草图
        sketch = None
        for s in rootComp.sketches:
            if s.name == sketch_name:
                sketch = s
                break
        
        if not sketch:
            raise Exception(f"找不到名为 '{sketch_name}' 的草图")
        
        # 删除草图
        sketch.deleteMe()
        
        return f"已成功删除草图 '{sketch_name}'"
    
    except Exception as e:
        error_msg = f"删除草图失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def _get_sketch_plane(rootComp: adsk.fusion.Component, plane_name: str) -> Optional[adsk.core.Base]:
    """
    获取草图平面
    
    Args:
        rootComp: 根组件
        plane_name: 平面名称
    
    Returns:
        平面对象（可以是构造平面或基础平面）
    """
    plane_name_upper = plane_name.upper()
    
    if plane_name_upper == "XY" or plane_name.lower() == "top":
        # XY 平面（顶部）
        return rootComp.xYConstructionPlane
    
    elif plane_name_upper == "XZ" or plane_name.lower() == "front":
        # XZ 平面（前面）
        return rootComp.xZConstructionPlane
    
    elif plane_name_upper == "YZ" or plane_name.lower() == "right":
        # YZ 平面（右面）
        return rootComp.yZConstructionPlane
    
    else:
        return None

