"""仪表盘近期主题热度与趋势聚合服务。"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import text

from app.core.database import db_manager
from app.core.theme_tags import split_themes
from app.logging_config import get_logger

logger = get_logger(__name__)

_RECENT_WINDOW_DAYS = 90
_TREND_WINDOW_DAYS = _RECENT_WINDOW_DAYS * 2
_MIN_TREND_SAMPLE_SIZE = 3
_STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "using", "via", "into",
    "are", "was", "can", "will", "new", "based", "towards", "under", "over", "more",
    "model", "models", "learning", "paper", "papers", "research", "method", "methods",
    "data", "analysis", "approach", "approaches", "system", "systems", "study", "studies",
}

# 仪表盘统计缓存：避免每次打开页面都全表扫描，TTL 5 分钟
_CACHE_TTL_SECONDS = 300
_cache: Tuple[float, Dict[str, Any]] = (0.0, {})
# 缓存过期瞬间可能有多个并发请求同时判定为"未命中"，若不加锁会全部
# 触发一次全表扫描（惊群效应）。用锁确保同一时刻只有一个请求真正计算，
# 其余请求等待后直接复用其结果。
_cache_lock = threading.Lock()


class DashboardService:
    """跨论文库聚合近期主题热度、变化趋势和关键词。"""

    def overview(self, use_cache: bool = True) -> Dict[str, Any]:
        """返回仪表盘统计概览。默认使用 5 分钟缓存避免频繁全表扫描。

        注意：本方法内部为同步数据库查询（可能遍历多个 SQLite 引擎做全表扫描），
        调用方（API 路由）必须在线程池中调用，不能直接在事件循环协程里执行。
        """
        global _cache
        if use_cache:
            cached_at, cached_data = _cache
            now = time.monotonic()
            if cached_data and (now - cached_at) < _CACHE_TTL_SECONDS:
                logger.debug("仪表盘统计命中缓存，跳过全表扫描")
                return cached_data

        with _cache_lock:
            # 双重检查：等待锁期间，缓存可能已被其他线程刷新
            if use_cache:
                cached_at, cached_data = _cache
                now = time.monotonic()
                if cached_data and (now - cached_at) < _CACHE_TTL_SECONDS:
                    logger.debug("仪表盘统计命中缓存（等锁后命中），跳过全表扫描")
                    return cached_data

            result = self._compute_overview()
            _cache = (time.monotonic(), result)
            return result

    @staticmethod
    def invalidate_cache() -> None:
        """手动清除仪表盘缓存（在数据变更后调用）。"""
        global _cache
        with _cache_lock:
            _cache = (0.0, {})

    def _compute_overview(self) -> Dict[str, Any]:
        all_theme_counts: Counter[str] = Counter()
        dated_papers: List[Dict[str, Any]] = []
        total_papers = 0
        summarized_papers = 0

        for library_id, engine in db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    columns = {row[1] for row in conn.execute(text("PRAGMA table_info(papers)"))}
                    total_papers += conn.execute(text("SELECT COUNT(*) FROM papers")).scalar() or 0
                    if "summary" in columns:
                        summarized_papers += conn.execute(text(
                            "SELECT COUNT(*) FROM papers WHERE COALESCE(summary, '') != ''"
                        )).scalar() or 0
                    if "theme" in columns:
                        # theme 为分隔符多值存储（如 "A|B"），需在 Python 层拆分统计，
                        # 一篇跨主题论文会计入其归属的每一个主题（有意为之，非重复计数错误）。
                        rows = conn.execute(text("""
                            SELECT theme FROM papers WHERE COALESCE(theme, '') != ''
                        """)).fetchall()
                        for (raw_theme,) in rows:
                            all_theme_counts.update(split_themes(raw_theme))
                    dated_papers.extend(self._load_dated_papers(conn, columns))
            except Exception as exc:
                logger.warning("仪表盘统计失败 [{}]: {}", library_id, exc)

        latest_date = max((paper["published_date"] for paper in dated_papers), default=None)
        trend_papers = self._recent_papers(dated_papers, latest_date)
        current_papers = self._current_window_papers(dated_papers, latest_date)
        theme_trends = self._build_theme_trends(dated_papers, latest_date)
        current_themes = self._build_current_themes(current_papers, theme_trends, all_theme_counts)
        trend_series = self._build_monthly_series(trend_papers, latest_date, current_themes)
        keywords = self._collect_keywords(current_papers)

        return {
            "overview": {
                "total_papers": total_papers,
                "summarized_papers": summarized_papers,
                "theme_count": len(all_theme_counts),
                "latest_published_date": latest_date.isoformat() if latest_date else None,
                "window_days": _RECENT_WINDOW_DAYS,
                "dated_paper_count": len(dated_papers),
            },
            "themes": current_themes,
            "theme_trends": theme_trends,
            "trend": trend_series,
            "keywords": keywords,
            "insights": self._build_insights(theme_trends, latest_date),
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }

    @staticmethod
    def _load_dated_papers(conn: Any, columns: set[str]) -> List[Dict[str, Any]]:
        """读取具有有效发布日期的论文；主题缺失的论文不进入主题趋势。

        theme 字段为分隔符多值存储（如 "A|B"），下游的趋势/关键词统计均以
        `paper["theme"]` 作为单一主题名使用，因此这里需要把一篇跨主题论文
        按其归属的每个主题各展开一条记录，而不是把整个复合字符串当成一个新主题。
        """
        required = {"theme", "published_date"}
        if not required.issubset(columns):
            return []
        content_fields = [field for field in ("title", "abstract", "keywords") if field in columns]
        select_fields = ["theme", "published_date", *content_fields]
        rows = conn.execute(text(
            f"SELECT {', '.join(select_fields)} FROM papers "
            "WHERE COALESCE(theme, '') != '' AND COALESCE(published_date, '') != ''"
        )).mappings().all()
        papers: List[Dict[str, Any]] = []
        for row in rows:
            published_date = DashboardService._parse_date(str(row["published_date"]))
            if published_date is None:
                continue
            content = " ".join(str(row.get(field) or "") for field in content_fields)
            for theme_name in split_themes(str(row["theme"])):
                papers.append({
                    "theme": theme_name,
                    "published_date": published_date,
                    "content": content,
                })
        return papers

    @staticmethod
    def _parse_date(value: str) -> Optional[date]:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return datetime.strptime(value[:10], "%Y-%m-%d").date()
            except ValueError:
                return None

    @staticmethod
    def _recent_papers(papers: Iterable[Dict[str, Any]], latest_date: Optional[date]) -> List[Dict[str, Any]]:
        if latest_date is None:
            return []
        start_date = latest_date - timedelta(days=_TREND_WINDOW_DAYS - 1)
        return [paper for paper in papers if paper["published_date"] >= start_date]

    @staticmethod
    def _current_window_papers(papers: Iterable[Dict[str, Any]], latest_date: Optional[date]) -> List[Dict[str, Any]]:
        if latest_date is None:
            return []
        start_date = latest_date - timedelta(days=_RECENT_WINDOW_DAYS - 1)
        return [paper for paper in papers if paper["published_date"] >= start_date]

    @staticmethod
    def _build_theme_trends(papers: Iterable[Dict[str, Any]], latest_date: Optional[date]) -> List[Dict[str, Any]]:
        if latest_date is None:
            return []
        current_start = latest_date - timedelta(days=_RECENT_WINDOW_DAYS - 1)
        previous_start = current_start - timedelta(days=_RECENT_WINDOW_DAYS)
        counts: Dict[str, Counter[str]] = defaultdict(Counter)
        for paper in papers:
            published = paper["published_date"]
            if current_start <= published <= latest_date:
                counts[paper["theme"]]["current"] += 1
            elif previous_start <= published < current_start:
                counts[paper["theme"]]["previous"] += 1
        trends: List[Dict[str, Any]] = []
        for theme, values in counts.items():
            current = values["current"]
            previous = values["previous"]
            total = current + previous
            if total < _MIN_TREND_SAMPLE_SIZE:
                continue
            delta = current - previous
            percent_change = round(delta / previous * 100, 1) if previous else None
            direction = "rising" if delta > 0 else "falling" if delta < 0 else "stable"
            trends.append({
                "name": theme,
                "current_count": current,
                "previous_count": previous,
                "delta": delta,
                "percent_change": percent_change,
                "direction": direction,
                "sample_size": total,
            })
        return sorted(trends, key=lambda item: (item["delta"], item["current_count"]), reverse=True)

    @staticmethod
    def _build_current_themes(
        papers: Iterable[Dict[str, Any]], trends: Iterable[Dict[str, Any]], all_theme_counts: Counter[str],
    ) -> List[Dict[str, Any]]:
        recent_counts: Counter[str] = Counter(paper["theme"] for paper in papers)
        trend_lookup = {trend["name"]: trend for trend in trends}
        return [
            {
                "name": name,
                "count": count,
                "total_count": all_theme_counts[name],
                "delta": trend_lookup.get(name, {}).get("delta"),
                "direction": trend_lookup.get(name, {}).get("direction", "insufficient"),
            }
            for name, count in recent_counts.most_common(8)
        ]

    @staticmethod
    def _build_monthly_series(
        papers: Iterable[Dict[str, Any]], latest_date: Optional[date], themes: Iterable[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if latest_date is None:
            return []
        latest_month = latest_date.replace(day=1)
        months = [
            date(
                latest_month.year if latest_month.month > offset else latest_month.year - 1,
                (latest_month.month - offset - 1) % 12 + 1,
                1,
            )
            for offset in range(5, -1, -1)
        ]
        month_keys = [month.strftime("%Y-%m") for month in months]
        selected = {theme["name"] for theme in list(themes)[:5]}
        series: Dict[str, Counter[str]] = defaultdict(Counter)
        for paper in papers:
            if paper["theme"] in selected:
                series[paper["theme"]][paper["published_date"].strftime("%Y-%m")] += 1
        return [{"month": month, **{theme: series[theme][month] for theme in selected}} for month in month_keys]

    @staticmethod
    def _collect_keywords(papers: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        counter: Counter[str] = Counter()
        for paper in papers:
            terms = re.findall(r"[A-Za-z][A-Za-z0-9+.#-]{2,}|[\u4e00-\u9fff]{2,}", paper["content"].lower())
            counter.update(term for term in terms if term not in _STOP_WORDS and not term.isdigit())
        return [{"name": name, "value": count} for name, count in counter.most_common(25)]

    @staticmethod
    def _build_insights(trends: List[Dict[str, Any]], latest_date: Optional[date]) -> List[Dict[str, str]]:
        if latest_date is None:
            return []
        insights: List[Dict[str, str]] = []
        rising = [trend for trend in trends if trend["direction"] == "rising"][:2]
        falling = sorted(
            (trend for trend in trends if trend["direction"] == "falling"),
            key=lambda item: (item["delta"], -item["current_count"]),
        )[:2]
        for trend in rising:
            metric = f"{trend['delta']:+d} 篇"
            if trend["percent_change"] is not None:
                metric += f" · {trend['percent_change']:+.1f}%"
            insights.append({
                "icon": "📈", "title": f"{trend['name']}近期关注度上升",
                "description": f"最近 90 天发表 {trend['current_count']} 篇，较此前 90 天增加 {trend['delta']} 篇。",
                "badge": "上升主题", "metric": metric,
            })
        for trend in falling:
            insights.append({
                "icon": "📉", "title": f"{trend['name']}近期热度回落",
                "description": f"最近 90 天发表 {trend['current_count']} 篇，较此前 90 天减少 {abs(trend['delta'])} 篇。",
                "badge": "回落主题", "metric": f"{trend['delta']:+d} 篇",
            })
        return insights[:4]


_dashboard_service = DashboardService()


def get_dashboard_service() -> DashboardService:
    return _dashboard_service
