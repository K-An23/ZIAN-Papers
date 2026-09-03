"""
自定义论文库相关 Pydantic 模型
"""
from typing import Optional

from pydantic import BaseModel, Field


class LibraryCreate(BaseModel):
    """创建自定义论文库请求"""

    name: str = Field(..., min_length=1, max_length=200, description="库名称")
    description: str = Field(default="", max_length=1000, description="库描述")


class LibraryUpdate(BaseModel):
    """更新自定义论文库请求"""

    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)


class LibraryInfo(BaseModel):
    """自定义论文库信息"""

    id: str = Field(description="库ID")
    name: str = Field(description="库名称")
    description: str = Field(default="", description="库描述")
    created_at: Optional[str] = Field(default=None, description="创建时间")
    updated_at: Optional[str] = Field(default=None, description="更新时间")
    paper_count: int = Field(default=0, description="论文数量")


class LibraryPaperCreate(BaseModel):
    """向自定义库添加论文请求"""

    id: Optional[str] = Field(default=None, description="论文ID（不传则自动生成）")
    title: str = Field(..., min_length=1, max_length=1000, description="标题")
    authors: Optional[str] = Field(default=None, description="作者")
    abstract: Optional[str] = Field(default=None, description="摘要")
    pdf_url: Optional[str] = Field(default=None, description="PDF链接")
    year: Optional[int] = Field(default=None, ge=1900, le=2100, description="年份")
    conference: Optional[str] = Field(default=None, description="会议/期刊名称")
    summary: Optional[str] = Field(default=None, description="总结")
    theme: Optional[str] = Field(default=None, description="主题")


class LibraryPaperUpdate(BaseModel):
    """更新自定义库内单篇论文请求"""

    title: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    authors: Optional[str] = Field(default=None)
    abstract: Optional[str] = Field(default=None)
    pdf_url: Optional[str] = Field(default=None)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    conference: Optional[str] = Field(default=None)
    summary: Optional[str] = Field(default=None)
    theme: Optional[str] = Field(default=None)
