"""
提取相关 API 路由

注意：除 `extract_paper`（内部调用真正的异步 LLM 提取函数）外，
其余路由均声明为 `def`（同步）而非 `async def`。FastAPI 会将同步路由
自动放入线程池执行，而 `extraction_service` 的方法全部是同步数据库
操作，若声明为 `async def` 却直接调用，会在事件循环线程里执行阻塞
查询，拖慢整个后端对其他请求的响应。
"""
import asyncio
import json
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.logging_config import get_logger
from app.models.common import APIResponse

logger = get_logger(__name__)
from app.models.extraction import (
    CheckPublishedResponse,
    ExtractionResult,
    ExtractPaperRequest,
    PaperExtractionSummary,
    Phenomenon,
    PhenomenonCreate,
    PhenomenonMergeRequest,
    PhenomenonUpdate,
    ProblemSolution,
    ProblemSolutionCreate,
    ProblemSolutionMergeRequest,
    ProblemSolutionUpdate,
    PublishManualRequest,
)
from app.models.paper import PaperUpdate
from app.services.extraction_service import ExtractionService, get_extraction_service
from app.services.paper_service import PaperService, get_paper_service
from app.services.settings_service import SettingsService, get_settings_service

router = APIRouter()


@router.get("/phenomena", response_model=APIResponse[List[Phenomenon]])
def get_phenomena(
    search: Optional[str] = None,
    service: ExtractionService = Depends(get_extraction_service),
):
    """获取所有实验现象"""
    phenomena = service.get_all_phenomena(search)
    return APIResponse(data=phenomena)


@router.post("/phenomena")
def create_phenomenon(
    payload: PhenomenonCreate,
    service: ExtractionService = Depends(get_extraction_service),
):
    """创建实验现象"""
    phenomenon_id = service.create_phenomenon(payload.content, payload.paper_ids)
    return APIResponse(data={"id": phenomenon_id}, message="创建成功")


@router.put("/phenomena/{phenomenon_id}")
def update_phenomenon(
    phenomenon_id: int,
    payload: PhenomenonUpdate,
    service: ExtractionService = Depends(get_extraction_service),
):
    """更新实验现象内容或关联论文"""
    existing = next(
        (item for item in service.get_all_phenomena() if item.id == phenomenon_id), None
    )
    success = service.update_phenomenon(
        phenomenon_id,
        content=payload.content,
        paper_ids=payload.paper_ids,
        paper_titles=payload.paper_titles,
    )
    if not success:
        raise HTTPException(status_code=404, detail="实验现象不存在")
    paper_ids = payload.paper_ids or (existing.paper_ids.split(",") if existing and existing.paper_ids else [])
    service.sync_global_knowledge_to_papers(paper_ids)
    return APIResponse(message="更新成功")


@router.delete("/phenomena/{phenomenon_id}")
def delete_phenomenon(
    phenomenon_id: int,
    service: ExtractionService = Depends(get_extraction_service),
):
    """删除实验现象"""
    success = service.delete_phenomenon(phenomenon_id)
    if not success:
        raise HTTPException(status_code=404, detail="实验现象不存在")
    return APIResponse(message="删除成功")


@router.post("/phenomena/{phenomenon_id}/merge")
def merge_phenomena(
    phenomenon_id: int,
    payload: PhenomenonMergeRequest,
    service: ExtractionService = Depends(get_extraction_service),
):
    """合并实验现象：将 payload.source_id 合并进 phenomenon_id（作为目标）"""
    success = service.merge_phenomena(payload.source_id, phenomenon_id)
    return APIResponse(success=success, message="合并成功" if success else "合并失败")


@router.get("/problem-solutions", response_model=APIResponse[List[ProblemSolution]])
def get_problem_solutions(
    search: Optional[str] = None,
    service: ExtractionService = Depends(get_extraction_service),
):
    """获取所有问题-解决方案"""
    solutions = service.get_all_problem_solutions(search)
    return APIResponse(data=solutions)


@router.post("/problem-solutions")
def create_problem_solution(
    payload: ProblemSolutionCreate,
    service: ExtractionService = Depends(get_extraction_service),
):
    """创建问题-解决方案"""
    record_id = service.create_problem_solution(payload.problem, payload.solutions)
    return APIResponse(data={"id": record_id}, message="创建成功")


@router.put("/problem-solutions/{record_id}")
def update_problem_solution(
    record_id: int,
    payload: ProblemSolutionUpdate,
    service: ExtractionService = Depends(get_extraction_service),
):
    """更新问题-解决方案"""
    existing = next(
        (item for item in service.get_all_problem_solutions() if item.id == record_id), None
    )
    success = service.update_problem_solution(
        record_id, problem=payload.problem, solutions=payload.solutions, status=payload.status
    )
    if not success:
        raise HTTPException(status_code=404, detail="记录不存在")
    solutions = payload.solutions
    if solutions is None and existing:
        try:
            solutions = json.loads(existing.solutions or "{}")
        except json.JSONDecodeError:
            solutions = {}
    service.sync_global_knowledge_to_papers(list((solutions or {}).keys()))
    return APIResponse(message="更新成功")


@router.delete("/problem-solutions/{record_id}")
def delete_problem_solution(
    record_id: int,
    service: ExtractionService = Depends(get_extraction_service),
):
    """删除问题-解决方案"""
    success = service.delete_problem_solution(record_id)
    if not success:
        raise HTTPException(status_code=404, detail="记录不存在")
    return APIResponse(message="删除成功")


@router.post("/problem-solutions/{record_id}/merge")
def merge_problem_solutions(
    record_id: int,
    payload: ProblemSolutionMergeRequest,
    service: ExtractionService = Depends(get_extraction_service),
):
    """合并问题-解决方案：将 payload.source_id 合并进 record_id（作为目标）"""
    success = service.merge_problem_solutions(payload.source_id, record_id)
    return APIResponse(success=success, message="合并成功" if success else "合并失败")


@router.post("/publish")
def publish_extraction(
    result: ExtractionResult,
    force: bool = False,
    service: ExtractionService = Depends(get_extraction_service),
):
    """发布提取结果到全局数据库

    发布失败返回 200 + success=False，避免前端全局知识库页面抛出未处理异常；
    调用方可根据 payload 中的 error 字段决定重试或提示用户。
    """
    try:
        service.publish_to_global_db(result, force)
    except ValueError as exc:
        return APIResponse(success=False, message=f"发布失败: {exc}", code="PUBLISH_VALIDATION_ERROR")
    except Exception as exc:
        logger.exception("发布提取结果到全局数据库失败")
        return APIResponse(success=False, message=f"发布失败: {exc}", code="PUBLISH_ERROR")
    return APIResponse(message="发布成功")


@router.post("/publish-manual")
def publish_manual(
    request: PublishManualRequest,
    service: ExtractionService = Depends(get_extraction_service),
):
    """发布手动编辑内容

    与 /publish 一致：发布失败时返回 200 + success=False，保持前端交互稳定。
    """
    try:
        service.publish_manual_content(request)
    except ValueError as exc:
        return APIResponse(success=False, message=f"发布失败: {exc}", code="PUBLISH_VALIDATION_ERROR")
    except Exception as exc:
        logger.exception("发布手动内容到全局数据库失败")
        return APIResponse(success=False, message=f"发布失败: {exc}", code="PUBLISH_ERROR")
    return APIResponse(message="发布成功")


@router.get("/by-paper/{paper_id}", response_model=APIResponse[PaperExtractionSummary])
def get_extraction_by_paper(
    paper_id: str,
    service: ExtractionService = Depends(get_extraction_service),
):
    """查询论文关联的所有实验现象和问题-解决方案"""
    summary = service.get_by_paper_id(paper_id)
    return APIResponse(data=summary)


@router.get("/check-published/{paper_id}", response_model=APIResponse[CheckPublishedResponse])
def check_published(
    paper_id: str,
    service: ExtractionService = Depends(get_extraction_service),
):
    """检查论文是否已发布"""
    result = service.check_published(paper_id)
    return APIResponse(data=result)


@router.post("/extract-paper", response_model=APIResponse[dict])
async def extract_paper(
    request: ExtractPaperRequest,
    paper_service: PaperService = Depends(get_paper_service),
    settings_service: SettingsService = Depends(get_settings_service),
):
    """
    对单篇论文进行结构化信息提取（实验模型/对比方法/评估指标/数据集/核心问题/实验现象/问题-解决方案），
    并将结果写回论文表的提取字段，供主题详情页“提取结果”标签页展示与统计图表使用。
    使用系统全局默认的 LLM 配置（与批量提取保持一致，避免每次都要求前端传递 API 档案）。
    """
    from app.services.paper_extractor import extract_paper_content

    loop = asyncio.get_running_loop()

    try:
        paper = await loop.run_in_executor(
            None, paper_service.get_paper, request.paper_id, request.conference
        )
    except Exception:
        paper = None
    if not paper:
        return APIResponse(success=False, message="论文不存在，无法读取其总结模型配置", code="PAPER_NOT_FOUND")
    abstract = paper.abstract or ""
    profile_id = request.api_profile_id or paper.summary_api_profile_id
    model_name = request.model_name or paper.summary_model_name
    if not profile_id:
        return APIResponse(
            success=False,
            message="该论文没有已保存的总结模型配置，请点击“重新总结”后自动完成提取。",
            code="SUMMARY_MODEL_NOT_FOUND",
        )
    try:
        llm_config = settings_service.build_llm_config(profile_id, model_name)
    except ValueError as exc:
        return APIResponse(success=False, message=f"无法复用总结模型：{exc}", code="INVALID_API_PROFILE")

    result = await extract_paper_content(
        title=request.title,
        summary=request.summary,
        abstract=abstract,
        llm_config=llm_config,
        usage_scenario="手动重新提取",
    )

    if not result["success"]:
        # 失败不留旧内容：手动/批量重新提取失败时，上一次成功提取的历史内容一并清空，
        # 只保留失败状态与原因（用户点击“重新提取/重试”即表示不再需要旧内容）。
        await loop.run_in_executor(
            None,
            paper_service.update_paper,
            request.paper_id,
            request.conference,
            PaperUpdate(
                extraction_status="failed",
                extraction_error=result.get("message", "提取失败"),
                metadata_json="[]",
                core_question="",
                general_phenomena="[]",
                method_solutions_json="{}",
            ),
        )
        # 同步其它页面：旧的自动提取结果已发布到全局现象/解决方案页，
        # 失败即视为旧内容作废，一并撤销该论文的 auto 全局条目（manual 保留）。
        await loop.run_in_executor(
            None,
            lambda: get_extraction_service().remove_paper_contributions(
                request.paper_id, auto_only=True
            ),
        )
        return APIResponse(
            success=False,
            message=result.get("message", "提取失败"),
            code=result.get("error", "EXTRACTION_FAILED"),
        )

    data = result["data"]
    await loop.run_in_executor(
        None,
        paper_service.update_paper,
        request.paper_id,
        request.conference,
        PaperUpdate(
            extraction_status="completed",
            extraction_error=None,
            metadata_json=json.dumps(data["metadata"], ensure_ascii=False),
            core_question=data["core_question"],
            general_phenomena=json.dumps(data["general_phenomena"], ensure_ascii=False),
            method_solutions_json=json.dumps(data["method_solutions"], ensure_ascii=False),
        ),
    )
    # 发布失败不影响本地提取结果；记录状态供页面提示和后续重试。
    global_sync_status = "completed"
    global_sync_error = None
    try:
        await loop.run_in_executor(
            None,
            get_extraction_service().publish_to_global_db,
            ExtractionResult(
                paper_id=request.paper_id,
                paper_title=request.title,
                general_phenomena=data["general_phenomena"],
                problem_solutions=data["method_solutions"],
            ),
            True,
        )
        await loop.run_in_executor(
            None,
            paper_service.update_paper,
            request.paper_id,
            request.conference,
            PaperUpdate(
                global_sync_status="completed",
                global_sync_error="",
                global_synced_at=datetime.now(),
            ),
        )
    except Exception as exc:
        global_sync_status = "failed"
        global_sync_error = str(exc)
        await loop.run_in_executor(
            None,
            paper_service.update_paper,
            request.paper_id,
            request.conference,
            PaperUpdate(global_sync_status="failed", global_sync_error=global_sync_error),
        )

    return APIResponse(
        data={
            "extraction_status": "completed",
            "extraction_error": None,
            "global_sync_status": global_sync_status,
            "global_sync_error": global_sync_error,
            "metadata_json": json.dumps(data["metadata"], ensure_ascii=False),
            "core_question": data["core_question"],
            "general_phenomena": json.dumps(data["general_phenomena"], ensure_ascii=False),
            "method_solutions_json": json.dumps(data["method_solutions"], ensure_ascii=False),
            "raw_response": result.get("raw_response", ""),
        },
        message="提取成功",
    )


@router.post("/paper/{paper_id}/unpublish", response_model=APIResponse[dict])
def unpublish_paper(
    paper_id: str,
    service: ExtractionService = Depends(get_extraction_service),
):
    """从全局知识库（实验现象 / 问题-解决方案）移除该论文的自动提取发布记录。

    供“论文提取失败 / 重新总结失败后的同步清理”调用：失败即视为旧内容作废，
    已发布到其它页面的自动条目应同步撤销；手动(manual)条目保留。
    幂等：无论该论文是否发布过均可调用。
    """
    removed = service.remove_paper_contributions(paper_id, auto_only=True)
    return APIResponse(
        data={"removed_rows": removed},
        message=(
            f"已同步移除该论文在全局知识库中的 {removed} 条自动条目"
            if removed
            else "该论文在全局知识库中没有需要移除的自动条目"
        ),
    )
