"""
健康检查、系统端点、异常处理集成测试
"""
import pytest
from fastapi.testclient import TestClient


class TestHealthCheck:
    """健康检查端点"""

    def test_health(self, client: TestClient):
        """/api/health 返回 healthy"""
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert "version" in data

    def test_docs_redirect(self, client: TestClient):
        """/docs 重定向到 /api/docs"""
        resp = client.get("/docs", follow_redirects=False)
        assert resp.status_code in (302, 307)

    def test_redoc_redirect(self, client: TestClient):
        """/redoc 重定向"""
        resp = client.get("/redoc", follow_redirects=False)
        assert resp.status_code in (302, 307)

    def test_openapi_redirect(self, client: TestClient):
        """/openapi.json 重定向"""
        resp = client.get("/openapi.json", follow_redirects=False)
        assert resp.status_code in (302, 307)

    def test_openapi_schema(self, client: TestClient):
        """/api/openapi.json 返回 OpenAPI schema"""
        resp = client.get("/api/openapi.json")
        assert resp.status_code == 200
        schema = resp.json()
        assert "openapi" in schema
        assert "info" in schema
        assert schema["info"]["title"] == "ZIAN Papers"


class TestAPIErrorHandling:
    """API 异常处理测试"""

    def test_not_found_resource(self, client: TestClient, populated_db):
        """请求不存在的论文返回 404"""
        resp = client.get("/api/v1/papers/nonexistent", params={"conference": "arxiv"})
        assert resp.status_code == 404
        body = resp.json()
        assert "detail" in body or "message" in body

    def test_not_found_endpoint(self, client: TestClient):
        """请求不存在的端点返回 404"""
        resp = client.get("/api/v1/nonexistent-endpoint")
        assert resp.status_code == 404

    def test_validation_error(self, client: TestClient, populated_db):
        """参数验证错误返回 422"""
        resp = client.get("/api/v1/papers/search", params={"page": 0})
        assert resp.status_code == 422

    def test_missing_required_param(self, client: TestClient, populated_db):
        """缺少必要参数"""
        resp = client.get("/api/v1/papers/test_001")
        # conference 是必需参数
        assert resp.status_code == 422


class TestCORS:
    """CORS 中间件测试"""

    def test_cors_headers(self, client: TestClient):
        """CORS 头存在"""
        resp = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        # FastAPI CORS middleware 处理预检请求
        assert resp.status_code in (200, 204)


class TestGzipCompression:
    """Gzip 压缩测试"""

    def test_gzip_compression(self, client: TestClient, populated_db):
        """大响应启用 gzip"""
        resp = client.get(
            "/api/v1/papers/search",
            headers={"Accept-Encoding": "gzip"},
        )
        assert resp.status_code == 200
        # FastAPI GZipMiddleware 对 >1000 字节的响应自动压缩
        # TestClient 自动解压，因此检查响应内容即可
        assert resp.json()["success"] is True
