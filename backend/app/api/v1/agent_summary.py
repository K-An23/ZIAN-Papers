"""桌面 agent 总结 API（只读）。

抓取与 AI 总结已移交桌面端 agent，本模块只提供读取接口，
不会触发任何外部网络请求或 LLM 调用。
"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from app.models.common import APIResponse
from app.services.agent_summary_service import (
    AgentSummaryService,
    get_agent_summary_service,
)

router = APIRouter()


@router.get("/status", response_model=APIResponse[Dict[str, Any]])
async def get_agent_status(
    service: AgentSummaryService = Depends(get_agent_summary_service),
):
    """报告投递箱状态：agent 是否在正常投递、有哪些周期的总结可用。"""
    return APIResponse(data=service.status(), message="agent 投递箱状态获取成功")


@router.get("/trend", response_model=APIResponse[Dict[str, Any]])
async def get_trend_state(
    service: AgentSummaryService = Depends(get_agent_summary_service),
):
    """主看板数据：当前热点主题与热度变化。"""
    data = service.get_trend_state()
    message = "趋势状态读取成功" if data.get("available") else f"趋势状态不可用：{data.get('error', '')}"
    return APIResponse(data=data, message=message)


@router.get("/daily", response_model=APIResponse[Dict[str, Any]])
async def get_daily_summary(
    date: str = Query(None, description="日期，格式 YYYY-MM-DD；缺省取最新一天"),
    service: AgentSummaryService = Depends(get_agent_summary_service),
):
    """每日总结。"""
    return APIResponse(data=service.get_daily(date), message="每日总结读取完成")


@router.get("/weekly", response_model=APIResponse[Dict[str, Any]])
async def get_weekly_summary(
    period: str = Query(None, description="周标识，格式 YYYY-Www（如 2026-W38）；缺省取最新一周"),
    service: AgentSummaryService = Depends(get_agent_summary_service),
):
    """周报。"""
    return APIResponse(data=service.get_weekly(period), message="周报读取完成")


@router.get("/monthly", response_model=APIResponse[Dict[str, Any]])
async def get_monthly_summary(
    period: str = Query(None, description="月标识，格式 YYYY-MM（如 2026-09）；缺省取最新一月"),
    service: AgentSummaryService = Depends(get_agent_summary_service),
):
    """月报。"""
    return APIResponse(data=service.get_monthly(period), message="月报读取完成")
