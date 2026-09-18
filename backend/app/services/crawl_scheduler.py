"""
爬取调度器服务
处理自动爬取调度、数据源健康检测的定时刷新、AI 日报的每日定时生成
"""
import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import text

from app.config import settings
from app.core.database import db_manager
from app.core.theme_tags import split_themes
from app.logging_config import get_logger
from app.services.arxiv_service import get_arxiv_service
from app.services.background_task_service import get_background_task_service

logger = get_logger(__name__)

# 数据源健康检测间隔的默认值（小时）：与零点对齐，每 4 小时一次
_DEFAULT_DATA_SOURCE_CHECK_INTERVAL_HOURS = 4
# AI 每日情报的默认定时生成时间。
# 三路信源（HN/HF Daily Papers/GitHub Trending）的活跃高峰均集中在北京时间夜间
# （对应欧美白天到傍晚），09:00 抓取会拿到"刚起步、还没攒够热度"的半成品数据。
# 改为 23:00，确保抓到的是前一晚已充分沉淀过的内容（详见 ZIAN_SYSTEM_MASTER_PLAN.md B 部分）。
_DEFAULT_DAILY_BRIEFING_HOUR = 23
_DEFAULT_DAILY_BRIEFING_MINUTE = 0
# 数据源检测间隔仅允许能整除 24 的取值，保证每次调度都能与零点对齐
_ALLOWED_CHECK_INTERVAL_HOURS = (1, 2, 3, 4, 6, 8, 12, 24)


class CrawlScheduler:
    """爬取调度器"""

    def __init__(self) -> None:
        self.scheduler = AsyncIOScheduler()
        self.status_file = settings.scheduler.status_file
        self.today_stats_file = settings.scheduler.today_stats_file
        self.status = self._load_status()
        self.today_stats = self._load_today_stats()
        self.known_themes: Set[str] = set()

    def _load_status(self) -> Dict[str, Any]:
        """加载状态"""
        if self.status_file.exists():
            try:
                with open(self.status_file, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    loaded.setdefault(
                        "data_source_check_interval_hours",
                        _DEFAULT_DATA_SOURCE_CHECK_INTERVAL_HOURS,
                    )
                    loaded.setdefault(
                        "daily_briefing_time",
                        f"{_DEFAULT_DAILY_BRIEFING_HOUR:02d}:{_DEFAULT_DAILY_BRIEFING_MINUTE:02d}",
                    )
                    return loaded
            except Exception as e:
                logger.error(f"加载状态失败: {e}")
        return {
            "themes": {},
            "last_daily_crawl": None,
            "last_daily_crawl_time": None,
            "total_crawled": 0,
            "daily_crawl_time": f"{settings.scheduler.daily_crawl_hour:02d}:{settings.scheduler.daily_crawl_minute:02d}",
            "data_source_check_interval_hours": _DEFAULT_DATA_SOURCE_CHECK_INTERVAL_HOURS,
            "daily_briefing_time": f"{_DEFAULT_DAILY_BRIEFING_HOUR:02d}:{_DEFAULT_DAILY_BRIEFING_MINUTE:02d}",
        }

    def _save_status(self) -> None:
        """保存状态"""
        try:
            self.status_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.status_file, "w", encoding="utf-8") as f:
                json.dump(self.status, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存状态失败: {e}")

    def _load_today_stats(self) -> Dict[str, Any]:
        """加载今日统计"""
        today = datetime.now().strftime("%Y-%m-%d")
        if self.today_stats_file.exists():
            try:
                with open(self.today_stats_file, "r", encoding="utf-8") as f:
                    stats = json.load(f)
                    if stats.get("date") == today:
                        return stats
            except Exception as e:
                logger.error(f"加载今日统计失败: {e}")
        return {
            "date": today,
            "tasks": [],
            "total_added": 0,
            "last_update": None,
        }

    def _save_today_stats(self) -> None:
        """保存今日统计"""
        try:
            self.today_stats_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.today_stats_file, "w", encoding="utf-8") as f:
                json.dump(self.today_stats, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存今日统计失败: {e}")

    def _init_known_themes(self) -> None:
        """初始化已知主题"""
        try:
            db_themes = self._get_db_themes()
            self.known_themes = db_themes.copy()
            logger.info(f"从数据库加载 {len(self.known_themes)} 个已知主题")
            self._cleanup_status_themes(db_themes)
        except Exception as e:
            logger.error(f"初始化已知主题失败: {e}")
            self.known_themes = set()

    def _get_db_themes(self) -> Set[str]:
        """从数据库获取所有已知主题。theme 字段为分隔符多值存储（如 "A|B"），
        需在 Python 层拆分后再去重，否则跨主题论文会被当成一个复合的"主题字符串"。"""
        themes = set()
        for db_name, engine in db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    result = conn.execute(
                        text("SELECT theme FROM papers WHERE theme IS NOT NULL AND theme != ''")
                    )
                    for row in result:
                        themes.update(split_themes(row[0]))
            except Exception as e:
                logger.error(f"获取主题失败 [{db_name}]: {e}")
        return themes

    def _cleanup_status_themes(self, db_themes: Set[str]) -> None:
        """清理状态中的无效主题"""
        db_themes_lower = {t.lower() for t in db_themes}
        to_remove = [
            theme
            for theme in self.status.get("themes", {}).keys()
            if theme.lower() not in db_themes_lower
        ]
        if to_remove:
            logger.info(f"清理无效主题: {to_remove}")
            for theme in to_remove:
                del self.status["themes"][theme]
            self._save_status()

    def is_new_theme(self, theme: str) -> bool:
        """检查是否为新主题"""
        return theme not in self.known_themes

    def mark_theme_as_done(self, theme: str) -> None:
        """标记主题为已处理"""
        self.known_themes.add(theme)

    def get_schedule(self) -> str:
        """获取定时爬取时间"""
        return self.status.get("daily_crawl_time", "02:00")

    def set_schedule(self, hour: int, minute: int) -> bool:
        """设置定时爬取时间"""
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return False

        time_str = f"{hour:02d}:{minute:02d}"
        self.status["daily_crawl_time"] = time_str
        self._save_status()

        # 重新调度任务
        self._reschedule_daily_crawl()
        return True

    def _reschedule_daily_crawl(self) -> None:
        """重新调度每日爬取任务"""
        try:
            self.scheduler.remove_job("daily_crawl")
        except Exception:
            pass

        time_str = self.get_schedule()
        hour, minute = map(int, time_str.split(":"))

        self.scheduler.add_job(
            self._daily_crawl_job,
            trigger=CronTrigger(hour=hour, minute=minute),
            id="daily_crawl",
            name="Daily ArXiv Crawl",
            replace_existing=True,
        )
        logger.info(f"已设置每日爬取时间为: {hour:02d}:{minute:02d}")

    async def _daily_crawl_job(self) -> None:
        """每日爬取任务"""
        tracker = get_background_task_service()
        task_id = tracker.create_task("scheduled_daily_crawl", "定时主题论文抓取", total=len(self.known_themes))
        tracker.update_task(task_id, status="running", message="开始每日主题论文抓取")
        logger.info("开始每日爬取任务")

        theme_list = sorted(self.known_themes)
        for index, theme in enumerate(theme_list, start=1):
            # 主题之间留出间隔：16 个主题连续猛发请求会直接触发 arXiv 429，
            # 导致整轮抓取全灭（详见 config.ArxivConfig.theme_interval）。
            if index > 1:
                interval = settings.arxiv.theme_interval
                if interval > 0:
                    await asyncio.sleep(interval)
            tracker.update_task(task_id, processed=index - 1, current_item=theme, message=f"正在抓取主题：{theme}")
            await self._crawl_theme(theme)
            tracker.update_task(task_id, processed=index)

        tracker.complete(task_id, "定时主题论文抓取完成")
        self.status["last_daily_crawl"] = datetime.now().isoformat()
        self._save_status()
        logger.info("每日爬取任务完成")

    async def _crawl_theme(self, theme: str) -> None:
        """爬取单个主题"""
        try:
            # 获取主题关键词
            from app.services.theme_service import get_theme_service

            theme_service = get_theme_service()
            keywords = theme_service.get_keywords_for_theme(theme)

            if not keywords:
                # 使用主题名生成关键词
                keywords = [self._theme_to_keywords(theme)]

            arxiv_service = get_arxiv_service()
            succeeded_years = 0

            for index, year in enumerate(settings.arxiv.default_years):
                # 同一主题的多年份查询之间也要留间隔，避免瞬间连发被限流。
                if index > 0 and settings.arxiv.theme_interval > 0:
                    await asyncio.sleep(settings.arxiv.theme_interval)
                papers = await arxiv_service.search_papers(
                    keywords=";".join(keywords),
                    year=year,
                    max_results=50,
                )
                if papers:
                    await arxiv_service.save_papers(papers)
                    succeeded_years += 1

            if succeeded_years == 0:
                logger.error(f"主题 '{theme}' 全部年份均未取到数据（可能被 arXiv 限流）")
            else:
                logger.info(f"主题 '{theme}' 爬取完成（{succeeded_years} 个年份有数据）")

        except Exception as e:
            logger.error(f"爬取主题 '{theme}' 失败: {e}")

    def _theme_to_keywords(self, theme: str) -> str:
        """主题转关键词"""
        cleaned = re.sub(r"[^\w\s]", "", theme)
        words = cleaned.split()
        return ";".join(words)

    async def _check_data_sources_job(self) -> None:
        """定时刷新数据源健康状态缓存。

        探测函数本身是同步阻塞的网络请求，放到线程池中执行，避免阻塞事件循环。
        """
        tracker = get_background_task_service()
        task_id = tracker.create_task("data_source_health_check", "数据源健康检测", total=1)
        tracker.update_task(task_id, status="running", message="开始检测数据源")
        logger.info("开始定时数据源健康检测")
        try:
            from app.services.data_source_health_service import refresh_data_source_cache

            loop = asyncio.get_event_loop()
            with ThreadPoolExecutor(max_workers=1) as executor:
                await loop.run_in_executor(executor, refresh_data_source_cache)
            tracker.update_task(task_id, processed=1, succeeded=1)
            tracker.complete(task_id, "数据源健康检测完成，缓存已刷新")
            logger.info("数据源健康检测完成，缓存已刷新")
        except Exception as e:
            tracker.fail(task_id, f"数据源健康检测失败: {e}")
            logger.error(f"数据源健康检测失败: {e}")

    async def _generate_daily_briefing_job(self) -> None:
        """定时生成当日 AI 日报快照。

        统一走 `start_generation()` 启动后台线程，而不是在此直接调用 `get_briefing()`：
        这样定时任务的 task_id 会登记到后台任务存储中，前端补齐逻辑与各接口
        才能通过 `find_active_task()` 发现"定时任务已经在跑"，从而复用而非重复开跑。
        构建过程（网络请求 + LLM 调用）在该线程内执行，不阻塞事件循环。
        """
        logger.info("开始定时生成 AI 日报")
        try:
            from app.services.daily_briefing_service import get_daily_briefing_service

            service = get_daily_briefing_service()
            # start_generation 内部已处理去重：若其它入口正在生成，会复用同一任务。
            task_id = await asyncio.get_event_loop().run_in_executor(
                None, lambda: service.start_generation(force=True)
            )
            logger.info("AI 日报定时生成任务已提交：task_id=%s", task_id)
        except Exception as e:
            logger.error(f"AI 日报定时生成失败: {e}")

    # ------------------------------------------------------------------
    # 数据源健康检测：检测间隔（小时）可配置，取值需能整除 24 以对齐零点
    # ------------------------------------------------------------------

    def get_data_source_check_interval_hours(self) -> int:
        """获取数据源健康检测的间隔（小时）。"""
        return int(
            self.status.get(
                "data_source_check_interval_hours",
                _DEFAULT_DATA_SOURCE_CHECK_INTERVAL_HOURS,
            )
        )

    def set_data_source_check_interval_hours(self, interval_hours: int) -> bool:
        """设置数据源健康检测的间隔（小时）并立即重新调度。

        仅允许能整除 24 的取值（1/2/3/4/6/8/12/24），确保每次调度都与零点对齐。
        """
        if interval_hours not in _ALLOWED_CHECK_INTERVAL_HOURS:
            return False
        self.status["data_source_check_interval_hours"] = interval_hours
        self._save_status()
        self._schedule_data_source_check()
        return True

    def _schedule_data_source_check(self) -> None:
        """注册数据源健康检测定时任务：按配置的间隔（小时）循环，与零点对齐。"""
        try:
            self.scheduler.remove_job("check_data_sources")
        except Exception:
            pass

        interval_hours = self.get_data_source_check_interval_hours()
        hours_expr = ",".join(str(h) for h in range(0, 24, interval_hours))
        self.scheduler.add_job(
            self._check_data_sources_job,
            trigger=CronTrigger(hour=hours_expr, minute=0),
            id="check_data_sources",
            name="Data Source Health Check",
            replace_existing=True,
        )
        logger.info(f"已设置数据源健康检测间隔为: 每 {interval_hours} 小时一次（{hours_expr} 时整点）")

    # ------------------------------------------------------------------
    # AI 每日情报：定时生成时间（时:分）可配置
    # ------------------------------------------------------------------

    def get_daily_briefing_time(self) -> str:
        """获取 AI 每日情报定时生成时间（HH:MM）。"""
        return self.status.get(
            "daily_briefing_time",
            f"{_DEFAULT_DAILY_BRIEFING_HOUR:02d}:{_DEFAULT_DAILY_BRIEFING_MINUTE:02d}",
        )

    def set_daily_briefing_time(self, hour: int, minute: int) -> bool:
        """设置 AI 每日情报定时生成时间并立即重新调度。"""
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return False
        self.status["daily_briefing_time"] = f"{hour:02d}:{minute:02d}"
        self._save_status()
        self._schedule_daily_briefing()
        return True

    def _schedule_daily_briefing(self) -> None:
        """注册 AI 日报定时生成任务：按配置的时:分执行。"""
        try:
            self.scheduler.remove_job("generate_daily_briefing")
        except Exception:
            pass

        time_str = self.get_daily_briefing_time()
        hour, minute = map(int, time_str.split(":"))
        self.scheduler.add_job(
            self._generate_daily_briefing_job,
            trigger=CronTrigger(hour=hour, minute=minute),
            id="generate_daily_briefing",
            name="Daily AI Briefing Generation",
            replace_existing=True,
        )
        logger.info(f"已设置 AI 日报定时生成时间为: {hour:02d}:{minute:02d}")

    def start(self) -> None:
        """启动调度器。

        ⚠️ 抓取类定时任务已断开接入（详见 docs/DEPRECATED_MODULES.md）：
        抓取与 AI 总结已整体移交给桌面端 agent（WorkBuddy），本系统退化为纯展示层，
        不再抓取 arXiv / GitHub / HuggingFace / RSS，也不再调用 LLM 生成日报。
        断开这三个任务同时消除了原先 arXiv 批量抓取触发的 429 限流问题。

        下面三个 _reschedule/_schedule 调用全部注释保留：代码本身不变，仅不再注册任务，
        便于日后需要恢复时直接取消注释。调度器本身仍会 start()，以支持
        "后台任务中心"等页面读取既有状态。
        """
        self._init_known_themes()
        # ── 以下三个抓取/探测/日报任务已断开（职责移交桌面端 agent）──
        # self._reschedule_daily_crawl()       # arXiv 主题批量抓取（429 来源）
        # self._schedule_data_source_check()   # 每 4 小时探测外部数据源
        # self._schedule_daily_briefing()      # 定时抓取 + LLM 生成日报
        self.scheduler.start()
        logger.info("爬取调度器已启动（抓取类定时任务已断开，改由桌面端 agent 负责）")


    def shutdown(self) -> None:
        """关闭调度器"""
        self.scheduler.shutdown()
        logger.info("爬取调度器已关闭")


# 全局调度器实例
_scheduler: Optional[CrawlScheduler] = None


def init_scheduler() -> None:
    """初始化调度器"""
    global _scheduler
    if _scheduler is None:
        _scheduler = CrawlScheduler()
        _scheduler.start()


def get_scheduler() -> Optional[CrawlScheduler]:
    """获取调度器实例"""
    return _scheduler
