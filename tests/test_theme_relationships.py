"""测试主题关联分析（关系图）功能 — Item 22

验证项：
1. get_theme_relationships() 返回合法的 ThemeRelationshipGraph 结构
2. nodes 和 links 数据一致（边的 source/target 都在 nodes 中）
3. strength 在 0-1 范围内
4. API 端点 GET /api/v1/themes/relationships 可正常响应
"""
import sys
import os

# 添加 backend 目录到 Python 路径
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))

import logging
logging.disable(logging.WARNING)

from app.core.database import db_manager
db_manager.initialize()

from app.services.theme_service import get_theme_service
from app.models.theme import ThemeRelationshipGraph


def test_service_method():
    """测试 service 层 get_theme_relationships"""
    print("=" * 60)
    print("[1] 测试 ThemeService.get_theme_relationships()")
    print("=" * 60)

    service = get_theme_service()
    graph = service.get_theme_relationships()

    assert isinstance(graph, ThemeRelationshipGraph), "返回类型应为 ThemeRelationshipGraph"
    assert hasattr(graph, 'nodes'), "应包含 nodes 字段"
    assert hasattr(graph, 'links'), "应包含 links 字段"

    print(f"  ✅ 返回类型: ThemeRelationshipGraph")
    print(f"  ✅ 节点数: {len(graph.nodes)}")
    print(f"  ✅ 边数: {len(graph.links)}")

    if graph.nodes:
        node = graph.nodes[0]
        print(f"  ✅ 首个节点: name={node.name}, paper_count={node.paper_count}")
        assert node.paper_count > 0, "paper_count 应大于 0"

    if graph.links:
        link = graph.links[0]
        print(f"  ✅ 首条边: {link.source} → {link.target}, strength={link.strength}, co_occurrence={link.co_occurrence}")
        assert 0 <= link.strength <= 1, "strength 应在 0-1 范围"
        assert link.co_occurrence >= 1, "co_occurrence 应 >= 1"

    # 验证边引用的节点都存在于 nodes 中
    node_names = {n.name for n in graph.nodes}
    for link in graph.links:
        assert link.source in node_names, f"边 source '{link.source}' 不在节点列表中"
        assert link.target in node_names, f"边 target '{link.target}' 不在节点列表中"

    print(f"  ✅ 所有边的 source/target 均存在于节点列表中")
    print()

    # 展示部分数据
    print("  --- 前 5 个节点 ---")
    for n in graph.nodes[:5]:
        print(f"    {n.name}: {n.paper_count} 篇")
    print()
    print("  --- 前 5 条边（按共现降序）---")
    for l in graph.links[:5]:
        print(f"    {l.source} ↔ {l.target}: 共现 {l.co_occurrence}, 强度 {l.strength:.4f}")
    print()


def test_api_endpoint():
    """测试 API 端点"""
    print("=" * 60)
    print("[2] 测试 API 端点 GET /api/v1/themes/relationships")
    print("=" * 60)

    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    response = client.get("/api/v1/themes/relationships")

    assert response.status_code == 200, f"HTTP 状态码应为 200, 实际: {response.status_code}"
    body = response.json()
    assert body["success"] is True, "success 应为 True"
    assert "data" in body, "应包含 data 字段"
    assert "nodes" in body["data"], "data 应包含 nodes"
    assert "links" in body["data"], "data 应包含 links"

    data = body["data"]
    print(f"  ✅ HTTP 200, success=True")
    print(f"  ✅ 节点数: {len(data['nodes'])}")
    print(f"  ✅ 边数: {len(data['links'])}")

    if data["nodes"]:
        n = data["nodes"][0]
        print(f"  ✅ 首个节点: {n}")
    if data["links"]:
        l = data["links"][0]
        print(f"  ✅ 首条边: {l}")

    print()


if __name__ == "__main__":
    test_service_method()
    test_api_endpoint()
    print("🎉 全部测试通过！")
