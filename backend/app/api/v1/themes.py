"""
主题相关 API 路由
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException

from app.models.common import APIResponse
from app.models.theme import (
    DeleteThemeResult,
    GenerateThemeAnalysisRequest,
    IngestRequest,
    IngestTaskStatus,
    RenameThemeRequest,
    RenameThemeResult,
    ThemeAnalysisUpdate,
    ThemeCreate,
    ThemeGroup,
    ThemeGroupAssign,
    ThemeGroupCreate,
    ThemeGroupTree,
    ThemeGroupUpdate,
    ThemeMetadataStatsExtended,
    ThemeRelationshipGraph,
    ThemeStatistics,
    ThemeWithKeywords,
)
from app.services.theme_ingest_service import (
    ThemeIngestService,
    get_theme_ingest_service,
)
from app.services.theme_service import ThemeService, get_theme_service
from app.core.theme_tags import validate_theme_name

router = APIRouter()


@router.get("", response_model=APIResponse[List[ThemeWithKeywords]])
def get_themes(
    service: ThemeService = Depends(get_theme_service),
):
    """获取所有主题列表

    使用同步 def：service.get_all_themes() 内部是同步 SQLAlchemy 查询与聚合，
    主题/论文数量增长后耗时会明显增加，FastAPI 会将同步路由自动放入线程池执行，
    避免阻塞事件循环。
    """
    themes = service.get_all_themes()
    return APIResponse(data=themes)


@router.post("", response_model=APIResponse[ThemeWithKeywords])
def create_theme(
    payload: ThemeCreate,
    service: ThemeService = Depends(get_theme_service),
):
    """新建（预建）一个主题——**不要求已经有论文**。

    主题在本系统中由论文的 theme 字段推导，因此"还没有论文的主题"默认不存在；
    本接口把它登记进 `theme_registry.json`，登记后它会立刻出现在主题列表、文件夹树
    与「更改主题」弹窗里（paper_count=0），随后即可把论文放进去
    （卡片勾选 / 「🔄 主题」弹窗 / 主题管理页拖拽）。
    """
    try:
        created = service.register_theme(payload.name)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="CREATE_THEME_FAILED")

    keywords = payload.keywords or []
    if keywords:
        keywords_map = service._load_keywords()
        keywords_map.setdefault(created["name"], keywords)
        service._save_keywords(keywords_map)

    theme = next(
        (t for t in service.get_all_themes() if t.name == created["name"]),
        None,
    )
    if theme is None:  # 理论上不会发生，兜底返回最小结构
        theme = ThemeWithKeywords(id=0, name=created["name"], paper_count=0, keywords=keywords)
    return APIResponse(data=theme, message=f"主题「{created['name']}」已创建")


@router.get("/relationships", response_model=APIResponse[ThemeRelationshipGraph])
def get_theme_relationships(
    service: ThemeService = Depends(get_theme_service),
):
    """获取主题关联图数据（基于真实共现统计），供 ECharts force graph 渲染。

    关联度定义：两主题同时出现在同一篇论文的 theme 字段中的频率。
    同步 def：内部需扫描全部论文并在 Python 层计算共现矩阵，属于耗时操作。
    """
    graph = service.get_theme_relationships()
    return APIResponse(data=graph)


# ──────────────────────────────────────────────
# 主题分组（子树目录）API
# ──────────────────────────────────────────────


@router.get("/groups", response_model=APIResponse[ThemeGroupTree])
def get_theme_groups(
    service: ThemeService = Depends(get_theme_service),
):
    """获取分组树结构（含未分组主题列表），供前端渲染侧边栏目录"""
    tree = service.get_groups_tree()
    return APIResponse(data=tree)


@router.post("/groups", response_model=APIResponse[ThemeGroup])
def create_theme_group(
    payload: ThemeGroupCreate,
    service: ThemeService = Depends(get_theme_service),
):
    """创建新分组（parent_id 非空时在指定文件夹下创建子文件夹）"""
    try:
        group = service.create_group(payload.name, payload.parent_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return APIResponse(data=group, message="分组创建成功")


@router.put("/groups/{group_id}", response_model=APIResponse[ThemeGroup])
def update_theme_group(
    group_id: str,
    payload: ThemeGroupUpdate,
    service: ThemeService = Depends(get_theme_service),
):
    """编辑分组名称"""
    group = service.update_group(group_id, payload.name)
    if not group:
        raise HTTPException(status_code=404, detail="分组不存在")
    return APIResponse(data=group, message="分组重命名成功")


@router.delete("/groups/{group_id}", response_model=APIResponse[dict])
def delete_theme_group(
    group_id: str,
    service: ThemeService = Depends(get_theme_service),
):
    """删除分组（组内主题自动移入未分组；其子分组随父文件夹一并删除）"""
    ok = service.delete_group(group_id)
    if not ok:
        raise HTTPException(status_code=404, detail="分组不存在")
    return APIResponse(data={"group_id": group_id}, message="分组已删除，组内主题已移入未分组")


@router.put("/{theme_name}/group", response_model=APIResponse[dict])
def assign_theme_to_group(
    theme_name: str,
    payload: ThemeGroupAssign,
    service: ThemeService = Depends(get_theme_service),
):
    """将主题移入指定分组（group_id=null 移入未分组）"""
    try:
        service.assign_theme_to_group(theme_name, payload.group_id)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="ASSIGN_THEME_FAILED")
    return APIResponse(
        data={"theme": theme_name, "group_id": payload.group_id},
        message="主题分组已更新",
    )


@router.post("/ingest/tasks/{task_id}/cancel", response_model=APIResponse[IngestTaskStatus])
async def cancel_ingest_task(
    task_id: str,
    ingest_service: ThemeIngestService = Depends(get_theme_ingest_service),
):
    """请求取消正在执行的导入任务。"""
    task = await ingest_service.cancel_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    return APIResponse(data=task)


@router.post("/ingest/tasks/{task_id}/retry", response_model=APIResponse[IngestTaskStatus])
async def retry_ingest_task(
    task_id: str,
    ingest_service: ThemeIngestService = Depends(get_theme_ingest_service),
):
    """创建仅包含失败项的重试任务。"""
    task = await ingest_service.retry_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在、尚无可重试项目或服务已重启")
    return APIResponse(data=task)


@router.get("/ingest/tasks/{task_id}", response_model=APIResponse[IngestTaskStatus])
async def get_ingest_task(
    task_id: str,
    ingest_service: ThemeIngestService = Depends(get_theme_ingest_service),
):
    """查询单个导入任务进度。"""
    task = await ingest_service.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    return APIResponse(data=task)


@router.get("/ingest/tasks", response_model=APIResponse[List[IngestTaskStatus]])
async def list_ingest_tasks(
    ingest_service: ThemeIngestService = Depends(get_theme_ingest_service),
):
    """获取可用于页面恢复的近期导入任务。"""
    return APIResponse(data=await ingest_service.list_tasks())


@router.post("/{theme_name}/ingest", response_model=APIResponse[IngestTaskStatus])
async def ingest_theme_papers(
    theme_name: str,
    payload: IngestRequest,
    ingest_service: ThemeIngestService = Depends(get_theme_ingest_service),
):
    """提交主题论文异步导入任务。"""
    try:
        validate_theme_name(theme_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    task = await ingest_service.create_task(theme_name, payload)
    return APIResponse(data=task, message="导入任务已创建")


@router.get("/{theme_name}/papers")
def get_theme_papers(
    theme_name: str,
    service: ThemeService = Depends(get_theme_service),
):
    """获取主题下的所有论文"""
    from app.services.paper_service import get_paper_service

    paper_service = get_paper_service()
    papers = paper_service.get_papers_by_theme(theme_name)
    return APIResponse(data=papers)


@router.get("/{theme_name}/stats", response_model=APIResponse[ThemeStatistics])
def get_theme_statistics(
    theme_name: str,
    service: ThemeService = Depends(get_theme_service),
):
    """获取主题统计信息"""
    stats = service.get_theme_statistics(theme_name)
    return APIResponse(data=stats)


@router.post("/{theme_name}/keywords")
def set_theme_keywords(
    theme_name: str,
    keywords: List[str],
    service: ThemeService = Depends(get_theme_service),
):
    """设置主题关键词"""
    service.set_keywords_for_theme(theme_name, keywords)
    return APIResponse(message="关键词设置成功")


@router.get("/{theme_name}/analysis")
def get_theme_analysis(
    theme_name: str,
    service: ThemeService = Depends(get_theme_service),
):
    """获取主题分析报告"""
    analysis = service.get_theme_analysis(theme_name)
    return APIResponse(data=analysis)


@router.get("/{theme_name}/metadata-stats", response_model=APIResponse[ThemeMetadataStatsExtended])
def get_theme_metadata_stats(
    theme_name: str,
    service: ThemeService = Depends(get_theme_service),
):
    """获取主题下论文提取出的实验模型/对比方法/评估指标/数据集频次统计，供统计图表使用。"""
    stats = service.get_theme_metadata_stats(theme_name)
    return APIResponse(data=stats)


@router.post("/{theme_name}/generate-analysis", response_model=APIResponse[dict])
async def generate_theme_analysis(
    theme_name: str,
    payload: GenerateThemeAnalysisRequest,
    service: ThemeService = Depends(get_theme_service),
):
    """调用 LLM 基于主题下论文自动生成趋势分析报告，并保存为该主题的分析内容。"""
    try:
        content = await service.generate_theme_analysis(
            theme_name,
            api_profile_id=payload.api_profile_id,
            model_name=payload.model_name,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
        )
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="GENERATE_ANALYSIS_FAILED")
    return APIResponse(data={"analysis_content": content}, message="趋势分析生成成功")


@router.post("/{theme_name}/analysis")
def update_theme_analysis(
    theme_name: str,
    payload: ThemeAnalysisUpdate,
    service: ThemeService = Depends(get_theme_service),
):
    """更新主题分析报告。"""
    service.update_theme_analysis(theme_name, payload.analysis_content)
    return APIResponse(message="分析报告更新成功")


@router.put("/{theme_name}", response_model=APIResponse[RenameThemeResult])
def rename_theme(
    theme_name: str,
    payload: RenameThemeRequest,
    service: ThemeService = Depends(get_theme_service),
):
    """重命名主题：对所有包含该主题的论文，将 theme 字段（分隔符多值存储）中
    对应的片段替换为新名称（该论文若同时归属其他主题，其他标签不受影响），
    并同步迁移关键词配置与趋势分析记录。"""
    try:
        affected = service.rename_theme(theme_name, payload.new_name)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="RENAME_THEME_FAILED")
    message = (
        f"主题重命名成功，共更新 {affected} 篇论文"
        if affected > 0
        else f"空主题已重命名为「{payload.new_name}」（没有论文需要更新）"
    )
    return APIResponse(
        data=RenameThemeResult(
            old_name=theme_name,
            new_name=payload.new_name,
            affected_papers=affected,
        ),
        message=message,
    )


@router.delete("/{theme_name}", response_model=APIResponse[DeleteThemeResult])
def delete_theme(
    theme_name: str,
    service: ThemeService = Depends(get_theme_service),
):
    """删除主题：从所有包含该主题的论文里，摘除 theme 字段中对应的分隔符片段
    （论文本身不会被删除，该论文若还归属其他主题则保留），
    并移除对应的关键词配置与趋势分析记录。"""
    try:
        affected = service.delete_theme(theme_name)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="DELETE_THEME_FAILED")
    message = (
        f"主题删除成功，共清空 {affected} 篇论文的主题标签"
        if affected > 0
        else f"空主题「{theme_name}」已删除（没有论文携带该标签）"
    )
    return APIResponse(
        data=DeleteThemeResult(theme=theme_name, affected_papers=affected),
        message=message,
    )
