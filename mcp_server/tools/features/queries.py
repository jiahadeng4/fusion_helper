"""
查询操作工具。

包含：get_document_content
"""

from __future__ import annotations

import hashlib
import json
from typing import Optional

from fastmcp import FastMCP

from mcp_server.clients import Fusion360Client, Fusion360ClientError

__all__ = ["register"]

# 缓存上次的文档内容哈希值
_last_content_hash: Optional[str] = None


def register(app: FastMCP, client: Fusion360Client) -> None:
    """注册查询操作工具。"""

    @app.tool()
    async def get_document_content() -> str:
        """
        Read current Fusion 360 document content (bodies, sketches, features).
        
        [Important] Call ONCE before specifying entity names!
        When user mentions "实体1" / "实体2" / "实体X" / "草图1" / "草图2":
        1. Call this tool ONCE to get entity/sketch list
        2. Find matching entity/sketch name from results (check "名称:" field)
        3. Use exact name in other tools (e.g., create_entity_relative, modify_body_dimensions)
        4. Don't call again! Reuse the results in the same turn.
        
        [When to Use]
        - User mentions entity/sketch by name/number: "实体1", "实体2", "草图1", "第一个实体"
        - Before calling tools that need entity/sketch names:
          * create_entity_relative (needs base_body_name)
          * modify_body_dimensions (needs body_name)
          * rotate_body (needs body_name)
          * fillet/chamfer/shell (needs body_name)
          * combine (needs target_body and tool_bodies)
          * delete_body (needs body_name)
          * extrude/revolve (needs profile_name)
          * delete_sketch (needs sketch_name)
        
        [When NOT to Use]
        - ❌ User says "创建一个长方体" (no entity name mentioned) → use create_box directly, no need to call this
        - ❌ User says "创建一个圆柱体" (no entity name mentioned) → use create_cylinder directly, no need to call this
        - ❌ Already called in this turn → reuse previous results, don't call again
        
        [Returns]
        - Bodies: name, volume, area, bounding box, face/edge count
        - Sketches: name, profile/curve count, visibility
        - Features: name, type, suppressed status
        
        [Name Matching]
        - User says "实体1" → find name containing "1" or first entity (from "名称: 实体1" field)
        - User says "第一个实体" → use first entity in list
        - User says "最后一个实体" → use last entity in list
        - Extract exact name from "名称: XXX" field in results
        
        [Note]
        - Returns structured text with all document objects
        - If content unchanged since last call, returns brief message only
        - Call ONCE per turn, reuse results for all entity name lookups
        - This tool is for getting entity/sketch names, not for creating entities
        """
        global _last_content_hash
        
        try:
            result = await client.request("/api/document/content", method="GET")
            
            if not result.get("success", False):
                error = result.get("error", "未知错误")
                return f"获取文档内容失败: {error}"
            
            # 计算当前内容的哈希值（排除 success 字段）
            content_for_hash = {
                "bodies": result.get("bodies", []),
                "sketches": result.get("sketches", []),
                "features": result.get("features", []),
                "bodies_count": result.get("bodies_count", 0),
                "sketches_count": result.get("sketches_count", 0),
                "features_count": result.get("features_count", 0),
            }
            content_json = json.dumps(content_for_hash, sort_keys=True, ensure_ascii=False)
            current_hash = hashlib.md5(content_json.encode('utf-8')).hexdigest()
            
            # 如果内容与上次相同，返回简短提示
            if _last_content_hash == current_hash:
                bodies_count = result.get("bodies_count", 0)
                sketches_count = result.get("sketches_count", 0)
                features_count = result.get("features_count", 0)
                return f"文档内容未变化（实体: {bodies_count}, 草图: {sketches_count}, 特征: {features_count}）"
            
            # 更新缓存哈希值
            _last_content_hash = current_hash
            
            # 格式化输出
            output_lines = []
            output_lines.append("=== Fusion 360 文档内容 ===\n")
            
            # 实体信息
            bodies = result.get("bodies", [])
            bodies_count = result.get("bodies_count", 0)
            output_lines.append(f"实体数量: {bodies_count}")
            for i, body in enumerate(bodies, 1):
                output_lines.append(f"\n实体 {i}:")
                output_lines.append(f"  名称: {body.get('name', 'N/A')}")
                if "error" in body:
                    output_lines.append(f"  错误: {body['error']}")
                else:
                    if body.get("volume") is not None:
                        output_lines.append(f"  体积: {body['volume']:.2f}")
                    if body.get("area") is not None:
                        output_lines.append(f"  面积: {body['area']:.2f}")
                    # 显示实体中心坐标（重要信息）
                    center = body.get("center")
                    if center:
                        output_lines.append(f"  中心坐标: ({center['x']:.2f}, {center['y']:.2f}, {center['z']:.2f}) mm")
                    # 显示实体尺寸
                    size = body.get("size")
                    if size:
                        output_lines.append(f"  尺寸: 长{size['width']:.2f}mm × 宽{size['height']:.2f}mm × 高{size['depth']:.2f}mm")
                    bbox = body.get("bounding_box")
                    if bbox:
                        output_lines.append(f"  边界框: X[{bbox['min_x']:.2f}, {bbox['max_x']:.2f}], "
                                          f"Y[{bbox['min_y']:.2f}, {bbox['max_y']:.2f}], "
                                          f"Z[{bbox['min_z']:.2f}, {bbox['max_z']:.2f}]")
                    output_lines.append(f"  面数: {body.get('faces_count', 0)}")
                    output_lines.append(f"  边数: {body.get('edges_count', 0)}")
            
            # 草图信息
            sketches = result.get("sketches", [])
            sketches_count = result.get("sketches_count", 0)
            output_lines.append(f"\n\n草图数量: {sketches_count}")
            for i, sketch in enumerate(sketches, 1):
                output_lines.append(f"\n草图 {i}:")
                output_lines.append(f"  名称: {sketch.get('name', 'N/A')}")
                if "error" in sketch:
                    output_lines.append(f"  错误: {sketch['error']}")
                else:
                    output_lines.append(f"  轮廓数: {sketch.get('profiles_count', 0)}")
                    output_lines.append(f"  曲线数: {sketch.get('curves_count', 0)}")
                    output_lines.append(f"  可见: {'是' if sketch.get('is_visible', False) else '否'}")
            
            # 特征信息
            features = result.get("features", [])
            features_count = result.get("features_count", 0)
            output_lines.append(f"\n\n特征数量: {features_count}")
            for i, feature in enumerate(features, 1):
                output_lines.append(f"\n特征 {i}:")
                output_lines.append(f"  名称: {feature.get('name', 'N/A')}")
                if "error" in feature:
                    output_lines.append(f"  错误: {feature['error']}")
                else:
                    output_lines.append(f"  类型: {feature.get('type', 'N/A')}")
                    if feature.get("is_suppressed") is not None:
                        output_lines.append(f"  已抑制: {'是' if feature['is_suppressed'] else '否'}")
            
            return "\n".join(output_lines)
        except Fusion360ClientError as exc:
            raise RuntimeError(str(exc)) from exc

