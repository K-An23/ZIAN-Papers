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
        """删除一个完全不存在（既没有论文、也没有登记）的主题：应明确失败而不是静默成功。

        行为变更：此前该接口对不存在的主题返回 success=true + affected_papers=0，
        与"删除一个空主题成功"无法区分；引入预建空主题后必须区分，否则用户会误以为删掉了。
        """
        resp = client.delete("/api/v1/themes/ZZTEST不存在不存在")
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert body["code"] == "DELETE_THEME_FAILED"
        assert body["data"] is None


class TestEmptyThemeRegistry:
    """预建（空）主题：「先把主题/目录建好，之后再往里放论文」"""

    def _create(self, client: TestClient, name: str):
        return client.post("/api/v1/themes", json={"name": name})

    def _names(self, client: TestClient) -> list:
        return [t["name"] for t in client.get("/api/v1/themes").json()["data"]]

    def test_create_empty_theme_appears_with_zero_papers(self, client: TestClient, populated_db):
        """新建主题后立刻出现在主题列表里，且 paper_count=0"""
        resp = self._create(client, "ZZTEST空主题1")
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["data"]["name"] == "ZZTEST空主题1"
        assert body["data"]["paper_count"] == 0

        themes = {t["name"]: t for t in client.get("/api/v1/themes").json()["data"]}
        assert "ZZTEST空主题1" in themes
        assert themes["ZZTEST空主题1"]["paper_count"] == 0

        # 清理
        assert client.delete("/api/v1/themes/ZZTEST空主题1").json()["success"] is True
        assert "ZZTEST空主题1" not in self._names(client)

    def test_create_duplicate_name_rejected(self, client: TestClient, populated_db):
        """重名（已有论文在用 / 已登记过）都要被拒绝"""
        assert self._create(client, "ZZTEST空主题2").json()["success"] is True
        again = self._create(client, "ZZTEST空主题2").json()
        assert again["success"] is False
        assert again["code"] == "CREATE_THEME_FAILED"

        # 已有论文使用的主题名（见 conftest 的 sample_papers）
        used = self._create(client, "Transformer").json()
        assert used["success"] is False

        client.delete("/api/v1/themes/ZZTEST空主题2")

    def test_create_invalid_name(self, client: TestClient, populated_db):
        """空名字被 Pydantic 拒绝；含分隔符 | 的名字被服务层拒绝"""
        assert self._create(client, "").status_code == 422
        bad = self._create(client, "ZZTEST坏|名字").json()
        assert bad["success"] is False
        assert "分隔符" in bad["message"] or "|" in bad["message"]

    def test_empty_theme_rename_then_delete(self, client: TestClient, populated_db):
        """空主题可以重命名（没有论文要改），随后可以删除"""
        assert self._create(client, "ZZTEST空主题3").json()["success"] is True

        renamed = client.put("/api/v1/themes/ZZTEST空主题3", json={"new_name": "ZZTEST空主题3改"}).json()
        assert renamed["success"] is True
        assert renamed["data"]["affected_papers"] == 0
        names = self._names(client)
        assert "ZZTEST空主题3改" in names
        assert "ZZTEST空主题3" not in names

        # 重命名到已登记的名字应被拒绝
        assert self._create(client, "ZZTEST空主题4").json()["success"] is True
        conflict = client.put("/api/v1/themes/ZZTEST空主题4", json={"new_name": "ZZTEST空主题3改"}).json()
        assert conflict["success"] is False
        client.delete("/api/v1/themes/ZZTEST空主题4")

        assert client.delete("/api/v1/themes/ZZTEST空主题3改").json()["success"] is True
        assert "ZZTEST空主题3改" not in self._names(client)

    def test_empty_theme_in_group_tree_and_assignable(self, client: TestClient, populated_db):
        """空主题出现在文件夹树的未分组里，并可移入文件夹（移动后仍在树里）"""
        assert self._create(client, "ZZTEST空主题5").json()["success"] is True
        tree = client.get("/api/v1/themes/groups").json()["data"]
        assert "ZZTEST空主题5" in tree["ungrouped"]

        group = client.post("/api/v1/themes/groups", json={"name": "ZZTEST空主题分组"}).json()["data"]
        moved = client.put(
            "/api/v1/themes/ZZTEST空主题5/group", json={"group_id": group["id"]}
        ).json()
        assert moved["success"] is True
        tree = client.get("/api/v1/themes/groups").json()["data"]
        target = next(g for g in tree["groups"] if g["id"] == group["id"])
        assert "ZZTEST空主题5" in target["theme_names"]

        # 删除该空主题后，分组里也不应残留幽灵名
        assert client.delete("/api/v1/themes/ZZTEST空主题5").json()["success"] is True
        tree = client.get("/api/v1/themes/groups").json()["data"]
        target = next(g for g in tree["groups"] if g["id"] == group["id"])
        assert "ZZTEST空主题5" not in target["theme_names"]
        client.delete(f"/api/v1/themes/groups/{group['id']}")

    def test_assign_unknown_theme_rejected(self, client: TestClient, populated_db):
        """把不存在的主题名移入文件夹应被拒绝（否则会写入永不显示的幽灵名）"""
        group = client.post("/api/v1/themes/groups", json={"name": "ZZTEST幽灵分组"}).json()["data"]
        resp = client.put(
            "/api/v1/themes/ZZTEST根本没这个主题/group", json={"group_id": group["id"]}
        ).json()
        assert resp["success"] is False
        assert resp["code"] == "ASSIGN_THEME_FAILED"
        client.delete(f"/api/v1/themes/groups/{group['id']}")

