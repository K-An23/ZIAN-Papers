"""
ArXiv 相关 API 路由
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query

from app.models.common import APIResponse
from app.models.paper import (
    ArxivCrawlRequest,
    ArxivImportRequest,
    ArxivImportResult,
    ArxivSearchRequest,
    CrawlTaskResponse,
    CrawlTaskStatus,
)
from app.services.arxiv_service import ArxivService, get_arxiv_service

router = APIRouter()


@router.post("/search/tasks", response_model=APIResponse[Dict[str, str]])
async def start_arxiv_preview_search_task(
    request: ArxivSearchRequest,
    service: ArxivService = Depends(get_arxiv_service),
):
    """创建可在页面切换后继续运行的 arXiv 预览检索任务。"""
    task_id = await service.start_preview_search_task(
        request.keywords, request.year, request.max_results
    )
    return APIResponse(data={"task_id": task_id}, message="arXiv 检索任务已启动")


@router.get("/search/tasks/{task_id}", response_model=APIResponse[Dict[str, Any]])
async def get_arxiv_preview_search_task(
    task_id: str,
    service: ArxivService = Depends(get_arxiv_service),
):
    """查询可恢复的 arXiv 预览检索任务状态和完成结果。"""
    task = service.get_preview_search_task(task_id)
    if task is None:
        return APIResponse(success=False, message="检索任务不存在或已过期")
    return APIResponse(data=task)


@router.post("/search", response_model=APIResponse[List[Dict[str, Any]]])
async def search_arxiv(
    request: ArxivSearchRequest,
):
    """
    搜索 ArXiv 论文（预览，不保存）

    搜索语法（简化版）：
    - 空格分隔 = AND (transformer attention = transformer AND attention)
    - "phrase" = 精确短语 ("attention mechanism")
    - +word = 必须包含 (+BERT)
    - -word = 排除 (-GPT)

    示例：
    - "large language model" attention
    - transformer +BERT -GPT
    - "chain of thought" reasoning
    """
    service = get_arxiv_service()
    papers = await service.search(
        keywords=request.keywords,
        year=request.year,
        max_results=request.max_results,
    )
    papers = await service.mark_existing_papers(papers)
    new_count = sum(not paper["exists_in_library"] for paper in papers)
    return APIResponse(
        data=papers,
        message=f"找到 {len(papers)} 篇论文，其中 {new_count} 篇尚未收录",
    )


@router.post("/import", response_model=APIResponse[ArxivImportResult])
async def import_arxiv_papers(
    request: ArxivImportRequest,
):
    """确认后导入本次外部 arXiv 搜索中尚未收录的论文。"""
    service = get_arxiv_service()
    added, skipped = await service.save_papers(request.papers)
    return APIResponse(
        data=ArxivImportResult(added=added, skipped=skipped),
        message=f"成功导入 {added} 篇论文，跳过 {skipped} 篇已存在论文",
    )


@router.get("/search/simple",  response_model=APIResponse[List[Dict[str, Any]]])
async def search_arxiv_simple(
    q: str = Query(..., description="搜索关键词", min_length=1),
    year: Optional[int] = Query(None, description="年份筛选", ge=1900, le=2100),
    limit: int = Query(20, description="返回数量", ge=1, le=100),
):
    """
    简化版 ArXiv 搜索（GET 接口，适合前端直接调用）

    示例：
    - GET /api/v1/arxiv/search/simple?q=transformer&limit=10
    - GET /api/v1/arxiv/search/simple?q="attention mechanism"&year=2024&limit=5
    """
    service = get_arxiv_service()
    papers = await service.search(
        keywords=q,
        year=year,
        max_results=limit,
    )
    return APIResponse(
        data=papers,
        message=f"找到 {len(papers)} 篇论文",
    )


@router.post("/crawl", response_model=APIResponse[CrawlTaskResponse])
async def start_crawl(
    request: ArxivCrawlRequest,
    service: ArxivService = Depends(get_arxiv_service),
):
    """启动批量爬取任务"""
    response = await service.start_crawl_task(request)
    return APIResponse(data=response, message="任务已启动")


@router.get("/tasks/{task_id}", response_model=APIResponse[CrawlTaskStatus])
async def get_task_status(
    task_id: str,
    service: ArxivService = Depends(get_arxiv_service),
):
    """获取爬取任务状态"""
    status = await service.get_task_status(task_id)
    if not status:
        return APIResponse(success=False, message="任务不存在")
    return APIResponse(data=status)


@router.get("/tasks", response_model=APIResponse[List[CrawlTaskStatus]])
async def get_all_tasks(
    service: ArxivService = Depends(get_arxiv_service),
):
    """获取所有爬取任务"""
    tasks = await service.get_all_tasks()
    return APIResponse(data=tasks)
