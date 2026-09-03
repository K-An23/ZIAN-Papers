"""系统运行时 API 配置与论文总结提示词 API。"""
import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from app.models.common import APIResponse
from app.models.settings import (
    APIProfileCreate,
    APIProfileTestRequest,
    APIProfileUpdate,
    APIProfileView,
    DailyBriefingModelSettings,
    DailyBriefingModelUpdate,
    PromptUpdateRequest,
    UserPreferences,
    UserPreferencesUpdate,
    VectorSearchProfileCreate,
    VectorSearchProfileUpdate,
)
from app.services.settings_service import SettingsService, get_settings_service
from app.services.llm_usage_service import get_llm_usage_service
from app.services.background_task_service import get_background_task_service
from app.services.vector_search_service import get_vector_search_service

router = APIRouter()


def _bad_request(error: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(error))


@router.get("/providers", response_model=APIResponse[List[Dict[str, str]]])
def list_providers(service: SettingsService = Depends(get_settings_service)):
    """返回内置及 providers/ 目录自动发现的 Provider。"""
    return APIResponse(data=service.list_providers())


@router.get("/api-profiles", response_model=APIResponse[List[APIProfileView]])
def list_api_profiles(service: SettingsService = Depends(get_settings_service)):
    """列出可供论文总结选择的 API 配置档案。"""
    return APIResponse(data=service.list_api_profiles())


@router.post("/api-profiles", response_model=APIResponse[APIProfileView])
def create_api_profile(
    request: APIProfileCreate,
    service: SettingsService = Depends(get_settings_service),
):
    try:
        return APIResponse(data=service.create_api_profile(request), message="API 配置已新增")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.put("/api-profiles/{profile_id}", response_model=APIResponse[APIProfileView])
def update_api_profile(
    profile_id: str,
    request: APIProfileUpdate,
    service: SettingsService = Depends(get_settings_service),
):
    try:
        return APIResponse(data=service.update_api_profile(profile_id, request), message="API 配置已保存")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.delete("/api-profiles/{profile_id}", response_model=APIResponse[Dict[str, str]])
def delete_api_profile(
    profile_id: str,
    service: SettingsService = Depends(get_settings_service),
):
    try:
        service.delete_api_profile(profile_id)
        return APIResponse(data={"id": profile_id}, message="API 配置已删除")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.post("/api-profiles/test", response_model=APIResponse[Dict[str, str]])
async def test_api_profile(
    request: APIProfileTestRequest,
    service: SettingsService = Depends(get_settings_service),
):
    """使用当前表单数据进行真实模型请求，不会保存档案。"""
    try:
        return APIResponse(data=await service.test_api_profile(request), message="API 连接测试成功")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.get("/llm-usage", response_model=APIResponse[Dict[str, object]])
def get_llm_usage():
    """返回 SQLite 账本中的调用、Provider cache Token 与业务快照缓存统计。"""
    return APIResponse(data=get_llm_usage_service().overview())


@router.get("/background-tasks", response_model=APIResponse[List[Dict[str, Any]]])
def list_background_tasks(limit: int = 100):
    """列出统一后台任务中心中的近期任务状态。同步 def：内部会扫描并反序列化任务目录下
    所有 JSON 快照文件，任务数量变多后耗时会增长。"""
    return APIResponse(data=get_background_task_service().list_tasks(limit=limit))


@router.get("/background-tasks/{task_id}/logs", response_model=APIResponse[List[str]])
def get_background_task_logs(task_id: str, limit: int = 300):
    """读取指定后台任务的独立日志末尾。同步 def：内部会先完整读取日志文件再取末尾，
    日志较大时属于耗时 IO 操作。"""
    service = get_background_task_service()
    if service.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail="后台任务不存在")
    return APIResponse(data=service.get_logs(task_id, limit=limit))


@router.get("/vector-search-profiles", response_model=APIResponse[List[Dict[str, Any]]])
def list_vector_search_profiles():
    """列出全部向量检索配置档案（含向量覆盖统计与是否有运行中的回填任务）。

    同步 def：内部逐配置跨全部数据库执行 schema 检查与统计 SQL，耗时可能较长。
    """
    return APIResponse(data=get_vector_search_service().list_profiles())


@router.post("/vector-search-profiles", response_model=APIResponse[Dict[str, Any]])
def create_vector_search_profile(request: VectorSearchProfileCreate):
    """同步 def：内部会对全部数据库执行 schema 迁移（DDL）。"""
    try:
        return APIResponse(data=get_vector_search_service().create_profile(request.model_dump()), message="向量检索配置已新增")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.put("/vector-search-profiles/{profile_id}", response_model=APIResponse[Dict[str, Any]])
def update_vector_search_profile(profile_id: str, request: VectorSearchProfileUpdate):
    try:
        return APIResponse(data=get_vector_search_service().update_profile(profile_id, request.model_dump()), message="向量检索配置已保存")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.delete("/vector-search-profiles/{profile_id}", response_model=APIResponse[Dict[str, str]])
def delete_vector_search_profile(profile_id: str):
    """同步 def：内部会遍历所有数据库删除该 profile 的向量记录。"""
    try:
        get_vector_search_service().delete_profile(profile_id)
        return APIResponse(data={"id": profile_id}, message="向量检索配置已删除")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.post("/vector-search-profiles/{profile_id}/activate", response_model=APIResponse[Dict[str, Any]])
def activate_vector_search_profile(profile_id: str):
    """将指定配置设为当前启用（用于新论文自动补向量与检索融合），同一时间仅一份配置生效。"""
    try:
        return APIResponse(data=get_vector_search_service().set_active_profile(profile_id), message="已切换当前启用的向量检索配置")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.post("/vector-search-profiles/test", response_model=APIResponse[Dict[str, Any]])
async def test_vector_search_profile(payload: Dict[str, Any]):
    """测试向量模型连接。底层为同步 httpx 请求 + 最多 10 次指数退避重试，
    最坏情况可耗时十几分钟，放到线程池执行避免阻塞事件循环。"""
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, get_vector_search_service().test_embedding, payload)
        return APIResponse(data=result, message="向量模型连接测试成功")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.get("/vector-search-profiles/{profile_id}/preview", response_model=APIResponse[Dict[str, Any]])
def preview_vector_search_profile(profile_id: str):
    """预览该配置的向量覆盖情况（总数/已覆盖/待处理），各配置的统计相互独立。

    同步 def：内部需跨全部数据库执行 COUNT 统计 SQL。
    """
    try:
        return APIResponse(data=get_vector_search_service().preview_model_switch(profile_id))
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.post("/vector-search-profiles/{profile_id}/backfill", response_model=APIResponse[Dict[str, Any]])
def start_vector_search_backfill(profile_id: str):
    """启动该配置的全量回填任务；若已有任务在跑，直接返回该任务而不会重复创建。"""
    try:
        return APIResponse(data=get_vector_search_service().start_backfill(profile_id), message="向量回填任务已创建")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.post("/vector-search-profiles/{profile_id}/backfill/pause", response_model=APIResponse[Dict[str, Any]])
def pause_vector_search_backfill(profile_id: str):
    """暂停（取消）该配置正在运行的回填任务，任务会在处理完当前项后安全停止。"""
    try:
        return APIResponse(data=get_vector_search_service().pause_backfill(profile_id), message="已请求暂停回填任务")
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.get("/daily-briefing-model", response_model=APIResponse[DailyBriefingModelSettings])
def get_daily_briefing_model(service: SettingsService = Depends(get_settings_service)):
    """获取 AI 每日情报总结使用的模型配置，默认 gemini-3.5-flash-lite。"""
    return APIResponse(data=service.get_daily_briefing_model())


@router.put("/daily-briefing-model", response_model=APIResponse[DailyBriefingModelSettings])
def save_daily_briefing_model(
    request: DailyBriefingModelUpdate,
    service: SettingsService = Depends(get_settings_service),
):
    """保存 AI 每日情报总结使用的 API 档案与模型。"""
    try:
        return APIResponse(
            data=service.save_daily_briefing_model(request), message="日报总结模型已保存"
        )
    except Exception as exc:
        raise _bad_request(exc) from exc


@router.get("/prompts/paper-summary", response_model=APIResponse[Dict[str, object]])
def get_paper_summary_prompt(service: SettingsService = Depends(get_settings_service)):
    return APIResponse(data=service.get_paper_summary_prompt())


@router.put("/prompts/paper-summary", response_model=APIResponse[Dict[str, object]])
def save_paper_summary_prompt(
    request: PromptUpdateRequest,
    service: SettingsService = Depends(get_settings_service),
):
    return APIResponse(
        data=service.save_paper_summary_prompt(request.content),
        message="论文总结系统提示词已保存",
    )


@router.post("/prompts/paper-summary/reset", response_model=APIResponse[Dict[str, object]])
def reset_paper_summary_prompt(service: SettingsService = Depends(get_settings_service)):
    return APIResponse(
        data=service.reset_paper_summary_prompt(),
        message="已恢复内置论文总结系统提示词",
    )


@router.get("/user-preferences", response_model=APIResponse[UserPreferences])
def get_user_preferences(service: SettingsService = Depends(get_settings_service)):
    """获取用户设置页面「通知设置」的当前配置，持久化于服务端。"""
    return APIResponse(data=service.get_user_preferences())


@router.put("/user-preferences", response_model=APIResponse[UserPreferences])
def save_user_preferences(
    request: UserPreferencesUpdate,
    service: SettingsService = Depends(get_settings_service),
):
    """保存用户设置页面「通知设置」，立即持久化，跨设备/跨会话均可读取。"""
    try:
        return APIResponse(data=service.save_user_preferences(request), message="通知设置已保存")
    except Exception as exc:
        raise _bad_request(exc) from exc
