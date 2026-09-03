"""
主题相关 Pydantic 模型
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ThemeBase(BaseModel):
    """主题基础模型"""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="主题名称",
        examples=["Large Language Models"],
    )
    description: Optional[str] = Field(default=None, description="主题描述")


class ThemeCreate(ThemeBase):
    """创建主题请求"""

    keywords: Optional[List[str]] = Field(
        default=None, description="搜索关键词列表（用于自动爬取）"
    )


class ThemeUpdate(BaseModel):
    """更新主题请求"""

    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None)
    keywords: Optional[List[str]] = Field(default=None)


class ThemeInDB(ThemeBase):
    """数据库中的主题模型"""

    model_config = {"from_attributes": True}

    id: int = Field(description="主题ID")
    paper_count: int = Field(default=0, description="论文数量")
    created_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)


class Theme(ThemeInDB):
    """主题完整模型"""

    pass


class ThemeWithKeywords(Theme):
    """包含关键词的主题"""

    keywords: List[str] = Field(default_factory=list, description="搜索关键词")
    growth_rate: float = Field(
        default=0.0,
        description="近 30 天 vs 上 30 天的论文增量增长率（正值=增长，负值=下降，0=稳定）",
    )
    monthly_trend: float = Field(
        default=0.0,
        description="近 30 天新增论文数（绝对值，用于趋势展示）",
    )


class ThemeStatistics(BaseModel):
    """主题统计信息"""

    theme_name: str = Field(description="主题名称")
    total_papers: int = Field(description="论文总数")
    by_year: Dict[int, int] = Field(description="按年份分布")
    by_conference: Dict[str, int] = Field(description="按会议分布")
    recent_papers: int = Field(description="最近一年论文数")
    has_analysis: bool = Field(description="是否有分析报告")


class ThemeAnalysisCreate(BaseModel):
    """创建主题分析请求"""

    theme: str = Field(..., min_length=1, description="主题名称")
    analysis_content: str = Field(..., min_length=1, description="分析内容")


class ThemeAnalysisUpdate(BaseModel):
    """更新主题分析请求"""

    analysis_content: str = Field(..., min_length=1, description="分析内容")


class ThemeAnalysisResponse(BaseModel):
    """主题分析响应"""

    theme: str = Field(description="主题名称")
    analysis_content: str = Field(description="分析内容")
    created_at: Optional[datetime] = Field(default=None)
    updated_at: Optional[datetime] = Field(default=None)


class ThemeMetadataStats(BaseModel):
    """主题元数据统计"""

    theme: str = Field(description="主题名称")
    total_papers: int = Field(description="论文总数")
    by_year: Dict[int, int] = Field(description="按年份统计")
    by_conference: Dict[str, int] = Field(description="按会议统计")
    top_authors: List[Dict[str, Any]] = Field(description="主要作者")
    keyword_frequency: Dict[str, int] = Field(description="关键词频率")


class MetadataItemPaperRef(BaseModel):
    """元数据项关联的论文引用，供统计图表点击下钻展示"""

    paper_id: str = Field(description="论文ID")
    title: str = Field(description="论文标题")
    conf: str = Field(default="", description="会议/数据库名")
    year: Optional[int] = Field(default=None, description="发表年份")
    value: str = Field(description="该论文中对应的元数据项名称（即统计维度名本身）")


class MetadataItemCount(BaseModel):
    """单个元数据项的出现次数"""

    count: int = Field(description="出现次数")
    papers: List[MetadataItemPaperRef] = Field(default_factory=list, description="提及该项的论文列表")


class ThemeMetadataStatsExtended(BaseModel):
    """主题的提取元数据统计（实验模型/对比方法/评估指标/数据集），供主题详情页统计图表使用。"""

    theme: str = Field(description="主题名称")
    extracted_papers: int = Field(description="已完成提取的论文数")
    experimental_models: Dict[str, MetadataItemCount] = Field(default_factory=dict, description="实验模型频次")
    baseline_methods: Dict[str, MetadataItemCount] = Field(default_factory=dict, description="对比方法频次")
    evaluation_metrics: Dict[str, MetadataItemCount] = Field(default_factory=dict, description="评估指标频次")
    datasets: Dict[str, MetadataItemCount] = Field(default_factory=dict, description="数据集频次")


class GenerateThemeAnalysisRequest(BaseModel):
    """AI 生成主题趋势分析请求"""

    api_profile_id: Optional[str] = Field(default=None, description="API 配置档案 ID")
    model_name: Optional[str] = Field(default=None, description="模型名称")
    temperature: float = Field(default=0.4, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=128, le=32768)


class ThemeKeywordsRequest(BaseModel):
    """设置主题关键词请求"""

    theme: str = Field(..., min_length=1, description="主题名称")
    keywords: List[str] = Field(..., description="关键词列表")


class IngestPaperItem(BaseModel):
    """Agent 推送的单篇论文。"""

    title: str = Field(..., min_length=1, max_length=1000)
    arxiv_id: Optional[str] = None
    authors: Optional[str] = None
    abstract: Optional[str] = None
    pdf_url: Optional[str] = None
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    conference: Optional[str] = "arXiv"
    agent_summary: Optional[str] = None


class IngestRequest(BaseModel):
    """主题论文导入请求。"""

    papers: List[IngestPaperItem] = Field(..., min_length=1, max_length=200)
    keywords: Optional[List[str]] = None
    analysis: Optional[str] = None
    auto_summarize: bool = True
    overwrite_theme: bool = False


class IngestPaperResult(BaseModel):
    """单篇论文导入的处理结果。"""

    title: str
    arxiv_id: Optional[str] = None
    stage: str
    matched_by: Optional[str] = None
    summarized: bool = False
    error: Optional[str] = None
    error_stage: Optional[str] = None


class IngestTaskStatus(BaseModel):
    """可轮询的主题导入任务状态。"""

    id: str
    theme: str
    status: str = "pending"
    phase: str = "matching"
    progress: int = Field(default=0, ge=0, le=100)
    total: int
    processed: int = 0
    matched: int = 0
    fetched: int = 0
    created: int = 0
    summarized: int = 0
    summarize_failed: int = 0
    not_found: int = 0
    failed: int = 0
    message: str = ""
    details: List[IngestPaperResult] = Field(default_factory=list)
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None


class MergeThemesRequest(BaseModel):
    """合并主题请求"""

    source_theme: str = Field(..., min_length=1, description="源主题名称")
    target_theme: str = Field(..., min_length=1, description="目标主题名称")


class RenameThemeRequest(BaseModel):
    """重命名主题请求"""

    new_name: str = Field(..., min_length=1, max_length=200, description="新主题名称")


class DeleteThemeResult(BaseModel):
    """删除主题结果"""

    theme: str = Field(description="被删除的主题名称")
    affected_papers: int = Field(description="被清空主题字段的论文数量")


class RenameThemeResult(BaseModel):
    """重命名主题结果"""

    old_name: str = Field(description="原主题名称")
    new_name: str = Field(description="新主题名称")
    affected_papers: int = Field(description="被更新主题字段的论文数量")


class SplitThemeRequest(BaseModel):
    """拆分主题请求"""

    original_theme: str = Field(..., min_length=1, description="原主题名称")
    new_themes: List[ThemeCreate] = Field(
        ..., min_length=2, description="新主题列表（至少2个）"
    )


# ──────────────────────────────────────────────
# 主题分组（子树目录）相关模型
# ──────────────────────────────────────────────


class ThemeGroup(BaseModel):
    """主题分组（文件夹），支持 parent_id 构建多层文件夹目录"""

    id: str = Field(description="分组ID")
    name: str = Field(..., min_length=1, max_length=200, description="分组名称")
    theme_names: List[str] = Field(default_factory=list, description="该分组下的主题名称列表")
    parent_id: Optional[str] = Field(
        default=None, description="父分组ID；None 表示顶级分组（文件夹下的子文件夹）"
    )


class ThemeGroupCreate(BaseModel):
    """创建分组请求"""

    name: str = Field(..., min_length=1, max_length=200, description="分组名称")
    parent_id: Optional[str] = Field(
        default=None, description="父分组ID；None 表示创建顶级分组"
    )


class ThemeGroupUpdate(BaseModel):
    """更新分组请求"""

    name: str = Field(..., min_length=1, max_length=200, description="新分组名称")


class ThemeGroupAssign(BaseModel):
    """将主题移入分组请求"""

    group_id: Optional[str] = Field(default=None, description="目标分组ID，null表示移入未分组")


class ThemeGroupTree(BaseModel):
    """分组树结构（含未分组），供前端渲染侧边栏目录"""

    groups: List[ThemeGroup] = Field(default_factory=list, description="用户创建的分组列表")
    ungrouped: List[str] = Field(default_factory=list, description="未归入任何分组的主题名称列表")


# ──────────────────────────────────────────────
# 主题关联分析（关系图）相关模型
# ──────────────────────────────────────────────


class ThemeRelationshipNode(BaseModel):
    """关系图中的节点（主题）"""

    name: str = Field(description="主题名称")
    paper_count: int = Field(description="该主题下的论文数量")


class ThemeRelationshipLink(BaseModel):
    """关系图中的边（主题间关联）"""

    source: str = Field(description="源主题名称")
    target: str = Field(description="目标主题名称")
    strength: float = Field(ge=0, le=1, description="关联强度（0-1，归一化的共现频率）")
    co_occurrence: int = Field(description="两主题同时出现的论文数")


class ThemeRelationshipGraph(BaseModel):
    """主题关联图数据，供 ECharts force graph 渲染"""

    nodes: List[ThemeRelationshipNode] = Field(default_factory=list, description="节点列表")
    links: List[ThemeRelationshipLink] = Field(default_factory=list, description="边列表")
