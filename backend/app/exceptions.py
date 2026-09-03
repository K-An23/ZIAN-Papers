"""
自定义异常类和全局异常处理
"""
from http import HTTPStatus
from typing import Any, Dict, List, Optional, Union

from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger


class AppException(Exception):
    """应用基础异常"""

    def __init__(
        self,
        message: str,
        status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR,
        code: str = "INTERNAL_ERROR",
        details: Optional[Dict[str, Any]] = None,
    ):
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}
        super().__init__(self.message)


class NotFoundException(AppException):
    """资源不存在异常"""

    def __init__(
        self,
        message: str = "资源不存在",
        resource_type: str = "Resource",
        resource_id: Optional[str] = None,
    ):
        details = {}
        if resource_id:
            details["resource_id"] = resource_id
        super().__init__(
            message=message,
            status_code=HTTPStatus.NOT_FOUND,
            code=f"{resource_type.upper()}_NOT_FOUND",
            details=details,
        )


class ValidationException(AppException):
    """参数验证异常"""

    def __init__(
        self,
        message: str = "参数验证失败",
        field: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        error_details = details or {}
        if field:
            error_details["field"] = field
        super().__init__(
            message=message,
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            details=error_details,
        )


class DatabaseException(AppException):
    """数据库操作异常"""

    def __init__(
        self,
        message: str = "数据库操作失败",
        operation: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        error_details = details or {}
        if operation:
            error_details["operation"] = operation
        super().__init__(
            message=message,
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
            code="DATABASE_ERROR",
            details=error_details,
        )


class ExternalServiceException(AppException):
    """外部服务调用异常"""

    def __init__(
        self,
        message: str = "外部服务调用失败",
        service: str = "ExternalService",
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            status_code=HTTPStatus.BAD_GATEWAY,
            code=f"{service.upper()}_ERROR",
            details=details or {},
        )


class ArxivAPIException(ExternalServiceException):
    """ArXiv API 调用异常"""

    def __init__(
        self,
        message: str = "ArXiv API 调用失败",
        details: Optional[Dict[str, Any]] = None,
        status_code: int = HTTPStatus.SERVICE_UNAVAILABLE,
    ):
        # arXiv 限流与暂时不可达均应明确反馈给前端，而非笼统返回 502。
        AppException.__init__(
            self,
            message=message,
            status_code=status_code,
            code="ARXIV_ERROR",
            details=details,
        )


class DifyAPIException(ExternalServiceException):
    """Dify API 调用异常"""

    def __init__(
        self,
        message: str = "Dify API 调用失败",
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            service="DIFY",
            details=details,
        )


class DuplicateException(AppException):
    """资源重复异常"""

    def __init__(
        self,
        message: str = "资源已存在",
        resource_type: str = "Resource",
        identifier: Optional[str] = None,
    ):
        details = {}
        if identifier:
            details["identifier"] = identifier
        super().__init__(
            message=message,
            status_code=HTTPStatus.CONFLICT,
            code=f"{resource_type.upper()}_ALREADY_EXISTS",
            details=details,
        )


class UnauthorizedException(AppException):
    """未授权异常"""

    def __init__(
        self,
        message: str = "未授权访问",
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            status_code=HTTPStatus.UNAUTHORIZED,
            code="UNAUTHORIZED",
            details=details or {},
        )


class ForbiddenException(AppException):
    """禁止访问异常"""

    def __init__(
        self,
        message: str = "禁止访问",
        details: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            status_code=HTTPStatus.FORBIDDEN,
            code="FORBIDDEN",
            details=details or {},
        )


# 异常响应模型
class ErrorResponse:
    """错误响应结构"""

    def __init__(
        self,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ):
        self.code = code
        self.message = message
        self.details = details or {}
        self.request_id = request_id

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "success": False,
            "code": self.code,
            "message": self.message,
        }
        if self.details:
            result["details"] = self.details
        if self.request_id:
            result["request_id"] = self.request_id
        return result


# 全局异常处理器
async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    """处理应用自定义异常"""
    logger.warning(
        f"AppException: {exc.code} - {exc.message} "
        f"(path: {request.url.path}, method: {request.method})"
    )

    error_response = ErrorResponse(
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )

    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.to_dict(),
    )


async def validation_exception_handler(request: Request, exc: ValidationException) -> JSONResponse:
    """处理验证异常"""
    return await app_exception_handler(request, exc)


async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """处理未捕获的异常"""
    logger.exception(f"Unhandled exception: {exc}")

    error_response = ErrorResponse(
        code="INTERNAL_ERROR",
        message="服务器内部错误",
        details={} if not "debug" in str(request.query_params) else {"error": str(exc)},
    )

    return JSONResponse(
        status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
        content=error_response.to_dict(),
    )


# 注册异常处理器
def register_exception_handlers(app: Any) -> None:
    """注册所有异常处理器"""
    app.add_exception_handler(AppException, app_exception_handler)
    app.add_exception_handler(ValidationException, validation_exception_handler)
    app.add_exception_handler(Exception, general_exception_handler)
