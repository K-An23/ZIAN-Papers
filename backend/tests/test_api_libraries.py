"""
自定义论文库 API 端点集成测试
"""
import pytest
from fastapi.testclient import TestClient


class TestLibraryAPI:
    """自定义库 API 测试"""

    def test_create_and_delete_library(self, client: TestClient):
        """创建并删除库"""
        # 创建
        resp = client.post("/api/v1/custom-libraries", json={
            "name": "API Test Lib",
            "description": "Test Description",
        })
        assert resp.status_code == 200
        data = resp.json()["data"]
        lib_id = data["id"]
        assert data["library"]["name"] == "API Test Lib"

        # 删除
        resp = client.delete(f"/api/v1/custom-libraries/{lib_id}")
        assert resp.status_code == 200

    def test_list_libraries(self, client: TestClient):
        """列出所有库"""
        resp = client.get("/api/v1/custom-libraries")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "libraries" in data

    def test_create_duplicate_name(self, client: TestClient):
        """重名创建返回 409"""
        client.post("/api/v1/custom-libraries", json={"name": "Dup Name Lib"})
        resp = client.post("/api/v1/custom-libraries", json={"name": "Dup Name Lib"})
        assert resp.status_code == 409

    def test_update_library(self, client: TestClient):
        """更新库名/描述"""
        create_resp = client.post("/api/v1/custom-libraries", json={"name": "Rename Me"})
        lib_id = create_resp.json()["data"]["id"]

        resp = client.put(f"/api/v1/custom-libraries/{lib_id}", json={
            "name": "Renamed",
            "description": "Updated",
        })
        assert resp.status_code == 200
        assert resp.json()["data"]["name"] == "Renamed"

        client.delete(f"/api/v1/custom-libraries/{lib_id}")

    def test_delete_nonexistent(self, client: TestClient):
        """删除不存在的库返回 404"""
        resp = client.delete("/api/v1/custom-libraries/nonexistent_lib")
        assert resp.status_code == 404


class TestLibraryPaperAPI:
    """库内论文管理 API 测试"""

    @pytest.fixture
    def test_lib_id(self, client: TestClient):
        """创建临时测试库"""
        resp = client.post("/api/v1/custom-libraries", json={"name": "Paper API Test"})
        lib_id = resp.json()["data"]["id"]
        yield lib_id
        client.delete(f"/api/v1/custom-libraries/{lib_id}")

    def test_add_paper(self, client: TestClient, test_lib_id: str):
        """添加论文"""
        resp = client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
            "id": "api_test_001",
            "title": "API Test Paper",
            "authors": "Author",
            "year": 2024,
        })
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_get_papers(self, client: TestClient, test_lib_id: str):
        """获取论文列表"""
        client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
            "id": "api_list_001",
            "title": "List Paper",
        })
        resp = client.get(f"/api/v1/custom-libraries/{test_lib_id}/papers")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["total"] >= 1

    def test_get_papers_with_keywords(self, client: TestClient, test_lib_id: str):
        """关键词搜索"""
        client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
            "id": "api_kw_001", "title": "Machine Learning",
        })
        resp = client.get(f"/api/v1/custom-libraries/{test_lib_id}/papers",
                         params={"keywords": "machine"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["total"] >= 1

    def test_update_paper(self, client: TestClient, test_lib_id: str):
        """更新论文"""
        client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
            "id": "api_upd_001", "title": "Original",
        })
        resp = client.put(
            f"/api/v1/custom-libraries/{test_lib_id}/papers/api_upd_001",
            json={"title": "Updated"},
        )
        assert resp.status_code == 200

    def test_remove_paper(self, client: TestClient, test_lib_id: str):
        """移除论文"""
        client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
            "id": "api_rm_001", "title": "To Remove",
        })
        resp = client.delete(
            f"/api/v1/custom-libraries/{test_lib_id}/papers/api_rm_001"
        )
        assert resp.status_code == 200

    def test_get_papers_nonexistent_lib(self, client: TestClient):
        """不存在的库返回 404"""
        resp = client.get("/api/v1/custom-libraries/nonexistent_lib/papers")
        assert resp.status_code == 404

    def test_add_paper_nonexistent_lib(self, client: TestClient):
        """向不存在的库添加论文返回 404"""
        resp = client.post("/api/v1/custom-libraries/nonexistent_lib/papers", json={
            "title": "Test",
        })
        assert resp.status_code == 404

    def test_pagination(self, client: TestClient, test_lib_id: str):
        """分页"""
        for i in range(12):
            client.post(f"/api/v1/custom-libraries/{test_lib_id}/papers", json={
                "id": f"api_page_{i:03d}",
                "title": f"Page Paper {i}",
            })
        resp = client.get(
            f"/api/v1/custom-libraries/{test_lib_id}/papers",
            params={"page": 1, "pageSize": 9},
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["total"] == 12
        assert len(data["papers"]) == 9
