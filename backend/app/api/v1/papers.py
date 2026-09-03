"""
论文相关 API 路由
"""
import asyncio
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app.models.common import APIResponse, ListResponse, Pagination
from app.models.paper import (
    Paper,
    PaperChatRequest,
    PaperChatResponse,
    PaperListItem,
    PaperSearchParams,
    PaperStatistics,
    PaperUpdate,
    SummaryRefineRequest,
    SummaryRefineResponse,
)
from app.models.settings import SummaryOptions
from app.services.citation_service import get_citation_service
from app.services.paper_service import PaperService, get_paper_service
from app.services.settings_service import SettingsService, get_settings_service
from app.logging_config import get_logger

logger = get_logger(__name__)

router = APIRouter()


def _bad_request(error: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(error))


@router.get("/libraries", response_model=APIResponse[List[dict]])
def get_paper_libraries():
    """获取自动发现的论文库及其可用年份。同步 def：内部为同步文件/DB 扫描。"""
    from app.core.database import db_manager

    return APIResponse(data=db_manager.get_libraries())


@router.get("/search", response_model=APIResponse[ListResponse[PaperListItem]])
def search_papers(
    q: Optional[str] = Query(None, description="搜索关键词"),
    conference: Optional[str] = Query("all", description="会议筛选"),
    year: Optional[int] = Query(None, description="年份筛选"),
    theme: Optional[str] = Query(None, description="主题筛选"),
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(10, ge=1, le=100, description="每页数量"),
    sort_by: Optional[str] = Query("default", description="排序模式: default | citations | recent | title"),
    service: PaperService = Depends(get_paper_service),
):
    """搜索论文

    同步 def：service.search_papers() 可能跨库执行同步 SQLAlchemy 查询甚至同步
    向量检索，属于高频接口，FastAPI 会将同步路由自动放入线程池执行，避免阻塞事件循环。
    """
    params = PaperSearchParams(
        q=q,
        conference=conference,
        year=year,
        theme=theme,
        page=page,
        size=size,
        sort_by=sort_by,
    )

    total, papers = service.search_papers(params)

    pagination = Pagination(
        page=page,
        size=size,
        total=total,
        pages=0,  # 自动计算
    )

    return APIResponse(
        data=ListResponse(items=papers, pagination=pagination)
    )


@router.get("/{paper_id}", response_model=APIResponse[Paper])
def get_paper(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
):
    """获取论文详情"""
    paper = service.get_paper(paper_id, conference)
    return APIResponse(data=paper)


@router.put("/{paper_id}", response_model=APIResponse[Paper])
def update_paper(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    update: PaperUpdate = ...,
    service: PaperService = Depends(get_paper_service),
):
    """更新论文信息"""
    paper = service.update_paper(paper_id, conference, update)
    return APIResponse(data=paper, message="更新成功")


@router.delete("/{paper_id}/summary")
def delete_summary(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
):
    """删除论文总结。"""
    success = service.update_paper_summary(paper_id, conference, "")
    return APIResponse(
        success=success,
        message="删除成功" if success else "删除失败",
    )


@router.patch("/{paper_id}/summary")
def update_summary(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    payload: Dict[str, Any] = Body(...),
    service: PaperService = Depends(get_paper_service),
):
    """更新论文总结"""
    summary = payload.get("summary", "")
    success = service.update_paper_summary(paper_id, conference, summary)
    return APIResponse(
        success=success,
        message="更新成功" if success else "更新失败",
    )


@router.patch("/{paper_id}/theme")
def update_theme(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    payload: Dict[str, Any] = Body(...),
    service: PaperService = Depends(get_paper_service),
):
    """更新论文主题"""
    theme = payload.get("theme", "")
    success = service.update_paper_theme(paper_id, conference, theme)
    return APIResponse(
        success=success,
        message="更新成功" if success else "更新失败",
    )


@router.get("/stats/overview", response_model=APIResponse[PaperStatistics])
def get_statistics(
    service: PaperService = Depends(get_paper_service),
):
    """获取论文统计信息。同步 def：内部跨库扫描统计，属于耗时操作。"""
    stats = service.get_statistics()
    return APIResponse(data=stats)


@router.post("/{paper_id}/summarize", response_model=APIResponse[dict])
async def summarize_paper(
    paper_id: str,
    options: SummaryOptions,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
    settings_service: SettingsService = Depends(get_settings_service),
):
    """
    使用 LLM 生成论文总结

    可通过请求体指定 API 配置档案、模型、系统提示词与生成参数。
    """
    from app.services.paper_summarizer import summarize_paper

    # 获取论文信息
    paper = service.get_paper(paper_id, conference)
    if not paper:
        return APIResponse(success=False, message="论文不存在")

    # 如果已经有总结，直接返回
    if not options.force and paper.summary and len(paper.summary) > 100:
        return APIResponse(
            data={"summary": paper.summary, "cached": True},
            message="已使用现有总结"
        )

    # 基于页面选中的 API 档案创建本次请求专用客户端，不覆盖全局默认配置。
    try:
        llm_config = settings_service.build_llm_config(
            options.api_profile_id, options.model_name
        )
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="INVALID_API_PROFILE")

    # 默认基于 PDF 全文总结：先下载论文 PDF、抽取全文文本，再交给 LLM。
    # 注意：不做“降级为仅标题+摘要”的静默兜底——凡是需要全文总结但
    # PDF 缺失/下载失败/解析失败，一律直接返回总结失败（success=false），
    # 前端会把具体原因写入“总结失败”详情。若确实想只基于标题+摘要总结，
    # 请由用户在页面总结设置中显式选择“仅标题 + 摘要”（use_full_text=false）。
    from app.services.pdf_fulltext import fetch_pdf_text

    content = None
    content_source = "abstract"
    if options.use_full_text:
        if not (paper.pdf_url and paper.pdf_url.strip()):
            return APIResponse(
                success=False,
                message="该论文没有 PDF 链接，无法进行全文总结（如需摘要总结，请在总结设置中选择“仅标题 + 摘要”）",
                code="PDF_NOT_AVAILABLE",
            )
        try:
            content, content_source = await asyncio.to_thread(
                fetch_pdf_text, paper.pdf_url.strip()
            )
        except Exception as exc:
            # 全文获取失败：不降级、不调用 LLM、不覆盖已有总结，直接标记失败并说明原因
            return APIResponse(
                success=False,
                message=f"{exc}（本次未生成或覆盖任何总结）",
                code="PDF_FETCH_FAILED",
            )

    result = await summarize_paper(
        title=paper.title,
        abstract=paper.abstract or "",
        content=content,
        temperature=options.temperature,
        max_tokens=options.max_tokens,
        llm_config=llm_config,
        system_prompt=options.system_prompt,
        usage_scenario="论文总结",
    )

    if result["success"]:
        # 先保存总结，再立即自动抽取并发布问题、现象和解决方案。
        summary_text = result["data"].get("raw_response", "")
        extraction_warning = ""
        if summary_text:
            service.update_paper(
                paper_id,
                conference,
                PaperUpdate(
                    summary=summary_text,
                    summary_api_profile_id=options.api_profile_id or "",
                    summary_provider=llm_config.provider,
                    summary_model_name=llm_config.model_name or "",
                ),
            )
            from app.services.paper_extractor import extract_paper_content
            from app.services.extraction_service import get_extraction_service
            from app.models.extraction import ExtractionResult

            extraction = await extract_paper_content(
                title=paper.title,
                summary=summary_text,
                abstract=paper.abstract or "",
                llm_config=llm_config,
                usage_scenario="总结后自动提取",
            )
            if extraction["success"]:
                data = extraction["data"]
                service.update_paper(
                    paper_id,
                    conference,
                    PaperUpdate(
                        extraction_status="completed",
                        extraction_error=None,
                        metadata_json=json.dumps(data["metadata"], ensure_ascii=False),
                        core_question=data["core_question"],
                        general_phenomena=json.dumps(data["general_phenomena"], ensure_ascii=False),
                        method_solutions_json=json.dumps(data["method_solutions"], ensure_ascii=False),
                    ),
                )
                global_sync_status = "completed"
                global_sync_error = None
                try:
                    get_extraction_service().publish_to_global_db(
                        ExtractionResult(
                            paper_id=paper_id,
                            paper_title=paper.title,
                            general_phenomena=data["general_phenomena"],
                            problem_solutions=data["method_solutions"],
                        ),
                        force=True,
                    )
                    service.update_paper(
                        paper_id,
                        conference,
                        PaperUpdate(
                            global_sync_status="completed",
                            global_sync_error="",
                            global_synced_at=datetime.now(),
                        ),
                    )
                except Exception as exc:
                    global_sync_status = "failed"
                    global_sync_error = str(exc)
                    service.update_paper(
                        paper_id,
                        conference,
                        PaperUpdate(
                            global_sync_status="failed",
                            global_sync_error=global_sync_error,
                        ),
                    )
            else:
                global_sync_status = "pending"
                global_sync_error = None
                extraction_warning = f"；自动知识提取失败：{extraction.get('message', '未知错误')}"
                # 提取失败即清空旧的自动提取内容：用户点击“重新总结/重试”意味着不再需要
                # 旧内容，失败状态下不允许残留上一次成功提取的历史结果（手动编辑内容保留）。
                service.update_paper(
                    paper_id,
                    conference,
                    PaperUpdate(
                        extraction_status="failed",
                        extraction_error=extraction.get("message", "自动提取失败"),
                        metadata_json="[]",
                        core_question="",
                        general_phenomena="[]",
                        method_solutions_json="{}",
                    ),
                )
                # 同步其它页面：旧的自动提取结果已发布到全局现象/解决方案页，
                # 失败即视为旧内容作废，一并撤销该论文的 auto 全局条目（manual 保留）。
                try:
                    from app.services.extraction_service import get_extraction_service

                    get_extraction_service().remove_paper_contributions(
                        paper_id, auto_only=True
                    )
                except Exception as exc:
                    logger.warning("移除论文全局发布记录失败 [%s]: %s", paper_id, exc)

        response_data = dict(result["data"])
        response_data["content_source"] = content_source
        if summary_text:
            response_data["extraction"] = {
                "extraction_status": "completed" if not extraction_warning else "failed",
                "extraction_error": extraction_warning.lstrip("；") or None,
                "global_sync_status": global_sync_status,
                "global_sync_error": global_sync_error,
                "metadata_json": json.dumps(data["metadata"], ensure_ascii=False) if not extraction_warning else "[]",
                "core_question": data["core_question"] if not extraction_warning else "",
                "general_phenomena": json.dumps(data["general_phenomena"], ensure_ascii=False) if not extraction_warning else "[]",
                "method_solutions_json": json.dumps(data["method_solutions"], ensure_ascii=False) if not extraction_warning else "{}",
            }
        return APIResponse(
            data=response_data,
            message=f"总结生成成功{extraction_warning}"
        )
    else:
        return APIResponse(
            success=False,
            message=result.get("message", "总结生成失败"),
            code=result.get("error", "SUMMARY_FAILED")
        )


@router.post("/{paper_id}/quick-summary", response_model=APIResponse[dict])
async def quick_summarize_paper(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
):
    """
    快速总结论文（基于标题和摘要，生成简短总结）
    """
    from app.services.paper_summarizer import quick_summarize

    # 获取论文信息
    paper = service.get_paper(paper_id, conference)
    if not paper:
        return APIResponse(success=False, message="论文不存在")

    # 调用 LLM 生成快速总结
    result = await quick_summarize(
        title=paper.title,
        abstract=paper.abstract or "",
    )

    if result["success"]:
        return APIResponse(
            data=result["data"],
            message="快速总结生成成功"
        )
    else:
        return APIResponse(
            success=False,
            message=result.get("message", "总结生成失败"),
            code=result.get("error", "SUMMARY_FAILED")
        )


@router.post("/{paper_id}/chat", response_model=APIResponse[PaperChatResponse])
async def chat_with_paper(
    paper_id: str,
    request: PaperChatRequest,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
    settings_service: SettingsService = Depends(get_settings_service),
):
    """
    与指定论文进行 AI 问答：基于论文标题/摘要/已有总结及历史对话，回答用户本轮提问。
    不落库，由前端在会话内维护完整对话历史。
    """
    from app.services.paper_summarizer import chat_about_paper

    paper = service.get_paper(paper_id, conference)
    if not paper:
        return APIResponse(success=False, message="论文不存在")

    profile_id = request.api_profile_id or paper.summary_api_profile_id
    model_name = request.model_name or paper.summary_model_name
    if not profile_id:
        return APIResponse(
            success=False,
            message="请先在论文总结设置中选择 API 配置，或先重新总结以保存该论文的模型来源。",
            code="SUMMARY_MODEL_NOT_FOUND",
        )
    try:
        llm_config = settings_service.build_llm_config(profile_id, model_name)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="INVALID_API_PROFILE")

    history = [{"role": m.role, "content": m.content} for m in request.history]
    result = await chat_about_paper(
        title=paper.title,
        abstract=paper.abstract or "",
        summary=paper.summary,
        message=request.message,
        history=history,
        temperature=request.temperature,
        max_tokens=request.max_tokens,
        llm_config=llm_config,
    )

    if result["success"]:
        return APIResponse(data=PaperChatResponse(reply=result["data"]["reply"]), message="回复成功")
    return APIResponse(
        success=False,
        message=result.get("message", "对话失败"),
        code=result.get("error", "CHAT_FAILED"),
    )


@router.post("/{paper_id}/summary/refine", response_model=APIResponse[SummaryRefineResponse])
async def refine_paper_summary(
    paper_id: str,
    request: SummaryRefineRequest,
    conference: str = Query(..., description="会议/数据库名"),
    service: PaperService = Depends(get_paper_service),
    settings_service: SettingsService = Depends(get_settings_service),
):
    """
    将一段 AI 对话中的有效信息智能融合进论文总结，并直接保存（不预览）。
    """
    from app.services.paper_summarizer import refine_summary_with_chat

    paper = service.get_paper(paper_id, conference)
    if not paper:
        return APIResponse(success=False, message="论文不存在")

    profile_id = request.api_profile_id or paper.summary_api_profile_id
    model_name = request.model_name or paper.summary_model_name
    if not profile_id:
        return APIResponse(
            success=False,
            message="请先在论文总结设置中选择 API 配置，或先重新总结以保存该论文的模型来源。",
            code="SUMMARY_MODEL_NOT_FOUND",
        )
    try:
        llm_config = settings_service.build_llm_config(profile_id, model_name)
    except ValueError as exc:
        return APIResponse(success=False, message=str(exc), code="INVALID_API_PROFILE")

    history = [{"role": m.role, "content": m.content} for m in request.history]
    result = await refine_summary_with_chat(
        title=paper.title,
        current_summary=paper.summary,
        history=history,
        temperature=request.temperature,
        max_tokens=request.max_tokens,
        llm_config=llm_config,
    )

    if not result["success"]:
        return APIResponse(
            success=False,
            message=result.get("message", "总结融合失败"),
            code=result.get("error", "REFINE_FAILED"),
        )

    new_summary = result["data"]["summary"]
    service.update_paper_summary(paper_id, conference, new_summary)
    return APIResponse(data=SummaryRefineResponse(summary=new_summary), message="已将对话内容融入总结并保存")


# ----------------------------------------------------------------------
# 论文引用次数（ZIAN_SYSTEM_MASTER_PLAN.md D 部分）：
# 单篇同步查询供论文详情页按需触发；批量任务用于主题库整体补齐，
# 与向量检索回填一致的设计——同一时间只允许一个批量任务运行，支持暂停。
# ----------------------------------------------------------------------
@router.post("/{paper_id}/citation", response_model=APIResponse[Dict[str, Any]])
async def fetch_paper_citation(
    paper_id: str,
    conference: str = Query(..., description="会议/数据库名"),
):
    """单篇同步查询并写回引用次数（DOI → arXiv ID → 标题三级降级）。

    底层 `fetch_and_save_one` 内部为同步 httpx 请求 + 指数退避重试，
    命中 S2 限流时最坏耗时可达数十秒，放到线程池执行避免阻塞事件循环。
    """
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None, get_citation_service().fetch_and_save_one, conference, paper_id
        )
        message = "引用次数已更新" if result.get("found") else "未能匹配到引用数据"
        return APIResponse(data=result, message=message)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.post("/citations/batch-refresh", response_model=APIResponse[Dict[str, Any]])
async def start_citation_batch_refresh(
    conference: str = Query(..., description="会议/数据库名"),
    only_theme: bool = Query(True, description="是否仅处理已归入主题的论文（推荐，避免误刷全库）"),
    refresh_stale_days: Optional[int] = Query(
        None, description="超过该天数未更新的记录会被重新刷新；缺省时仅处理从未获取过的论文"
    ),
):
    """启动引用次数批量获取后台任务；若已有任务在跑，直接返回该任务而不会重复创建。"""
    try:
        task = get_citation_service().start_batch_refresh(
            conference, only_theme=only_theme, refresh_stale_days=refresh_stale_days,
        )
        return APIResponse(data=task, message="引用次数批量获取任务已创建")
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.post("/citations/batch-refresh/pause", response_model=APIResponse[Dict[str, Any]])
async def pause_citation_batch_refresh():
    """暂停（取消）正在运行的引用次数批量获取任务，任务会在处理完当前项后安全停止。"""
    try:
        task = get_citation_service().pause_batch_refresh()
        return APIResponse(data=task, message="已请求暂停批量获取任务")
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.get("/citations/batch-refresh/status", response_model=APIResponse[Optional[Dict[str, Any]]])
async def get_citation_batch_refresh_status():
    """查询当前是否有正在运行的引用次数批量获取任务（供前端轮询进度）。"""
    return APIResponse(data=get_citation_service().get_running_task())


@router.get("/summary/status", response_model=APIResponse[dict])
async def get_summary_status():
    """
    获取 LLM 总结服务状态
    """
    from app.services.llm_providers import LLMNotConfiguredError, get_llm_client

    try:
        client = get_llm_client()
        return APIResponse(
            data={
                "configured": True,
                "provider": "configured",
            },
            message="LLM 服务已配置"
        )
    except LLMNotConfiguredError as e:
        return APIResponse(
            data={
                "configured": False,
                "provider": None,
            },
            message=str(e)
        )
