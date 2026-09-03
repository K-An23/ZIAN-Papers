"""AI 日报聚合 API。"""
import asyncio
from datetime import date as date_type
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.models.common import APIResponse
from app.services.daily_briefing_service import (
    DailyBriefingService,
    get_daily_briefing_service,
)

router = APIRouter()


@router.get("/dates", response_model=APIResponse[List[str]])
async def get_daily_briefing_dates(
    service: DailyBriefingService = Depends(get_daily_briefing_service),
):
    """获取所有已生成日报快照的日期列表（降序），供前端日期选择器使用。"""
    dates = service.list_available_dates()
    return APIResponse(data=dates, message="日期列表获取成功")


@router.post("/qbitai/sync", response_model=APIResponse[Dict[str, Any]])
async def sync_qbitai_today(
    service: DailyBriefingService = Depends(get_daily_briefing_service),
):
    """抓取量子位北京时间当天全部 AI 匹配内容，并写入今天的日报快照。

    当天快照缺失或损坏时会触发 `_build_briefing()`，内部含同步网络抓取
    （HN/RSS/GitHub Trending/HuggingFace）+ 批量 LLM 中文化调用，耗时可达数十秒，
    放到线程池执行避免阻塞事件循环。
    """
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, service.sync_qbitai_today)
    count = sum(1 for item in data.get("sections", {}).get("hotspots", []) if item.get("source") == "量子位")
    return APIResponse(data=data, message=f"量子位当天内容已同步：{count} 条")


@router.post("/generate", response_model=APIResponse[Dict[str, Any]])
async def generate_daily_briefing(
    service: DailyBriefingService = Depends(get_daily_briefing_service),
):
    """创建当天日报后台生成任务，避免浏览器请求被外部源或 LLM 阻塞。"""
    task_id = service.start_generation(force=True)
    return APIResponse(data={"task_id": task_id}, message="日报生成任务已创建或正在运行")


@router.get("", response_model=APIResponse[Dict[str, Any]])
async def get_daily_briefing(
    refresh: bool = Query(False, description="兼容旧调用；生成日报请改用 POST /generate"),
    date: Optional[str] = Query(None, description="查询指定日期的日报，格式 YYYY-MM-DD；缺省为今天"),
    service: DailyBriefingService = Depends(get_daily_briefing_service),
):
    """获取 AI 热点、论文精选和开源动态三栏日报。"""
    target_date: Optional[date_type] = None
    if date:
        try:
            target_date = date_type.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="date 参数格式应为 YYYY-MM-DD")

    # 读取接口绝不执行外部抓取或 LLM 调用；当天快照缺失时返回历史回退内容并后台生成。
    data = service.get_display_briefing(target_date=target_date)
    message = "日报快照已读取"
    if data.get("is_fallback"):
        message = "当天日报正在后台生成，当前展示最近可用快照"
    return APIResponse(data=data, message=message)
