"""论文引用次数获取服务（Semantic Scholar 三级降级 + 指数退避重试）。

方案依据：ZIAN_SYSTEM_MASTER_PLAN.md 第 D 部分「论文引用次数获取」，
第零节已实测验证：429 是可恢复的瞬时限流，指数退避重试即可稳定拿到数据，
小批量场景无需申请 API Key；arXiv 论文优先按 arXiv ID 查询，不要走 OpenAlex
（实测 `doi:10.48550/arXiv...` 404，标题过滤召回也差）。

查询优先级（按 §5.2）：
    1. 有 DOI      → GET /paper/DOI:{doi}
    2. 有 arXiv ID → GET /paper/arXiv:{id}（本项目 papers.id 本身就是 arXiv ID）
    3. 仅有标题    → GET /paper/search/match?query={title}，检查 matchScore
    4. 均失败      → 不写入脏数据，仅记录失败

安全边界：
    - 单篇失败不中断整批任务（参考 theme_ingest_service 的容错模式）；
    - matchScore 过低（<80，经验阈值）的标题匹配结果视为误匹配，不采纳；
    - 每次成功查询之间做主动限速，进一步降低触发 429 的概率；
    - 默认只处理"主题库中的论文"或"调用方显式指定"的论文，不做静默全量刷库。
"""
from __future__ import annotations

import re
import threading
import time
import urllib.parse
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.database import db_manager
from app.core.rate_limiter import get_rate_limiter
from app.logging_config import get_logger
from app.services.background_task_service import get_background_task_service

logger = get_logger(__name__)

_S2_BASE = "https://api.semanticscholar.org/graph/v1"
_S2_FIELDS = "title,year,venue,citationCount,influentialCitationCount,externalIds"
# 无 API Key 时 S2 限流很紧（实测约几秒 1 次），保守设置默认 RPM；
# 若后续申请了官方 API Key，可在 httpx 请求头加 x-api-key 并适当调高此值。
_DEFAULT_RPM_LIMIT = 15
_DEFAULT_MAX_RETRIES = 4
_RETRY_BACKOFF_BASE = 2.0  # 2, 4, 8, 16 秒
_RETRY_BACKOFF_MAX = 30.0
_MATCH_SCORE_THRESHOLD = 80.0
# 单批查询之间的请求间隔（秒），叠加限流器一起降低 429 概率。
_REQUEST_INTERVAL = 0.5


def _strip_arxiv_version(arxiv_id: str) -> str:
    """剥离 arXiv ID 的版本号后缀，如 '2303.11366v4' -> '2303.11366'。"""
    return re.split(r"v\d+$", arxiv_id.strip())[0]


def _looks_like_arxiv_id(paper_id: str) -> bool:
    """粗略判断 papers.id 是否形如 arXiv ID（本项目论文均来自 arXiv 抓取）。"""
    return bool(re.match(r"^\d{4}\.\d{4,5}(v\d+)?$", paper_id.strip()))


class CitationService:
    """管理论文引用次数的查询、写入与后台批量刷新任务。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # 同一时间只允许一个批量刷新任务运行，避免重复点击创建任务（与向量检索回填一致的设计）。
        self._running_task_id: Optional[str] = None
        self._reap_orphan_tasks()

    def _reap_orphan_tasks(self) -> None:
        """服务实例化（含 uvicorn --reload 进程重启）时清理遗留的孤儿后台任务，
        避免磁盘上的 pending/running 状态因进程重启而无法再被真正的线程推进，永久卡死。"""
        try:
            tracker = get_background_task_service()
            for task in tracker.list_tasks(limit=200):
                if task.get("type") != "citation_refresh":
                    continue
                if task.get("status") in ("pending", "running"):
                    tracker.update_task(
                        task["id"], status="failed",
                        message="进程重启导致任务中断，请重新发起", error="orphaned_on_restart",
                    )
                    tracker.log(task["id"], "WARNING", "检测到进程重启，任务已标记为失败，请重新发起")
        except Exception as exc:
            logger.warning(f"清理孤儿引用次数任务失败: {exc}")

    # ------------------------------------------------------------------
    # 底层 HTTP：指数退避重试
    # ------------------------------------------------------------------
    def _s2_get(self, path: str, max_retries: int = _DEFAULT_MAX_RETRIES,
                rpm_limit: int = _DEFAULT_RPM_LIMIT) -> Optional[Dict[str, Any]]:
        """请求 Semantic Scholar，429/5xx 时指数退避重试；仍失败返回 None（不抛异常中断批量任务）。"""
        last_exc: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            if not get_rate_limiter().acquire(f"s2:{path.split('?')[0]}", rpm_limit, timeout=60.0):
                logger.warning(f"S2 限流等待超时（{path}），仍尝试发起请求")
            try:
                response = httpx.get(f"{_S2_BASE}/{path}", headers={"User-Agent": "ZIAN-Papers/1.0"}, timeout=25.0)
                if response.status_code == 404:
                    return None  # 明确未找到，不算错误，不重试
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                status = exc.response.status_code
                if status == 429 or 500 <= status < 600:
                    if attempt < max_retries:
                        delay = min(_RETRY_BACKOFF_BASE * (2 ** attempt), _RETRY_BACKOFF_MAX)
                        logger.warning(f"S2 请求限流/错误（第 {attempt + 1}/{max_retries} 次重试前等待 {delay:.1f}s）: {exc}")
                        time.sleep(delay)
                        continue
                else:
                    logger.warning(f"S2 请求失败（不可重试）: {exc}")
                    return None
            except Exception as exc:  # 网络超时等
                last_exc = exc
                if attempt < max_retries:
                    delay = min(_RETRY_BACKOFF_BASE * (2 ** attempt), _RETRY_BACKOFF_MAX)
                    logger.warning(f"S2 请求异常（第 {attempt + 1}/{max_retries} 次重试前等待 {delay:.1f}s）: {exc}")
                    time.sleep(delay)
                    continue
        logger.warning(f"S2 请求重试耗尽（{path}）: {last_exc}")
        return None

    # ------------------------------------------------------------------
    # 三级降级查询
    # ------------------------------------------------------------------
    def fetch_citation(self, paper: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """按 DOI → arXiv ID → 标题 的优先级降级查询；全部失败返回 None，不写脏数据。"""
        doi = (paper.get("doi") or "").strip()
        if doi:
            result = self._s2_get(f"paper/DOI:{urllib.parse.quote(doi)}?fields={_S2_FIELDS}")
            if result:
                result["_matched_by"] = "doi"
                return result

        paper_id = str(paper.get("id") or "").strip()
        if paper_id and _looks_like_arxiv_id(paper_id):
            arxiv_id = _strip_arxiv_version(paper_id)
            result = self._s2_get(f"paper/arXiv:{arxiv_id}?fields={_S2_FIELDS}")
            if result:
                result["_matched_by"] = "arxiv_id"
                return result

        title = (paper.get("title") or "").strip()
        if title:
            query = urllib.parse.quote(title)
            result = self._s2_get(f"paper/search/match?query={query}&fields={_S2_FIELDS}")
            if result:
                candidates = result.get("data") or []
                hit = candidates[0] if candidates else None
                if hit and hit.get("matchScore", 0) >= _MATCH_SCORE_THRESHOLD:
                    hit["_matched_by"] = "title_match"
                    return hit
                if hit:
                    logger.info(f"标题匹配得分过低（{hit.get('matchScore')}），拒绝采纳: {title[:60]}")
        return None

    # ------------------------------------------------------------------
    # 数据库读写
    # ------------------------------------------------------------------
    def _write_citation(self, engine: Engine, paper_id: str, data: Dict[str, Any]) -> None:
        external_ids = data.get("externalIds") or {}
        doi = external_ids.get("DOI")
        now = datetime.now().isoformat()
        with engine.connect() as conn:
            conn.execute(text("""
                UPDATE papers SET
                    citation_count = :citation_count,
                    influential_citation_count = :influential_citation_count,
                    doi = COALESCE(:doi, doi),
                    venue = :venue,
                    citation_source = :source,
                    citation_updated_at = :now
                WHERE id = :id
            """), {
                "citation_count": data.get("citationCount"),
                "influential_citation_count": data.get("influentialCitationCount"),
                "doi": doi,
                "venue": data.get("venue"),
                "source": f"s2:{data.get('_matched_by', 'unknown')}",
                "now": now,
                "id": paper_id,
            })
            conn.commit()

    def _iter_target_papers(self, engine: Engine, only_theme: bool, paper_ids: Optional[List[str]],
                             refresh_stale_days: Optional[int]) -> Iterable[Dict[str, Any]]:
        """按条件枚举待查询论文：显式 ID 列表 > 仅主题库论文 > 全库（默认仅主题库，避免误刷全量）。"""
        with engine.connect() as conn:
            columns = {row[1] for row in conn.execute(text("PRAGMA table_info(papers)"))}
            if "citation_count" not in columns:
                return []
            if paper_ids:
                placeholders = ", ".join(f":id{i}" for i in range(len(paper_ids)))
                params = {f"id{i}": pid for i, pid in enumerate(paper_ids)}
                rows = conn.execute(
                    text(f"SELECT id, title, doi FROM papers WHERE id IN ({placeholders})"), params,
                ).mappings().all()
                return [dict(row) for row in rows]

            conditions = []
            if only_theme:
                conditions.append("COALESCE(theme, '') != ''")
            if refresh_stale_days is not None:
                conditions.append(
                    f"(citation_updated_at IS NULL OR "
                    f"julianday('now') - julianday(citation_updated_at) >= {int(refresh_stale_days)})"
                )
            else:
                conditions.append("citation_updated_at IS NULL")
            where_clause = " AND ".join(conditions) if conditions else "1=1"
            rows = conn.execute(text(f"SELECT id, title, doi FROM papers WHERE {where_clause}")).mappings().all()
            return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # 单篇同步查询（供 API 直接调用，如论文详情页“获取引用数”按钮）
    # ------------------------------------------------------------------
    def fetch_and_save_one(self, library_id: str, paper_id: str) -> Dict[str, Any]:
        engine = db_manager.get_engine(library_id)
        if engine is None:
            raise ValueError(f"论文库不存在: {library_id}")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT id, title, doi FROM papers WHERE id = :id"), {"id": paper_id},
            ).mappings().first()
        if not row:
            raise ValueError("论文不存在")
        data = self.fetch_citation(dict(row))
        if not data:
            return {
                "found": False,
                "message": "未能匹配到引用数据（已尝试 DOI/arXiv ID/标题三种方式）",
            }
        self._write_citation(engine, paper_id, data)
        return {
            "found": True,
            "citation_count": data.get("citationCount"),
            "influential_citation_count": data.get("influentialCitationCount"),
            "venue": data.get("venue"),
            "matched_by": data.get("_matched_by"),
        }

    # ------------------------------------------------------------------
    # 批量后台任务：同一时间只允许一个运行，支持暂停（取消）
    # ------------------------------------------------------------------
    def start_batch_refresh(self, library_id: str, only_theme: bool = True,
                             paper_ids: Optional[List[str]] = None,
                             refresh_stale_days: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            if self._running_task_id:
                existing = get_background_task_service().get_task(self._running_task_id)
                if existing and existing.get("status") in ("pending", "running"):
                    return existing
                self._running_task_id = None

            engine = db_manager.get_engine(library_id)
            if engine is None:
                raise ValueError(f"论文库不存在: {library_id}")
            candidates = list(self._iter_target_papers(engine, only_theme, paper_ids, refresh_stale_days))
            task_id = get_background_task_service().create_task(
                "citation_refresh", "论文引用次数批量获取", total=len(candidates),
                metadata={"library_id": library_id, "only_theme": only_theme},
            )
            self._running_task_id = task_id
        thread = threading.Thread(
            target=self._batch_task, args=(task_id, library_id, candidates), daemon=True,
        )
        thread.start()
        return get_background_task_service().get_task(task_id) or {"id": task_id}

    def pause_batch_refresh(self) -> Dict[str, Any]:
        if not self._running_task_id:
            raise ValueError("当前没有正在运行的引用数批量获取任务")
        task = get_background_task_service().cancel(self._running_task_id)
        if not task:
            raise ValueError("任务不存在")
        return task

    def get_running_task(self) -> Optional[Dict[str, Any]]:
        if not self._running_task_id:
            return None
        task = get_background_task_service().get_task(self._running_task_id)
        if task and task.get("status") in ("pending", "running"):
            return task
        self._running_task_id = None
        return None

    def _batch_task(self, task_id: str, library_id: str, candidates: List[Dict[str, Any]]) -> None:
        tracker = get_background_task_service()
        tracker.update_task(task_id, status="running", message="开始获取论文引用次数")
        engine = db_manager.get_engine(library_id)
        succeeded = failed = skipped = 0
        total = len(candidates)
        try:
            for index, paper in enumerate(candidates, start=1):
                if tracker.is_cancel_requested(task_id):
                    tracker.cancelled(task_id, f"已暂停：完成 {index - 1}/{total}（成功 {succeeded}，失败 {failed}，跳过 {skipped}）")
                    return
                title = paper.get("title", "")
                tracker.update_task(task_id, processed=index - 1, current_item=title, message=f"正在查询：{title[:60]}")
                try:
                    data = self.fetch_citation(paper)
                    if data:
                        self._write_citation(engine, paper["id"], data)
                        succeeded += 1
                        tracker.log(task_id, "INFO", f"已获取 {index}/{total}：{title[:60]} → 引用 {data.get('citationCount')}")
                    else:
                        skipped += 1
                        tracker.log(task_id, "WARNING", f"未匹配到引用数据 {index}/{total}：{title[:60]}")
                except Exception as exc:
                    failed += 1
                    tracker.log(task_id, "ERROR", f"处理失败 {title[:60]}: {exc}")
                tracker.update_task(task_id, processed=index, succeeded=succeeded, failed=failed, skipped=skipped)
                if tracker.is_cancel_requested(task_id):
                    tracker.cancelled(task_id, f"已暂停：完成 {index}/{total}（成功 {succeeded}，失败 {failed}，跳过 {skipped}）")
                    return
                time.sleep(_REQUEST_INTERVAL)
            tracker.complete(task_id, f"引用次数获取完成：成功 {succeeded}，未匹配 {skipped}，失败 {failed}")
        finally:
            with self._lock:
                if self._running_task_id == task_id:
                    self._running_task_id = None


_citation_service: Optional[CitationService] = None
_service_lock = threading.Lock()


def get_citation_service() -> CitationService:
    """获取全局共享的引用次数服务单例。"""
    global _citation_service
    if _citation_service is None:
        with _service_lock:
            if _citation_service is None:
                _citation_service = CitationService()
    return _citation_service
