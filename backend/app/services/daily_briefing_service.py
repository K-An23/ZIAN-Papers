"""AI 日报聚合服务：抓取候选、去重排序、透明降级并保存每日快照。"""
from __future__ import annotations

import asyncio
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.core.rate_limiter import get_rate_limiter
from app.logging_config import get_logger
from app.services.briefing_ranking_service import BriefingRankingService
from app.services.llm_providers.factory import create_llm_client
from app.services.llm_usage_service import get_llm_usage_service
from app.services.settings_service import get_settings_service
from app.services.background_task_service import get_background_task_service

logger = get_logger(__name__)

_HOTSPOT_CATEGORIES = ["模型与研究", "产品与平台", "行业与政策", "工程与工具", "其他"]
_OPEN_SOURCE_CATEGORIES = ["Python", "Rust", "JavaScript", "Jupyter Notebook", "Shell", "其他"]
_PAPER_CATEGORIES = ["模型与架构", "推理与效率", "多模态", "Agent", "数据与评测", "模型可解释性", "其他"]


class DailyBriefingService:
    """构建带来源、入选依据和栏目健康状态的 AI 日报快照。"""

    _HN_KEYWORDS = (
        "ai", "artificial intelligence", "llm", "language model", "openai",
        "anthropic", "deepmind", "gemini", "deepseek", "transformer",
        "machine learning", "generative", "agent",
    )
    _QBITAI_AI_KEYWORDS = (
        "ai", "人工智能", "大模型", "llm", "智能体", "agent", "世界模型",
        "具身智能", "多模态", "扩散模型", "机器学习", "推理", "算力", "模型",
    )
    _OFFICIAL_FEEDS = (
        ("OpenAI News", "https://openai.com/news/rss.xml"),
        # Anthropic 已移除公开 RSS，改为解析其官方新闻页面 HTML
        ("Anthropic News", "https://www.anthropic.com/news"),
        ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
        ("量子位", "https://www.qbitai.com/rss"),
    )
    # 日报展示去重后的全部候选内容，不在服务端做条数截断。
    _DISPLAY_LIMITS = {"hotspots": None, "papers": None, "opensource": None}
    # 保持在模型单次稳定输出范围内，并配合按返回顺序的容错映射避免遗漏。
    _LLM_BATCH_SIZE = 20
    _CHINA_TIMEZONE = ZoneInfo("Asia/Shanghai")

    def __init__(self) -> None:
        self.snapshot_dir = settings.base_dir / "cache" / "daily_briefings"
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self.ranking = BriefingRankingService()
        self._generation_lock = threading.Lock()
        self._generation_tasks: Dict[str, str] = {}

    def get_briefing(
        self, refresh: bool = False, target_date: Optional[date] = None
    ) -> Dict[str, Any]:
        """读取已生成快照；仅允许为当天重新生成公开源内容。"""
        query_date = target_date or date.today()
        is_today = query_date == date.today()
        snapshot_path = self._snapshot_path(query_date)
        if snapshot_path.exists() and not (refresh and is_today):
            try:
                briefing = json.loads(snapshot_path.read_text(encoding="utf-8"))
                get_llm_usage_service().record_business_cache(scenario="daily_briefing_snapshot")
                return self._upgrade_snapshot(briefing, is_today=is_today)
            except (OSError, json.JSONDecodeError):
                get_llm_usage_service().record_business_cache_miss(scenario="daily_briefing_snapshot")
                logger.warning("AI 日报快照无法读取：%s", query_date.isoformat())
                if not is_today:
                    return self._empty_briefing(query_date, "该日期的日报快照损坏，无法读取。")
        else:
            get_llm_usage_service().record_business_cache_miss(scenario="daily_briefing_snapshot")
        if not is_today:
            return self._empty_briefing(query_date, "该日期暂无已生成的日报数据。")
        briefing = self._build_briefing()
        # 低质量或部分生成版本仍可保存供诊断，但前端会明确显示其状态。
        snapshot_path.write_text(json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8")
        return briefing

    def get_display_briefing(self, target_date: Optional[date] = None) -> Dict[str, Any]:
        """立即返回目标快照；当天尚未生成时回退到最近历史快照并启动后台生成。"""
        query_date = target_date or date.today()
        snapshot_path = self._snapshot_path(query_date)
        if snapshot_path.exists():
            try:
                briefing = json.loads(snapshot_path.read_text(encoding="utf-8"))
                get_llm_usage_service().record_business_cache(scenario="daily_briefing_snapshot")
                return self._with_display_metadata(
                    self._upgrade_snapshot(briefing, is_today=query_date == date.today()),
                    requested_date=query_date,
                    displayed_date=query_date,
                    fallback=False,
                    generation_task_id=self._generation_tasks.get(query_date.isoformat()),
                )
            except (OSError, json.JSONDecodeError):
                get_llm_usage_service().record_business_cache_miss(scenario="daily_briefing_snapshot")
                logger.warning("AI 日报快照无法读取：%s", query_date.isoformat())
        else:
            get_llm_usage_service().record_business_cache_miss(scenario="daily_briefing_snapshot")
        if query_date == date.today():
            task_id = self.start_generation(force=False)
            fallback = self._read_latest_snapshot(exclude_date=query_date)
            if fallback:
                return self._with_display_metadata(
                    fallback[1], requested_date=query_date, displayed_date=fallback[0], fallback=True,
                    generation_task_id=task_id,
                )
            return self._with_display_metadata(
                self._empty_briefing(query_date, "当天日报正在后台生成，暂时没有可回退的历史快照。"),
                requested_date=query_date, displayed_date=None, fallback=True, generation_task_id=task_id,
            )
        return self._with_display_metadata(
            self._empty_briefing(query_date, "该日期暂无已生成的日报数据。"),
            requested_date=query_date, displayed_date=None, fallback=False, generation_task_id=None,
        )

    def start_generation(self, force: bool = True) -> str:
        """创建当天日报生成任务；同一天运行中的任务复用同一 ID。

        去重不能只看进程内的 `_generation_tasks`：定时任务与各接口都可能启动生成，
        只有查磁盘上的任务记录才能识别出"别的入口已经在跑"，避免重复抓取与双倍 LLM 开销。
        """
        target_date = date.today()
        date_key = target_date.isoformat()
        tracker = get_background_task_service()
        with self._generation_lock:
            active = tracker.find_active_task("daily_briefing_generation")
            if active:
                active_id = str(active.get("id") or "")
                # 复用期间保持字典指向真实运行中的任务，便于展示层读取 task_id。
                if active_id:
                    self._generation_tasks[date_key] = active_id
                logger.info(
                    "当天日报已有生成任务在运行，复用任务：task_id=%s，date=%s",
                    active_id, date_key,
                )
                return active_id
            task_id = tracker.create_task(
                "daily_briefing_generation", "AI 每日情报生成", total=4,
                metadata={"date": date_key, "force": force},
            )
            self._generation_tasks[date_key] = task_id
        threading.Thread(
            target=self._generate_in_background, args=(task_id, target_date, force), daemon=True,
        ).start()
        return task_id

    def _generate_in_background(self, task_id: str, target_date: date, force: bool) -> None:
        # force 已写入任务元数据，保留参数以区分手动重生成和自动补齐。
        _ = force
        tracker = get_background_task_service()
        tracker.update_task(task_id, status="running", message="正在抓取公开来源并生成日报", current_item="数据源抓取")
        try:
            briefing = self._build_briefing()
            tracker.update_task(task_id, processed=3, succeeded=3, message="已完成抓取、去重和中文化", current_item="写入日报快照")
            self._snapshot_path(target_date).write_text(
                json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            tracker.update_task(task_id, processed=4, succeeded=4)
            tracker.complete(task_id, f"{target_date.isoformat()} 日报生成完成")
        except Exception as exc:
            logger.exception("AI 日报后台生成失败")
            tracker.fail(task_id, f"AI 日报生成失败: {type(exc).__name__}: {exc}")
        finally:
            with self._generation_lock:
                self._generation_tasks.pop(target_date.isoformat(), None)

    def _read_latest_snapshot(self, exclude_date: Optional[date] = None) -> Optional[tuple[date, Dict[str, Any]]]:
        for date_text in self.list_available_dates():
            snapshot_date = date.fromisoformat(date_text)
            if snapshot_date == exclude_date:
                continue
            path = self._snapshot_path(snapshot_date)
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return snapshot_date, self._upgrade_snapshot(data, is_today=False)
            except (OSError, json.JSONDecodeError):
                continue
        return None

    @staticmethod
    def _with_display_metadata(
        briefing: Dict[str, Any], *, requested_date: date, displayed_date: Optional[date],
        fallback: bool, generation_task_id: Optional[str],
    ) -> Dict[str, Any]:
        briefing["requested_date"] = requested_date.isoformat()
        briefing["displayed_date"] = displayed_date.isoformat() if displayed_date else None
        briefing["is_fallback"] = fallback
        briefing["generation_task_id"] = generation_task_id
        return briefing

    def list_available_dates(self) -> List[str]:
        dates: List[date] = []
        for path in self.snapshot_dir.glob("*.json"):
            try:
                dates.append(date.fromisoformat(path.stem))
            except ValueError:
                continue
        if date.today() not in dates:
            dates.append(date.today())
        return [item.isoformat() for item in sorted(dates, reverse=True)]

    def _empty_briefing(self, query_date: date, message: str) -> Dict[str, Any]:
        return {
            "date": query_date.isoformat(),
            "generated_at": self._now_iso(),
            "coverage_window": "无可用快照",
            "snapshot_state": "unavailable",
            "degraded": True,
            "message": message,
            "sections": {"hotspots": [], "opensource": []},
            "paper_groups": [],
            "section_status": {
                key: self._section_status("unavailable", 0, 0, 0, [], [message])
                for key in ("hotspots", "papers", "opensource")
            },
            "quality": {"configured_sources": 0, "successful_sources": 0, "llm_status": "unavailable"},
            "highlights": [],
            "hotspot_categories": _HOTSPOT_CATEGORIES,
            "opensource_categories": _OPEN_SOURCE_CATEGORIES,
            "paper_categories": _PAPER_CATEGORIES,
            "sources": {},
        }

    def _build_briefing(self) -> Dict[str, Any]:
        hotspot_results = [self._fetch_hacker_news(), *self._fetch_official_feeds()]
        paper_results = [self._fetch_huggingface_papers()]
        opensource_results = [self._fetch_github_trending("daily"), self._fetch_github_trending("weekly")]

        hotspot_items, hotspot_status = self._finalize_section("hotspots", hotspot_results)
        paper_items, paper_status = self._finalize_section("papers", paper_results)
        opensource_items, opensource_status = self._finalize_section("opensource", opensource_results)
        paper_groups, theme_paper_errors = self._build_paper_groups(paper_items)

        llm_errors: List[str] = []
        client = self._create_briefing_llm_client()
        llm_status = "unavailable" if client is None else "completed"
        self._enrich_items_with_llm(client, hotspot_items, _HOTSPOT_CATEGORIES, "AI 热点", llm_errors)
        self._enrich_items_with_llm(client, opensource_items, _OPEN_SOURCE_CATEGORIES, "开源动态", llm_errors)
        for group in paper_groups:
            self._enrich_items_with_llm(client, group["items"], _PAPER_CATEGORIES, group["theme"], llm_errors)
        self._complete_missing_titles_with_llm(client, hotspot_items, "AI 热点", llm_errors)
        self._complete_missing_titles_with_llm(client, opensource_items, "开源动态", llm_errors)
        for group in paper_groups:
            self._complete_missing_titles_with_llm(client, group["items"], group["theme"], llm_errors)
        if llm_errors:
            llm_status = "failed"

        all_display_items = [*hotspot_items, *paper_items, *opensource_items]
        highlights = sorted(
            all_display_items,
            key=lambda item: item.get("selection_score", 0),
            reverse=True,
        )[:5]
        section_status = {
            "hotspots": hotspot_status,
            "papers": paper_status,
            "opensource": opensource_status,
        }
        source_errors = [
            error for status in section_status.values() for error in status.get("errors", [])
        ]
        source_errors.extend(theme_paper_errors)
        if theme_paper_errors:
            section_status["papers"]["state"] = "partial"
            section_status["papers"]["errors"].extend(theme_paper_errors)
        if llm_errors:
            source_errors.append("智能摘要未完成，当前以来源原始摘要展示。")
        configured_sources = sum(status["configured_sources"] for status in section_status.values())
        successful_sources = sum(status["successful_sources"] for status in section_status.values())
        degraded = bool(source_errors) or successful_sources < configured_sources
        return {
            "date": date.today().isoformat(),
            "generated_at": self._now_iso(),
            "coverage_window": "公开来源最近 24 小时 / 当日趋势快照",
            "snapshot_state": "partial" if degraded else "complete",
            "degraded": degraded,
            "message": "；".join(source_errors) if source_errors else "公开来源已完成采集、去重与规则筛选。",
            "sections": {"hotspots": hotspot_items, "opensource": opensource_items},
            "paper_groups": paper_groups,
            "section_status": section_status,
            "quality": {
                "configured_sources": configured_sources,
                "successful_sources": successful_sources,
                "llm_status": llm_status,
            },
            "highlights": highlights,
            "hotspot_categories": _HOTSPOT_CATEGORIES,
            "opensource_categories": _OPEN_SOURCE_CATEGORIES,
            "paper_categories": _PAPER_CATEGORIES,
            "sources": {
                "hotspots": [result["source"] for result in hotspot_results],
                "papers": [result["source"] for result in paper_results],
                "opensource": [result["source"] for result in opensource_results],
            },
        }

    def _finalize_section(
        self, section: str, results: Iterable[Dict[str, Any]]
    ) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
        results = list(results)
        candidates = [item for result in results for item in result.get("items", [])]
        ranked = self.ranking.rank(candidates, self._DISPLAY_LIMITS[section])
        for item in ranked:
            item["category"] = self._fallback_category(section, item)
        errors = [f"{result['source']}：{result['error']}" for result in results if result.get("error")]
        successful = sum(1 for result in results if result.get("success"))
        state = "normal"
        if successful == 0:
            state = "unavailable"
        elif errors or not ranked:
            state = "partial"
        return ranked, self._section_status(
            state, len(results), successful, len(candidates),
            [result["source"] for result in results if result.get("success")], errors,
            displayed_count=len(ranked), deduplicated_count=len(self.ranking.deduplicate(candidates)),
        )

    def _fetch_hacker_news(self) -> Dict[str, Any]:
        source = "Hacker News"
        try:
            with httpx.Client(
                timeout=httpx.Timeout(15.0, connect=5.0),
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ZIAN-Papers/2.0; +https://github.com)"},
            ) as client:
                ids = client.get("https://hacker-news.firebaseio.com/v0/topstories.json").raise_for_status().json()[:200]
                # 并发获取 HN story 详情，避免串行 200 次请求
                stories = self._fetch_hn_stories_concurrent(client, ids)
                items: List[Dict[str, Any]] = []
                for story in stories:
                    if not story or story.get("type") != "story":
                        continue
                    title = story.get("title", "")
                    item_id = story.get("id", "")
                    story_url = story.get("url") or f"https://news.ycombinator.com/item?id={item_id}"
                    haystack = f"{title} {story_url}".lower()
                    if not any(re.search(rf"(?<![a-z]){re.escape(keyword)}(?![a-z])", haystack) for keyword in self._HN_KEYWORDS):
                        continue
                    summary, summary_source = self._extract_hn_summary(client, story, title, story_url)
                    item = self._base_item(
                        title=title,
                        summary=summary,
                        url=story_url,
                        source=source,
                        metric=f"HN：{story.get('score', 0)} points",
                        published_at=datetime.fromtimestamp(story.get("time", 0), tz=timezone.utc).isoformat(),
                    )
                    item["summary_source"] = summary_source
                    items.append(item)
            return self._source_result(source, items)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("获取 Hacker News 日报热点失败: %s", exc)
            return self._source_result(source, [], "暂时不可访问")

    @staticmethod
    def _fetch_hn_stories_concurrent(client: httpx.Client, ids: List[int]) -> List[Dict[str, Any]]:
        """并发获取 HN story 详情，最多 20 个并发线程。"""
        def fetch_one(item_id: int) -> Dict[str, Any]:
            try:
                return client.get(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json").raise_for_status().json()
            except (httpx.HTTPError, ValueError):
                return {}
        with ThreadPoolExecutor(max_workers=20) as executor:
            results = list(executor.map(fetch_one, ids))
        return results

    def _extract_hn_summary(
        self, client: httpx.Client, story: Dict[str, Any], title: str, story_url: str,
    ) -> tuple[str, str]:
        """按 HN 正文、外链元描述、标题概述顺序获得差异化简介。"""
        story_text = BeautifulSoup(str(story.get("text") or ""), "html.parser").get_text(" ", strip=True)
        if story_text:
            return self._compact(story_text, 360), "HN 帖子正文"
        if "news.ycombinator.com" not in story_url:
            try:
                response = client.get(story_url)
                response.raise_for_status()
                soup = BeautifulSoup(response.content, "html.parser")
                description = next((
                    tag.get("content", "").strip()
                    for tag in soup.find_all("meta")
                    if tag.get("content") and (
                        tag.get("property", "").lower() in {"og:description", "twitter:description"}
                        or tag.get("name", "").lower() == "description"
                    )
                ), "")
                if description:
                    return self._compact(description, 360), "外链页面简介"
            except (httpx.HTTPError, ValueError):
                pass
        return f"该 Hacker News 条目围绕“{title}”展开，详情请查看原文与社区讨论。", "标题概述"

    def _fetch_official_feeds(self) -> List[Dict[str, Any]]:
        """抓取官方 RSS；量子位单独按北京时间当日全量处理；
        Anthropic News 改为解析 HTML 页面（已移除公开 RSS）。
        """
        results: List[Dict[str, Any]] = []
        for source, endpoint in self._OFFICIAL_FEEDS:
            if source == "量子位":
                results.append(self._fetch_qbitai_today())
                continue
            if source == "Anthropic News":
                results.append(self._fetch_anthropic_news_html(endpoint))
                continue
            try:
                with httpx.Client(
                    timeout=12.0,
                    follow_redirects=True,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ZIAN-Papers/2.0; +https://github.com)"},
                ) as client:
                    response = client.get(endpoint)
                    response.raise_for_status()
                soup = BeautifulSoup(response.content, "xml")
                items = []
                for entry in soup.find_all(["item", "entry"])[:30]:
                    title_node = entry.find("title")
                    link_node = entry.find("link")
                    title = title_node.get_text(" ", strip=True) if title_node else ""
                    url = link_node.get("href") if link_node and link_node.get("href") else (link_node.get_text(strip=True) if link_node else "")
                    if not title or not url:
                        continue
                    summary_node = entry.find("description") or entry.find("summary")
                    published_node = entry.find("pubDate") or entry.find("published") or entry.find("updated")
                    items.append(self._base_item(
                        title=title,
                        summary=self._compact(summary_node.get_text(" ", strip=True) if summary_node else "官方发布内容，请查看原文。", 240),
                        url=url,
                        source=source,
                        metric="官方发布",
                        published_at=self._parse_feed_datetime(published_node.get_text(strip=True) if published_node else ""),
                    ))
                results.append(self._source_result(source, items))
            except (httpx.HTTPError, ValueError) as exc:
                logger.info("获取官方 RSS 失败 [%s]: %s", source, exc)
                results.append(self._source_result(source, [], "暂时不可访问"))
        return results

    def _fetch_anthropic_news_html(self, endpoint: str) -> Dict[str, Any]:
        """解析 Anthropic 官方新闻页面 HTML（已移除公开 RSS）。

        通过抓取 anthropic.com/news 的链接列表获取最新发布内容，
        提取标题、URL 和摘要文本，最多返回最近 20 条。
        """
        source = "Anthropic News"
        base_url = "https://www.anthropic.com"
        try:
            with httpx.Client(
                timeout=15.0,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/125.0.0.0 Safari/537.36"
                    )
                },
            ) as client:
                response = client.get(endpoint)
                response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            items: List[Dict[str, Any]] = []
            seen_urls: set = set()
            # Anthropic 新闻页面的每条新闻通常是一个带 /news/xxx 路径的 <a> 标签
            for a_tag in soup.find_all("a", href=True):
                href: str = a_tag.get("href", "")
                # 仅收录 /news/<slug> 格式的链接，排除 /news 列表页本身
                if not href.startswith("/news/") or href == "/news/":
                    continue
                full_url = f"{base_url}{href}" if href.startswith("/") else href
                if full_url in seen_urls:
                    continue
                seen_urls.add(full_url)
                # 获取标题：优先使用 <a> 内嵌套的标题标签，否则取 a.text
                title_tag = a_tag.find(["h1", "h2", "h3", "h4"])
                raw_title = title_tag.get_text(" ", strip=True) if title_tag else a_tag.get_text(" ", strip=True)
                # 过滤掉太短或只含导航词的条目
                if len(raw_title) < 8:
                    continue
                # 截断过长标题
                title = raw_title[:120]
                # 尝试从父容器提取摘要文本
                parent = a_tag.parent
                summary = ""
                if parent:
                    p_tags = parent.find_all("p")
                    if p_tags:
                        summary = self._compact(p_tags[0].get_text(" ", strip=True), 240)
                if not summary:
                    summary = "Anthropic 官方发布内容，请查看原文了解详情。"
                items.append(self._base_item(
                    title=title,
                    summary=summary,
                    url=full_url,
                    source=source,
                    metric="官方发布",
                    published_at=None,
                ))
                if len(items) >= 20:
                    break
            logger.info("Anthropic News HTML 解析成功，获取 %d 条内容", len(items))
            return self._source_result(source, items)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Anthropic News HTML 获取失败: %s", exc)
            return self._source_result(source, [], "暂时不可访问")

    def _fetch_qbitai_today(self) -> Dict[str, Any]:
        """全量遍历量子位 RSS，仅保留北京时间当天且匹配 AI 主题的文章。"""
        source, endpoint = next(item for item in self._OFFICIAL_FEEDS if item[0] == "量子位")
        today = datetime.now(self._CHINA_TIMEZONE).date()
        try:
            response = self._request_qbitai_rss(endpoint)
            soup = BeautifulSoup(response.content, "xml")
            items: List[Dict[str, Any]] = []
            for entry in soup.find_all(["item", "entry"]):
                title_node = entry.find("title")
                link_node = entry.find("link")
                title = title_node.get_text(" ", strip=True) if title_node else ""
                url = link_node.get("href") if link_node and link_node.get("href") else (link_node.get_text(strip=True) if link_node else "")
                published_node = entry.find("pubDate") or entry.find("published") or entry.find("updated")
                published_at = self._parse_feed_datetime(published_node.get_text(strip=True) if published_node else "")
                if not title or not url or not self._is_china_today(published_at, today):
                    continue
                entry_text = " ".join([title, *[node.get_text(" ", strip=True) for node in entry.find_all("category")]])
                if not any(keyword.lower() in entry_text.lower() for keyword in self._QBITAI_AI_KEYWORDS):
                    continue
                summary_node = entry.find("description") or entry.find("summary")
                item = self._base_item(
                    title=title,
                    summary=self._compact(summary_node.get_text(" ", strip=True) if summary_node else "量子位当天 AI 动态，请查看原文。", 240),
                    url=url,
                    source=source,
                    metric="量子位当天 RSS",
                    published_at=published_at,
                )
                # 量子位 RSS 原始内容为中文，避免重复 LLM 调用并保证界面直接显示中文标题。
                item["title_zh"] = title
                item["processing"] = "量子位当天 RSS（已中文）"
                items.append(item)
            return self._source_result(source, items)
        except (httpx.HTTPError, ValueError) as exc:
            reason = self._describe_rss_error(exc)
            logger.warning("量子位 RSS 获取失败：endpoint={}，error_type={}，reason={}", endpoint, type(exc).__name__, reason)
            return self._source_result(source, [], f"暂时不可访问（{reason}）")

    def _request_qbitai_rss(self, endpoint: str) -> httpx.Response:
        """以浏览器兼容请求头访问量子位 RSS，并对短暂链路故障做有限重试。"""
        timeout = httpx.Timeout(settings.rss_timeout, connect=min(10.0, settings.rss_timeout))
        client_options: Dict[str, Any] = {
            "timeout": timeout,
            "follow_redirects": True,
            "headers": {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36",
                "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            },
        }
        if settings.rss_proxy:
            client_options["proxy"] = settings.rss_proxy
        attempts = settings.rss_retry_count + 1
        last_error: Optional[httpx.HTTPError] = None
        for attempt in range(1, attempts + 1):
            started_at = datetime.now(timezone.utc)
            try:
                with httpx.Client(**client_options) as client:
                    response = client.get(endpoint)
                    response.raise_for_status()
                elapsed_ms = int((datetime.now(timezone.utc) - started_at).total_seconds() * 1000)
                logger.info("量子位 RSS 获取成功：status={}，elapsed_ms={}，proxy_enabled={}", response.status_code, elapsed_ms, bool(settings.rss_proxy))
                return response
            except httpx.HTTPError as exc:
                last_error = exc
                logger.warning("量子位 RSS 请求失败：attempt={}/{}，error_type={}，reason={}，proxy_enabled={}", attempt, attempts, type(exc).__name__, self._describe_rss_error(exc), bool(settings.rss_proxy))
                if attempt < attempts:
                    threading.Event().wait(0.8 * attempt)
        assert last_error is not None
        raise last_error

    @staticmethod
    def _describe_rss_error(exc: Exception) -> str:
        """将网络异常映射为便于页面和日志诊断的中文原因。"""
        if isinstance(exc, httpx.ConnectTimeout):
            return "连接超时，请检查公网出口或 RSS_PROXY"
        if isinstance(exc, httpx.ReadTimeout):
            return "读取超时，目标站点响应过慢或链路受限"
        if isinstance(exc, httpx.ConnectError):
            detail = str(exc).strip() or "连接被拒绝或重置"
            return f"连接失败：{detail}"
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP {exc.response.status_code}"
        return str(exc).strip() or type(exc).__name__

    def sync_qbitai_today(self) -> Dict[str, Any]:
        """将量子位当天全量 AI 内容直接覆盖式合入当前日报快照。"""
        snapshot_path = self._snapshot_path(date.today())
        if snapshot_path.exists():
            try:
                briefing = json.loads(snapshot_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                briefing = self._build_briefing()
        else:
            briefing = self._build_briefing()
        result = self._fetch_qbitai_today()
        hotspots = list(briefing.setdefault("sections", {}).get("hotspots", []))
        hotspots = [item for item in hotspots if item.get("source") != "量子位"]
        hotspots.extend(result["items"])
        hotspots = self.ranking.rank(hotspots, None)
        for item in hotspots:
            item["category"] = self._fallback_category("hotspots", item)
        briefing["sections"]["hotspots"] = hotspots
        briefing["sources"]["hotspots"] = [
            source for source in briefing.get("sources", {}).get("hotspots", []) if source != "量子位"
        ] + ["量子位"]
        status = briefing.setdefault("section_status", {}).setdefault(
            "hotspots", self._section_status("normal", 0, 0, 0, [], [])
        )
        status["candidate_count"] = len(hotspots)
        status["deduplicated_count"] = len(hotspots)
        status["displayed_count"] = len(hotspots)
        status["errors"] = [error for error in status.get("errors", []) if not error.startswith("量子位：")]
        if result["success"]:
            status["successful_source_names"] = list(dict.fromkeys(status.get("successful_source_names", []) + ["量子位"]))
        else:
            status["errors"].append(f"量子位：{result['error']}")
        all_items = [*hotspots, *[item for group in briefing.get("paper_groups", []) for item in group.get("items", [])], *briefing["sections"].get("opensource", [])]
        briefing["highlights"] = sorted(all_items, key=lambda item: item.get("selection_score", 0), reverse=True)[:5]
        briefing["generated_at"] = self._now_iso()
        briefing["message"] = f"量子位当天同步完成：{len(result['items'])} 条符合 AI 条件的内容已更新。"
        snapshot_path.write_text(json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8")
        return briefing

    def _is_china_today(self, value: str, today: date) -> bool:
        if not value:
            return False
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(self._CHINA_TIMEZONE).date() == today
        except ValueError:
            return False

    def _fetch_huggingface_papers(self) -> Dict[str, Any]:
        """抓取 Hugging Face Daily Papers。

        固定使用 hf-mirror.com 镜像：实测本环境访问官方 huggingface.co 为
        确定性不可达（连接超时，连续多次均在 12 秒左右失败，无随机性），
        而镜像约 400ms 即可返回。原先「先等官方超时 20 秒、再切镜像」的写法
        每次生成日报都要白白浪费 20 秒，故镜像改为唯一默认源。
        镜像若偶尔失败，再回退官方作为兜底，保证栏目不会整体空白。
        """
        sources = (
            ("HF Mirror Daily Papers", "https://hf-mirror.com/api/daily_papers"),
            ("Hugging Face Daily Papers", "https://huggingface.co/api/daily_papers"),
        )
        errors = []
        for source, endpoint in sources:
            try:
                with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                    response = client.get(endpoint)
                    response.raise_for_status()
                data = response.json()
                records = data if isinstance(data, list) else data.get("papers", [])
                items = [item for item in (self._normalize_hf_paper(record, source) for record in records[:80]) if item]
                return self._source_result(source, items)
            except (httpx.HTTPError, ValueError, AttributeError) as exc:
                logger.warning("获取 %s 失败: %s", source, exc)
                errors.append(f"{source} 暂时不可访问")
        return self._source_result("Hugging Face Daily Papers", [], "；".join(errors))

    def _normalize_hf_paper(self, record: Dict[str, Any], source: str) -> Dict[str, Any] | None:
        paper = record.get("paper", record)
        title = paper.get("title") or record.get("title")
        if not title:
            return None
        paper_id = paper.get("id") or record.get("id", "")
        return self._base_item(
            title=title,
            summary=self._compact(paper.get("summary") or record.get("summary") or "论文摘要暂不可用。", 240),
            url=paper.get("url") or f"https://huggingface.co/papers/{paper_id}",
            source=source,
            metric=f"HF：{paper.get('upvotes', record.get('upvotes', 0))} upvotes",
            published_at=paper.get("publishedAt") or record.get("publishedAt") or "",
        )

    def _fetch_github_trending(self, period: str) -> Dict[str, Any]:
        source = f"GitHub Trending ({period})"
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True, headers={"User-Agent": "ZIAN-Papers-Daily-Briefing/2.0"}) as client:
                html = client.get(f"https://github.com/trending?since={period}").raise_for_status().text
            soup = BeautifulSoup(html, "html.parser")
            items = []
            for article in soup.select("article.Box-row"):
                anchor = article.select_one("h2 a")
                if not anchor:
                    continue
                repository = re.sub(r"\s+", "", anchor.get_text(" ", strip=True))
                href = anchor.get("href", "")
                description_node = article.select_one("p")
                language_node = article.select_one("[itemprop='programmingLanguage']")
                stars_node = next((node for node in article.find_all(string=re.compile(r"stars today|stars this week"))), "")
                language = language_node.get_text(strip=True) if language_node else "其他"
                stars_text = re.sub(r"\s+", " ", str(stars_node)).strip() or "Trending"
                items.append(self._base_item(
                    title=repository,
                    summary=self._compact(description_node.get_text(" ", strip=True) if description_node else "GitHub 趋势开源项目。", 240),
                    url=f"https://github.com{href}",
                    source=source,
                    metric=f"GitHub {period}：{stars_text}",
                    category=language if language in _OPEN_SOURCE_CATEGORIES else "其他",
                ))
            return self._source_result(source, items)
        except httpx.HTTPError as exc:
            logger.warning("获取 GitHub Trending 失败: %s", exc)
            return self._source_result(source, [], "暂时不可访问")

    def _build_paper_groups(self, paper_items: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], List[str]]:
        theme_errors: List[str] = []
        groups = [{
            "theme": "公开论文热榜",
            "subtitle": "来源内热度、发布时间与规则筛选后的论文",
            "items": paper_items,
            "message": "暂无可用论文热榜数据。" if not paper_items else "",
            "error": not bool(paper_items),
        }]
        from app.services.theme_service import get_theme_service
        from app.services.arxiv_service import get_arxiv_service
        themes = get_theme_service().get_all_themes()
        if not themes:
            return groups, theme_errors
        service = get_arxiv_service()
        for theme in themes[:3]:
            keywords = [keyword for keyword in theme.keywords if keyword.strip()]
            if not keywords:
                continue
            try:
                papers = self._run_arxiv_search(service, ", ".join(keywords[:4]))
                candidates = [self._normalize_arxiv_paper(paper, theme.name) for paper in papers]
                items = self.ranking.rank(candidates, 4, keywords)
                groups.append({
                    "theme": theme.name,
                    "subtitle": f"定向 arXiv 追踪 · {', '.join(keywords[:4])}",
                    "items": items,
                    "message": "未检索到相关论文。" if not items else "",
                    "error": False,
                })
            except Exception as exc:
                logger.warning("主题 arXiv 日报检索失败 [%s]: %s", theme.name, exc)
                theme_errors.append(f"主题「{theme.name}」的 arXiv 追踪暂时不可用")
                groups.append({"theme": theme.name, "subtitle": "定向 arXiv 追踪", "items": [], "message": "arXiv 暂时不可用。", "error": True})
        return groups, theme_errors

    @staticmethod
    def _run_arxiv_search(service: Any, keywords: str) -> List[Dict[str, Any]]:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(asyncio.run, service.search(keywords=keywords, max_results=20))
            return future.result(timeout=20)

    def _normalize_arxiv_paper(self, paper: Dict[str, Any], theme: str) -> Dict[str, Any]:
        return self._base_item(
            title=paper.get("title", "未命名论文"),
            summary=self._compact(paper.get("abstract", "论文摘要暂不可用。"), 240),
            url=paper.get("pdf_url") or paper.get("url") or "#",
            source="arXiv API",
            metric="arXiv 最新收录",
            published_at=paper.get("published_date") or "",
            topic_terms=[theme],
        )

    def _create_briefing_llm_client(self) -> Any:
        try:
            config = get_settings_service().build_daily_briefing_llm_config()
            if not config.api_key:
                return None
            return create_llm_client(config.provider, config=config)
        except Exception as exc:
            logger.warning(f"AI 日报 LLM 客户端初始化失败：{type(exc).__name__}: {exc}")
            return None

    def _enrich_items_with_llm(
        self, client: Any, items: List[Dict[str, Any]], categories: List[str], context: str, errors: List[str]
    ) -> None:
        """分批中文化所有标题和简介，并由模型细化规则分类。"""
        if not items:
            return
        if not client:
            errors.append(f"{context} 中文化未执行：日报模型客户端不可用")
            for item in items:
                item["processing"] = "规则分类；中文化未完成"
            return

        model = get_settings_service().get_daily_briefing_model()
        for batch_start in range(0, len(items), self._LLM_BATCH_SIZE):
            batch = items[batch_start:batch_start + self._LLM_BATCH_SIZE]
            if not get_rate_limiter().acquire(model.model_name, model.rpm_limit, timeout=90.0):
                error = f"{context} 第 {batch_start + 1}-{batch_start + len(batch)} 条中文化排队超时"
                logger.warning(error)
                errors.append(error)
                for item in batch:
                    item["processing"] = "规则分类；中文化未完成"
                continue
            payload = [
                {"index": index, "title": item["title"], "summary": item["summary"]}
                for index, item in enumerate(batch)
            ]
            prompt = (
                "你是严谨的 AI 情报编辑。仅根据输入内容翻译和归类，不得编造事实。"
                "严格输出 JSON 数组，每项含 index、title_zh、category、summary_zh。"
                "title_zh 必须是忠实、自然的中文标题；summary_zh 必须是中文且不超过 90 个汉字；"
                "不得输出任何解释、Markdown 或额外字段。"
                f"可选分类：{json.dumps(categories, ensure_ascii=False)}；输入：{json.dumps(payload, ensure_ascii=False)}"
            )
            try:
                response = client.chat(
                    [{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=max(2048, 180 * len(batch)),
                    max_retries=2,
                )
                match = re.search(r"\[[\s\S]*\]", response)
                enriched = json.loads(match.group(0) if match else response)
                if not isinstance(enriched, list):
                    raise ValueError("模型返回的 JSON 根节点不是数组")
                processed_indices = set()
                for result_position, result in enumerate(enriched):
                    if not isinstance(result, dict):
                        continue
                    raw_index = result.get("index")
                    try:
                        index = int(raw_index)
                    except (TypeError, ValueError):
                        index = result_position
                    # 模型偶发遗漏/改写 index 时，按输出顺序回退映射；仅在范围有效时采用。
                    if not 0 <= index < len(batch) or index in processed_indices:
                        index = result_position
                    if not 0 <= index < len(batch) or index in processed_indices:
                        continue
                    item = batch[index]
                    title_zh = str(result.get("title_zh") or "").strip()
                    summary_zh = str(result.get("summary_zh") or "").strip()
                    if not title_zh or not summary_zh:
                        continue
                    item["title_zh"] = title_zh
                    item["summary"] = summary_zh
                    if result.get("category") in categories:
                        item["category"] = result["category"]
                    item["processing"] = "AI 中文化与分类"
                    processed_indices.add(index)
                missing_indices = set(range(len(batch))) - processed_indices
                if missing_indices:
                    self._retry_missing_items_individually(
                        client, [batch[index] for index in sorted(missing_indices)], categories, context, errors
                    )
            except Exception as exc:
                error = f"{context} 第 {batch_start + 1}-{batch_start + len(batch)} 条中文化失败：{type(exc).__name__}: {exc}"
                logger.warning(error)
                errors.append(error)
                self._retry_missing_items_individually(client, batch, categories, context, errors)

    def _retry_missing_items_individually(
        self, client: Any, items: List[Dict[str, Any]], categories: List[str], context: str, errors: List[str]
    ) -> None:
        """批量输出不完整时逐条重试，避免一条异常导致整批英文内容遗留。"""
        for item in items:
            model = get_settings_service().get_daily_briefing_model()
            if not get_rate_limiter().acquire(model.model_name, model.rpm_limit, timeout=120.0):
                errors.append(f"{context} 单条中文化排队超时：{item['title']}")
                item["processing"] = "规则分类；中文化未完成"
                continue
            prompt = (
                "仅根据输入翻译和归类。严格输出一个 JSON 对象，含 title_zh、category、summary_zh；"
                "标题和简介必须为中文，不得输出解释。"
                f"可选分类：{json.dumps(categories, ensure_ascii=False)}；"
                f"输入：{json.dumps({'title': item['title'], 'summary': item['summary']}, ensure_ascii=False)}"
            )
            try:
                response = client.chat([{"role": "user", "content": prompt}], temperature=0.0, max_tokens=1024, max_retries=2)
                match = re.search(r"\{[\s\S]*\}", response)
                result = json.loads(match.group(0) if match else response)
                title_zh = str(result.get("title_zh") or "").strip()
                summary_zh = str(result.get("summary_zh") or "").strip()
                if not title_zh or not summary_zh:
                    raise ValueError("模型未返回完整中文标题和简介")
                item["title_zh"] = title_zh
                item["summary"] = summary_zh
                if result.get("category") in categories:
                    item["category"] = result["category"]
                item["processing"] = "AI 中文化与分类"
            except Exception as exc:
                errors.append(f"{context} 单条中文化失败：{item['title']}：{type(exc).__name__}: {exc}")
                item["processing"] = "规则分类；中文化未完成"

    def _complete_missing_titles_with_llm(
        self, client: Any, items: List[Dict[str, Any]], context: str, errors: List[str]
    ) -> None:
        """补齐模型主流程中遗漏的中文标题，保证每个展示条目均有中文标题。"""
        pending_items = [item for item in items if not str(item.get("title_zh") or "").strip()]
        if not pending_items:
            return
        if not client:
            error = f"{context} 有 {len(pending_items)} 条内容缺少中文标题，且日报模型客户端不可用"
            logger.warning(error)
            errors.append(error)
            return

        model = get_settings_service().get_daily_briefing_model()
        for batch_start in range(0, len(pending_items), self._LLM_BATCH_SIZE):
            batch = pending_items[batch_start:batch_start + self._LLM_BATCH_SIZE]
            if not get_rate_limiter().acquire(model.model_name, model.rpm_limit, timeout=90.0):
                error = f"{context} 第 {batch_start + 1}-{batch_start + len(batch)} 条标题中文化排队超时"
                logger.warning(error)
                errors.append(error)
                continue
            payload = [{"index": index, "title": item["title"]} for index, item in enumerate(batch)]
            prompt = (
                "你是专业科技编辑。仅将输入标题翻译为忠实、自然的中文，不得编造或省略。"
                "严格输出 JSON 数组，每项只含 index、title_zh；不得输出解释、Markdown 或额外字段。"
                f"输入：{json.dumps(payload, ensure_ascii=False)}"
            )
            try:
                response = client.chat(
                    [{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=max(1024, 80 * len(batch)),
                    max_retries=2,
                )
                match = re.search(r"\[[\s\S]*\]", response)
                translated = json.loads(match.group(0) if match else response)
                if not isinstance(translated, list):
                    raise ValueError("模型返回的 JSON 根节点不是数组")
                completed = set()
                for result in translated:
                    index = result.get("index") if isinstance(result, dict) else None
                    title_zh = str(result.get("title_zh") or "").strip() if isinstance(result, dict) else ""
                    if isinstance(index, int) and 0 <= index < len(batch) and title_zh:
                        batch[index]["title_zh"] = title_zh
                        completed.add(index)
                missing = len(batch) - len(completed)
                if missing:
                    raise ValueError(f"模型返回不完整，缺少 {missing} 条中文标题")
            except Exception as exc:
                error = f"{context} 第 {batch_start + 1}-{batch_start + len(batch)} 条标题中文化失败：{type(exc).__name__}: {exc}"
                logger.warning(error)
                errors.append(error)

    @staticmethod
    def _fallback_category(section: str, item: Dict[str, Any]) -> str:
        """模型不可用时也能提供稳定、可见的本地分类。"""
        content = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        rules = {
            "hotspots": [
                ("行业与政策", ("policy", "regulation", "law", "government", "lobby", "版权", "监管", "政策")),
                ("产品与平台", ("openai", "anthropic", "gemini", "claude", "chatgpt", "release", "launch", "发布")),
                ("工程与工具", ("tool", "api", "sdk", "code", "agent", "开发", "工具")),
                ("模型与研究", ("model", "llm", "research", "training", "benchmark", "模型", "研究")),
            ],
            "papers": [
                ("多模态", ("multimodal", "vision", "image", "video", "视觉", "图像", "视频")),
                ("智能体", ("agent", "tool use", "智能体")),
                ("推理与效率", ("reasoning", "inference", "efficient", "latency", "推理", "效率")),
                ("数据与评测", ("benchmark", "dataset", "evaluation", "评测", "数据集")),
                ("模型可解释性", ("interpret", "explain", "可解释")),
                ("模型与架构", ("model", "architecture", "transformer", "模型", "架构")),
            ],
        }
        for category, terms in rules.get(section, []):
            if any(term in content for term in terms):
                return category
        return item.get("category") or "其他"

    def _base_item(
        self, title: str, summary: str, url: str, source: str, metric: str,
        category: str = "其他", published_at: str = "", topic_terms: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return {
            "title": title,
            "summary": summary,
            "url": url,
            "source": source,
            "source_attributions": [source],
            "metric": metric,
            "category": category,
            "published_at": published_at,
            "collected_at": self._now_iso(),
            "processing": "来源原始摘要",
            "topic_terms": topic_terms or [],
        }

    @staticmethod
    def _source_result(source: str, items: List[Dict[str, Any]], error: str = "") -> Dict[str, Any]:
        return {"source": source, "items": items, "success": not bool(error), "error": error}

    @staticmethod
    def _section_status(
        state: str, configured: int, successful: int, candidate_count: int,
        successful_source_names: List[str], errors: List[str], displayed_count: int = 0,
        deduplicated_count: int = 0,
    ) -> Dict[str, Any]:
        return {
            "state": state,
            "configured_sources": configured,
            "successful_sources": successful,
            "successful_source_names": successful_source_names,
            "candidate_count": candidate_count,
            "deduplicated_count": deduplicated_count,
            "displayed_count": displayed_count,
            "errors": errors,
        }

    def _upgrade_snapshot(self, briefing: Dict[str, Any], is_today: bool) -> Dict[str, Any]:
        """为旧快照补齐新版展示字段，明确其透明度信息不可追溯而非伪造状态。"""
        briefing.setdefault("snapshot_state", "cached" if is_today else "historical")
        briefing.setdefault("coverage_window", "历史快照；部分透明度字段未在生成时记录")
        briefing.setdefault("quality", {"configured_sources": 0, "successful_sources": 0, "llm_status": "unknown"})
        briefing.setdefault("section_status", {})
        for key in ("hotspots", "papers", "opensource"):
            items: List[Dict[str, Any]] = []
            if key == "papers":
                for group in briefing.get("paper_groups", []):
                    for item in group.get("items", []):
                        items.append(item)
            else:
                items = list(briefing.get("sections", {}).get(key, []))
            for item in items:
                item.setdefault("processing", "历史快照原始字段")
                item.setdefault("selection", {"reasons": ["历史快照：未记录入选依据"]})
                item.setdefault("published_at", item.get("collected_at", ""))
            briefing["section_status"].setdefault(key, self._section_status(
                "historical", 0, 0, len(items), [], ["历史快照未记录来源健康状态"],
                displayed_count=len(items), deduplicated_count=len(items),
            ))
        return briefing

    def _snapshot_path(self, target_date: Optional[date] = None) -> Path:
        return self.snapshot_dir / f"{(target_date or date.today()).isoformat()}.json"

    @staticmethod
    def _compact(value: str, limit: int) -> str:
        text = re.sub(r"\s+", " ", value).strip()
        return text if len(text) <= limit else f"{text[:limit - 1]}…"

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _parse_feed_datetime(value: str) -> str:
        if not value:
            return ""
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            return value


_daily_briefing_service = DailyBriefingService()


def get_daily_briefing_service() -> DailyBriefingService:
    return _daily_briefing_service
