"""
通用 Pydantic 模型
"""
from typing import Any, Dict, Generic, List, Optional, TypeVar

from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")


class PageParams(BaseModel):
    """分页参数"""

    page: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页数量")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class Pagination(BaseModel):
    """分页信息"""

    page: int = Field(description="当前页码")
    size: int = Field(description="每页数量")
    total: int = Field(description="总数量")
    pages: int = Field(description="总页数")

    @field_validator("pages", mode="before")
    @classmethod
    def calculate_pages(cls, v: int, info) -> int:
        if v == 0:
            data = info.data
            total = data.get("total", 0)
            size = data.get("size", 10)
            return (total + size - 1) // size if size > 0 else 0
        return v


class ErrorDetail(BaseModel):
    """错误详情"""

    code: str = Field(description="错误代码")
    message: str = Field(description="错误信息")
    details: Optional[Dict[str, Any]] = Field(default=None, description="额外详情")


class APIResponse(BaseModel, Generic[T]):
    """标准 API 响应"""

    success: bool = Field(default=True, description="是否成功")
    code: str = Field(default="SUCCESS", description="响应代码")
    message: str = Field(default="操作成功", description="响应消息")
    data: Optional[T] = Field(default=None, description="响应数据")


class ListResponse(BaseModel, Generic[T]):
    """列表响应"""

    items: List[T] = Field(description="列表数据")
    pagination: Pagination = Field(description="分页信息")


class SearchParams(BaseModel):
    """搜索参数基类"""

    q: Optional[str] = Field(default=None, description="搜索关键词")
    sort_by: Optional[str] = Field(default=None, description="排序字段")
    sort_order: str = Field(default="desc", pattern="^(asc|desc)$")


class DateRangeParams(BaseModel):
    """日期范围参数"""

    start_date: Optional[str] = Field(default=None, description="开始日期 (YYYY-MM-DD)")
    end_date: Optional[str] = Field(default=None, description="结束日期 (YYYY-MM-DD)")


# 通用 ID 响应
class IDResponse(BaseModel):
    """ID 响应"""

    id: str = Field(description="对象ID")


# 批量操作结果
class BatchOperationResult(BaseModel):
    """批量操作结果"""

    total: int = Field(description="总数")
    success: int = Field(description="成功数")
    failed: int = Field(description="失败数")
    errors: List[Dict[str, Any]] = Field(default_factory=list, description="错误详情")
