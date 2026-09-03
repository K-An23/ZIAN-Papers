"""
主题 API 端点集成测试
"""
import pytest
from fastapi.testclient import TestClient


class TestThemeAPI:
    """主题 API 测试"""

    def test_get_themes(self, client: TestClient, populated_db):
        """获取主题列表"""
        resp = client.get("/api/v1/themes")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert isinstance(data, list)
        assert len(data) >= 1

    def test_get_theme_papers(self, client: TestClient, populated_db):
        """获取主题下论文"""
        resp = client.get("/api/v1/themes/Transformer/papers")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert isinstance(data, list)
        assert len(data) >= 1

    def test_get_theme_papers_nonexistent(self, client: TestClient, populated_db):
        """不存在的主题返回空列表"""
        resp = client.get("/api/v1/themes/不存在的主题/papers")
        assert resp.status_code == 200
        assert len(resp.json()["data"]) == 0

    def test_get_theme_statistics(self, client: TestClient, populated_db):
        """获取主题统计"""
        resp = client.get("/api/v1/themes/Transformer/stats")
        assert resp.status_code == 200

    def test_get_theme_relationships(self, client: TestClient, populated_db):
        """获取主题关联图"""
        resp = client.get("/api/v1/themes/relationships")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "nodes" in data or "links" in data or isinstance(data, dict)

    def test_get_theme_groups(self, client: TestClient, populated_db):
        """获取主题分组"""
        resp = client.get("/api/v1/themes/groups")
        assert resp.status_code == 200

    def test_rename_theme_invalid_name(self, client: TestClient, populated_db):
        """重命名主题：非法名称返回 422 验证错误"""
        resp = client.put("/api/v1/themes/TestTheme", json={"new_name": ""})
        assert resp.status_code == 422  # Pydantic 验证拒绝空字符串

    def test_delete_nonexistent_theme(self, client: TestClient, populated_db):
        """删除不存在的主题"""
        resp = client.delete("/api/v1/themes/不存在不存在不存在")
        assert resp.status_code == 200
        assert resp.json()["data"]["affected_papers"] == 0
