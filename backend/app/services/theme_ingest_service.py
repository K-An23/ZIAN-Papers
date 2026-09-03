"""主题论文异步导入服务。"""
import asyncio
import json
import re
import threading
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text

from app.config import settings
from app.core.database import db_manager
from app.core.theme_tags import add_theme, validate_theme_name
from app.logging_config import get_logger
from app.models.theme import (
    IngestPaperItem,
    IngestPaperResult,
    IngestRequest,
    IngestTaskStatus,
)
from app.services.arxiv_service import ArxivService
from app.services.paper_summarizer import quick_summarize
from app.services.theme_service import get_theme_service
from app.services.background_task_service import get_background_task_service
from app.services.vector_search_service import get_vector_search_service

logger = get_logger(__name__)

try:
    from rapidfuzz.fuzz import token_sort_ratio
except ImportError:  # pragma: no cover - compatibility for partially installed environments
    from difflib import SequenceMatcher

    def token_sort_ratio(left: str, right: str) -> float:
        return SequenceMatcher(None, " ".join(sorted(left.split())), " ".join(sorted(right.split()))).ratio() * 100


class ThemeIngestService:
    """将 Agent 推送的论文以可恢复、可轮询的后台任务方式导入 arXiv 库。"""

    def __init__(self) -> None:
        self.tasks: Dict[str, IngestTaskStatus] = {}
        self.requests: Dict[str, IngestRequest] = {}
        self.cancelled: set[str] = set()
        # 注意：不要在 __init__ 里创建 asyncio.Lock()。
        # Python 3.9 的 Lock 在构造时会调用 get_event_loop() 绑定事件循环，
        # 而本服务可能由 FastAPI 的同步依赖在 AnyIO worker 线程中首次实例化，
        # 该线程没有事件循环，会抛 RuntimeError。改为首次 await 时惰性创建。
        self._lock_instance: Optional[asyncio.Lock] = None
        # 所有主题导入任务共享此限速器：arXiv 官方 API 请求至少相隔 3 秒。
        self._arxiv_request_delay = max(3.0, float(settings.arxiv.request_delay))
        self._arxiv_schedule_lock = threading.Lock()
        self._arxiv_next_request_at = 0.0
        self._arxiv_search_cache: Dict[str, Tuple[Optional[Dict[str, Any]], Optional[str]]] = {}
        self._arxiv_cache_timestamps: Dict[str, float] = {}
        self._arxiv_cache_max_size = 500
        self._arxiv_cache_ttl = 3600.0  # 1 小时后过期
        self._arxiv_inflight: Dict[str, asyncio.Future] = {}
        # 延迟构造信号量，避免在 AnyIO worker 线程中初始化 asyncio 原语。
        self._item_semaphore: Optional[asyncio.Semaphore] = None
        self._summary_semaphore: Optional[asyncio.Semaphore] = None
        # 保持后台任务引用，防止被 Python GC 回收导致任务被静默取消
        self._running_tasks: Dict[str, asyncio.Task] = {}
        self.cache_dir = settings.base_dir / "cache" / "ingest_tasks"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._restore_tasks()

    @property
    def _lock(self) -> asyncio.Lock:
        """惰性创建锁，确保在运行中的事件循环内构造。"""
        if self._lock_instance is None:
            self._lock_instance = asyncio.Lock()
        return self._lock_instance

    @property
    def _item_workers(self) -> asyncio.Semaphore:
        """最多并行处理 6 篇论文；arXiv 和 SQLite 写入仍受各自保护。"""
        if self._item_semaphore is None:
            self._item_semaphore = asyncio.Semaphore(6)
        return self._item_semaphore

    @property
    def _summary_workers(self) -> asyncio.Semaphore:
        """LLM 总结最多并发 3 路，避免耗尽模型 RPM/连接配额。"""
        if self._summary_semaphore is None:
            self._summary_semaphore = asyncio.Semaphore(3)
        return self._summary_semaphore

    @staticmethod
    def normalize_title(title: str) -> str:
        """归一化标题，消除 arXiv 返回中常见的空白、标点和 LaTeX 差异。"""
        value = unicodedata.normalize("NFKC", title or "").lower()
        value = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r" \1 ", value)
        value = re.sub(r"\\[a-zA-Z]+", " ", value)
        value = re.sub(r"[$^{}_]", " ", value)
        value = re.sub(r"[^\w\s]", " ", value)
        return " ".join(value.split())

    def _cache_path(self, task_id: str) -> Path:
        return self.cache_dir / f"{task_id}.json"

    def _persist(self, task: IngestTaskStatus) -> None:
        """每次状态变化立即落盘，避免重启后丢失已处理结果。"""
        try:
            self._cache_path(task.id).write_text(
                task.model_dump_json(indent=2), encoding="utf-8"
            )
        except Exception as exc:
            logger.warning("持久化主题导入任务失败 [%s]: %s", task.id, exc)

    def _restore_tasks(self) -> None:
        for path in self.cache_dir.glob("*.json"):
            try:
                task = IngestTaskStatus.model_validate_json(path.read_text(encoding="utf-8"))
                if task.status in {"pending", "running"}:
                    task.status = "failed"
                    task.message = "服务重启导致任务中断，请使用重试失败项继续。"
                    task.end_time = datetime.now()
                    self._persist(task)
                self.tasks[task.id] = task
            except Exception as exc:
                logger.warning("读取主题导入任务缓存失败 [%s]: %s", path.name, exc)

    async def create_task(self, theme: str, request: IngestRequest) -> IngestTaskStatus:
        # 校验主题名不含分隔符 |，避免多主题存储被破坏
        theme = validate_theme_name(theme)
        task_id = uuid.uuid4().hex[:12]
        task = IngestTaskStatus(
            id=task_id,
            theme=theme,
            total=len(request.papers),
            message="等待开始...",
        )
        async with self._lock:
            self.tasks[task_id] = task
            self.requests[task_id] = request
            self._persist(task)
        get_background_task_service().create_task(
            "theme_ingest", f"主题论文导入：{theme}", total=len(request.papers),
            metadata={"theme": theme}, task_id=f"theme-{task_id}",
        )
        task_obj = asyncio.create_task(self._run_task(task_id))
        self._running_tasks[task_id] = task_obj
        task_obj.add_done_callback(lambda t, tid=task_id: self._running_tasks.pop(tid, None))
        return task

    async def get_task(self, task_id: str) -> Optional[IngestTaskStatus]:
        async with self._lock:
            return self.tasks.get(task_id)

    async def list_tasks(self) -> List[IngestTaskStatus]:
        async with self._lock:
            return sorted(self.tasks.values(), key=lambda task: task.start_time or datetime.min, reverse=True)

    async def cancel_task(self, task_id: str) -> Optional[IngestTaskStatus]:
        async with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status in {"pending", "running"}:
                self.cancelled.add(task_id)
                task.message = "正在取消..."
                self._persist(task)
            return task

    async def retry_task(self, task_id: str) -> Optional[IngestTaskStatus]:
        async with self._lock:
            original = self.tasks.get(task_id)
            request = self.requests.get(task_id)
            if not original or not request:
                return None
            # 用 details 列表中的索引精确匹配失败项，避免同标题论文被误包含
            failed_indices = {
                idx for idx, detail in enumerate(original.details)
                if detail.stage == "failed" and idx < len(request.papers)
            }
            retry_items = [request.papers[idx] for idx in sorted(failed_indices)]
        if not retry_items:
            return None
        retry_request = request.model_copy(update={"papers": retry_items})
        return await self.create_task(original.theme, retry_request)

    async def _update(self, task_id: str, **values: Any) -> IngestTaskStatus:
        async with self._lock:
            task = self.tasks[task_id]
            for key, value in values.items():
                setattr(task, key, value)
            self._persist(task)
            return task

    async def _run_task(self, task_id: str) -> None:
        task = await self.get_task(task_id)
        if not task:
            return
        request = self.requests[task_id]
        await self._update(task_id, status="running", phase="matching", start_time=datetime.now(), message="开始匹配本地论文库...")
        get_background_task_service().update_task(f"theme-{task_id}", status="running", message="开始匹配本地论文库...")
        try:
            await asyncio.gather(
                *(self._process_item(task_id, item, request) for item in request.papers)
            )
            if task_id in self.cancelled:
                await self._update(task_id, status="cancelled", end_time=datetime.now(), message="任务已取消")
                get_background_task_service().update_task(f"theme-{task_id}", status="cancelled", message="任务已取消")
                return

            await self._update(task_id, phase="finalizing", message="正在保存主题信息...")
            theme_service = get_theme_service()
            if request.keywords is not None:
                theme_service.set_keywords_for_theme(task.theme, request.keywords)
            if request.analysis:
                theme_service.update_theme_analysis(task.theme, request.analysis)
            await self._update(task_id, status="completed", phase="finalizing", progress=100, end_time=datetime.now(), message="导入完成")
            get_background_task_service().complete(f"theme-{task_id}", "主题论文导入完成")
        except Exception as exc:
            logger.exception("主题导入任务失败 [%s]", task_id)
            await self._update(task_id, status="failed", end_time=datetime.now(), message=f"任务异常: {exc}")
            get_background_task_service().fail(f"theme-{task_id}", f"主题论文导入失败: {exc}")

    async def _process_item(self, task_id: str, item: IngestPaperItem, request: IngestRequest) -> None:
        """处理单篇论文；多篇可并发推进，但受全局工作池限制。"""
        async with self._item_workers:
            if task_id in self.cancelled:
                return
            task = await self.get_task(task_id)
            assert task is not None
            await self._update(task_id, phase="matching", message=f"正在匹配：{item.title}")
            try:
                paper, matched_by = await self._find_local_paper(item)
                result_stage = "matched"
                if paper is None:
                    await self._update(task_id, phase="searching", message=f"正在检索 arXiv：{item.title}")
                    paper, matched_by = await self._search_arxiv(item)
                    if paper:
                        result_stage = "fetched"
                        self._upsert_paper(paper, task.theme)
                    elif self._has_fallback_data(item):
                        await self._update(task_id, phase="inserting", message=f"正在写入原始信息：{item.title}")
                        paper = self._item_to_paper(item)
                        self._upsert_paper(paper, task.theme)
                        result_stage = "created"
                        matched_by = "agent_payload"
                    else:
                        await self._record(
                            task_id,
                            IngestPaperResult(
                                title=item.title, arxiv_id=item.arxiv_id, stage="failed",
                                error="本地和 arXiv 均未找到，且缺少可入库的原始信息",
                                error_stage="search",
                            ),
                            not_found=1, failed=1,
                        )
                        return
                else:
                    self._assign_theme(paper["id"], task.theme, request.overwrite_theme)

                summary_written, summary_error = await self._ensure_summary(
                    task_id, item, paper, request.auto_summarize
                )
                result = IngestPaperResult(
                    title=item.title,
                    arxiv_id=paper.get("id"),
                    stage=result_stage,
                    matched_by=matched_by,
                    summarized=summary_written,
                    error=summary_error,
                    error_stage="summarize" if summary_error else None,
                )
                increments: Dict[str, int] = {result_stage: 1}
                if summary_written:
                    increments["summarized"] = 1
                await self._record(task_id, result, **increments)
            except Exception as exc:
                logger.exception("导入论文失败: %s", item.title)
                await self._record(
                    task_id,
                    IngestPaperResult(
                        title=item.title, arxiv_id=item.arxiv_id, stage="failed",
                        error=str(exc), error_stage="insert",
                    ),
                    failed=1,
                )

    @staticmethod
    def _find_local_paper_sync(item: IngestPaperItem) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """同步执行本地论文匹配（在线程池中运行，避免阻塞事件循环）。

        匹配策略：arxiv_id 精确匹配 → 标题精确匹配 → 标题模糊匹配（rapidfuzz）。
        模糊匹配只加载 title 列而非全行 SELECT *，减少内存占用和传输量。
        """
        engine = db_manager.get_engine("arxiv")
        if not engine:
            raise RuntimeError("arXiv 数据库不可用")
        target = ThemeIngestService.normalize_title(item.title)
        with engine.connect() as conn:
            if item.arxiv_id:
                row = conn.execute(text("SELECT * FROM papers WHERE id = :id"), {"id": item.arxiv_id}).mappings().first()
                if row:
                    return dict(row), "id"
            rows = conn.execute(text("SELECT * FROM papers WHERE lower(title) = lower(:title)"), {"title": item.title}).mappings().all()
            if rows:
                return dict(rows[0]), "title_exact"
            # 模糊匹配：只取 id + title 列，避免加载全表所有列到内存
            title_rows = conn.execute(text("SELECT id, title FROM papers")).mappings().all()
        best_id: Optional[str] = None
        best_score = 0.0
        for row in title_rows:
            score = token_sort_ratio(target, ThemeIngestService.normalize_title(row["title"]))
            if score > best_score:
                best_id, best_score = row["id"], score
        if best_id and best_score >= 92:
            # 找到最佳匹配后再单独取整行数据
            with engine.connect() as conn:
                row = conn.execute(text("SELECT * FROM papers WHERE id = :id"), {"id": best_id}).mappings().first()
                if row:
                    return dict(row), "title_fuzzy"
        return None, None

    async def _find_local_paper(self, item: IngestPaperItem) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """在线程池中执行本地论文匹配，避免同步 DB I/O 阻塞事件循环。"""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._find_local_paper_sync, item)

    async def _search_arxiv(self, item: IngestPaperItem) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """按标题到 arXiv 检索并校验是否同一篇。

        跨任务共享查询缓存与限速队列：
        - 相同标题只发一次真实请求，后续直接复用结果。
        - 任意时刻两笔请求之间至少间隔 _arxiv_request_delay 秒。

        注意：关键词只能传 '"标题"'（半角引号包裹、不带 ti: 前缀）。
        ArxivService._parse_keywords 会自行把引号内容拼成 ti:"..." ；
        若这里再加 ti: 前缀，残留的 'ti:' 会被当作剩余关键词，
        拼出 'ti:"..." OR all:ti:' 这种畸形 query，导致 arXiv 返回 400。
        """
        title = (item.title or "").strip().replace('"', " ")
        if not title:
            return None, None

        cache_key = self.normalize_title(title)

        # ---- 命中缓存 ----
        if cache_key in self._arxiv_search_cache:
            # 检查 TTL 是否过期
            cached_time = self._arxiv_cache_timestamps.get(cache_key, 0.0)
            if time.monotonic() - cached_time < self._arxiv_cache_ttl:
                cached = self._arxiv_search_cache[cache_key]
                if cached[0] is not None:
                    # 深拷贝避免后续 mutation 污染缓存
                    return dict(cached[0]), cached[1]
                return None, None
            else:
                # 过期，清除旧缓存
                self._arxiv_search_cache.pop(cache_key, None)
                self._arxiv_cache_timestamps.pop(cache_key, None)

        # ---- 去重：相同标题正在查询，等待其 Future 完成 ----
        loop = asyncio.get_running_loop()
        if cache_key in self._arxiv_inflight:
            fut = self._arxiv_inflight[cache_key]
            try:
                result = await fut
            except Exception:
                result = (None, None)
            if result[0] is not None:
                return dict(result[0]), result[1]
            return None, None

        # ---- 首次查询：创建 Future 供后续去重等待 ----
        fut = loop.create_future()
        self._arxiv_inflight[cache_key] = fut

        try:
            await self._wait_arxiv_slot()
            try:
                papers = await ArxivService().search_papers(
                    keywords=f'"{title}"', max_results=10, sort_by="relevance"
                )
            except Exception as exc:
                logger.warning("arXiv 标题检索失败: %s | %s", title[:60], exc)
                self._arxiv_search_cache[cache_key] = (None, None)
                self._arxiv_cache_timestamps[cache_key] = time.monotonic()
                if not fut.done():
                    fut.set_result((None, None))
                return None, None

            target = self.normalize_title(title)
            match: Optional[Tuple[Optional[Dict[str, Any]], Optional[str]]] = (None, None)
            for paper in papers:
                if token_sort_ratio(target, self.normalize_title(paper.get("title", ""))) >= 92:
                    paper["conference"] = "arXiv"
                    match = (paper, "arxiv_api")
                    break
            self._arxiv_search_cache[cache_key] = match
            self._arxiv_cache_timestamps[cache_key] = time.monotonic()
            # 淘汰最旧的缓存项，避免无限制增长
            if len(self._arxiv_search_cache) > self._arxiv_cache_max_size:
                oldest_key = min(self._arxiv_cache_timestamps, key=self._arxiv_cache_timestamps.get)
                self._arxiv_search_cache.pop(oldest_key, None)
                self._arxiv_cache_timestamps.pop(oldest_key, None)
            if not fut.done():
                fut.set_result(match)
            if match[0] is not None:
                return dict(match[0]), match[1]
            return None, None
        finally:
            self._arxiv_inflight.pop(cache_key, None)

    async def _wait_arxiv_slot(self) -> None:
        """阻塞当前协程，直到距离上一次 arXiv 请求已过至少 _arxiv_request_delay 秒。

        使用线程锁保护 _arxiv_next_request_at 的读写（跨任务共享），
        计算需要等待的时间后异步 sleep，确保不阻塞事件循环。
        """
        with self._arxiv_schedule_lock:
            now = time.monotonic()
            wait = max(0.0, self._arxiv_next_request_at - now)
            self._arxiv_next_request_at = max(now, self._arxiv_next_request_at) + self._arxiv_request_delay
        if wait > 0:
            await asyncio.sleep(wait)

    @staticmethod
    def _has_fallback_data(item: IngestPaperItem) -> bool:
        return bool(item.abstract or item.pdf_url or item.authors or item.arxiv_id)

    @staticmethod
    def _item_to_paper(item: IngestPaperItem) -> Dict[str, Any]:
        paper_id = item.arxiv_id or f"agent-{uuid.uuid4().hex}"
        return {"id": paper_id, "title": item.title, "authors": item.authors or "", "abstract": item.abstract or "", "pdf_url": item.pdf_url or "", "year": item.year, "conference": item.conference or "Agent", "published_date": None}

    def _upsert_paper(self, paper: Dict[str, Any], theme: str) -> None:
        """写入/更新一篇论文。theme 字段为分隔符多值存储：若论文已存在且已归属其他主题，
        本次推送的主题会被幂等追加而非覆盖，避免"重复推送不同主题"时静默丢失旧主题标签
        （MULTI_THEME_SUPPORT_PLAN.md §4 核心改造点）。"""
        engine = db_manager.get_engine("arxiv")
        assert engine is not None
        with engine.connect() as conn:
            existing = conn.execute(
                text("SELECT theme FROM papers WHERE id = :id"), {"id": paper["id"]},
            ).first()
            merged_theme = add_theme(existing[0] if existing else "", theme)
            # 兼容 arXiv API 返回的 primary_category 字段，将其作为 keywords 写入
            keywords_value = paper.get("keywords") or paper.get("primary_category") or ""
            conn.execute(text("""INSERT INTO papers (id, title, authors, abstract, pdf_url, year, published_date, conference, theme, summary, keywords)
                VALUES (:id, :title, :authors, :abstract, :pdf_url, :year, :published_date, :conference, :theme, '', :keywords)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title, authors=excluded.authors, abstract=excluded.abstract,
                pdf_url=excluded.pdf_url, year=excluded.year, conference=excluded.conference, theme=excluded.theme,
                keywords=CASE WHEN excluded.keywords != '' THEN excluded.keywords ELSE papers.keywords END"""), {**paper, "theme": merged_theme, "keywords": keywords_value})
            conn.commit()
        get_vector_search_service().queue_embedding_for_paper("arxiv", paper["id"])

    def _assign_theme(self, paper_id: str, theme: str, overwrite: bool) -> None:
        """为已存在的本地论文打上主题标签。默认幂等追加（保留论文原有的其他主题），
        `overwrite=True` 时语义为"替换全部主题"（该论文只保留本次推送的这一个主题），
        而不是像旧版那样"只要 current 非空就跳过写入"。"""
        engine = db_manager.get_engine("arxiv")
        assert engine is not None
        with engine.connect() as conn:
            row = conn.execute(text("SELECT theme FROM papers WHERE id = :id"), {"id": paper_id}).first()
            current = row[0] if row else ""
            new_theme_value = theme if overwrite else add_theme(current, theme)
            if new_theme_value != current:
                conn.execute(text("UPDATE papers SET theme = :theme WHERE id = :id"), {"theme": new_theme_value, "id": paper_id})
                conn.commit()

    async def _ensure_summary(
        self, task_id: str, item: IngestPaperItem, paper: Dict[str, Any], auto_summarize: bool,
    ) -> Tuple[bool, Optional[str]]:
        """为论文补充总结；LLM 调用受全局信号量约束，避免冲破 RPM 限制。

        Returns:
            (summary_written, error_message)  — 成功写入返回 (True, None)，
            无需总结返回 (False, None)，LLM 失败返回 (False, "原因")。
        """
        engine = db_manager.get_engine("arxiv")
        assert engine is not None
        with engine.connect() as conn:
            row = conn.execute(text("SELECT summary FROM papers WHERE id = :id"), {"id": paper["id"]}).first()
        if row and row[0]:
            return False, None
        if item.agent_summary:
            self._write_summary(paper["id"], item.agent_summary)
            return True, None
        if not auto_summarize:
            return False, None
        await self._update(task_id, phase="summarizing", message=f"正在生成总结：{item.title}")
        async with self._summary_workers:
            try:
                response = await quick_summarize(paper["title"], paper.get("abstract") or "")
            except Exception as exc:  # LLM 侧异常不应中断整批
                response = {"success": False, "message": str(exc)}
        if response.get("success"):
            self._write_summary(paper["id"], response["data"]["summary"])
            return True, None
        reason = (
            response.get("message")
            or response.get("error")
            or "LLM 总结失败（未返回具体原因）"
        )
        error_msg = str(reason)[:300]
        async with self._lock:
            task = self.tasks.get(task_id)
            if task is not None:
                task.summarize_failed += 1
                self._persist(task)
        return False, error_msg

    def _write_summary(self, paper_id: str, summary: str) -> None:
        engine = db_manager.get_engine("arxiv")
        assert engine is not None
        with engine.connect() as conn:
            conn.execute(text("UPDATE papers SET summary = :summary WHERE id = :id"), {"summary": summary, "id": paper_id})
            conn.commit()

    async def _record(self, task_id: str, result: IngestPaperResult, **increments: int) -> None:
        """记录单篇论文处理结果，更新任务计数器并持久化。

        整个读取-修改-持久化操作在锁内完成，避免并发处理多篇论文时
        竞态条件导致计数器丢失或持久化旧状态。
        """
        async with self._lock:
            task = self.tasks.get(task_id)
            if task is None:
                return
            task.details.append(result)
            task.processed += 1
            for key, value in increments.items():
                setattr(task, key, getattr(task, key) + value)
            task.progress = int(task.processed * 100 / task.total) if task.total else 100
            task.message = f"已处理 {task.processed}/{task.total} 篇"
            self._persist(task)
            # 在锁内拷贝需要传递给 background_task_service 的值，避免锁外读取被并发修改
            processed = task.processed
            succeeded = task.matched + task.fetched + task.created
            failed = task.failed
            message = task.message
        get_background_task_service().update_task(
            f"theme-{task_id}", processed=processed,
            succeeded=succeeded,
            failed=failed, message=message, current_item=result.title,
        )
        if result.error:
            get_background_task_service().log(f"theme-{task_id}", "ERROR", f"{result.title}: {result.error}")
        else:
            get_background_task_service().log(f"theme-{task_id}", "INFO", f"{result.title}: {result.stage}")


_ingest_service: Optional[ThemeIngestService] = None


def get_theme_ingest_service() -> ThemeIngestService:
    global _ingest_service
    if _ingest_service is None:
        _ingest_service = ThemeIngestService()
    return _ingest_service
