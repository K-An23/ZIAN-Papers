"""
ArXiv 服务层

包含两套互补的能力：
- 关键词搜索：`search()` 使用类 Google Scholar 的自然语言语法（推荐给前端搜索框使用），
  `search_papers()` 使用更底层的布尔查询语法（AND/OR/分号分组，供主题关键词批量爬取等
  内部调用场景使用，语义更精确可控）。
- 批量后台爬取：`start_crawl_task` / `get_task_status` 等，基于 `CrawlTaskManager`
  维护多年份、多批次的长任务状态。

历史上这两套搜索能力曾拆分为 `arxiv_service.py`（v1）与 `arxiv_service_v2.py`（v2）
两个文件维护，除查询构建语法外，其余抓取、解析、去重逻辑高度重复。现已合并为一个类，
避免后续修改时漏改其中一份。
"""
import asyncio
import re
import ssl
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError

from sqlalchemy import bindparam, text

from app.config import settings
from app.core.database import db_manager
from app.exceptions import ArxivAPIException, DatabaseException
from app.logging_config import get_logger
from app.services.background_task_service import get_background_task_service
from app.services.vector_search_service import get_vector_search_service
from app.models.paper import (
    ArxivCrawlRequest,
    CrawlTaskResponse,
    CrawlTaskStatus,
)

logger = get_logger(__name__)


def _parse_retry_after(headers: Any) -> Optional[float]:
    """解析 HTTP 响应头中的 Retry-After（秒）。

    仅支持"秒数"形式；HTTP-date 形式对本地时钟敏感，这里直接忽略并回退到指数退避。
    """
    if not headers:
        return None
    raw = headers.get("Retry-After")
    if not raw:
        return None
    try:
        seconds = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _compute_backoff(attempt: int, status_code: Optional[int]) -> float:
    """计算退避秒数：优先尊重服务端 Retry-After，否则按 429/其他分别指数退避。

    attempt 从 0 开始计数；基数与上限来自 `settings.arxiv`，便于按网络情况调整。
    """
    config = settings.arxiv
    base = config.retry_backoff_base
    if status_code != 429:
        # 非限流错误（连接重置/超时等）通常可较快恢复，用基数的 1/4 起退避。
        base = max(1.0, base / 4)
    return min(base * (2 ** attempt), config.retry_backoff_max)


class CrawlTaskManager:
    """爬取任务管理器"""

    def __init__(self):
        self.tasks: Dict[str, CrawlTaskStatus] = {}
        self._lock = asyncio.Lock()
        # 保持后台爬取任务的强引用，防止被 Python GC 提前回收导致任务静默终止
        # （asyncio 官方文档明确警告：未保存引用的 task 可能在任意时刻被回收）。
        self.running_tasks: Dict[str, asyncio.Task] = {}

    def track(self, task_id: str, task_obj: "asyncio.Task") -> None:
        """保存后台任务的强引用，并在任务结束后自动清理。"""
        self.running_tasks[task_id] = task_obj
        task_obj.add_done_callback(lambda t, tid=task_id: self.running_tasks.pop(tid, None))

    async def create_task(
        self,
        keywords: str,
        years: Optional[List[int]] = None,
    ) -> str:
        """创建新任务"""
        task_id = str(uuid.uuid4())[:8]

        async with self._lock:
            self.tasks[task_id] = CrawlTaskStatus(
                id=task_id,
                keywords=keywords,
                years=years or [],
                status="pending",
                progress=0,
                total_found=0,
                added=0,
                skipped=0,
                current_batch=0,
                message="等待开始...",
            )

        return task_id

    async def update_task(self, task_id: str, **kwargs: Any) -> None:
        """更新任务状态"""
        async with self._lock:
            if task_id in self.tasks:
                task = self.tasks[task_id]
                for key, value in kwargs.items():
                    if hasattr(task, key):
                        setattr(task, key, value)

    async def get_task(self, task_id: str) -> Optional[CrawlTaskStatus]:
        """获取任务状态"""
        async with self._lock:
            return self.tasks.get(task_id)

    async def get_all_tasks(self) -> List[CrawlTaskStatus]:
        """获取所有任务"""
        async with self._lock:
            return list(self.tasks.values())

    async def cleanup_old_tasks(self, max_age_hours: int = 24) -> None:
        """清理过期任务"""
        now = datetime.now()
        async with self._lock:
            to_remove = []
            for task_id, task in self.tasks.items():
                if task.end_time:
                    age = (now - task.end_time).total_seconds() / 3600
                    if age > max_age_hours:
                        to_remove.append(task_id)
            for task_id in to_remove:
                del self.tasks[task_id]


# 全局任务管理器
task_manager = CrawlTaskManager()


class ArxivService:
    """ArXiv 服务"""

    def __init__(self) -> None:
        self.config = settings.arxiv
        self.ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
        # 保存强引用，保证页面离开后检索协程仍能执行完毕。
        self._preview_tasks: Dict[str, asyncio.Task] = {}
        # FastAPI 会在 AnyIO 工作线程中创建同步依赖；该线程可能没有事件循环，
        # 因此异步锁延迟到真正处理异步请求时再创建，避免绑定到错误的循环。
        self._request_lock: Optional[asyncio.Lock] = None
        self._last_request_at = 0.0

    # ------------------------------------------------------------------
    # 查询构建：两套语法分别服务不同场景，故意保留两个方法而不是合并成一个，
    # 避免"猜测式兼容"两种语法导致查询语义变得难以预测。
    # ------------------------------------------------------------------

    def _parse_keywords(self, keywords: str) -> str:
        """解析关键词为 ArXiv 布尔查询语法（AND/OR/分号分组）。

        供 `search_papers()` 使用：主题关键词批量爬取、按标题精确匹配等
        内部场景需要更精确可控的查询语义。
        """
        if not keywords:
            return "all:*"

        # 检查是否有引号（精确标题搜索）
        quoted_titles, remaining = self._extract_quoted_strings(keywords)

        queries = []

        # 处理精确标题
        for title in quoted_titles:
            title = title.strip()
            if title:
                queries.append(f'ti:"{title}"')

        # 处理剩余关键词
        if remaining.strip():
            # 检测是否为逗号分隔的精确标题列表
            if ',' in remaining and ';' not in remaining:
                parts = [p.strip() for p in remaining.split(',') if p.strip()]
                title_like_count = sum(
                    1 for p in parts if len(p) > 40 and len(p.split()) > 4
                )
                if title_like_count >= len(parts) * 0.5:
                    # 精确标题列表
                    for p in parts:
                        queries.append(f'ti:"{p}"')
                else:
                    # 关键词 OR
                    for term in parts:
                        queries.append(f"all:{term}")
            else:
                # 分号分隔 AND，逗号分隔 OR
                and_groups = remaining.split(';')
                and_queries = []
                for group in and_groups:
                    group = group.strip()
                    if not group:
                        continue
                    if ',' in group:
                        or_terms = [t.strip() for t in group.split(',') if t.strip()]
                        or_query = ' OR '.join(f"all:{t}" for t in or_terms)
                        and_queries.append(f"({or_query})")
                    else:
                        and_queries.append(f"all:{group}")

                if and_queries:
                    queries.append(' AND '.join(and_queries))

        return ' OR '.join(queries) if queries else "all:*"

    def _extract_quoted_strings(self, text: str) -> Tuple[List[str], str]:
        """提取引号括住的字符串"""
        pattern = r'[""]([^""]+)[""]'
        matches = re.findall(pattern, text)
        remaining = re.sub(pattern, "", text)
        remaining = re.sub(r"[,;]+", " ", remaining).strip()
        return matches, remaining

    def _build_date_range(self, year: int) -> str:
        """构建日期范围"""
        return f"submittedDate:[{year}0101000000 TO {year}1231235959]"

    def _build_query(self, keywords: str) -> str:
        """构建 ArXiv 查询语句（类 Google Scholar 自然语言语法）。

        供 `search()` 使用：面向前端搜索框的简化语法。
        - 空格分隔 = AND
        - "phrase" = 精确短语
        - +word = 必须包含
        - -word = 排除
        - title:/author:/cat: 等前缀会被视为已经是 ArXiv 原生语法，直接透传
        """
        if not keywords or not keywords.strip():
            return "all:*"

        keywords = keywords.strip()

        # 检查是否已经是 ArXiv 查询语法（包含冒号或特定格式）
        if any(op in keywords for op in ["ti:", "au:", "cat:", "all:", "AND", "OR"]):
            return keywords

        # 提取精确短语（引号包裹）
        phrases = []
        pattern = r'"([^"]+)"'
        for match in re.finditer(pattern, keywords):
            phrase = match.group(1).strip()
            if phrase:
                phrases.append(phrase)
                keywords = keywords[:match.start()] + " " + keywords[match.end():]

        queries = []
        # 处理精确短语 - 较长短语优先在标题中搜索
        for phrase in phrases:
            if len(phrase) > 20 or len(phrase.split()) > 3:
                queries.append(f'ti:"{phrase}"')
            else:
                queries.append(f'all:"{phrase}"')

        # 处理剩余的关键词
        keywords = keywords.strip()
        if keywords:
            tokens = keywords.split()
            positive_terms = []
            negative_terms = []

            for token in tokens:
                if token.startswith('-') and len(token) > 1:
                    negative_terms.append(token[1:])
                elif token.startswith('+') and len(token) > 1:
                    positive_terms.append(token[1:])
                elif token and token not in ['AND', 'OR', 'NOT']:
                    positive_terms.append(token)

            if positive_terms:
                if len(positive_terms) == 1:
                    queries.append(f"all:{positive_terms[0]}")
                else:
                    term_queries = [f"all:{t}" for t in positive_terms]
                    queries.append(f"({' AND '.join(term_queries)})")

            for neg in negative_terms:
                queries.append(f"NOT all:{neg}")

        if not queries:
            return "all:*"

        final_query = ' AND '.join(queries)
        logger.info(f"Built arXiv query: {final_query}")
        return final_query

    # ------------------------------------------------------------------
    # 搜索入口
    # ------------------------------------------------------------------

    async def search_papers(
        self,
        keywords: str,
        year: Optional[int] = None,
        max_results: int = 100,
        sort_by: str = "submittedDate",
    ) -> List[Dict[str, Any]]:
        """搜索 ArXiv 论文（布尔查询语法，内部场景使用）

        遇到 429 限流时采用指数退避重试（最多 3 次），避免批量爬取因瞬时限流中断。
        """
        query = self._parse_keywords(keywords)

        if year:
            date_range = self._build_date_range(year)
            query = f"({query}) AND {date_range}"

        logger.info(f"Searching arXiv: query={query}, year={year}, max_results={max_results}")
        search_start_time = time.monotonic()

        all_papers = []
        start = 0
        batch_size = min(100, max_results)
        max_retries = settings.arxiv.max_retries

        while start < max_results:
            batch = None
            last_exc: Optional[Exception] = None
            for attempt in range(max_retries):
                try:
                    batch = await self._fetch_batch(query, start, batch_size, sort_by)
                    break
                except ArxivAPIException as exc:
                    last_exc = exc
                    status_code = exc.details.get("status_code")
                    if attempt < max_retries - 1:
                        # 优先使用服务端 Retry-After；否则按 429/其他错误指数退避。
                        wait_time = exc.details.get("retry_after") or _compute_backoff(
                            attempt, status_code
                        )
                        logger.warning(
                            f"search_papers: arXiv 请求失败（尝试 {attempt + 1}/{max_retries}，"
                            f"status={status_code}），{wait_time:.0f}s 后重试..."
                        )
                        await asyncio.sleep(wait_time)
                    else:
                        logger.error(f"search_papers: 已重试 {max_retries} 次，放弃本批次")
                        raise
            if batch is None:
                break
            if not batch:
                break
            all_papers.extend(batch)
            start += len(batch)
            if len(batch) < batch_size:
                break
            # 遵守请求频率限制
            await asyncio.sleep(self.config.request_delay)

        elapsed = round(time.monotonic() - search_start_time, 2)
        logger.info(
            f"arXiv search complete: query={query}, "
            f"results={len(all_papers[:max_results])}, elapsed={elapsed}s, source=search_papers"
        )
        return all_papers[:max_results]

    async def start_preview_search_task(
        self, keywords: str, year: Optional[int], max_results: int
    ) -> str:
        """创建可跨页面观察的 arXiv 预览检索任务。"""
        tracker = get_background_task_service()
        task_id = tracker.create_task(
            "arxiv_preview_search",
            "arXiv 论文检索",
            total=1,
            metadata={
                "keywords": keywords,
                "year": year,
                "max_results": max_results,
                "results": None,
            },
        )
        task = asyncio.create_task(
            self._run_preview_search_task(task_id, keywords, year, max_results)
        )
        self._preview_tasks[task_id] = task
        task.add_done_callback(lambda _: self._preview_tasks.pop(task_id, None))
        return task_id

    async def _run_preview_search_task(
        self, task_id: str, keywords: str, year: Optional[int], max_results: int
    ) -> None:
        """执行预览检索并把结果与状态立即持久化，供返回页面恢复。"""
        tracker = get_background_task_service()
        tracker.update_task(task_id, status="running", message="正在查询 arXiv…", current_item=keywords)
        try:
            papers = await self.search(keywords=keywords, year=year, max_results=max_results)
            papers = await self.mark_existing_papers(papers)
            new_count = sum(not paper.get("exists_in_library", False) for paper in papers)
            current = tracker.get_task(task_id) or {}
            metadata = dict(current.get("metadata") or {})
            metadata["results"] = papers
            tracker.update_task(
                task_id,
                status="completed",
                processed=1,
                succeeded=1,
                message=f"检索完成：找到 {len(papers)} 篇，其中 {new_count} 篇未收录",
                metadata=metadata,
            )
        except Exception as exc:
            logger.exception("arXiv 预览检索失败 [%s]", task_id)
            tracker.fail(task_id, f"arXiv 检索失败：{exc}")

    def get_preview_search_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """读取持久化的预览检索任务，进程重启后已完成结果仍可恢复。"""
        task = get_background_task_service().get_task(task_id)
        if task and task.get("type") == "arxiv_preview_search":
            return task
        return None

    async def search(
        self,
        keywords: str,
        year: Optional[int] = None,
        max_results: int = 100,
    ) -> List[Dict[str, Any]]:
        """搜索 ArXiv 论文（自然语言语法，供前端搜索框使用，带自动重试与限流退避）

        arXiv API 单次请求最多返回 200 条；当 max_results > 200 时自动分页获取。
        """
        query = self._build_query(keywords)

        if year:
            date_range = self._build_date_range(year)
            query = f"({query}) AND {date_range}"

        logger.info(f"Searching arXiv: keywords='{keywords}', query='{query}', max_results={max_results}")
        search_start_time = time.monotonic()

        # arXiv API 单次最多 200 条，超过时自动分页
        batch_size = min(200, max_results)
        all_papers: List[Dict[str, Any]] = []
        start = 0
        max_retries = 4

        while start < max_results and len(all_papers) < max_results:
            current_batch_size = min(batch_size, max_results - len(all_papers))
            batch = await self._fetch_with_retry(query, start, current_batch_size, max_retries)
            if not batch:
                break

            all_papers.extend(batch)
            start += len(batch)

            # 返回数少于请求数说明已无更多结果
            if len(batch) < current_batch_size:
                break

            await asyncio.sleep(self.config.request_delay)

        elapsed = round(time.monotonic() - search_start_time, 2)
        logger.info(
            f"arXiv search complete: keywords='{keywords}', "
            f"results={len(all_papers[:max_results])}, elapsed={elapsed}s, source=search"
        )
        return all_papers[:max_results]

    async def _fetch_with_retry(
        self,
        query: str,
        start: int,
        max_results: int,
        max_retries: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """带重试与限流退避的批量获取（仅 `search()` 使用）"""
        if max_retries is None:
            max_retries = settings.arxiv.max_retries
        for attempt in range(max_retries):
            try:
                return await self._fetch_batch_with_fallback(query, start, max_results)
            except ArxivAPIException as exc:
                status_code = exc.details.get("status_code")
                logger.warning(
                    f"Fetch attempt {attempt + 1}/{max_retries} failed: {exc.message}"
                )
                if attempt < max_retries - 1:
                    # 尊重服务端 Retry-After；否则指数退避，避免在限流窗口内反复撞墙。
                    wait_time = exc.details.get("retry_after") or _compute_backoff(
                        attempt, status_code
                    )
                    logger.info(f"Retrying arXiv request in {wait_time:.0f}s...")
                    await asyncio.sleep(wait_time)
                else:
                    logger.error(f"All {max_retries} arXiv fetch attempts failed")
                    if status_code == 429:
                        raise ArxivAPIException(
                            message="arXiv 暂时限制了访问，请等待约一分钟后重试",
                            details=exc.details,
                        ) from exc
                    raise
        return []

    async def _fetch_batch_with_fallback(
        self, query: str, start: int, max_results: int
    ) -> List[Dict[str, Any]]:
        """获取一批论文（仅 `search()` 使用；内部已含备用节点回退）"""
        params = {
            "search_query": query,
            "start": start,
            "max_results": max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        return await self._fetch_batch_core(params)

    async def _fetch_batch(
        self, query: str, start: int, max_results: int, sort_by: str = "submittedDate"
    ) -> List[Dict[str, Any]]:
        """获取一批论文（`search_papers()` 使用；内部已含备用节点回退）

        sort_by: submittedDate（默认，按投稿时间倒序，适合增量爬取）
                 或 relevance（按相关性，适合按标题精确查找某一篇）。
        """
        params = {
            "search_query": query,
            "start": start,
            "max_results": max_results,
            "sortBy": sort_by,
            "sortOrder": "descending",
        }
        return await self._fetch_batch_core(params)

    def _build_endpoint_urls(self, params: Dict[str, Any]) -> List[str]:
        """按优先级生成 arXiv API 候选地址。

        顺序：用户配置 base_url → 同地址的 https 变体（若配置为明文 http）→
        https://export.arxiv.org/api/query → https://arxiv.org/api/query。
        部分网络会对 export.arxiv.org 的明文 HTTP 连接直接 RST（WinError 10054），
        https 或 arxiv.org 备用节点往往可用，逐个尝试可显著提升成功率。
        """
        query_string = urllib.parse.urlencode(params)
        bases: List[str] = [self.config.base_url]
        # 自动补 https 变体
        https_candidates = [
            "https://" + b[len("http://"):]
            for b in bases
            if b.startswith("http://")
        ]
        for candidate in https_candidates:
            if candidate.rstrip("/") not in {b.rstrip("/") for b in bases}:
                bases.append(candidate)
        # 官方 API 备用节点
        for alt in ("https://export.arxiv.org/api/query", "https://arxiv.org/api/query"):
            if alt.rstrip("/") not in {b.rstrip("/") for b in bases}:
                bases.append(alt)
        return [f"{b.rstrip('/')}?{query_string}" for b in bases]

    async def _fetch_batch_core(
        self, params: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """统一的批量获取核心：依次尝试候选地址，返回首批成功的解析结果。

        429 限流时立即停止（不再请求备用节点，避免加重限流）；
        其他错误（连接被重置/超时/解析异常等）继续尝试下一个候选地址。
        全部失败时抛出 ArxivAPIException，携带最后一次错误的 URL 与状态码。
        """
        urls = self._build_endpoint_urls(params)

        # 当前代码已运行在 FastAPI 的事件循环内；此时创建锁不会绑定到
        # AnyIO 的同步依赖工作线程。
        if self._request_lock is None:
            self._request_lock = asyncio.Lock()

        last_error: Optional[Exception] = None
        last_url: Optional[str] = None
        last_retry_after: Optional[float] = None
        for url in urls:
            try:
                async with self._request_lock:
                    elapsed = time.monotonic() - self._last_request_at
                    delay = max(0.0, self.config.request_delay - elapsed)
                    if delay:
                        await asyncio.sleep(delay)
                    loop = asyncio.get_running_loop()
                    papers = await loop.run_in_executor(None, self._sync_fetch, url)
                    self._last_request_at = time.monotonic()
                return papers
            except HTTPError as exc:
                self._last_request_at = time.monotonic()
                last_error = exc
                last_url = url
                logger.warning(f"arXiv endpoint returned HTTP {exc.code}: {url}")
                # 限流时不再请求备用节点或立即重试，避免进一步加重限流。
                if exc.code == 429:
                    last_retry_after = _parse_retry_after(getattr(exc, "headers", None))
                    if last_retry_after:
                        logger.warning(
                            f"arXiv 返回 Retry-After={last_retry_after:.0f}s，将按该值退避"
                        )
                    break
                continue
            except (URLError, TimeoutError) as exc:
                self._last_request_at = time.monotonic()
                last_error = exc
                last_url = url
                logger.warning(f"arXiv endpoint unavailable: {url}; error={exc}")
                continue
            except Exception as exc:
                last_error = exc
                last_url = url
                logger.error(f"ArXiv fetch error: {exc} (url={url})")
                continue

        status_code = last_error.code if isinstance(last_error, HTTPError) else None
        error_message = (
            "arXiv 暂时限制了访问，请等待约一分钟后重试"
            if status_code == 429
            else "无法连接 arXiv 服务（已尝试多个官方节点），请检查网络后重试"
        )
        raise ArxivAPIException(
            message=error_message,
            details={
                "url": last_url or urls[0],
                "urls": urls,
                "status_code": status_code,
                "retry_after": last_retry_after,
            },
        )

    def _sync_fetch(self, url: str) -> List[Dict[str, Any]]:
        """同步获取数据（在线程池中执行）"""
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "ZIAN-Papers/2.0 (Academic Paper Research Tool)"
            },
        )

        handlers = []
        # ARXIV_PROXY 显式代理：配置后所有 arXiv 请求（含 https）固定走该代理
        proxy = getattr(self.config, "proxy", None)
        if proxy:
            handlers.append(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            )
        if self.config.disable_ssl_verify:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=ctx))

        opener = urllib.request.build_opener(*handlers)
        timeout = getattr(self.config, "timeout", 30)
        with opener.open(req, timeout=timeout) as response:
            data = response.read()

        return self._parse_xml(data)

    def _parse_xml(self, xml_data: bytes) -> List[Dict[str, Any]]:
        """解析 ArXiv XML 响应"""
        papers = []
        try:
            root = ET.fromstring(xml_data)
            entries = root.findall("atom:entry", self.ns)

            for entry in entries:
                paper = self._parse_entry(entry)
                if paper:
                    papers.append(paper)
        except ET.ParseError as e:
            logger.error(f"XML parse error: {e}")
        except Exception as e:
            logger.error(f"Unexpected error parsing XML: {e}")

        return papers

    def _parse_entry(self, entry: ET.Element) -> Optional[Dict[str, Any]]:
        """解析单个条目"""
        try:
            id_elem = entry.find("atom:id", self.ns)
            title_elem = entry.find("atom:title", self.ns)
            summary_elem = entry.find("atom:summary", self.ns)
            published_elem = entry.find("atom:published", self.ns)

            # 必须用 is None 判断：ET.Element 的 __len__ 返回子元素个数，
            # <title>/<summary> 这类纯文本节点 len()==0 会被当成 falsy，
            # 用 all([...]) 会导致每一条 entry 都被误判为解析失败而跳过。
            if any(elem is None for elem in (id_elem, title_elem, summary_elem)):
                return None

            id_text = id_elem.text
            title_text = title_elem.text
            summary_text = summary_elem.text

            # 提取 arXiv ID
            if not id_text:
                logger.warning("arXiv entry missing id text, skipping")
                return None
            arxiv_id = id_text.split("/")[-1]
            if arxiv_id and "v" in arxiv_id:
                parts = arxiv_id.rsplit("v", 1)
                if len(parts) == 2 and parts[1].isdigit():
                    arxiv_id = parts[0]

            # 提取作者
            authors = []
            for author in entry.findall("atom:author", self.ns):
                name = author.find("atom:name", self.ns)
                if name is not None and name.text:
                    authors.append(name.text)

            # 提取 PDF 链接
            pdf_url = ""
            for link in entry.findall("atom:link", self.ns):
                if link.get("title") == "pdf":
                    pdf_url = link.get("href", "")
                    break

            # 提取年份
            year = None
            if published_elem is not None and published_elem.text:
                try:
                    year = int(published_elem.text[:4])
                except ValueError:
                    pass

            # 提取分类
            categories = []
            primary_cat = ""
            for cat in entry.findall("atom:category", self.ns):
                term = cat.get("term", "")
                if term:
                    categories.append(term)
                    if not primary_cat:
                        primary_cat = term

            # 提取额外元数据
            doi = ""
            journal_ref = ""
            comment = ""

            doi_elem = entry.find("arxiv:doi", self.ns)
            if doi_elem is not None and doi_elem.text:
                doi = doi_elem.text

            journal_elem = entry.find("arxiv:journal_ref", self.ns)
            if journal_elem is not None and journal_elem.text:
                journal_ref = journal_elem.text

            comment_elem = entry.find("arxiv:comment", self.ns)
            if comment_elem is not None and comment_elem.text:
                comment = comment_elem.text

            # 清理标题和摘要
            title = self._clean_text(title_text or "")
            abstract = self._clean_text(summary_text or "")

            return {
                "id": arxiv_id,
                "title": title,
                "authors": ", ".join(authors),
                "abstract": abstract,
                "pdf_url": pdf_url,
                "year": year,
                "published_date": published_elem.text if published_elem is not None else None,
                "primary_category": primary_cat,
                "categories": categories,
                "doi": doi,
                "journal_ref": journal_ref,
                "comment": comment,
            }

        except Exception as e:
            logger.error(f"Parse entry error: {e}")
            return None

    def _clean_text(self, text: str) -> str:
        """清理文本"""
        text = re.sub(r'\s+', ' ', text)
        text = text.replace('\n', ' ').replace('\r', '')
        return text.strip()

    async def mark_existing_papers(
        self, papers: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """标记每条外部搜索结果是否已被 arXiv 论文库收录。"""
        engine = db_manager.get_engine("arxiv")
        if not engine:
            raise ArxivAPIException(message="ArXiv 数据库未配置")

        if not papers:
            return papers

        paper_ids = [paper["id"] for paper in papers if paper.get("id")]
        titles = [paper["title"] for paper in papers if paper.get("title")]
        existing_ids = set()
        existing_titles = set()

        with engine.connect() as conn:
            if paper_ids:
                rows = conn.execute(
                    text("SELECT id FROM papers WHERE id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    {"ids": paper_ids},
                )
                existing_ids = {row[0] for row in rows}
            if titles:
                rows = conn.execute(
                    text("SELECT title FROM papers WHERE title IN :titles").bindparams(
                        bindparam("titles", expanding=True)
                    ),
                    {"titles": titles},
                )
                existing_titles = {row[0] for row in rows}

        for paper in papers:
            paper["exists_in_library"] = (
                paper.get("id") in existing_ids
                or paper.get("title") in existing_titles
            )
        return papers

    async def save_papers(
        self, papers: List[Dict[str, Any]], check_duplicates: bool = True
    ) -> Tuple[int, int]:
        """保存论文到数据库（批量去重优化版）

        当 check_duplicates=True 时，一次性查询所有待导入论文的 id 和 title，
        避免逐条 SELECT 的 N+1 查询模式。
        """
        engine = db_manager.get_engine("arxiv")
        if not engine:
            raise DatabaseException(message="ArXiv 数据库未配置")

        added = 0
        skipped = 0

        with engine.connect() as conn:
            # 批量查询已存在的 id 和 title，避免 N+1
            existing_ids: set = set()
            existing_titles: set = set()
            if check_duplicates and papers:
                all_ids = [p["id"] for p in papers if p.get("id")]
                all_titles = [p["title"] for p in papers if p.get("title")]
                if all_ids:
                    rows = conn.execute(
                        text("SELECT id FROM papers WHERE id IN :ids").bindparams(
                            bindparam("ids", expanding=True)
                        ),
                        {"ids": all_ids},
                    )
                    existing_ids = {row[0] for row in rows}
                if all_titles:
                    rows = conn.execute(
                        text("SELECT title FROM papers WHERE title IN :titles").bindparams(
                            bindparam("titles", expanding=True)
                        ),
                        {"titles": all_titles},
                    )
                    existing_titles = {row[0] for row in rows}

            for paper in papers:
                # 批量去重结果判断
                if check_duplicates:
                    if paper.get("id") in existing_ids or paper.get("title") in existing_titles:
                        skipped += 1
                        continue

                # primary_category 是 search()/_parse_entry 的字段名，
                # 兼容 search_papers() 路径下没有该字段的历史调用方。
                primary_category = paper.get("primary_category", "")

                try:
                    conn.execute(
                        text("""
                            INSERT INTO papers
                            (id, title, authors, abstract, pdf_url, year, published_date,
                             theme, summary, keywords, conference)
                            VALUES (:id, :title, :authors, :abstract, :pdf_url, :year,
                                    :published_date, '', '', :primary_category, 'arxiv')
                        """),
                        {**paper, "primary_category": primary_category},
                    )
                    added += 1
                except Exception as e:
                    logger.error(f"Save paper error: {e}")
                    skipped += 1

            conn.commit()

        # 论文数据已变更，清除仪表盘统计缓存
        from app.services.dashboard_service import DashboardService
        DashboardService.invalidate_cache()

        for paper in papers:
            get_vector_search_service().queue_embedding_for_paper("arxiv", paper["id"])
        return added, skipped

    # ------------------------------------------------------------------
    # 批量后台爬取任务
    # ------------------------------------------------------------------

    async def start_crawl_task(
        self,
        request: ArxivCrawlRequest,
    ) -> CrawlTaskResponse:
        """启动后台爬取任务"""
        years = request.years or settings.arxiv.default_years

        # 创建任务
        task_id = await task_manager.create_task(request.keywords, years)

        get_background_task_service().create_task(
            "arxiv_crawl", "arXiv 批量爬取", total=len(years),
            metadata={"keywords": request.keywords, "years": years}, task_id=f"arxiv-{task_id}",
        )
        # 启动后台任务，并保存引用防止被 GC 提前回收导致静默终止
        task_obj = asyncio.create_task(
            self._execute_crawl_task(
                task_id=task_id,
                keywords=request.keywords,
                years=years,
                max_results_per_year=request.max_results_per_year,
            )
        )
        task_manager.track(task_id, task_obj)

        return CrawlTaskResponse(
            task_id=task_id,
            status="pending",
            message=f"任务已创建，将爬取 {len(years)} 个年份的论文",
        )

    async def _execute_crawl_task(
        self,
        task_id: str,
        keywords: str,
        years: List[int],
        max_results_per_year: int,
    ) -> None:
        """执行爬取任务"""
        get_background_task_service().update_task(f"arxiv-{task_id}", status="running", message="开始 arXiv 爬取")
        await task_manager.update_task(
            task_id,
            status="running",
            start_time=datetime.now(),
            message="开始爬取...",
        )

        total_found = 0
        total_added = 0
        total_skipped = 0
        year_details = {}

        try:
            for i, year in enumerate(years):
                progress = int((i / len(years)) * 100)
                await task_manager.update_task(
                    task_id,
                    progress=progress,
                    message=f"正在爬取 {year} 年的论文...",
                    current_batch=i + 1,
                )

                # 搜索论文
                papers = await self.search_papers(
                    keywords=keywords,
                    year=year,
                    max_results=max_results_per_year,
                )

                year_found = len(papers)

                # 保存论文
                if papers:
                    added, skipped = await self.save_papers(papers)
                else:
                    added, skipped = 0, 0

                year_details[str(year)] = {
                    "found": year_found,
                    "added": added,
                    "skipped": skipped,
                }

                total_found += year_found
                total_added += added
                total_skipped += skipped

                # 更新进度
                await task_manager.update_task(
                    task_id,
                    total_found=total_found,
                    added=total_added,
                    skipped=total_skipped,
                    year_details=year_details,
                )

                get_background_task_service().update_task(
                    f"arxiv-{task_id}", processed=i + 1, succeeded=total_added,
                    skipped=total_skipped, message=f"已完成 {year} 年爬取",
                )
                # 避免请求过于频繁
                if i < len(years) - 1:
                    await asyncio.sleep(self.config.request_delay)

            # 任务完成
            get_background_task_service().complete(f"arxiv-{task_id}", f"arXiv 爬取完成，新增 {total_added} 篇")
            await task_manager.update_task(
                task_id,
                status="completed",
                progress=100,
                message=f"爬取完成，共找到 {total_found} 篇论文，新增 {total_added} 篇",
                end_time=datetime.now(),
            )

        except Exception as e:
            logger.error(f"Crawl task error: {e}")
            get_background_task_service().fail(f"arxiv-{task_id}", f"arXiv 爬取失败: {e}")
            await task_manager.update_task(
                task_id,
                status="failed",
                message=f"爬取失败: {str(e)}",
                error=str(e),
                end_time=datetime.now(),
            )

    async def get_task_status(self, task_id: str) -> Optional[CrawlTaskStatus]:
        """获取任务状态"""
        return await task_manager.get_task(task_id)

    async def get_all_tasks(self) -> List[CrawlTaskStatus]:
        """获取所有任务"""
        return await task_manager.get_all_tasks()


# 服务单例
_arxiv_service: Optional[ArxivService] = None


def get_arxiv_service() -> ArxivService:
    """获取 ArXiv 服务实例"""
    global _arxiv_service
    if _arxiv_service is None:
        _arxiv_service = ArxivService()
    return _arxiv_service
