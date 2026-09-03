"""
异常体系单元测试
验证自定义异常类、错误码、HTTP 状态码、异常处理器
"""
import pytest
from fastapi import Request
from http import HTTPStatus

from app.exceptions import (
    AppException,
    ArxivAPIException,
    DatabaseException,
    DifyAPIException,
    DuplicateException,
    ErrorResponse,
    ExternalServiceException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
    ValidationException,
    app_exception_handler,
    general_exception_handler,
    register_exception_handlers,
)


class TestAppException:
    """AppException 基础异常"""

    def test_default_values(self):
        exc = AppException("Something went wrong")
        assert exc.message == "Something went wrong"
        assert exc.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert exc.code == "INTERNAL_ERROR"
        assert exc.details == {}

    def test_custom_values(self):
        exc = AppException(
            message="Custom error",
            status_code=400,
            code="CUSTOM_ERROR",
            details={"key": "value"},
        )
        assert exc.message == "Custom error"
        assert exc.status_code == 400
        assert exc.code == "CUSTOM_ERROR"
        assert exc.details == {"key": "value"}


class TestNotFoundException:
    """NotFoundException 资源不存在异常"""

    def test_default(self):
        exc = NotFoundException()
        assert exc.status_code == HTTPStatus.NOT_FOUND
        assert "RESOURCE_NOT_FOUND" in exc.code

    def test_with_resource(self):
        exc = NotFoundException(
            message="论文不存在",
            resource_type="Paper",
            resource_id="12345",
        )
        assert exc.status_code == 404
        assert exc.code == "PAPER_NOT_FOUND"
        assert exc.details["resource_id"] == "12345"


class TestValidationException:
    """ValidationException 参数验证异常"""

    def test_default(self):
        exc = ValidationException()
        assert exc.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
        assert exc.code == "VALIDATION_ERROR"

    def test_with_field(self):
        exc = ValidationException(message="标题不能为空", field="title")
        assert exc.status_code == 422
        assert exc.details["field"] == "title"


class TestDatabaseException:
    """DatabaseException 数据库异常"""

    def test_default(self):
        exc = DatabaseException()
        assert exc.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
        assert exc.code == "DATABASE_ERROR"

    def test_with_operation(self):
        exc = DatabaseException(message="查询失败", operation="search")
        assert exc.details["operation"] == "search"


class TestExternalServiceException:
    """外部服务异常"""

    def test_arxiv_exception(self):
        exc = ArxivAPIException(message="ArXiv 限流")
        assert exc.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert exc.code == "ARXIV_ERROR"

    def test_dify_exception(self):
        exc = DifyAPIException(message="Dify 超时")
        assert exc.status_code == HTTPStatus.BAD_GATEWAY
        assert exc.code == "DIFY_ERROR"

    def test_generic_external(self):
        exc = ExternalServiceException(message="外部服务失败", service="Twitter")
        assert exc.code == "TWITTER_ERROR"


class TestDuplicateException:
    """DuplicateException 资源重复异常"""

    def test_default(self):
        exc = DuplicateException()
        assert exc.status_code == HTTPStatus.CONFLICT

    def test_with_identifier(self):
        exc = DuplicateException(
            message="库名称已存在",
            resource_type="Library",
            identifier="my_lib",
        )
        assert exc.status_code == 409
        assert exc.code == "LIBRARY_ALREADY_EXISTS"
        assert exc.details["identifier"] == "my_lib"


class TestAuthExceptions:
    """认证授权异常"""

    def test_unauthorized(self):
        exc = UnauthorizedException()
        assert exc.status_code == HTTPStatus.UNAUTHORIZED
        assert exc.code == "UNAUTHORIZED"

    def test_forbidden(self):
        exc = ForbiddenException()
        assert exc.status_code == HTTPStatus.FORBIDDEN
        assert exc.code == "FORBIDDEN"


class TestErrorResponse:
    """错误响应模型"""

    def test_to_dict_basic(self):
        resp = ErrorResponse(code="TEST_ERROR", message="Test message")
        d = resp.to_dict()
        assert d["success"] is False
        assert d["code"] == "TEST_ERROR"
        assert d["message"] == "Test message"

    def test_to_dict_with_details(self):
        resp = ErrorResponse(
            code="TEST_ERROR",
            message="Test",
            details={"field": "value"},
            request_id="req-123",
        )
        d = resp.to_dict()
        assert d["details"] == {"field": "value"}
        assert d["request_id"] == "req-123"


class TestExceptionHandlers:
    """异常处理器测试"""

    @pytest.mark.asyncio
    async def test_app_exception_handler(self):
        """应用异常处理器返回正确的 JSONResponse"""
        exc = NotFoundException(message="论文不存在", resource_type="Paper", resource_id="123")
        # 构造 mock request
        from unittest.mock import MagicMock

        request = MagicMock(spec=Request)
        request.url.path = "/api/v1/papers/123"
        request.method = "GET"

        response = await app_exception_handler(request, exc)
        assert response.status_code == 404
        import json
        body = json.loads(response.body)
        assert body["success"] is False
        assert body["code"] == "PAPER_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_general_exception_handler(self):
        """通用异常处理器捕获未处理异常"""
        from unittest.mock import MagicMock

        request = MagicMock(spec=Request)
        request.url.path = "/api/v1/test"
        request.method = "GET"
        request.query_params = {}

        exc = RuntimeError("Unexpected error")
        response = await general_exception_handler(request, exc)
        assert response.status_code == 500
        import json
        body = json.loads(response.body)
        assert body["code"] == "INTERNAL_ERROR"


class TestExceptionInheritance:
    """异常继承链验证"""

    def test_all_exceptions_inherit_app(self):
        """所有自定义异常都继承 AppException"""
        exceptions = [
            NotFoundException(),
            ValidationException(),
            DatabaseException(),
            DuplicateException(),
            UnauthorizedException(),
            ForbiddenException(),
            ArxivAPIException(),
            DifyAPIException(),
        ]
        for exc in exceptions:
            assert isinstance(exc, AppException)
