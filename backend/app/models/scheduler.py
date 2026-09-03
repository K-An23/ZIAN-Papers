"""定时任务配置相关 Pydantic 模型：论文库主体爬取、数据源健康检测、AI 每日情报生成。"""
from typing import Optional

from pydantic import BaseModel, Field


class CrawlScheduleView(BaseModel):
    """论文库主体（主题库）每日爬取的定时配置。"""

    hour: int = Field(description="每日爬取的小时（0-23）")
    minute: int = Field(description="每日爬取的分钟（0-59）")
    time: str = Field(description="格式化后的时间，HH:MM")
    last_daily_crawl: Optional[str] = Field(default=None, description="上一次实际执行时间（ISO 格式）")


class CrawlScheduleUpdate(BaseModel):
    """更新论文库主体每日爬取时间。"""

    hour: int = Field(ge=0, le=23, description="每日爬取的小时（0-23）")
    minute: int = Field(ge=0, le=59, description="每日爬取的分钟（0-59）")


class DataSourceCheckScheduleView(BaseModel):
    """数据源健康检测的定时配置。"""

    interval_hours: int = Field(description="检测间隔（小时），例如 4 表示每 4 小时检测一次")
    hours_of_day: str = Field(description="实际生效的整点小时列表，例如 0,4,8,12,16,20")


class DataSourceCheckScheduleUpdate(BaseModel):
    """更新数据源健康检测间隔。"""

    interval_hours: int = Field(
        description="检测间隔（小时），必须能整除 24 以保证与零点对齐，可选值：1/2/3/4/6/8/12/24"
    )


class DailyBriefingScheduleView(BaseModel):
    """AI 每日情报定时生成的配置。"""

    hour: int = Field(description="每日生成的小时（0-23）")
    minute: int = Field(description="每日生成的分钟（0-59）")
    time: str = Field(description="格式化后的时间，HH:MM")


class DailyBriefingScheduleUpdate(BaseModel):
    """更新 AI 每日情报定时生成时间。"""

    hour: int = Field(ge=0, le=23, description="每日生成的小时（0-23）")
    minute: int = Field(ge=0, le=59, description="每日生成的分钟（0-59）")


class AllSchedulesView(BaseModel):
    """三个定时任务配置的汇总视图，供前端一次性加载。"""

    crawl: CrawlScheduleView
    data_source_check: DataSourceCheckScheduleView
    daily_briefing: DailyBriefingScheduleView
