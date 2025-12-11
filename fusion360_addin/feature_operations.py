"""
特征操作模块

实现特征相关的 Fusion 360 API 操作（立方体、圆柱体、拉伸等）。
"""

import adsk.core
import adsk.fusion
import math
import traceback
from typing import Dict, Iterable, List, Optional

from .logger import get_default_logger

logger = get_default_logger()
def _get_design() -> adsk.fusion.Design:
    app = adsk.core.Application.get()
    design = adsk.fusion.Design.cast(app.activeProduct)
    if not design:
        raise Exception("没有活动的 Fusion 360 文档")
    return design


def _get_root_component() -> adsk.fusion.Component:
    return _get_design().rootComponent


def _get_feature_operation(operation: Optional[str]) -> adsk.fusion.FeatureOperations:
    mapping = {
        None: adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
        "NewBody": adsk.fusion.FeatureOperations.NewBodyFeatureOperation,
        "Join": adsk.fusion.FeatureOperations.JoinFeatureOperation,
        "Cut": adsk.fusion.FeatureOperations.CutFeatureOperation,
        "Intersect": adsk.fusion.FeatureOperations.IntersectFeatureOperation,
        "NewComponent": adsk.fusion.FeatureOperations.NewComponentFeatureOperation,
    }
    op = mapping.get(operation)
    if op is None:
        raise Exception(f"不支持的特征操作类型: {operation}")
    return op


def _find_sketch(root_comp: adsk.fusion.Component, sketch_name: str) -> adsk.fusion.Sketch:
    for sketch in root_comp.sketches:
        if sketch.name == sketch_name:
            return sketch
    raise Exception(f"找不到名为 '{sketch_name}' 的草图")


def _find_profile(root_comp: adsk.fusion.Component, profile_name: str) -> adsk.fusion.Profile:
    sketch = _find_sketch(root_comp, profile_name)
    profiles = sketch.profiles
    if profiles.count == 0:
        raise Exception(f"草图 '{profile_name}' 没有封闭轮廓")
    return profiles.item(0)


def _find_body(root_comp: adsk.fusion.Component, body_name: str) -> adsk.fusion.BRepBody:
    """
    查找实体，支持精确匹配和模糊匹配。
    
    Args:
        root_comp: 根组件
        body_name: 实体名称（支持精确匹配或部分匹配）
    
    Returns:
        找到的实体
    
    Raises:
        Exception: 如果找不到匹配的实体
    """
    if not body_name or not body_name.strip():
        raise Exception("实体名称不能为空")
    
    body_name = body_name.strip()
    
    # 首先尝试精确匹配
    for body in root_comp.bRepBodies:
        if body.name == body_name:
            return body
    
    # 如果精确匹配失败，尝试部分匹配（包含匹配）
    matching_bodies = []
    for body in root_comp.bRepBodies:
        body_name_actual = body.name or ""
        # 检查是否包含（不区分大小写）
        if body_name.lower() in body_name_actual.lower() or body_name_actual.lower() in body_name.lower():
            matching_bodies.append((body, body_name_actual))
    
    if len(matching_bodies) == 1:
        # 只有一个匹配，返回它
        return matching_bodies[0][0]
    elif len(matching_bodies) > 1:
        # 多个匹配，列出所有匹配的实体名称
        names = [name for _, name in matching_bodies]
        raise Exception(
            f"找到多个匹配的实体（名称包含 '{body_name}'）：{', '.join(names)}。"
            f"请使用 get_document_content 获取准确的实体名称，或使用更具体的名称。"
        )
    else:
        # 没有匹配，列出所有可用的实体名称
        all_names = [body.name or f"Body{i}" for i, body in enumerate(root_comp.bRepBodies)]
        if all_names:
            raise Exception(
                f"找不到名为 '{body_name}' 的实体体。"
                f"可用的实体名称：{', '.join(all_names)}。"
                f"请使用 get_document_content 获取准确的实体名称。"
            )
        else:
            raise Exception(f"找不到名为 '{body_name}' 的实体体，文档中没有任何实体。")


def _collect_edges(body: adsk.fusion.BRepBody, edge_indices: Optional[Iterable[int]]) -> adsk.core.ObjectCollection:
    collection = adsk.core.ObjectCollection.create()
    if edge_indices:
        for idx in edge_indices:
            try:
                collection.add(body.edges.item(int(idx)))
            except Exception:
                raise Exception(f"实体 '{body.name}' 不存在索引为 {idx} 的边")
    else:
        for i in range(body.edges.count):
            collection.add(body.edges.item(i))
    if collection.count == 0:
        raise Exception("没有可用的边用于操作")
    return collection


def _collect_faces(body: adsk.fusion.BRepBody, face_indices: Optional[Iterable[int]]) -> adsk.core.ObjectCollection:
    collection = adsk.core.ObjectCollection.create()
    if not face_indices:
        return collection
    for idx in face_indices:
        try:
            collection.add(body.faces.item(int(idx)))
        except Exception:
            raise Exception(f"实体 '{body.name}' 不存在索引为 {idx} 的面")
    return collection


def _get_axis(root_comp: adsk.fusion.Component, axis: str) -> adsk.fusion.ConstructionAxis:
    axis = (axis or "Z").upper()
    if axis == "X":
        return root_comp.xConstructionAxis
    if axis == "Y":
        return root_comp.yConstructionAxis
    if axis == "Z":
        return root_comp.zConstructionAxis
    raise Exception(f"不支持的轴向: {axis}")


def _convert_mm_to_document_units(value_mm: float) -> float:
    """
    将毫米值转换为文档的默认单位。
    
    Args:
        value_mm: 以毫米为单位的值
    
    Returns:
        转换为文档默认单位后的值
    """
    try:
        design = _get_design()
        default_units = design.unitsManager.defaultLengthUnits
        
        # 如果文档单位已经是毫米，直接返回
        if default_units == adsk.core.UnitsLength.MillimeterUnits:
            return value_mm
        
        # 手动转换到文档单位
        if default_units == adsk.core.UnitsLength.CentimeterUnits:
            return value_mm / 10.0  # mm to cm
        elif default_units == adsk.core.UnitsLength.MeterUnits:
            return value_mm / 1000.0  # mm to m
        elif default_units == adsk.core.UnitsLength.InchUnits:
            return value_mm / 25.4  # mm to inch
        elif default_units == adsk.core.UnitsLength.FootUnits:
            return value_mm / 304.8  # mm to foot
        else:
            # 默认返回原值（假设是毫米）
            return value_mm
    except Exception:
        # 如果转换失败，返回原值
        return value_mm


def _convert_document_units_to_mm(value_doc: float) -> float:
    """
    将文档默认单位的值转换为毫米。
    
    Args:
        value_doc: 以文档默认单位为单位的值
    
    Returns:
        转换为毫米后的值
    """
    try:
        design = _get_design()
        default_units = design.unitsManager.defaultLengthUnits
        
        # 如果文档单位已经是毫米，直接返回
        if default_units == adsk.core.UnitsLength.MillimeterUnits:
            return value_doc
        
        # 手动转换到毫米
        if default_units == adsk.core.UnitsLength.CentimeterUnits:
            return value_doc * 10.0  # cm to mm
        elif default_units == adsk.core.UnitsLength.MeterUnits:
            return value_doc * 1000.0  # m to mm
        elif default_units == adsk.core.UnitsLength.InchUnits:
            return value_doc * 25.4  # inch to mm
        elif default_units == adsk.core.UnitsLength.FootUnits:
            return value_doc * 304.8  # foot to mm
        else:
            # 默认返回原值（假设是毫米）
            return value_doc
    except Exception:
        # 如果转换失败，返回原值
        return value_doc


def _name_edges(body: adsk.fusion.BRepBody, 
                edge_name_map: Optional[Dict[str, str]] = None,
                entity_type: Optional[str] = None,
                entity_params: Optional[Dict[str, float]] = None) -> None:
    """
    为实体的所有边命名。
    
    Args:
        body: 要命名边的实体
        edge_name_map: 可选的边命名映射字典，格式为：
            - 对于长方体：{"length": "a", "width": "b", "height": "h"} 或类似
            - 如果提供，将根据边的方向使用相应的名称前缀
        entity_type: 实体类型（"box", "cylinder", "sphere"等），用于确定命名策略
        entity_params: 实体参数（如width, height, depth），用于识别边的方向
    """
    try:
        body_name = body.name or "Body"
        edges_count = body.edges.count
        
        # 如果提供了自定义命名映射，尝试根据边的方向命名
        if edge_name_map and entity_type == "box" and entity_params:
            _name_box_edges_by_direction(body, edge_name_map, entity_params)
            return
        
        # 默认命名方式：{body_name}_edge_{index}
        for i in range(edges_count):
            try:
                edge = body.edges.item(i)
                edge_name = f"{body_name}_edge_{i}"
                edge.name = edge_name
            except Exception:
                # 如果某条边命名失败，继续处理下一条边
                pass
    except Exception:
        # 如果命名过程失败，不影响实体创建，静默处理
        pass


def _name_box_edges_by_direction(body: adsk.fusion.BRepBody, 
                                  edge_name_map: Dict[str, str],
                                  entity_params: Dict[str, float]) -> None:
    """
    根据边的方向为长方体的边命名。
    
    Args:
        body: 长方体实体
        edge_name_map: 边命名映射，例如 {"length": "a", "width": "b", "height": "h"}
        entity_params: 实体参数，包含 width, height, depth
    """
    try:
        # 获取命名前缀
        length_name = edge_name_map.get("length", "length")
        width_name = edge_name_map.get("width", "width")
        height_name = edge_name_map.get("height", "height")
        
        # 获取实体尺寸（用于判断边的方向）
        width = entity_params.get("width", 0)
        height = entity_params.get("height", 0)
        depth = entity_params.get("depth", 0)
        
        # 计数器，用于同方向的边编号
        length_count = 0
        width_count = 0
        height_count = 0
        
        edges_count = body.edges.count
        
        for i in range(edges_count):
            try:
                edge = body.edges.item(i)
                
                # 获取边的几何信息
                edge_geom = edge.geometry
                if not edge_geom:
                    # 如果无法获取几何信息，使用默认命名
                    edge.name = f"{body.name or 'Body'}_edge_{i}"
                    continue
                
                # 尝试获取边的起点和终点
                # 对于直线边，可以使用边的顶点
                try:
                    # 获取边的顶点
                    vertices = edge.vertices
                    if vertices.count < 2:
                        # 如果顶点数不足，尝试从几何信息获取
                        if hasattr(edge_geom, 'startPoint') and hasattr(edge_geom, 'endPoint'):
                            start_point = edge_geom.startPoint
                            end_point = edge_geom.endPoint
                        else:
                            edge.name = f"{body.name or 'Body'}_edge_{i}"
                            continue
                    else:
                        start_point = vertices.item(0).geometry
                        end_point = vertices.item(vertices.count - 1).geometry
                except Exception:
                    # 如果无法获取顶点，尝试从几何信息获取
                    try:
                        if hasattr(edge_geom, 'startPoint') and hasattr(edge_geom, 'endPoint'):
                            start_point = edge_geom.startPoint
                            end_point = edge_geom.endPoint
                        else:
                            edge.name = f"{body.name or 'Body'}_edge_{i}"
                            continue
                    except Exception:
                        edge.name = f"{body.name or 'Body'}_edge_{i}"
                        continue
                
                # 计算边的方向向量
                direction = adsk.core.Vector3D.create(
                    end_point.x - start_point.x,
                    end_point.y - start_point.y,
                    end_point.z - start_point.z
                )
                
                # 归一化方向向量
                length_vec = direction.length
                if length_vec < 1e-9:
                    edge.name = f"{body.name or 'Body'}_edge_{i}"
                    continue
                
                direction.normalize()
                
                # 判断边的主要方向（X, Y, 或 Z）
                abs_x = abs(direction.x)
                abs_y = abs(direction.y)
                abs_z = abs(direction.z)
                
                # 确定边的主要方向
                if abs_x > abs_y and abs_x > abs_z:
                    # 主要沿X方向（长度方向）
                    edge_name = f"{length_name}_edge_{length_count}"
                    length_count += 1
                elif abs_y > abs_x and abs_y > abs_z:
                    # 主要沿Y方向（宽度方向）
                    edge_name = f"{width_name}_edge_{width_count}"
                    width_count += 1
                elif abs_z > abs_x and abs_z > abs_y:
                    # 主要沿Z方向（高度方向）
                    edge_name = f"{height_name}_edge_{height_count}"
                    height_count += 1
                else:
                    # 无法确定方向，使用默认命名
                    edge_name = f"{body.name or 'Body'}_edge_{i}"
                
                edge.name = edge_name
            except Exception:
                # 如果某条边命名失败，使用默认命名
                try:
                    edge.name = f"{body.name or 'Body'}_edge_{i}"
                except Exception:
                    pass
    except Exception:
        # 如果命名过程失败，回退到默认命名
        try:
            for i in range(body.edges.count):
                try:
                    edge = body.edges.item(i)
                    edge.name = f"{body.name or 'Body'}_edge_{i}"
                except Exception:
                    pass
        except Exception:
            pass




def create_box(width: float, height: float, depth: float, 
               center_x: float = 0.0, center_y: float = 0.0, center_z: float = 0.0,
               edge_names: Optional[Dict[str, str]] = None) -> str:
    """
    创建立方体特征
    
    通过创建草图然后拉伸来实现立方体，可以在指定坐标处创建。
    
    Args:
        width: 宽度（X 方向，单位：mm）
        height: 高度（Y 方向，单位：mm）
        depth: 深度（Z 方向，单位：mm）
        center_x: 中心点 X 坐标（单位：mm）
        center_y: 中心点 Y 坐标（单位：mm）
        center_z: 中心点 Z 坐标（单位：mm）
        edge_names: 可选的边命名映射字典，用于自定义边的名称。
            格式：{"length": "a", "width": "b", "height": "h"}
            - "length": 长度方向（X方向）边的名称前缀，例如 "a"
            - "width": 宽度方向（Y方向）边的名称前缀，例如 "b"
            - "height": 高度方向（Z方向）边的名称前缀，例如 "h"
            如果不提供，将使用默认命名：{body_name}_edge_{index}
    
    Returns:
        操作结果消息
    """
    try:
        # 将输入的毫米值转换为文档的默认单位
        width = _convert_mm_to_document_units(width)
        height = _convert_mm_to_document_units(height)
        depth = _convert_mm_to_document_units(depth)
        center_x = _convert_mm_to_document_units(center_x)
        center_y = _convert_mm_to_document_units(center_y)
        center_z = _convert_mm_to_document_units(center_z)
        
        rootComp = _get_root_component()
        
        # 获取 XY 平面
        xy_plane = rootComp.xYConstructionPlane
        
        # 创建草图
        sketches = rootComp.sketches
        sketch = sketches.add(xy_plane)
        
        # 在 XY 平面上绘制矩形（Z 坐标始终为 0，因为草图在 XY 平面上）
        # 矩形的中心点需要偏移到指定位置
        rect_x = center_x - width / 2
        rect_y = center_y - height / 2
        
        # 创建矩形点（草图在 XY 平面上，所以 Z 坐标为 0）
        point1 = adsk.core.Point3D.create(rect_x, rect_y, 0.0)
        point2 = adsk.core.Point3D.create(rect_x + width, rect_y, 0.0)
        point3 = adsk.core.Point3D.create(rect_x + width, rect_y + height, 0.0)
        point4 = adsk.core.Point3D.create(rect_x, rect_y + height, 0.0)
        
        # 绘制矩形线条
        lines = sketch.sketchCurves.sketchLines
        lines.addByTwoPoints(point1, point2)
        lines.addByTwoPoints(point2, point3)
        lines.addByTwoPoints(point3, point4)
        lines.addByTwoPoints(point4, point1)
        
        # 获取轮廓
        profiles = sketch.profiles
        if profiles.count == 0:
            raise Exception("无法创建矩形轮廓")
        
        profile = profiles.item(0)
        
        # 创建拉伸特征
        features = rootComp.features
        extrude_features = features.extrudeFeatures
        
        # 创建拉伸输入
        extrude_input = extrude_features.createInput(
            profile,
            adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )
        
        # 设置拉伸距离（注意 Python 包装器签名：setDistanceExtent(isSymmetric: bool, distance: ValueInput)）
        distance_input = adsk.core.ValueInput.createByReal(abs(depth))
        extrude_input.setDistanceExtent(False, distance_input)
        
        # 创建拉伸特征
        extrude_feature = extrude_features.add(extrude_input)
        
        # 检查拉伸是否成功
        if not extrude_feature:
            raise Exception("拉伸特征创建失败")
        
        # 获取创建的实体
        if extrude_feature.bodies.count == 0:
            raise Exception("拉伸后没有创建实体")
        
        body = extrude_feature.bodies.item(0)
        
        # 为实体的所有边命名
        entity_params = {
            "width": width,
            "height": height,
            "depth": depth
        }
        _name_edges(body, edge_name_map=edge_names, entity_type="box", entity_params=entity_params)
        
        # 计算需要移动的距离
        # 拉伸后，实体的中心在 (center_x, center_y, depth/2)
        # 需要移动到 (center_x, center_y, center_z)
        # 所以需要移动的向量为 (0, 0, center_z - depth/2)
        move_x = 0.0
        move_y = 0.0
        move_z = center_z - depth / 2
        
        # 如果中心点不在默认位置（原点且 Z=0），需要移动体
        if abs(move_x) > 1e-9 or abs(move_y) > 1e-9 or abs(move_z) > 1e-9:
            # 移动体到指定位置
            move_features = features.moveFeatures
            
            # 创建实体集合
            bodies_collection = adsk.core.ObjectCollection.create()
            bodies_collection.add(body)
            
            # 创建变换矩阵
            transform = adsk.core.Matrix3D.create()
            transform.translation = adsk.core.Vector3D.create(move_x, move_y, move_z)
            
            # 创建移动输入（第一个参数应该是 ObjectCollection）
            move_feature_input = move_features.createInput(
                bodies_collection,
                transform
            )
            
            # 执行移动操作
            move_feature = move_features.add(move_feature_input)
            
            # 检查移动是否成功
            if not move_feature:
                raise Exception(f"移动实体失败，移动向量: ({move_x}, {move_y}, {move_z})")
        
        # 获取创建的实体名称
        body_name = body.name or "Body"
        
        return f"已成功创建长方体：长度 {_convert_document_units_to_mm(width)}mm（X轴），宽度 {_convert_document_units_to_mm(height)}mm（Y轴），高度 {_convert_document_units_to_mm(depth)}mm（Z轴）。实体名称：'{body_name}'。任务已完成。"
    
    except Exception as e:
        error_msg = f"创建立方体失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def create_entity_relative(
    entity_type: str,
    base_body_name: Optional[str] = None,
    direction: str = "above",
    distance: float = 0.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    # Box 参数
    width: Optional[float] = None,
    height: Optional[float] = None,
    depth: Optional[float] = None,
    # Cylinder 参数
    radius: Optional[float] = None,
    cylinder_height: Optional[float] = None,
    cylinder_axis: str = "Z",
) -> str:
    """
    在指定实体相对于某个方向的位置创建新实体（长方体或圆柱体）。
    
    通过获取基础实体的边界框信息，计算新实体的位置。
    
    Args:
        entity_type: 要创建的实体类型，可选值："box"（长方体）或 "cylinder"（圆柱体）
        base_body_name: 基础实体名称（可选）。如果不提供，将使用文档中最后一个实体。
        direction: 相对于基础实体的方向，可选值：
            - "above" / "top" / "+Z": 上方（Z+方向）
            - "below" / "bottom" / "-Z": 下方（Z-方向）
            - "front" / "+Y": 前方（Y+方向）
            - "back" / "-Y": 后方（Y-方向）
            - "right" / "+X": 右侧（X+方向）
            - "left" / "-X": 左侧（X-方向）
        distance: 两个实体之间的距离（单位：mm）。新实体与基础实体边界之间的距离。
        offset_x: 新实体中心点相对于基础实体中心点的 X 方向偏移（可选，默认为 0.0）
        offset_y: 新实体中心点相对于基础实体中心点的 Y 方向偏移（可选，默认为 0.0）
        offset_z: 新实体中心点相对于基础实体中心点的 Z 方向偏移（可选，默认为 0.0）
        
        Box 参数（当 entity_type="box" 时必需）：
        - width: 长方体的宽度（X 方向尺寸）
        - height: 长方体的高度（Y 方向尺寸）
        - depth: 长方体的深度（Z 方向尺寸）
        
        Cylinder 参数（当 entity_type="cylinder" 时必需）：
        - radius: 圆柱体的半径
        - cylinder_height: 圆柱体的高度
        - cylinder_axis: 圆柱体的轴线方向（"X", "Y", "Z"），默认为 "Z"
    
    Returns:
        操作结果消息
    """
    try:
        rootComp = _get_root_component()
        
        # 获取基础实体
        base_body = None
        if base_body_name:
            base_body = _find_body(rootComp, base_body_name)
        else:
            # 如果没有指定实体名称，使用最后一个实体
            if rootComp.bRepBodies.count == 0:
                raise Exception("文档中没有实体，无法创建相对位置的新实体")
            base_body = rootComp.bRepBodies.item(rootComp.bRepBodies.count - 1)
            base_body_name = base_body.name or "最后一个实体"
        
        # 获取基础实体的边界框
        bbox = base_body.boundingBox
        if not bbox:
            raise Exception(f"无法获取实体 '{base_body_name}' 的边界框信息")
        
        # 计算基础实体的中心点和各方向的边界（已经是文档单位）
        base_center_x_doc = (bbox.minPoint.x + bbox.maxPoint.x) / 2
        base_center_y_doc = (bbox.minPoint.y + bbox.maxPoint.y) / 2
        base_center_z_doc = (bbox.minPoint.z + bbox.maxPoint.z) / 2
        
        # 将输入的 mm 单位转换为文档单位
        distance = _convert_mm_to_document_units(distance)
        offset_x = _convert_mm_to_document_units(offset_x)
        offset_y = _convert_mm_to_document_units(offset_y)
        offset_z = _convert_mm_to_document_units(offset_z)
        
        # 标准化方向名称
        direction_lower = direction.lower()
        direction_map = {
            "above": "+Z", "top": "+Z", "+z": "+Z",
            "below": "-Z", "bottom": "-Z", "-z": "-Z",
            "front": "+Y", "+y": "+Y",
            "back": "-Y", "-y": "-Y",
            "right": "+X", "+x": "+X",
            "left": "-X", "-x": "-X",
        }
        normalized_direction = direction_map.get(direction_lower, direction_lower)
        
        # 将尺寸参数转换为文档单位（用于位置计算）
        width_doc = _convert_mm_to_document_units(width) if width is not None else None
        height_doc = _convert_mm_to_document_units(height) if height is not None else None
        depth_doc = _convert_mm_to_document_units(depth) if depth is not None else None
        radius_doc = _convert_mm_to_document_units(radius) if radius is not None else None
        cylinder_height_doc = _convert_mm_to_document_units(cylinder_height) if cylinder_height is not None else None
        
        # 初始化新实体中心点位置（默认与基础实体中心对齐，然后根据方向和偏移调整）
        new_center_x = base_center_x_doc
        new_center_y = base_center_y_doc
        new_center_z = base_center_z_doc
        
        # 根据方向计算新实体的位置（使用文档单位）
        # 统一使用中心对齐方式：从基础实体的上表面开始计算，而不是从中心开始
        # 这样更符合"正上方"的直观理解
        if normalized_direction == "+Z":  # 上方
            entity_size = depth_doc if entity_type == "box" else cylinder_height_doc
            if entity_size is None:
                raise Exception("创建长方体时需要提供 depth 参数，创建圆柱体时需要提供 cylinder_height 参数")
            
            # 获取基础实体的上表面位置（Z方向最大边界）
            base_top_z = bbox.maxPoint.z
            
            # 使用上表面对齐方式：新实体中心 = 基础实体上表面 + distance + 新实体高度/2
            # distance=0 时：新实体下表面紧贴基础实体上表面（紧密贴合）
            # distance>0 时：新实体下表面距离基础实体上表面 distance
            # 注意：这里 distance 表示表面到表面的距离，不是中心到中心的距离
            new_center_z = base_top_z + distance + (entity_size / 2)
            
            # X 和 Y 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_x = base_center_x_doc + offset_x
            new_center_y = base_center_y_doc + offset_y
            # Z 方向偏移是相对于计算出的位置的额外偏移
            new_center_z = new_center_z + offset_z
        elif normalized_direction == "-Z":  # 下方
            entity_size = depth_doc if entity_type == "box" else cylinder_height_doc
            if entity_size is None:
                raise Exception("创建长方体时需要提供 depth 参数，创建圆柱体时需要提供 cylinder_height 参数")
            
            # 获取基础实体的下表面位置（Z方向最小边界）
            base_bottom_z = bbox.minPoint.z
            
            # 使用下表面对齐方式：新实体中心 = 基础实体下表面 - distance - 新实体高度/2
            # distance=0 时：新实体上表面紧贴基础实体下表面（紧密贴合）
            # distance>0 时：新实体上表面距离基础实体下表面 distance
            # 注意：这里 distance 表示表面到表面的距离，不是中心到中心的距离
            new_center_z = base_bottom_z - distance - (entity_size / 2)
            
            # X 和 Y 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_x = base_center_x_doc + offset_x
            new_center_y = base_center_y_doc + offset_y
            # Z 方向偏移是相对于计算出的位置的额外偏移
            new_center_z = new_center_z + offset_z
        elif normalized_direction == "+Y":  # 前方
            entity_size = height_doc if entity_type == "box" else (cylinder_height_doc if cylinder_axis == "Y" else radius_doc * 2 if radius_doc is not None else None)
            if entity_size is None:
                raise Exception("创建长方体时需要提供 height 参数，创建圆柱体时需要提供 radius 或 cylinder_height 参数")
            
            # 获取基础实体的前表面位置（Y方向最大边界）
            base_front_y = bbox.maxPoint.y
            
            # 使用前表面对齐方式：新实体中心 = 基础实体前表面 + distance + 新实体尺寸/2
            # distance=0 时：新实体后表面紧贴基础实体前表面（紧密贴合）
            # distance>0 时：新实体后表面距离基础实体前表面 distance
            new_center_y = base_front_y + distance + (entity_size / 2)
            
            # X 和 Z 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_x = base_center_x_doc + offset_x
            new_center_z = base_center_z_doc + offset_z
            # Y 方向偏移是相对于计算出的位置的额外偏移
            new_center_y = new_center_y + offset_y
        elif normalized_direction == "-Y":  # 后方
            entity_size = height_doc if entity_type == "box" else (cylinder_height_doc if cylinder_axis == "Y" else radius_doc * 2 if radius_doc is not None else None)
            if entity_size is None:
                raise Exception("创建长方体时需要提供 height 参数，创建圆柱体时需要提供 radius 或 cylinder_height 参数")
            
            # 获取基础实体的后表面位置（Y方向最小边界）
            base_back_y = bbox.minPoint.y
            
            # 使用后表面对齐方式：新实体中心 = 基础实体后表面 - distance - 新实体尺寸/2
            # distance=0 时：新实体前表面紧贴基础实体后表面（紧密贴合）
            # distance>0 时：新实体前表面距离基础实体后表面 distance
            new_center_y = base_back_y - distance - (entity_size / 2)
            
            # X 和 Z 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_x = base_center_x_doc + offset_x
            new_center_z = base_center_z_doc + offset_z
            # Y 方向偏移是相对于计算出的位置的额外偏移
            new_center_y = new_center_y + offset_y
        elif normalized_direction == "+X":  # 右侧
            entity_size = width_doc if entity_type == "box" else (cylinder_height_doc if cylinder_axis == "X" else radius_doc * 2 if radius_doc is not None else None)
            if entity_size is None:
                raise Exception("创建长方体时需要提供 width 参数，创建圆柱体时需要提供 radius 或 cylinder_height 参数")
            
            # 获取基础实体的右表面位置（X方向最大边界）
            base_right_x = bbox.maxPoint.x
            
            # 使用右表面对齐方式：新实体中心 = 基础实体右表面 + distance + 新实体尺寸/2
            # distance=0 时：新实体左表面紧贴基础实体右表面（紧密贴合）
            # distance>0 时：新实体左表面距离基础实体右表面 distance
            new_center_x = base_right_x + distance + (entity_size / 2)
            
            # Y 和 Z 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_y = base_center_y_doc + offset_y
            new_center_z = base_center_z_doc + offset_z
            # X 方向偏移是相对于计算出的位置的额外偏移
            new_center_x = new_center_x + offset_x
        elif normalized_direction == "-X":  # 左侧
            entity_size = width_doc if entity_type == "box" else (cylinder_height_doc if cylinder_axis == "X" else radius_doc * 2 if radius_doc is not None else None)
            if entity_size is None:
                raise Exception("创建长方体时需要提供 width 参数，创建圆柱体时需要提供 radius 或 cylinder_height 参数")
            
            # 获取基础实体的左表面位置（X方向最小边界）
            base_left_x = bbox.minPoint.x
            
            # 使用左表面对齐方式：新实体中心 = 基础实体左表面 - distance - 新实体尺寸/2
            # distance=0 时：新实体右表面紧贴基础实体左表面（紧密贴合）
            # distance>0 时：新实体右表面距离基础实体左表面 distance
            new_center_x = base_left_x - distance - (entity_size / 2)
            
            # Y 和 Z 方向：默认与基础实体中心对齐，然后加上偏移
            new_center_y = base_center_y_doc + offset_y
            new_center_z = base_center_z_doc + offset_z
            # X 方向偏移是相对于计算出的位置的额外偏移
            new_center_x = new_center_x + offset_x
        else:
            raise Exception(f"不支持的方向: {direction}，支持的方向: above/below/front/back/right/left")
        
        # 将文档单位的坐标转换回毫米（因为 create_box 和 create_cylinder 期望 mm 单位）
        new_center_x_mm = _convert_document_units_to_mm(new_center_x)
        new_center_y_mm = _convert_document_units_to_mm(new_center_y)
        new_center_z_mm = _convert_document_units_to_mm(new_center_z)
        
        # 根据实体类型创建（使用原始的 mm 单位参数，函数内部会进行转换）
        if entity_type.lower() == "box":
            if width is None or height is None or depth is None:
                raise Exception("创建长方体时需要提供 width、height 和 depth 参数")
            return create_box(
                width=width,
                height=height,
                depth=depth,
                center_x=new_center_x_mm,
                center_y=new_center_y_mm,
                center_z=new_center_z_mm
            )
        elif entity_type.lower() == "cylinder":
            if radius is None or cylinder_height is None:
                raise Exception("创建圆柱体时需要提供 radius 和 cylinder_height 参数")
            return create_cylinder(
                radius=radius,
                height=cylinder_height,
                center_x=new_center_x_mm,
                center_y=new_center_y_mm,
                center_z=new_center_z_mm,
                axis=cylinder_axis
            )
        else:
            raise Exception(f"不支持的实体类型: {entity_type}，支持的类型: box/cylinder")
    
    except Exception as e:
        error_msg = f"在实体相对位置创建新实体失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def create_cylinder(radius: float, height: float,
                   center_x: float = 0.0, center_y: float = 0.0, center_z: float = 0.0,
                   axis: str = "Z") -> str:
    """
    创建圆柱体特征
    
    通过创建草图（圆形）然后拉伸来实现圆柱体，可以在指定坐标处创建。
    
    Args:
        radius: 半径（单位：mm）
        height: 高度（单位：mm）
        center_x: 中心点 X 坐标（单位：mm）
        center_y: 中心点 Y 坐标（单位：mm）
        center_z: 中心点 Z 坐标（单位：mm）
        axis: 轴线方向 ("X", "Y", "Z")
    
    Returns:
        操作结果消息
    """
    try:
        # 将输入的毫米值转换为文档的默认单位
        radius = _convert_mm_to_document_units(radius)
        height = _convert_mm_to_document_units(height)
        center_x = _convert_mm_to_document_units(center_x)
        center_y = _convert_mm_to_document_units(center_y)
        center_z = _convert_mm_to_document_units(center_z)
        
        rootComp = _get_root_component()
        features = rootComp.features
        
        # 根据轴线方向选择草图平面和设置圆心坐标
        axis_upper = axis.upper()
        if axis_upper == "X":
            # 沿 X 轴拉伸，在 YZ 平面上绘制圆
            sketch_plane = rootComp.yZConstructionPlane
            # 在 YZ 平面上，圆心坐标是 (0, center_y, center_z)（世界坐标）
            # 因为 YZ 平面在 X=0 处
            center_point = adsk.core.Point3D.create(0.0, center_y, center_z)
            # 拉伸后，圆柱体的中心在 (height/2, center_y, center_z)
            # 需要移动到 (center_x, center_y, center_z)
            # 移动向量：(center_x - height/2, 0, 0)
            move_x = center_x - height / 2
            move_y = 0.0
            move_z = 0.0
        elif axis_upper == "Y":
            # 沿 Y 轴拉伸，在 XZ 平面上绘制圆
            sketch_plane = rootComp.xZConstructionPlane
            # 在 XZ 平面上，圆心坐标是 (center_x, 0, center_z)（世界坐标）
            # 因为 XZ 平面在 Y=0 处
            center_point = adsk.core.Point3D.create(center_x, 0.0, center_z)
            # 拉伸后，圆柱体的中心在 (center_x, height/2, center_z)
            # 需要移动到 (center_x, center_y, center_z)
            # 移动向量：(0, center_y - height/2, 0)
            move_x = 0.0
            move_y = center_y - height / 2
            move_z = 0.0
        else:  # Z 轴（默认）
            # 沿 Z 轴拉伸
            # 如果 center_z 不为 0，需要在目标 Z 位置创建构造平面
            if abs(center_z) > 1e-9:
                # 在目标 Z 位置创建构造平面
                # 获取 XY 平面作为参考
                base_plane = rootComp.xYConstructionPlane
                # 创建偏移平面
                planes = rootComp.constructionPlanes
                plane_input = planes.createInput()
                # 创建偏移量
                offset_value = adsk.core.ValueInput.createByReal(center_z)
                plane_input.setByOffset(base_plane, offset_value)
                sketch_plane = planes.add(plane_input)
                # 在偏移平面上，圆心坐标是 (center_x, center_y, center_z)（世界坐标）
                center_point = adsk.core.Point3D.create(center_x, center_y, center_z)
                # 由于草图已经在目标 Z 位置，拉伸后圆柱体的中心在 (center_x, center_y, center_z + height/2)
                # 需要向下移动 height/2，使中心在 (center_x, center_y, center_z)
                # 移动向量：(0, 0, -height/2)
                move_x = 0.0
                move_y = 0.0
                move_z = -height / 2
            else:
                # center_z 为 0，使用默认 XY 平面
                sketch_plane = rootComp.xYConstructionPlane
                center_point = adsk.core.Point3D.create(center_x, center_y, 0.0)
                # 拉伸后，圆柱体的中心在 (center_x, center_y, height/2)
                # center_z = 0，所以不需要移动
                move_x = 0.0
                move_y = 0.0
                move_z = 0.0
        
        # 创建草图
        sketches = rootComp.sketches
        sketch = sketches.add(sketch_plane)
        
        # 绘制圆形
        circles = sketch.sketchCurves.sketchCircles
        circle = circles.addByCenterRadius(center_point, radius)
        
        # 获取轮廓
        profiles = sketch.profiles
        if profiles.count == 0:
            raise Exception("无法创建圆形轮廓")
        
        profile = profiles.item(0)
        
        # 创建拉伸特征
        extrude_features = features.extrudeFeatures
        
        # 创建拉伸输入
        extrude_input = extrude_features.createInput(
            profile,
            adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )
        
        # 设置拉伸距离
        distance_input = adsk.core.ValueInput.createByReal(abs(height))
        extrude_input.setDistanceExtent(False, distance_input)
        
        # 创建拉伸特征
        # 注意：Fusion 360 的拉伸方向是相对于草图平面的法向量
        # 对于 YZ 平面（X 轴），法向量是 (1, 0, 0)，默认拉伸方向正确
        # 对于 XZ 平面（Y 轴），法向量是 (0, 1, 0)，默认拉伸方向正确
        # 对于 XY 平面（Z 轴），法向量是 (0, 0, 1)，默认拉伸方向正确
        extrude_feature = extrude_features.add(extrude_input)
        
        # 检查拉伸是否成功
        if not extrude_feature:
            raise Exception("拉伸特征创建失败")
        
        # 获取创建的实体
        if extrude_feature.bodies.count == 0:
            raise Exception("拉伸后没有创建实体")
        
        body = extrude_feature.bodies.item(0)
        
        # 为实体的所有边命名
        _name_edges(body)
        
        # 如果需要移动体到正确位置
        if abs(move_x) > 1e-9 or abs(move_y) > 1e-9 or abs(move_z) > 1e-9:
            # 移动体到指定位置
            move_features = features.moveFeatures
            
            # 创建实体集合
            bodies_collection = adsk.core.ObjectCollection.create()
            bodies_collection.add(body)
            
            # 创建变换矩阵
            transform = adsk.core.Matrix3D.create()
            transform.translation = adsk.core.Vector3D.create(move_x, move_y, move_z)
            
            # 创建移动输入（第一个参数应该是 ObjectCollection）
            move_feature_input = move_features.createInput(
                bodies_collection,
                transform
            )
            
            # 执行移动操作
            move_feature = move_features.add(move_feature_input)
            
            # 检查移动是否成功
            if not move_feature:
                raise Exception(f"移动实体失败，移动向量: ({move_x}, {move_y}, {move_z})")
        
        return f"已在坐标 ({center_x}, {center_y}, {center_z}) 处创建半径 {radius}、高度 {height} 的圆柱体（轴线：{axis_upper}）"
    
    except Exception as e:
        error_msg = f"创建圆柱体失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def create_sphere(radius: float,
                 center_x: float = 0.0, center_y: float = 0.0, center_z: float = 0.0) -> str:
    """
    创建球体特征
    
    通过创建半圆草图然后旋转来实现球体，可以在指定坐标处创建。
    
    Args:
        radius: 半径（单位：mm）
        center_x: 中心点 X 坐标（单位：mm）
        center_y: 中心点 Y 坐标（单位：mm）
        center_z: 中心点 Z 坐标（单位：mm）
    
    Returns:
        操作结果消息
    """
    try:
        # 将输入的毫米值转换为文档的默认单位
        radius = _convert_mm_to_document_units(radius)
        center_x = _convert_mm_to_document_units(center_x)
        center_y = _convert_mm_to_document_units(center_y)
        center_z = _convert_mm_to_document_units(center_z)
        
        rootComp = _get_root_component()
        features = rootComp.features
        
        # 在 XZ 平面上创建草图（用于旋转）
        # 如果 center_y 不为 0，需要创建偏移平面
        if abs(center_y) > 1e-9:
            # 在目标 Y 位置创建构造平面
            base_plane = rootComp.xZConstructionPlane
            planes = rootComp.constructionPlanes
            plane_input = planes.createInput()
            offset_value = adsk.core.ValueInput.createByReal(center_y)
            plane_input.setByOffset(base_plane, offset_value)
            sketch_plane = planes.add(plane_input)
            # 在偏移平面上，圆心坐标是 (center_x, 0, center_z)（草图坐标系）
            center_point = adsk.core.Point3D.create(center_x, 0.0, center_z)
        else:
            # center_y 为 0，使用默认 XZ 平面
            sketch_plane = rootComp.xZConstructionPlane
            center_point = adsk.core.Point3D.create(center_x, 0.0, center_z)
        
        # 创建草图
        sketches = rootComp.sketches
        sketch = sketches.add(sketch_plane)
        
        # 绘制半圆（从 -radius 到 +radius 沿 X 轴，高度为 radius）
        # 半圆的起点和终点（在XZ平面上，Y=0）
        # 半圆从底部到顶部，中心在 (center_x, 0, center_z)
        start_point = adsk.core.Point3D.create(center_x - radius, 0.0, center_z)
        end_point = adsk.core.Point3D.create(center_x + radius, 0.0, center_z)
        # 半圆的最高点（在中心上方radius距离）
        center_arc = adsk.core.Point3D.create(center_x, 0.0, center_z + radius)
        
        # 创建圆弧（半圆）
        arcs = sketch.sketchCurves.sketchArcs
        arc = arcs.addByThreePoints(start_point, center_arc, end_point)
        
        # 绘制连接起点和终点的直线（形成封闭轮廓）
        lines = sketch.sketchCurves.sketchLines
        line = lines.addByTwoPoints(start_point, end_point)
        
        # 获取轮廓
        profiles = sketch.profiles
        if profiles.count == 0:
            raise Exception("无法创建半圆轮廓")
        
        profile = profiles.item(0)
        
        # 创建旋转特征
        revolve_features = features.revolveFeatures
        
        # 获取旋转轴（Y 轴）
        axis = rootComp.yConstructionAxis
        
        # 创建旋转输入
        revolve_input = revolve_features.createInput(
            profile,
            axis,
            adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )
        
        # 设置旋转角度为 360 度
        angle_input = adsk.core.ValueInput.createByReal(math.radians(360.0))
        revolve_input.setAngleExtent(False, angle_input)
        
        # 创建旋转特征
        revolve_feature = revolve_features.add(revolve_input)
        
        # 检查旋转是否成功
        if not revolve_feature:
            raise Exception("旋转特征创建失败")
        
        # 获取创建的实体
        if revolve_feature.bodies.count == 0:
            raise Exception("旋转后没有创建实体")
        
        body = revolve_feature.bodies.item(0)
        
        # 为实体的所有边命名
        _name_edges(body)
        
        # 如果需要移动体到正确位置（Y 方向）
        if abs(center_y) > 1e-9:
            # 移动体到指定位置
            move_features = features.moveFeatures
            
            # 创建实体集合
            bodies_collection = adsk.core.ObjectCollection.create()
            bodies_collection.add(body)
            
            # 创建变换矩阵（Y 方向移动）
            transform = adsk.core.Matrix3D.create()
            transform.translation = adsk.core.Vector3D.create(0.0, center_y, 0.0)
            
            # 创建移动输入
            move_feature_input = move_features.createInput(
                bodies_collection,
                transform
            )
            
            # 执行移动操作
            move_feature = move_features.add(move_feature_input)
            
            # 检查移动是否成功
            if not move_feature:
                raise Exception(f"移动实体失败，移动向量: (0, {center_y}, 0)")
        
        return f"已在坐标 ({center_x}, {center_y}, {center_z}) 处创建半径 {radius} 的球体"
    
    except Exception as e:
        error_msg = f"创建球体失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def extrude(profile_name: str, distance: float, direction: str = "Normal") -> str:
    """
    执行拉伸操作
    
    Args:
        profile_name: 要拉伸的草图或轮廓名称
        distance: 拉伸距离（如果为负值则反向拉伸）
        direction: 拉伸方向 ("Normal", "TwoSides", "Symmetric")
    
    Returns:
        操作结果消息
    """
    try:
        if not profile_name or not str(profile_name).strip():
            raise Exception("未提供 profile_name，请先创建草图并指定名称")
        rootComp = _get_root_component()
        
        # 查找草图
        sketches = rootComp.sketches
        sketch = None
        for s in sketches:
            if s.name == profile_name:
                sketch = s
                break
        
        if not sketch:
            raise Exception(f"找不到名为 '{profile_name}' 的草图。请先创建草图并绘制封闭轮廓")
        
        # 获取轮廓
        profiles = sketch.profiles
        if profiles.count == 0:
            raise Exception(f"草图 '{profile_name}' 没有可拉伸的封闭轮廓。请在该草图中绘制闭合图形后再试")
        
        # 使用第一个轮廓
        profile = profiles.item(0)
        
        # 创建拉伸特征
        features = rootComp.features
        extrude_features = features.extrudeFeatures
        
        # 创建拉伸输入
        extrude_input = extrude_features.createInput(
            profile,
            adsk.fusion.FeatureOperations.NewBodyFeatureOperation
        )
        
        # 设置拉伸距离（签名：setDistanceExtent(isSymmetric: bool, distance: ValueInput)）
        distance_input = adsk.core.ValueInput.createByReal(abs(distance))
        extrude_input.setDistanceExtent(False, distance_input)
        
        # 设置拉伸方向
        if direction == "TwoSides":
            extrude_input.setTwoSidesDistanceExtent(
                adsk.core.ValueInput.createByReal(abs(distance) / 2),
                adsk.core.ValueInput.createByReal(abs(distance) / 2)
            )
        elif direction == "Symmetric":
            extrude_input.setSymmetricDistanceExtent(
                adsk.core.ValueInput.createByReal(abs(distance) / 2)
            )
        
        # 创建拉伸特征
        extrude_feature = extrude_features.add(extrude_input)
        
        # 如果创建了新实体，为所有边命名
        if extrude_feature and extrude_feature.bodies.count > 0:
            for i in range(extrude_feature.bodies.count):
                body = extrude_feature.bodies.item(i)
                _name_edges(body)
        
        return f"已拉伸 {profile_name}，距离: {distance}"
    
    except Exception as e:
        # 直接抛出清晰的错误，由上层 HTTP 返回 JSON
        raise Exception(f"拉伸操作失败: {str(e)}")


def revolve(
    profile_name: str,
    axis: str = "Z",
    angle_degrees: float = 360.0,
    operation: Optional[str] = None,
) -> str:
    """
    围绕指定轴对草图轮廓进行旋转。
    """
    try:
        angle_value = float(angle_degrees)
        if angle_value == 0:
            raise Exception("旋转角度不能为 0")

        rootComp = _get_root_component()
        profile = _find_profile(rootComp, profile_name)
        axis_obj = _get_axis(rootComp, axis)

        revolve_features = rootComp.features.revolveFeatures
        revolve_input = revolve_features.createInput(
            profile,
            axis_obj,
            _get_feature_operation(operation),
        )

        angle_input = adsk.core.ValueInput.createByReal(math.radians(angle_value))
        revolve_input.setAngleExtent(False, angle_input)
        revolve_feature = revolve_features.add(revolve_input)

        # 如果创建了新实体，为所有边命名
        if revolve_feature and hasattr(revolve_feature, 'bodies') and revolve_feature.bodies.count > 0:
            for i in range(revolve_feature.bodies.count):
                body = revolve_feature.bodies.item(i)
                _name_edges(body)

        return f"已围绕 {axis.upper()} 轴旋转 {profile_name}，角度 {angle_value}°"
    except Exception as e:
        raise Exception(f"旋转操作失败: {str(e)}")


def sweep(
    profile_name: str,
    path_sketch: str,
    operation: Optional[str] = None,
) -> str:
    """
    沿路径草图对轮廓进行扫掠。
    """
    try:
        if not path_sketch:
            raise Exception("请提供路径草图名称 path_sketch")

        rootComp = _get_root_component()
        profile = _find_profile(rootComp, profile_name)
        path_sk = _find_sketch(rootComp, path_sketch)

        curves = adsk.core.ObjectCollection.create()
        sketch_curves = path_sk.sketchCurves
        for i in range(sketch_curves.count):
            curves.add(sketch_curves.item(i))

        if curves.count == 0:
            raise Exception(f"草图 '{path_sketch}' 中没有可用的路径曲线")

        path = adsk.fusion.Path.create(curves, adsk.fusion.ChainingOptions.connectedChaining)

        sweep_features = rootComp.features.sweepFeatures
        sweep_input = sweep_features.createInput(
            profile,
            path,
            _get_feature_operation(operation),
        )
        sweep_feature = sweep_features.add(sweep_input)

        # 如果创建了新实体，为所有边命名
        if sweep_feature and hasattr(sweep_feature, 'bodies') and sweep_feature.bodies.count > 0:
            for i in range(sweep_feature.bodies.count):
                body = sweep_feature.bodies.item(i)
                _name_edges(body)

        return f"已沿草图 {path_sketch} 扫掠 {profile_name}"
    except Exception as e:
        raise Exception(f"扫掠操作失败: {str(e)}")


def loft(section_profiles: List[str], operation: Optional[str] = None) -> str:
    """
    通过多个截面草图进行放样。
    """
    try:
        if len(section_profiles) < 2:
            raise Exception("放样至少需要两个截面草图")

        rootComp = _get_root_component()
        loft_features = rootComp.features.loftFeatures
        loft_input = loft_features.createInput(_get_feature_operation(operation))

        for profile_name in section_profiles:
            profile = _find_profile(rootComp, profile_name)
            loft_input.loftSections.add(profile)

        loft_feature = loft_features.add(loft_input)
        
        # 如果创建了新实体，为所有边命名
        if loft_feature and hasattr(loft_feature, 'bodies') and loft_feature.bodies.count > 0:
            for i in range(loft_feature.bodies.count):
                body = loft_feature.bodies.item(i)
                _name_edges(body)
        
        return f"已通过 {len(section_profiles)} 个截面完成放样"
    except Exception as e:
        raise Exception(f"放样操作失败: {str(e)}")


def fillet(
    body_name: str,
    radius: float,
    edge_indices: Optional[Iterable[int]] = None,
) -> str:
    """
    对实体边缘添加圆角。
    """
    try:
        radius_value = float(radius)
        if radius_value <= 0:
            raise Exception("圆角半径必须大于 0")

        rootComp = _get_root_component()
        body = _find_body(rootComp, body_name)
        edges = _collect_edges(body, edge_indices)

        fillet_features = rootComp.features.filletFeatures
        fillet_input = fillet_features.createInput()
        fillet_input.addConstantRadiusEdgeSet(
            edges,
            adsk.core.ValueInput.createByReal(radius_value),
            False,
        )
        fillet_features.add(fillet_input)

        return f"已对实体 {body_name} 添加圆角，半径 {radius_value}"
    except Exception as e:
        raise Exception(f"圆角操作失败: {str(e)}")


def chamfer(
    body_name: str,
    distance: float,
    edge_indices: Optional[Iterable[int]] = None,
) -> str:
    """
    对实体边缘添加倒角。
    """
    try:
        distance_value = float(distance)
        if distance_value <= 0:
            raise Exception("倒角距离必须大于 0")

        rootComp = _get_root_component()
        body = _find_body(rootComp, body_name)
        edges = _collect_edges(body, edge_indices)

        chamfer_features = rootComp.features.chamferFeatures
        chamfer_input = chamfer_features.createInput()
        chamfer_input.chamferEdgeSets.addEqualDistanceChamferEdgeSet(
            edges,
            adsk.core.ValueInput.createByReal(distance_value),
        )
        chamfer_features.add(chamfer_input)

        return f"已对实体 {body_name} 添加倒角，距离 {distance_value}"
    except Exception as e:
        raise Exception(f"倒角操作失败: {str(e)}")


def shell(
    body_name: str,
    thickness: float,
    face_indices: Optional[Iterable[int]] = None,
) -> str:
    """
    对实体执行抽壳操作。
    """
    try:
        thickness_value = float(thickness)
        if thickness_value <= 0:
            raise Exception("壳厚必须大于 0")

        rootComp = _get_root_component()
        body = _find_body(rootComp, body_name)

        bodies = adsk.core.ObjectCollection.create()
        bodies.add(body)

        faces = _collect_faces(body, face_indices)

        shell_features = rootComp.features.shellFeatures
        shell_input = shell_features.createInput(bodies)
        if faces.count > 0:
            shell_input.removeFaces = faces
        shell_input.insideThickness = adsk.core.ValueInput.createByReal(thickness_value)
        shell_features.add(shell_input)

        return f"已对实体 {body_name} 执行抽壳操作，壳厚 {thickness_value}"
    except Exception as e:
        raise Exception(f"抽壳操作失败: {str(e)}")


def combine(
    target_body: str,
    tool_bodies: List[str],
    operation: str = "Cut",
    keep_tools: bool = False,
) -> str:
    """
    对多个实体执行布尔运算。
    """
    try:
        if not tool_bodies:
            raise Exception("请至少指定一个工具实体用于布尔运算")

        rootComp = _get_root_component()
        target = _find_body(rootComp, target_body)

        tools = adsk.core.ObjectCollection.create()
        for name in tool_bodies:
            tools.add(_find_body(rootComp, name))

        combine_features = rootComp.features.combineFeatures
        combine_input = combine_features.createInput(
            target,
            tools,
            _get_feature_operation(operation),
        )
        combine_input.isKeepToolBodies = bool(keep_tools)
        combine_features.add(combine_input)

        return f"已对实体 {target_body} 与 {len(tool_bodies)} 个工具实体执行 {operation} 运算"
    except Exception as e:
        raise Exception(f"布尔运算失败: {str(e)}")


def rotate_body(
    body_name: str,
    angle_degrees: float,
    axis: str = "Z",
    center_x: float = 0.0,
    center_y: float = 0.0,
    center_z: float = 0.0,
) -> str:
    """
    旋转已存在的实体。
    
    Args:
        body_name: 实体名称
        angle_degrees: 旋转角度（度）
        axis: 旋转轴 ("X", "Y", "Z")
        center_x: 旋转中心点 X 坐标（可选，默认为 0.0）
        center_y: 旋转中心点 Y 坐标（可选，默认为 0.0）
        center_z: 旋转中心点 Z 坐标（可选，默认为 0.0）
    
    Returns:
        操作结果消息
    """
    try:
        angle_value = float(angle_degrees)
        if angle_value == 0:
            raise Exception("旋转角度不能为 0")
        
        rootComp = _get_root_component()
        body = _find_body(rootComp, body_name)
        
        # 获取旋转轴
        axis_obj = _get_axis(rootComp, axis)
        axis_geometry = axis_obj.geometry
        
        # 创建旋转中心点
        center_point = adsk.core.Point3D.create(center_x, center_y, center_z)
        
        # 创建旋转矩阵
        transform = adsk.core.Matrix3D.create()
        transform.setToRotation(
            math.radians(angle_value),
            axis_geometry,
            center_point
        )
        
        # 创建移动特征
        move_features = rootComp.features.moveFeatures
        move_input = move_features.createInput(
            body,
            transform
        )
        move_features.add(move_input)
        
        return f"已将实体 {body_name} 围绕 {axis.upper()} 轴旋转 {angle_value}°"
    except Exception as e:
        raise Exception(f"旋转实体失败: {str(e)}")


def get_document_content() -> dict:
    """
    获取当前文档的详细内容，包括实体、草图和特征信息。
    
    Returns:
        包含文档详细信息的字典
    """
    try:
        rootComp = _get_root_component()
        design = _get_design()
        
        # 获取所有实体信息
        bodies = []
        for i in range(rootComp.bRepBodies.count):
            body = rootComp.bRepBodies.item(i)
            try:
                # 获取实体的边界框
                bbox = body.boundingBox
                body_info = {
                    "name": body.name or f"Body{i}",
                    "index": i,
                    "volume": body.volume if hasattr(body, 'volume') else None,
                    "area": body.area if hasattr(body, 'area') else None,
                    "faces_count": body.faces.count,
                    "edges_count": body.edges.count,
                }
                
                if bbox:
                    # 计算实体中心（边界框的几何中心）
                    # 中心 = (min + max) / 2
                    center_x_doc = (bbox.minPoint.x + bbox.maxPoint.x) / 2
                    center_y_doc = (bbox.minPoint.y + bbox.maxPoint.y) / 2
                    center_z_doc = (bbox.minPoint.z + bbox.maxPoint.z) / 2
                    
                    # 转换为毫米
                    center_x_mm = _convert_document_units_to_mm(center_x_doc)
                    center_y_mm = _convert_document_units_to_mm(center_y_doc)
                    center_z_mm = _convert_document_units_to_mm(center_z_doc)
                    
                    body_info["bounding_box"] = {
                        "min_x": bbox.minPoint.x,
                        "min_y": bbox.minPoint.y,
                        "min_z": bbox.minPoint.z,
                        "max_x": bbox.maxPoint.x,
                        "max_y": bbox.maxPoint.y,
                        "max_z": bbox.maxPoint.z,
                    }
                    body_info["center"] = {
                        "x": center_x_mm,
                        "y": center_y_mm,
                        "z": center_z_mm,
                    }
                    body_info["size"] = {
                        "width": _convert_document_units_to_mm(bbox.maxPoint.x - bbox.minPoint.x),
                        "height": _convert_document_units_to_mm(bbox.maxPoint.y - bbox.minPoint.y),
                        "depth": _convert_document_units_to_mm(bbox.maxPoint.z - bbox.minPoint.z),
                    }
                else:
                    body_info["bounding_box"] = None
                    body_info["center"] = None
                    body_info["size"] = None
                
                bodies.append(body_info)
            except Exception as e:
                bodies.append({
                    "name": body.name or f"Body{i}",
                    "index": i,
                    "error": str(e)
                })
        
        # 获取所有草图信息
        sketches = []
        for i in range(rootComp.sketches.count):
            sketch = rootComp.sketches.item(i)
            try:
                profiles_count = sketch.profiles.count
                sketch_curves_count = sketch.sketchCurves.count
                sketches.append({
                    "name": sketch.name or f"Sketch{i}",
                    "index": i,
                    "profiles_count": profiles_count,
                    "curves_count": sketch_curves_count,
                    "is_visible": sketch.isVisible,
                })
            except Exception as e:
                sketches.append({
                    "name": sketch.name or f"Sketch{i}",
                    "index": i,
                    "error": str(e)
                })
        
        # 获取所有特征信息
        features = []
        for i in range(rootComp.features.count):
            feature = rootComp.features.item(i)
            try:
                # 尝试多种方法获取特征类型
                feature_type = "Unknown"
                if hasattr(feature, 'classType'):
                    try:
                        feature_type = feature.classType().name
                    except Exception:
                        pass
                if feature_type == "Unknown" and hasattr(feature, 'objectType'):
                    try:
                        feature_type = str(feature.objectType)
                    except Exception:
                        pass
                if feature_type == "Unknown":
                    feature_type = type(feature).__name__
                
                features.append({
                    "name": feature.name or f"Feature{i}",
                    "index": i,
                    "type": feature_type,
                    "is_suppressed": feature.isSuppressed if hasattr(feature, 'isSuppressed') else None,
                })
            except Exception as e:
                features.append({
                    "name": feature.name or f"Feature{i}",
                    "index": i,
                    "error": str(e)
                })
        
        return {
            "bodies": bodies,
            "sketches": sketches,
            "features": features,
            "bodies_count": len(bodies),
            "sketches_count": len(sketches),
            "features_count": len(features),
        }
    except Exception as e:
        raise Exception(f"获取文档内容失败: {str(e)}")


def modify_body_dimensions(
    body_name: str,
    entity_type: str,
    # Box 参数
    width: Optional[float] = None,
    height: Optional[float] = None,
    depth: Optional[float] = None,
    # Cylinder 参数
    radius: Optional[float] = None,
    cylinder_height: Optional[float] = None,
    cylinder_axis: str = "Z",
) -> str:
    """
    修改指定实体的维度。
    
    通过删除旧实体并在相同位置创建新尺寸的实体来实现。
    
    Args:
        body_name: 要修改的实体名称
        entity_type: 实体类型，"box"（长方体）或 "cylinder"（圆柱体）
        width: 长方体的宽度（X 方向尺寸，单位：mm，仅用于 box）
        height: 长方体的高度（Y 方向尺寸，单位：mm，仅用于 box）
        depth: 长方体的深度（Z 方向尺寸，单位：mm，仅用于 box）
        radius: 圆柱体的半径（单位：mm，仅用于 cylinder）
        cylinder_height: 圆柱体的高度（单位：mm，仅用于 cylinder）
        cylinder_axis: 圆柱体的轴线方向（仅用于 cylinder），默认为 "Z"
    
    Returns:
        操作结果消息
    """
    try:
        rootComp = _get_root_component()
        
        # 查找要修改的实体
        body = _find_body(rootComp, body_name)
        
        # 获取实体的边界框和中心点
        bbox = body.boundingBox
        if not bbox:
            raise Exception(f"无法获取实体 '{body_name}' 的边界框信息")
        
        # 计算实体的中心点（已经是文档单位）
        center_x_doc = (bbox.minPoint.x + bbox.maxPoint.x) / 2
        center_y_doc = (bbox.minPoint.y + bbox.maxPoint.y) / 2
        center_z_doc = (bbox.minPoint.z + bbox.maxPoint.z) / 2
        
        # 将文档单位的坐标转换为毫米（因为 create_box 期望 mm 单位）
        center_x = _convert_document_units_to_mm(center_x_doc)
        center_y = _convert_document_units_to_mm(center_y_doc)
        center_z = _convert_document_units_to_mm(center_z_doc)
        
        # 删除旧实体
        body.deleteMe()
        
        # 根据实体类型创建新实体
        entity_type_lower = entity_type.lower()
        if entity_type_lower == "box":
            if width is None or height is None or depth is None:
                raise Exception("修改长方体时需要提供 width、height 和 depth 参数")
            # 单位转换在 create_box 函数内部进行
            if width <= 0 or height <= 0 or depth <= 0:
                raise Exception(f"长方体的尺寸必须大于 0。当前值: width={width}, height={height}, depth={depth}")
            
            # 在相同位置创建新尺寸的长方体（create_box 会进行单位转换）
            result = create_box(width, height, depth, center_x, center_y, center_z)
            return f"已将实体 '{body_name}' 的尺寸修改为 {width}mm x {height}mm x {depth}mm，位置保持不变"
            
        elif entity_type_lower == "cylinder":
            if radius is None or cylinder_height is None:
                raise Exception("修改圆柱体时需要提供 radius 和 cylinder_height 参数")
            # 单位转换在 create_cylinder 函数内部进行
            if radius <= 0 or cylinder_height <= 0:
                raise Exception(f"圆柱体的半径和高度必须大于 0。当前值: radius={radius}, height={cylinder_height}")
            
            # 在相同位置创建新尺寸的圆柱体（create_cylinder 会进行单位转换）
            # center_x, center_y, center_z 已经在上面的 box 分支中转换为 mm
            result = create_cylinder(radius, cylinder_height, center_x, center_y, center_z, cylinder_axis)
            return f"已将实体 '{body_name}' 的尺寸修改为半径 {radius}mm、高度 {cylinder_height}mm，位置保持不变"
        else:
            raise Exception(f"不支持的实体类型: {entity_type}，支持的类型: box/cylinder")
    
    except Exception as e:
        error_msg = f"修改实体维度失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


def delete_body(body_name: str) -> str:
    """
    删除指定的实体。
    
    Args:
        body_name: 要删除的实体名称
    
    Returns:
        操作结果消息
    """
    try:
        rootComp = _get_root_component()
        
        # 查找要删除的实体
        body = _find_body(rootComp, body_name)
        
        # 删除实体
        body.deleteMe()
        
        return f"已成功删除实体 '{body_name}'"
    
    except Exception as e:
        error_msg = f"删除实体失败: {str(e)}"
        logger.error(error_msg, exc_info=True)
        raise Exception(error_msg)


