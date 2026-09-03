"""定时任务配置 API：论文库主体每日爬取、数据源健康检测间隔、AI 每日情报生成时间。

三个定时任务均由 app.services.crawl_scheduler.CrawlScheduler 统一调度；
本模块只负责读取/更新其时间配置，并在更新后立即触发重新调度，无需重启服务。
"""
from fastapi import APIRouter, HTTPException

from app.models.common import APIResponse
from app.models.scheduler import (
    AllSchedulesView,
    CrawlScheduleUpdate,
    CrawlScheduleView,
    DailyBriefingScheduleUpdate,
    DailyBriefingScheduleView,
    DataSourceCheckScheduleUpdate,
    DataSourceCheckScheduleView,
)
from app.services.crawl_scheduler import get_scheduler

router = APIRouter()


def _require_scheduler():
    scheduler = get_scheduler()
    if scheduler is None:
        raise HTTPException(status_code=503, detail="调度器尚未初始化，请稍后重试")
    return scheduler


@router.get("/all", response_model=APIResponse[AllSchedulesView])
async def get_all_schedules():
    """一次性返回三个定时任务的当前配置，供系统配置页面加载。"""
    scheduler = _require_scheduler()

    crawl_time = scheduler.get_schedule()
    crawl_hour, crawl_minute = map(int, crawl_time.split(":"))

    interval_hours = scheduler.get_data_source_check_interval_hours()
    hours_of_day = ",".join(str(h) for h in range(0, 24, interval_hours))

    briefing_time = scheduler.get_daily_briefing_time()
    briefing_hour, briefing_minute = map(int, briefing_time.split(":"))

    return APIResponse(data=AllSchedulesView(
        crawl=CrawlScheduleView(
            hour=crawl_hour,
            minute=crawl_minute,
            time=crawl_time,
            last_daily_crawl=scheduler.status.get("last_daily_crawl"),
        ),
        data_source_check=DataSourceCheckScheduleView(
            interval_hours=interval_hours,
            hours_of_day=hours_of_day,
        ),
        daily_briefing=DailyBriefingScheduleView(
            hour=briefing_hour,
            minute=briefing_minute,
            time=briefing_time,
        ),
    ))


@router.get("/crawl-schedule", response_model=APIResponse[CrawlScheduleView])
async def get_crawl_schedule():
    """获取论文库主体（主题库）每日爬取的定时配置。"""
    scheduler = _require_scheduler()
    time_str = scheduler.get_schedule()
    hour, minute = map(int, time_str.split(":"))
    return APIResponse(data=CrawlScheduleView(
        hour=hour,
        minute=minute,
        time=time_str,
        last_daily_crawl=scheduler.status.get("last_daily_crawl"),
    ))


@router.post("/crawl-schedule", response_model=APIResponse[CrawlScheduleView])
async def update_crawl_schedule(request: CrawlScheduleUpdate):
    """更新论文库主体每日爬取时间，立即生效（无需重启服务）。"""
    scheduler = _require_scheduler()
    if not scheduler.set_schedule(request.hour, request.minute):
        raise HTTPException(status_code=400, detail="时间参数不合法")
    time_str = scheduler.get_schedule()
    return APIResponse(
        data=CrawlScheduleView(
            hour=request.hour,
            minute=request.minute,
            time=time_str,
            last_daily_crawl=scheduler.status.get("last_daily_crawl"),
        ),
        message=f"论文库每日爬取时间已更新为 {time_str}",
    )


@router.get("/data-source-check-schedule", response_model=APIResponse[DataSourceCheckScheduleView])
async def get_data_source_check_schedule():
    """获取数据源健康检测的定时配置。"""
    scheduler = _require_scheduler()
    interval_hours = scheduler.get_data_source_check_interval_hours()
    hours_of_day = ",".join(str(h) for h in range(0, 24, interval_hours))
    return APIResponse(data=DataSourceCheckScheduleView(
        interval_hours=interval_hours,
        hours_of_day=hours_of_day,
    ))


@router.post("/data-source-check-schedule", response_model=APIResponse[DataSourceCheckScheduleView])
async def update_data_source_check_schedule(request: DataSourceCheckScheduleUpdate):
    """更新数据源健康检测间隔，立即生效（无需重启服务）。"""
    scheduler = _require_scheduler()
    if not scheduler.set_data_source_check_interval_hours(request.interval_hours):
        raise HTTPException(
            status_code=400,
            detail="检测间隔必须能整除 24 小时，可选值：1/2/3/4/6/8/12/24",
        )
    interval_hours = scheduler.get_data_source_check_interval_hours()
    hours_of_day = ",".join(str(h) for h in range(0, 24, interval_hours))
    return APIResponse(
        data=DataSourceCheckScheduleView(interval_hours=interval_hours, hours_of_day=hours_of_day),
        message=f"数据源健康检测间隔已更新为每 {interval_hours} 小时一次（{hours_of_day} 时整点）",
    )


@router.get("/daily-briefing-schedule", response_model=APIResponse[DailyBriefingScheduleView])
async def get_daily_briefing_schedule():
    """获取 AI 每日情报定时生成时间。"""
    scheduler = _require_scheduler()
    time_str = scheduler.get_daily_briefing_time()
    hour, minute = map(int, time_str.split(":"))
    return APIResponse(data=DailyBriefingScheduleView(hour=hour, minute=minute, time=time_str))


@router.post("/daily-briefing-schedule", response_model=APIResponse[DailyBriefingScheduleView])
async def update_daily_briefing_schedule(request: DailyBriefingScheduleUpdate):
    """更新 AI 每日情报定时生成时间，立即生效（无需重启服务）。"""
    scheduler = _require_scheduler()
    if not scheduler.set_daily_briefing_time(request.hour, request.minute):
        raise HTTPException(status_code=400, detail="时间参数不合法")
    time_str = scheduler.get_daily_briefing_time()
    return APIResponse(
        data=DailyBriefingScheduleView(hour=request.hour, minute=request.minute, time=time_str),
        message=f"AI 每日情报定时生成时间已更新为 {time_str}",
    )
