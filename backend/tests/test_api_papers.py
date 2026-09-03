"""
论文 API 端点集成测试
使用 FastAPI TestClient 验证 HTTP 层
"""
import pytest
from fastapi.testclient import TestClient


class TestPaperLibraries:
    """论文库列表 API"""

    def test_get_libraries(self, client: TestClient, populated_db):
        """获取论文库列表"""
        resp = client.get("/api/v1/papers/libraries")
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert isinstance(data["data"], list)
        lib_ids = [lib["id"] for lib in data["data"]]
        assert "arxiv" in lib_ids

    def test_libraries_have_metadata(self, client: TestClient, populated_db):
        """库元数据完整"""
        resp = client.get("/api/v1/papers/libraries")
        libs = resp.json()["data"]
        for lib in libs:
            assert "id" in lib
            assert "name" in lib
            assert "paper_count" in lib
            assert "years" in lib


class TestPaperSearch:
    """论文搜索 API"""

    def test_search_no_query(self, client: TestClient, populated_db):
        """无关键词搜索"""
        resp = client.get("/api/v1/papers/search", params={"page": 1, "size": 10})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["pagination"]["total"] >= 3
        assert len(data["items"]) <= 10

    def test_search_with_keyword(self, client: TestClient, populated_db):
        """关键词搜索"""
        resp = client.get("/api/v1/papers/search", params={"q": "attention"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["pagination"]["total"] >= 1

    def test_search_with_conference(self, client: TestClient, populated_db):
        """按会议搜索"""
        resp = client.get("/api/v1/papers/search", params={"conference": "arxiv"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["pagination"]["total"] >= 1

    def test_search_with_year(self, client: TestClient, populated_db):
        """按年份搜索"""
        resp = client.get("/api/v1/papers/search", params={"year": 2023})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["pagination"]["total"] >= 1
        for item in data["items"]:
            assert item["year"] == 2023

    def test_search_pagination(self, client: TestClient, populated_db):
        """分页"""
        resp = client.get("/api/v1/papers/search", params={"page": 1, "size": 2})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert len(data["items"]) <= 2
        assert data["pagination"]["page"] == 1
        assert data["pagination"]["size"] == 2

    def test_search_invalid_page(self, client: TestClient, populated_db):
        """非法页码"""
        resp = client.get("/api/v1/papers/search", params={"page": 0})
        assert resp.status_code == 422

    def test_search_invalid_size(self, client: TestClient, populated_db):
        """非法分页大小"""
        resp = client.get("/api/v1/papers/search", params={"size": 0})
        assert resp.status_code == 422

    def test_search_sort_by_title(self, client: TestClient, populated_db):
        """按标题排序"""
        resp = client.get("/api/v1/papers/search", params={"sort_by": "title"})
        assert resp.status_code == 200

    def test_search_no_results(self, client: TestClient, populated_db):
        """无结果搜索"""
        resp = client.get("/api/v1/papers/search", params={"q": "zzz_nonexistent_zzz"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["pagination"]["total"] == 0
        assert len(data["items"]) == 0


class TestPaperDetail:
    """论文详情 API"""

    def test_get_paper(self, client: TestClient, populated_db):
        """获取论文详情"""
        resp = client.get("/api/v1/papers/test_001", params={"conference": "arxiv"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["id"] == "test_001"
        assert data["title"] == "Attention Is All You Need"

    def test_get_paper_not_found(self, client: TestClient, populated_db):
        """论文不存在"""
        resp = client.get("/api/v1/papers/nonexistent", params={"conference": "arxiv"})
        assert resp.status_code == 404

    def test_get_paper_wrong_db(self, client: TestClient, populated_db):
        """数据库不存在"""
        resp = client.get("/api/v1/papers/test_001", params={"conference": "nonexistent"})
        assert resp.status_code == 404


class TestPaperUpdate:
    """论文更新 API"""

    def test_update_paper(self, client: TestClient, populated_db):
        """更新论文"""
        resp = client.put(
            "/api/v1/papers/test_001",
            params={"conference": "arxiv"},
            json={"title": "Updated Title"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["title"] == "Updated Title"

    def test_update_summary(self, client: TestClient, populated_db):
        """更新总结"""
        resp = client.patch(
            "/api/v1/papers/test_001/summary",
            params={"conference": "arxiv"},
            json={"summary": "New Summary"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_delete_summary(self, client: TestClient, populated_db):
        """删除总结"""
        resp = client.delete(
            "/api/v1/papers/test_001/summary",
            params={"conference": "arxiv"},
        )
        assert resp.status_code == 200

    def test_update_theme(self, client: TestClient, populated_db):
        """更新主题"""
        resp = client.patch(
            "/api/v1/papers/test_001/theme",
            params={"conference": "arxiv"},
            json={"theme": "新主题"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestPaperStatistics:
    """论文统计 API"""

    def test_get_statistics(self, client: TestClient, populated_db):
        """获取统计"""
        resp = client.get("/api/v1/papers/stats/overview")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["total_count"] >= 3
        assert isinstance(data["by_year"], dict)
        assert isinstance(data["by_conference"], dict)
        assert isinstance(data["by_theme"], dict)


class TestSummaryStatus:
    """总结服务状态 API"""

    def test_get_summary_status(self, client: TestClient, populated_db):
        """获取 LLM 状态"""
        resp = client.get("/api/v1/papers/summary/status")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "configured" in data
