"""
论文相关 Pydantic 模型
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from app.models.common import PageParams, SearchParams


class PaperBase(BaseModel):
    """论文基础模型"""

    title: str = Field(..., min_length=1, max_length=1000, description="论文标题")
    authors: Optional[str] = Field(default=None, description="作者列表")
    abstract: Optional[str] = Field(default=None, description="摘要")
    pdf_url: Optional[str] = Field(default=None, description="PDF链接")
    year: Optional[int] = Field(default=None, ge=1900, le=2100, description="发表年份")
    conference: Optional[str] = Field(default=None, description="会议/期刊名称")
    keywords: Optional[str] = Field(default=None, description="关键词")


class PaperCreate(PaperBase):
    """创建论文请求"""

    id: Optional[str] = Field(default=None, description="论文ID（可选，不传则自动生成）")
    theme: Optional[str] = Field(default=None, description="主题")
    summary: Optional[str] = Field(default=None, description="总结")
    published_date: Optional[str] = Field(default=None, description="发布日期")


class PaperUpdate(BaseModel):
    """更新论文请求"""

    title: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    authors: Optional[str] = Field(default=None)
    abstract: Optional[str] = Field(default=None)
    pdf_url: Optional[str] = Field(default=None)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    conference: Optional[str] = Field(default=None)
    theme: Optional[str] = Field(default=None)
    summary: Optional[str] = Field(default=None)
    keywords: Optional[str] = Field(default=None)
    # 以下为论文提取结果字段，供主题详情页“提取结果”标签页编辑保存使用。
    extraction_status: Optional[str] = Field(default=None, description="提取状态")
    extraction_error: Optional[str] = Field(default=None, description="提取错误信息")
    metadata_json: Optional[str] = Field(default=None, description="元数据JSON（实验模型/对比方法/评估指标/数据集）")
    core_question: Optional[str] = Field(default=None, description="核心问题")
    general_phenomena: Optional[str] = Field(default=None, description="实验现象（JSON数组字符串）")
    method_solutions_json: Optional[str] = Field(default=None, description="方法-解决方案JSON")
    # 手动编辑草稿字段（会议论文集页面“手动编辑”标签页使用，发布到全局现象/方案库前暂存）
    manual_phenomena: Optional[str] = Field(default=None, description="手动编辑的实验现象（每行一个）")
    manual_solutions: Optional[str] = Field(default=None, description="手动编辑的问题-解决方案（JSON字符串）")
    summary_api_profile_id: Optional[str] = Field(default=None, description="最近一次总结使用的 API 档案 ID")
    summary_provider: Optional[str] = Field(default=None, description="最近一次总结使用的 Provider")
    summary_model_name: Optional[str] = Field(default=None, description="最近一次总结使用的模型")
    global_sync_status: Optional[str] = Field(default=None, description="全局知识库同步状态")
    global_sync_error: Optional[str] = Field(default=None, description="全局知识库同步错误")
    global_synced_at: Optional[datetime] = Field(default=None, description="最近一次成功同步时间")


class PaperInDB(PaperBase):
    """数据库中的论文模型"""

    model_config = {"from_attributes": True}

    id: str = Field(description="论文ID")
    theme: Optional[str] = Field(default=None, description="主题")
    summary: Optional[str] = Field(default=None, description="总结")
    published_date: Optional[str] = Field(default=None, description="发布日期")
    extraction_status: str = Field(default="pending", description="提取状态")
    extraction_error: Optional[str] = Field(default=None, description="提取错误信息")
    metadata_json: Optional[str] = Field(default=None, description="元数据JSON")
    core_question: Optional[str] = Field(default=None, description="核心问题")
    general_phenomena: Optional[str] = Field(default=None, description="实验现象")
    method_solutions_json: Optional[str] = Field(default=None, description="方法-解决方案JSON")
    raw_summary_output: Optional[str] = Field(default=None, description="原始总结输出")
    raw_method_output: Optional[str] = Field(default=None, description="原始方法输出")
    manual_phenomena: Optional[str] = Field(default=None, description="手动编辑的实验现象")
    manual_solutions: Optional[str] = Field(default=None, description="手动编辑的问题-解决方案")
    summary_api_profile_id: Optional[str] = Field(default=None, description="最近一次总结使用的 API 档案 ID")
    summary_provider: Optional[str] = Field(default=None, description="最近一次总结使用的 Provider")
    summary_model_name: Optional[str] = Field(default=None, description="最近一次总结使用的模型")
    global_sync_status: str = Field(default="pending", description="全局知识库同步状态")
    global_sync_error: Optional[str] = Field(default=None, description="全局知识库同步错误")
    global_synced_at: Optional[datetime] = Field(default=None, description="最近一次成功同步时间")
    created_at: Optional[datetime] = Field(default=None, description="创建时间")
    updated_at: Optional[datetime] = Field(default=None, description="更新时间")
    # 引用次数相关字段（ZIAN_SYSTEM_MASTER_PLAN.md D 部分，citation_service.py 写入）
    citation_count: Optional[int] = Field(default=None, description="总引用数（Semantic Scholar）")
    influential_citation_count: Optional[int] = Field(default=None, description="有影响力引用数")
    doi: Optional[str] = Field(default=None, description="DOI（查询引用数时回填的关联键）")
    venue: Optional[str] = Field(default=None, description="发表venue（会议/期刊/arXiv.org）")
    citation_source: Optional[str] = Field(default=None, description="引用数据来源，如 s2:arxiv_id")
    citation_updated_at: Optional[datetime] = Field(default=None, description="引用数最近更新时间")


class Paper(PaperInDB):
    """论文完整模型（包含额外计算字段）"""

    source_db: Optional[str] = Field(default=None, description="来源数据库")
    source_lib: Optional[str] = Field(default=None, description="来源库ID")
    display_conf: Optional[str] = Field(default=None, description="显示用的会议名")

    @field_validator("display_conf", mode="before")
    @classmethod
    def set_display_conf(cls, v: Optional[str], info) -> str:
        if v:
            return v
        data = info.data
        conference = data.get("conference", "")
        if conference:
            return conference.upper()
        source_db = data.get("source_db", "")
        if source_db:
            return source_db.upper()
        return "Unknown"


class PaperListItem(BaseModel):
    """论文列表项（精简信息）"""

    model_config = {"from_attributes": True}

    id: str = Field(description="论文ID")
    title: str = Field(description="标题")
    authors: Optional[str] = Field(default=None, description="作者")
    abstract: Optional[str] = Field(default=None, description="摘要")
    year: Optional[int] = Field(default=None, description="年份")
    pdf_url: Optional[str] = Field(default=None, description="PDF链接")
    summary: Optional[str] = Field(default=None, description="总结")
    theme: Optional[str] = Field(default=None, description="主题")
    extraction_status: str = Field(default="pending", description="提取状态")
    extraction_error: Optional[str] = Field(default=None, description="提取错误信息")
    global_sync_status: str = Field(default="pending", description="全局知识库同步状态")
    global_sync_error: Optional[str] = Field(default=None, description="全局知识库同步错误")
    global_synced_at: Optional[datetime] = Field(default=None, description="最近一次成功同步时间")
    source_db: Optional[str] = Field(default=None, description="来源数据库")
    source_lib: Optional[str] = Field(default=None, description="来源库ID")
    display_conf: Optional[str] = Field(default=None, description="显示用的会议名")
    # 引用数和创建时间用于前端排序（sort_by=citations/recent）
    citation_count: Optional[int] = Field(default=None, description="总引用数")
    created_at: Optional[str] = Field(default=None, description="创建时间（ISO格式字符串）")


class PaperSearchParams(SearchParams, PageParams):
    """论文搜索参数"""

    conference: Optional[str] = Field(default="all", description="会议筛选 (all 或具体会议名)")
    year: Optional[int] = Field(default=None, ge=1900, le=2100, description="年份筛选")
    theme: Optional[str] = Field(default=None, description="主题筛选")
    exact: bool = Field(default=False, description="是否精确匹配标题")
    has_summary: Optional[bool] = Field(default=None, description="是否有总结")
    has_theme: Optional[bool] = Field(default=None, description="是否有主题")
    sort_by: Optional[str] = Field(default="default", description="排序模式: default | citations | recent | title")


class PaperDetailResponse(BaseModel):
    """论文详情响应"""

    paper: Paper = Field(description="论文详情")
    related_papers: List[PaperListItem] = Field(
        default_factory=list, description="相关论文"
    )


class BatchUpdateThemeRequest(BaseModel):
    """批量更新主题请求"""

    paper_ids: List[str] = Field(..., min_length=1, description="论文ID列表")
    theme: str = Field(..., min_length=1, description="新主题")


class PaperStatistics(BaseModel):
    """论文统计信息"""

    total_count: int = Field(description="总数")
    by_year: Dict[int, int] = Field(description="按年份统计")
    by_conference: Dict[str, int] = Field(description="按会议统计")
    by_theme: Dict[str, int] = Field(description="按主题统计")
    with_summary: int = Field(description="有总结的论文数")
    with_theme: int = Field(description="有主题的论文数")


class ChatMessage(BaseModel):
    """对话中的单条消息"""

    role: str = Field(description="角色：user 或 assistant")
    content: str = Field(description="消息内容")


class PaperChatRequest(BaseModel):
    """论文 AI 对话请求"""

    message: str = Field(..., min_length=1, max_length=8000, description="本轮用户提问")
    history: List[ChatMessage] = Field(default_factory=list, description="此前的对话历史（不含本轮提问）")
    api_profile_id: Optional[str] = Field(default=None, max_length=100)
    model_name: Optional[str] = Field(default=None, max_length=200)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=128, le=8192)


class PaperChatResponse(BaseModel):
    """论文 AI 对话响应"""

    reply: str = Field(description="AI 回复内容")


class SummaryRefineRequest(BaseModel):
    """将对话内容智能融入论文总结的请求"""

    history: List[ChatMessage] = Field(..., min_length=1, description="需要融入总结的对话历史（含用户提问与AI回答）")
    api_profile_id: Optional[str] = Field(default=None, max_length=100)
    model_name: Optional[str] = Field(default=None, max_length=200)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=16384, ge=128, le=131072)


class SummaryRefineResponse(BaseModel):
    """总结智能融入结果"""

    summary: str = Field(description="融合对话内容后的新总结（已保存）")


class ArxivSearchRequest(BaseModel):
    """ArXiv 搜索请求"""

    keywords: str = Field(..., min_length=1, description="搜索关键词")
    year: Optional[int] = Field(default=None, ge=1900, le=2100, description="年份")
    max_results: int = Field(default=50, ge=1, le=500, description="最大结果数")


class ArxivImportRequest(BaseModel):
    """确认导入外部 arXiv 检索结果的请求。"""

    papers: List[Dict[str, Any]] = Field(
        ..., min_length=1, max_length=1000, description="本次搜索中待导入的论文"
    )


class ArxivImportResult(BaseModel):
    """arXiv 导入结果。"""

    added: int = Field(description="成功导入数量")
    skipped: int = Field(description="因重复而跳过的数量")


class ArxivCrawlRequest(BaseModel):
    """ArXiv 批量爬取请求"""

    keywords: str = Field(..., min_length=1, description="搜索关键词或标题列表")
    years: Optional[List[int]] = Field(
        default=None, description="年份列表（为空则自动检测精确标题模式）"
    )
    max_results_per_year: int = Field(default=100, ge=1, le=500)


class CrawlTaskResponse(BaseModel):
    """爬取任务响应"""

    task_id: str = Field(description="任务ID")
    status: str = Field(description="任务状态")
    message: str = Field(description="状态消息")


class CrawlTaskStatus(BaseModel):
    """爬取任务状态"""

    id: str = Field(description="任务ID")
    keywords: str = Field(description="搜索关键词")
    years: List[int] = Field(description="年份列表")
    status: str = Field(description="状态: pending, running, completed, failed")
    progress: int = Field(description="进度百分比")
    total_found: int = Field(description="找到的总数")
    added: int = Field(description="新增数量")
    skipped: int = Field(description="跳过数量（已存在）")
    current_batch: int = Field(description="当前批次")
    message: str = Field(description="状态消息")
    start_time: Optional[datetime] = Field(default=None, description="开始时间")
    end_time: Optional[datetime] = Field(default=None, description="结束时间")
    error: Optional[str] = Field(default=None, description="错误信息")
    year_details: Dict[str, Dict[str, int]] = Field(
        default_factory=dict, description="每年的详细结果"
    )
    search_mode: Optional[str] = Field(default=None, description="搜索模式")
