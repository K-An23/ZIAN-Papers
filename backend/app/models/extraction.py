"""
提取相关 Pydantic 模型
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class ExtractionBase(BaseModel):
    """提取基础模型"""

    paper_id: str = Field(..., description="论文ID")
    paper_title: str = Field(..., description="论文标题")


class ExtractionCreate(ExtractionBase):
    """创建提取请求"""

    general_phenomena: List[str] = Field(default_factory=list, description="实验现象列表")
    problem_solutions: Dict[str, str] = Field(
        default_factory=dict, description="问题-解决方案字典"
    )
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="额外元数据")


class PaperExtraction(BaseModel):
    """论文提取结果"""

    model_config = {"from_attributes": True}

    paper_id: str = Field(description="论文ID")
    metadata_json: Optional[str] = Field(default=None, description="元数据JSON")
    core_question: Optional[str] = Field(default=None, description="核心问题")
    general_phenomena: Optional[str] = Field(default=None, description="实验现象")
    method_solutions_json: Optional[str] = Field(default=None, description="方法-解决方案JSON")
    raw_summary_output: Optional[str] = Field(default=None, description="原始总结输出")
    raw_method_output: Optional[str] = Field(default=None, description="原始方法输出")
    extraction_status: str = Field(default="pending", description="提取状态")
    extraction_error: Optional[str] = Field(default=None, description="提取错误")


class PhenomenonBase(BaseModel):
    """实验现象基础模型"""

    content: str = Field(..., min_length=1, description="现象内容")


class PhenomenonCreate(PhenomenonBase):
    """创建实验现象请求"""

    paper_ids: Optional[List[str]] = Field(default=None, description="相关论文ID列表")
    paper_titles: Optional[List[str]] = Field(default=None, description="相关论文标题列表")


class PhenomenonUpdate(BaseModel):
    """更新实验现象请求"""

    content: Optional[str] = Field(default=None, min_length=1)
    paper_ids: Optional[List[str]] = Field(default=None)
    paper_titles: Optional[List[str]] = Field(default=None)


class Phenomenon(PhenomenonBase):
    """实验现象模型"""

    model_config = {"from_attributes": True}

    id: int = Field(description="现象ID")
    paper_ids: Optional[str] = Field(default=None, description="相关论文IDs（逗号分隔）")
    paper_titles: Optional[str] = Field(default=None, description="相关论文标题")
    source: str = Field(default="auto", description="来源: auto, manual")
    created_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)

    @field_validator("paper_ids", mode="before")
    @classmethod
    def validate_paper_ids(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, list):
            return ",".join(str(x) for x in v)
        return str(v)


class PhenomenonMergeRequest(BaseModel):
    """合并实验现象请求"""

    source_id: int = Field(..., gt=0, description="源现象ID")
    target_id: int = Field(..., gt=0, description="目标现象ID")


class ProblemSolutionBase(BaseModel):
    """问题-解决方案基础模型"""

    problem: str = Field(..., min_length=1, description="问题描述")


class ProblemSolutionCreate(ProblemSolutionBase):
    """创建问题-解决方案请求"""

    solutions: Dict[str, Any] = Field(
        default_factory=dict, description="解决方案字典 {paper_id: {solution, title}}"
    )


class ProblemSolutionUpdate(BaseModel):
    """更新问题-解决方案请求"""

    problem: Optional[str] = Field(default=None, min_length=1)
    solutions: Optional[Dict[str, Any]] = Field(default=None)
    status: Optional[str] = Field(default=None, description="状态: open / in_progress / resolved")


class ProblemSolution(ProblemSolutionBase):
    """问题-解决方案模型"""

    model_config = {"from_attributes": True}

    id: int = Field(description="记录ID")
    solutions: str = Field(description="解决方案JSON字符串")
    paper_ids: Optional[str] = Field(default=None, description="关联论文ID（逗号分隔）")
    paper_titles: Optional[str] = Field(default=None, description="关联论文标题（逗号分隔，与 paper_ids 对齐）")
    source: str = Field(default="auto", description="来源: auto, manual")
    status: str = Field(default="open", description="状态: open / in_progress / resolved")
    created_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)


class ProblemSolutionMergeRequest(BaseModel):
    """合并问题-解决方案请求"""

    source_id: int = Field(..., gt=0, description="源记录ID")
    target_id: int = Field(..., gt=0, description="目标记录ID")


class ThemeAnalysis(BaseModel):
    """主题分析模型"""

    model_config = {"from_attributes": True}

    id: int = Field(description="分析ID")
    theme: str = Field(description="主题名称")
    analysis_content: str = Field(description="分析内容")
    created_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)


class ExtractionResult(BaseModel):
    """提取结果（用于发布到全局数据库）"""

    paper_id: str = Field(..., description="论文ID")
    paper_title: str = Field(..., description="论文标题")
    general_phenomena: List[str] = Field(default_factory=list, description="实验现象列表")
    problem_solutions: Dict[str, str] = Field(
        default_factory=dict, description="问题-解决方案字典"
    )


class ExtractPaperRequest(BaseModel):
    """提取单篇论文请求"""

    paper_id: str = Field(..., description="论文ID")
    conference: str = Field(..., description="会议/数据库名")
    title: str = Field(..., description="论文标题")
    summary: str = Field(..., description="论文总结/摘要")
    pdf_url: str = Field(..., description="PDF链接")
    api_profile_id: Optional[str] = Field(default=None, description="复用的总结 API 档案 ID；缺省时读取论文已保存的总结配置")
    model_name: Optional[str] = Field(default=None, description="复用的总结模型；缺省时读取论文已保存的总结配置")


class BatchExtractRequest(BaseModel):
    """批量提取请求"""

    theme: str = Field(..., min_length=1, description="主题名称")
    paper_ids: Optional[List[str]] = Field(default=None, description="指定论文ID列表（为空则提取该主题所有论文）")


class ExtractManualContentRequest(BaseModel):
    """保存手动编辑内容请求"""

    paper_id: str = Field(..., description="论文ID")
    conference: str = Field(..., description="会议/数据库名")
    manual_phenomena: str = Field(default="", description="手动编辑的实验现象（每行一个）")
    manual_solutions: str = Field(default="", description="手动编辑的问题-解决方案（JSON格式）")


class PublishManualRequest(BaseModel):
    """发布手动编辑内容请求"""

    paper_id: str = Field(..., description="论文ID")
    paper_title: str = Field(..., description="论文标题")
    conference: str = Field(..., description="会议/数据库名")
    manual_phenomena: str = Field(default="", description="手动编辑的实验现象")
    manual_solutions: str = Field(default="", description="手动编辑的问题-解决方案（JSON）")
    force: bool = Field(default=False, description="是否强制覆盖已存在记录")


class CheckPublishedResponse(BaseModel):
    """检查论文是否已发布响应"""

    published: bool = Field(description="是否已发布")
    count: int = Field(description="相关记录数")
    phenomena_count: int = Field(description="实验现象记录数")
    solutions_count: int = Field(description="解决方案记录数")


class PaperPhenomenonBrief(BaseModel):
    """论文关联的现象简要信息"""

    id: int = Field(description="现象ID")
    content: str = Field(description="现象内容")
    source: str = Field(default="auto", description="来源")


class PaperSolutionBrief(BaseModel):
    """论文关联的解决方案简要信息"""

    id: int = Field(description="记录ID")
    problem: str = Field(description="问题描述")
    solution: str = Field(default="", description="解决方案内容")


class PaperExtractionSummary(BaseModel):
    """论文关联的提取结果汇总（供搜索结果卡片展示）"""

    paper_id: str = Field(description="论文ID")
    phenomena: List[PaperPhenomenonBrief] = Field(default_factory=list, description="相关现象列表")
    solutions: List[PaperSolutionBrief] = Field(default_factory=list, description="相关解决方案列表")
    phenomena_count: int = Field(default=0, description="现象数量")
    solutions_count: int = Field(default=0, description="解决方案数量")
