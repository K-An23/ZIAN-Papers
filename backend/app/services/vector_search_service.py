"""可选向量生成、混合检索与后台回填服务。

支持维护多份相互独立的“向量检索配置档案”（VectorSearchProfile）：
- 每份配置拥有独立的 Embedding 模型/密钥/限流参数；
- 每份配置生成的向量在存储层通过 `profile_id` 隔离，互不覆盖、互不影响；
- 其中最多一份配置可被标记为“当前启用”，用于新论文自动补向量与检索融合；
- 每份配置的全量回填任务同一时间只能有一个在运行，避免重复点击创建任务；
- 回填任务支持“暂停”（取消）：调用方请求取消后，任务会在处理完当前项后安全停止。
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.config import update_runtime_settings
from app.core.database import db_manager
from app.core.rate_limiter import get_rate_limiter
from app.logging_config import get_logger
from app.services.background_task_service import get_background_task_service

logger = get_logger(__name__)
_DEFAULT_ENDPOINT = "https://aigc.sankuai.com/v1/openai/native/embeddings"
_DEFAULT_PROFILE_ID = "default"
# 429/5xx 重试策略：默认最大重试次数（可被用户配置覆盖）与指数退避基数（秒）。
_DEFAULT_MAX_RETRIES = 5
_MAX_RETRIES_CAP = 10
_RETRY_BACKOFF_BASE = 2.0
_RETRY_BACKOFF_MAX = 30.0
# 回填任务中每次成功请求后的最小间隔，用于主动避让限流（秒）。
_BACKFILL_REQUEST_INTERVAL = 0.3
# 默认 RPM 上限（每分钟请求数），可在配置页调整。
_DEFAULT_RPM_LIMIT = 60
_RPM_LIMIT_CAP = 600
# 轮询间隔：回填循环每处理一项都会检查一次取消标志，此外还按此间隔主动检查，避免长任务卡死无法响应暂停。
_CANCEL_CHECK_INTERVAL = 5


class VectorSearchService:
    """管理多份向量检索配置档案，保持功能默认关闭并在异常时安全降级。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # profile_id -> task_id，用于防止同一配置重复创建回填任务（进程内互斥）。
        # 注意：这是进程内内存态，进程重启（如 uvicorn --reload）后会清空；
        # 因此启动时需要把磁盘上遗留的“孤儿任务”（状态仍是 pending/running，但线程已不存在）标记为失败，
        # 避免它们永久卡在 running、误导前端展示，也避免真正回填时又跑出一个自愈死循环。
        self._running_backfills: Dict[str, str] = {}
        self._reap_orphan_tasks()

    def _reap_orphan_tasks(self) -> None:
        """服务实例化（含进程重启）时清理遗留的孤儿后台任务。"""
        try:
            tracker = get_background_task_service()
            for task in tracker.list_tasks(limit=200):
                if task.get("type") not in ("vector_backfill", "paper_embedding"):
                    continue
                if task.get("status") in ("pending", "running"):
                    tracker.update_task(
                        task["id"], status="failed",
                        message="进程重启导致任务中断，请重新发起全量应用",
                        error="orphaned_on_restart",
                    )
                    tracker.log(task["id"], "WARNING", "检测到进程重启，任务已标记为失败，请重新发起")
        except Exception as exc:
            logger.warning(f"清理孤儿后台任务失败: {exc}")

    # ------------------------------------------------------------------
    # 配置档案存取（多份配置）
    # ------------------------------------------------------------------
    def _profile_store(self) -> List[Dict[str, Any]]:
        """取得运行时配置档案列表；旧的单例 `vector_search` 配置会被迁移为默认档案。"""
        from app import config

        with config._RUNTIME_SETTINGS_LOCK:
            profiles = config._runtime_settings.get("vector_search_profiles")
            if isinstance(profiles, list):
                return [item.copy() for item in profiles if isinstance(item, dict)]
            legacy = config._runtime_settings.get("vector_search")

        if isinstance(legacy, dict) and legacy:
            now = datetime.now().isoformat()
            migrated = {
                "id": _DEFAULT_PROFILE_ID,
                "name": "默认向量检索配置",
                "api_profile_id": legacy.get("api_profile_id"),
                "api_key": legacy.get("api_key"),
                "endpoint": legacy.get("endpoint") or _DEFAULT_ENDPOINT,
                "model_name": legacy.get("model_name") or "text-embedding-v4",
                "rpm_limit": int(legacy.get("rpm_limit") or _DEFAULT_RPM_LIMIT),
                "max_retries": int(legacy.get("max_retries") if legacy.get("max_retries") is not None else _DEFAULT_MAX_RETRIES),
                "is_active": bool(legacy.get("enabled", False)),
                "created_at": now,
                "updated_at": now,
            }
            update_runtime_settings({"vector_search_profiles": [migrated]})
            return [migrated]
        return []

    def _save_profiles(self, profiles: List[Dict[str, Any]]) -> None:
        update_runtime_settings({"vector_search_profiles": profiles})

    def _find_profile(self, profiles: List[Dict[str, Any]], profile_id: str) -> Optional[Dict[str, Any]]:
        for profile in profiles:
            if profile.get("id") == profile_id:
                return profile
        return None

    def _active_profile_raw(self) -> Optional[Dict[str, Any]]:
        for profile in self._profile_store():
            if profile.get("is_active"):
                return profile
        return None

    def list_profiles(self) -> List[Dict[str, Any]]:
        """列出全部配置档案（含统计信息与掩码密钥），供前端渲染。"""
        profiles = self._profile_store()
        result = []
        for profile in profiles:
            preview = self._safe_preview(profile)
            result.append(self._serialize_profile(profile, preview))
        return result

    def get_profile(self, profile_id: str) -> Dict[str, Any]:
        profile = self._find_profile(self._profile_store(), profile_id)
        if not profile:
            raise ValueError("向量检索配置不存在")
        return profile

    def create_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        profiles = self._profile_store()
        now = datetime.now().isoformat()
        profile_id = uuid.uuid4().hex[:16]
        values = self._normalize_payload(payload)
        if not values.get("api_key") and not values.get("api_profile_id"):
            raise ValueError("请填写 API Key，或选择一个已保存密钥的 API 配置档案")
        profile = {"id": profile_id, "is_active": False, "created_at": now, "updated_at": now, **values}
        profiles.append(profile)
        # 首份配置默认设为启用，避免用户新建后忘记启用导致检索融合始终不生效。
        if len(profiles) == 1:
            profile["is_active"] = True
        self._save_profiles(profiles)
        self.ensure_schema_everywhere()
        return self._serialize_profile(profile, self._safe_preview(profile))

    def update_profile(self, profile_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        profiles = self._profile_store()
        for index, profile in enumerate(profiles):
            if profile.get("id") != profile_id:
                continue
            values = self._normalize_payload(payload)
            if not values.get("api_key"):
                values["api_key"] = profile.get("api_key")
            updated = {**profile, **values, "id": profile_id, "updated_at": datetime.now().isoformat()}
            profiles[index] = updated
            self._save_profiles(profiles)
            return self._serialize_profile(updated, self._safe_preview(updated))
        raise ValueError("向量检索配置不存在")

    def delete_profile(self, profile_id: str) -> None:
        if profile_id in self._running_backfills:
            raise ValueError("该配置正在执行全量回填，请先暂停任务后再删除")
        profiles = self._profile_store()
        filtered = [item for item in profiles if item.get("id") != profile_id]
        if len(filtered) == len(profiles):
            raise ValueError("向量检索配置不存在")
        # 若删除的是当前启用配置，且仍有剩余配置，自动启用第一个，避免检索融合悄然失效。
        if filtered and not any(item.get("is_active") for item in filtered):
            filtered[0]["is_active"] = True
            filtered[0]["updated_at"] = datetime.now().isoformat()
        self._save_profiles(filtered)
        self._drop_embeddings_for_profile(profile_id)

    def set_active_profile(self, profile_id: str) -> Dict[str, Any]:
        """将指定配置设为“当前启用”，用于新论文自动补向量与检索融合；同一时间只允许一份配置启用。"""
        profiles = self._profile_store()
        target = self._find_profile(profiles, profile_id)
        if not target:
            raise ValueError("向量检索配置不存在")
        now = datetime.now().isoformat()
        for profile in profiles:
            profile["is_active"] = profile.get("id") == profile_id
            if profile.get("id") == profile_id:
                profile["updated_at"] = now
        self._save_profiles(profiles)
        return self._serialize_profile(target, self._safe_preview(target))

    # ------------------------------------------------------------------
    # 兼容旧版单例配置读取接口（启用中的配置），供检索融合与自动补向量调用
    # ------------------------------------------------------------------
    def get_settings(self) -> Dict[str, Any]:
        """返回“当前启用”配置的运行时视图；若没有任何启用配置则视为关闭。"""
        active = self._active_profile_raw()
        if not active:
            return {
                "enabled": False, "api_profile_id": None, "endpoint": _DEFAULT_ENDPOINT,
                "model_name": "text-embedding-v4", "batch_size": 1, "rpm_limit": _DEFAULT_RPM_LIMIT,
                "max_retries": _DEFAULT_MAX_RETRIES, "has_api_key": False, "profile_id": None,
            }
        return {
            "enabled": True,
            "profile_id": active["id"],
            "api_profile_id": active.get("api_profile_id"),
            "endpoint": active.get("endpoint") or _DEFAULT_ENDPOINT,
            "model_name": active.get("model_name") or "text-embedding-v4",
            "batch_size": 1,
            "rpm_limit": int(active.get("rpm_limit") or _DEFAULT_RPM_LIMIT),
            "max_retries": int(active.get("max_retries") if active.get("max_retries") is not None else _DEFAULT_MAX_RETRIES),
            "has_api_key": bool(self._resolve_api_key(active)),
        }

    def preview_model_switch(self, profile_id: str) -> Dict[str, Any]:
        profile = self.get_profile(profile_id)
        return self._safe_preview(profile)

    def _safe_preview(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return self._compute_preview(profile["id"])
        except Exception as exc:  # 数据库异常不应影响配置列表展示
            logger.warning(f"统计向量覆盖情况失败 [{profile.get('id')}]: {exc}")
            return {"total_papers": 0, "covered_papers": 0, "pending_papers": 0}

    def _compute_preview(self, profile_id: str) -> Dict[str, Any]:
        total = covered = 0
        for engine in db_manager.engines.values():
            self.ensure_schema(engine)
            with engine.connect() as conn:
                total += conn.execute(text("SELECT COUNT(*) FROM papers")).scalar() or 0
                covered += conn.execute(text("""
                    SELECT COUNT(DISTINCT paper_id) FROM paper_embeddings
                    WHERE profile_id = :profile_id AND status = 'completed'
                """), {"profile_id": profile_id}).scalar() or 0
        return {
            "total_papers": total,
            "covered_papers": covered,
            "pending_papers": max(total - covered, 0),
        }

    def test_embedding(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        config = self._merged_config_from_payload(payload)
        vector = self._embed_text("测试", config)
        return {"model_name": config["model_name"], "dimensions": len(vector), "sample": vector[:5]}

    # ------------------------------------------------------------------
    # 存储结构：按 profile_id 隔离的 embedding 表
    # ------------------------------------------------------------------
    def ensure_schema(self, engine: Engine) -> None:
        with engine.connect() as conn:
            exists = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='paper_embeddings'"
            )).first()
            if exists:
                # 主键必须是 (paper_id, profile_id) 才能支持按配置隔离存储；
                # 旧版本主键是 (paper_id, model_name)，且 SQLite 的 ALTER TABLE 无法直接修改主键，
                # 因此需要整表重建迁移，而不是简单加列。
                pk_columns = [
                    row[1] for row in conn.execute(text("PRAGMA table_info(paper_embeddings)")) if row[5]
                ]
                if pk_columns != ["paper_id", "profile_id"]:
                    self._migrate_embeddings_table(conn)
            else:
                conn.execute(text("""
                    CREATE TABLE paper_embeddings (
                        paper_id TEXT NOT NULL,
                        profile_id TEXT NOT NULL,
                        model_name TEXT NOT NULL,
                        content_hash TEXT NOT NULL,
                        dimensions INTEGER,
                        embedding_json TEXT,
                        status TEXT NOT NULL DEFAULT 'pending',
                        error TEXT DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (paper_id, profile_id)
                    )
                """))
            conn.execute(text("""
                CREATE INDEX IF NOT EXISTS idx_paper_embeddings_profile_status
                ON paper_embeddings(profile_id, status)
            """))
            conn.commit()

    @staticmethod
    def _migrate_embeddings_table(conn: Any) -> None:
        """将旧结构（主键含 model_name，或缺少 profile_id 列）的 embedding 表整体迁移为按 profile_id 隔离的新结构。"""
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(paper_embeddings)"))}
        profile_id_expr = "profile_id" if "profile_id" in columns else "'default'"
        conn.execute(text("ALTER TABLE paper_embeddings RENAME TO paper_embeddings_legacy"))
        conn.execute(text("""
            CREATE TABLE paper_embeddings (
                paper_id TEXT NOT NULL,
                profile_id TEXT NOT NULL,
                model_name TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                dimensions INTEGER,
                embedding_json TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (paper_id, profile_id)
            )
        """))
        conn.execute(text(f"""
            INSERT OR REPLACE INTO paper_embeddings
                (paper_id, profile_id, model_name, content_hash, dimensions, embedding_json, status, error, created_at, updated_at)
            SELECT paper_id, {profile_id_expr}, model_name, content_hash, dimensions, embedding_json, status, error, created_at, updated_at
            FROM paper_embeddings_legacy
        """))
        conn.execute(text("DROP TABLE paper_embeddings_legacy"))
        logger.info("已将 paper_embeddings 表迁移为按 profile_id 隔离的新结构")

    def ensure_schema_everywhere(self) -> None:
        for engine in db_manager.engines.values():
            self.ensure_schema(engine)

    def _drop_embeddings_for_profile(self, profile_id: str) -> None:
        """删除配置档案时一并清理其独立存储的向量数据，做到彻底隔离与清理。"""
        for engine in db_manager.engines.values():
            try:
                self.ensure_schema(engine)
                with engine.connect() as conn:
                    conn.execute(text("DELETE FROM paper_embeddings WHERE profile_id = :profile_id"), {"profile_id": profile_id})
                    conn.commit()
            except Exception as exc:
                logger.warning(f"清理配置 [{profile_id}] 的向量数据失败: {exc}")

    # ------------------------------------------------------------------
    # 自动补向量（新论文入库）与检索融合：始终使用“当前启用”配置
    # ------------------------------------------------------------------
    def queue_embedding_for_paper(self, library_id: str, paper_id: str) -> None:
        """新论文写入后异步补向量；没有启用中的配置时不产生任何模型调用。"""
        active = self._active_profile_raw()
        if not active or not self._resolve_api_key(active):
            return
        config = self._merged_config(active)
        task_id = get_background_task_service().create_task(
            "paper_embedding", "新增论文向量生成", total=1,
            metadata={"library_id": library_id, "profile_id": active["id"], "model_name": config["model_name"]},
        )
        thread = threading.Thread(
            target=self._embed_one_task, args=(task_id, library_id, paper_id, config), daemon=True,
        )
        thread.start()

    def search_similar(self, query: str, model_name: Optional[str], limit: int = 100) -> Dict[Tuple[str, str], float]:
        active = self._active_profile_raw()
        if not active or not self._resolve_api_key(active):
            return {}
        config = self._merged_config(active)
        if model_name:
            config["model_name"] = model_name
        try:
            query_vector = self._embed_text(query, config)
        except Exception as exc:
            logger.warning(f"向量检索查询 embedding 失败，已退回 FTS: {exc}")
            return {}
        scores: Dict[Tuple[str, str], float] = {}
        for library_id, engine in db_manager.engines.items():
            self.ensure_schema(engine)
            with engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT paper_id, embedding_json FROM paper_embeddings
                    WHERE profile_id = :profile_id AND status = 'completed'
                    LIMIT :limit
                """), {"profile_id": active["id"], "limit": limit * 20}).mappings().all()
            for row in rows:
                try:
                    score = self._cosine(query_vector, json.loads(row["embedding_json"]))
                    scores[(library_id, row["paper_id"])] = score
                except (TypeError, ValueError, json.JSONDecodeError):
                    continue
        return dict(sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit])

    # ------------------------------------------------------------------
    # 全量回填：按配置档案隔离、互斥、可暂停（取消）
    # ------------------------------------------------------------------
    def start_backfill(self, profile_id: str) -> Dict[str, Any]:
        with self._lock:
            existing_task_id = self._running_backfills.get(profile_id)
            if existing_task_id:
                existing_task = get_background_task_service().get_task(existing_task_id)
                if existing_task and existing_task.get("status") in ("pending", "running"):
                    # 已有任务在跑，直接返回该任务，不重复创建，从根源避免无限点击刷任务。
                    return existing_task
                self._running_backfills.pop(profile_id, None)

            profile = self.get_profile(profile_id)
            if not self._resolve_api_key(profile):
                raise ValueError("请先配置向量模型 API Key 或选择含密钥的 API 配置档案")
            config = self._merged_config(profile)
            candidates = list(self._iter_pending(config))
            task_id = get_background_task_service().create_task(
                "vector_backfill", f"向量增量回填（补齐待处理） · {profile.get('name', profile_id)}", total=len(candidates),
                metadata={
                    "profile_id": profile_id,
                    "profile_name": profile.get("name"),
                    "model_name": config["model_name"],
                    "libraries": sorted({item[0] for item in candidates}),
                    "rpm_limit": config.get("rpm_limit"),
                    "max_retries": config.get("max_retries"),
                },
            )
            self._running_backfills[profile_id] = task_id
        thread = threading.Thread(
            target=self._backfill_task, args=(task_id, profile_id, candidates, config), daemon=True,
        )
        thread.start()
        return get_background_task_service().get_task(task_id) or {"id": task_id}

    def pause_backfill(self, profile_id: str) -> Dict[str, Any]:
        """暂停（取消）指定配置正在运行的回填任务。"""
        task_id = self._running_backfills.get(profile_id)
        if not task_id:
            raise ValueError("该配置当前没有正在运行的回填任务")
        task = get_background_task_service().cancel(task_id)
        if not task:
            raise ValueError("回填任务不存在")
        return task

    def get_running_backfill(self, profile_id: str) -> Optional[Dict[str, Any]]:
        task_id = self._running_backfills.get(profile_id)
        if not task_id:
            return None
        task = get_background_task_service().get_task(task_id)
        if task and task.get("status") in ("pending", "running"):
            return task
        self._running_backfills.pop(profile_id, None)
        return None

    def _embed_one_task(self, task_id: str, library_id: str, paper_id: str, config: Dict[str, Any]) -> None:
        tracker = get_background_task_service()
        tracker.update_task(task_id, status="running", message="正在生成论文向量", current_item=paper_id)
        try:
            engine = db_manager.get_engine(library_id)
            if not engine:
                raise ValueError(f"论文库不存在: {library_id}")
            paper = self._get_paper(engine, paper_id)
            if not paper:
                tracker.complete(task_id, "论文已删除，跳过向量生成")
                return
            generated = self._embed_paper(engine, paper, config)
            tracker.update_task(task_id, processed=1, succeeded=1 if generated else 0, skipped=0 if generated else 1)
            tracker.complete(task_id, "论文向量生成完成" if generated else "论文内容未变，跳过生成")
        except Exception as exc:
            tracker.update_task(task_id, processed=1, failed=1)
            tracker.fail(task_id, f"向量生成失败: {exc}")

    def _backfill_task(self, task_id: str, profile_id: str, candidates: List[Tuple[str, Dict[str, Any]]], config: Dict[str, Any]) -> None:
        tracker = get_background_task_service()
        tracker.update_task(task_id, status="running", message="开始补齐论文向量")
        succeeded = failed = skipped = 0
        total = len(candidates)
        start_time = time.monotonic()
        try:
            for index, (library_id, paper) in enumerate(candidates, start=1):
                if tracker.is_cancel_requested(task_id):
                    tracker.cancelled(task_id, f"已暂停：完成 {index - 1}/{total}（成功 {succeeded}，失败 {failed}，跳过 {skipped}）")
                    return
                tracker.update_task(task_id, processed=index - 1, current_item=paper["title"], message=f"正在处理：{paper['title']}")
                try:
                    engine = db_manager.get_engine(library_id)
                    assert engine is not None
                    if self._embed_paper(engine, paper, config):
                        succeeded += 1
                    else:
                        skipped += 1
                    tracker.log(task_id, "INFO", f"已处理 {index}/{len(candidates)}：{paper['title']}")
                except Exception as exc:
                    failed += 1
                    tracker.log(task_id, "ERROR", f"处理失败 {paper['title']}: {exc}")
                # 依据已处理项的平均耗时估算剩余完成时间（ETA），随着任务推进不断刷新。
                elapsed = time.monotonic() - start_time
                remaining = total - index
                avg_per_item = elapsed / index if index else 0.0
                eta_seconds = round(avg_per_item * remaining, 1) if remaining > 0 else 0.0
                tracker.update_task(
                    task_id, processed=index, succeeded=succeeded, failed=failed, skipped=skipped,
                    metadata={**(tracker.get_task(task_id) or {}).get("metadata", {}), "eta_seconds": eta_seconds, "elapsed_seconds": round(elapsed, 1)},
                )
                # 主动限速，降低触发网关限流（429）的概率；同时按小间隔拆分等待，以便更快响应取消请求。
                if tracker.is_cancel_requested(task_id):
                    tracker.cancelled(task_id, f"已暂停：完成 {index}/{total}（成功 {succeeded}，失败 {failed}，跳过 {skipped}）")
                    return
                time.sleep(_BACKFILL_REQUEST_INTERVAL)
            tracker.complete(task_id, f"向量回填完成：成功 {succeeded}，跳过 {skipped}，失败 {failed}")
        finally:
            with self._lock:
                if self._running_backfills.get(profile_id) == task_id:
                    self._running_backfills.pop(profile_id, None)

    def _iter_pending(self, config: Dict[str, Any]) -> Iterable[Tuple[str, Dict[str, Any]]]:
        for library_id, engine in db_manager.engines.items():
            self.ensure_schema(engine)
            with engine.connect() as conn:
                columns = {row[1] for row in conn.execute(text("PRAGMA table_info(papers)"))}
                keywords = "COALESCE(p.keywords, '') AS keywords" if "keywords" in columns else "'' AS keywords"
                rows = conn.execute(text(f"SELECT p.id, p.title, p.abstract, {keywords} FROM papers p")).mappings().all()
            for row in rows:
                paper = dict(row)
                # 动态哈希无法在 SQLite 侧安全计算，以下检查排除内容未变项。
                if not self._is_embedding_current(engine, paper, config["profile_id"]):
                    yield library_id, paper

    def _get_paper(self, engine: Engine, paper_id: str) -> Optional[Dict[str, Any]]:
        with engine.connect() as conn:
            columns = {row[1] for row in conn.execute(text("PRAGMA table_info(papers)"))}
            keywords = "COALESCE(keywords, '') AS keywords" if "keywords" in columns else "'' AS keywords"
            row = conn.execute(text(f"SELECT id, title, abstract, {keywords} FROM papers WHERE id = :id"), {"id": paper_id}).mappings().first()
            return dict(row) if row else None

    def _is_embedding_current(self, engine: Engine, paper: Dict[str, Any], profile_id: str) -> bool:
        expected = self._content_hash(paper)
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT content_hash, status FROM paper_embeddings
                WHERE paper_id = :paper_id AND profile_id = :profile_id
            """), {"paper_id": paper["id"], "profile_id": profile_id}).mappings().first()
        return bool(row and row["status"] == "completed" and row["content_hash"] == expected)

    def _embed_paper(self, engine: Engine, paper: Dict[str, Any], config: Dict[str, Any]) -> bool:
        self.ensure_schema(engine)
        profile_id = config["profile_id"]
        if self._is_embedding_current(engine, paper, profile_id):
            return False
        content_hash = self._content_hash(paper)
        try:
            vector = self._embed_text(self._paper_text(paper), config)
            now = datetime.now().isoformat()
            with engine.connect() as conn:
                conn.execute(text("""
                    INSERT INTO paper_embeddings
                    (paper_id, profile_id, model_name, content_hash, dimensions, embedding_json, status, error, created_at, updated_at)
                    VALUES (:paper_id, :profile_id, :model_name, :content_hash, :dimensions, :embedding_json, 'completed', '', :now, :now)
                    ON CONFLICT(paper_id, profile_id) DO UPDATE SET
                      model_name=excluded.model_name, content_hash=excluded.content_hash, dimensions=excluded.dimensions,
                      embedding_json=excluded.embedding_json, status='completed', error='', updated_at=excluded.updated_at
                """), {
                    "paper_id": paper["id"], "profile_id": profile_id, "model_name": config["model_name"],
                    "content_hash": content_hash, "dimensions": len(vector),
                    "embedding_json": json.dumps(vector, separators=(",", ":")), "now": now,
                })
                conn.commit()
            return True
        except Exception as exc:
            now = datetime.now().isoformat()
            with engine.connect() as conn:
                conn.execute(text("""
                    INSERT INTO paper_embeddings
                    (paper_id, profile_id, model_name, content_hash, dimensions, embedding_json, status, error, created_at, updated_at)
                    VALUES (:paper_id, :profile_id, :model_name, :content_hash, NULL, NULL, 'failed', :error, :now, :now)
                    ON CONFLICT(paper_id, profile_id) DO UPDATE SET status='failed', error=excluded.error, updated_at=excluded.updated_at
                """), {"paper_id": paper["id"], "profile_id": profile_id, "model_name": config["model_name"], "content_hash": content_hash, "error": str(exc)[:500], "now": now})
                conn.commit()
            raise

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _normalize_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        values = {
            "name": (payload.get("name") or "").strip() or "未命名配置",
            "api_profile_id": payload.get("api_profile_id") or None,
            "endpoint": (payload.get("endpoint") or _DEFAULT_ENDPOINT).strip(),
            "model_name": (payload.get("model_name") or "text-embedding-v4").strip(),
            "rpm_limit": max(1, min(int(payload.get("rpm_limit", _DEFAULT_RPM_LIMIT) or _DEFAULT_RPM_LIMIT), _RPM_LIMIT_CAP)),
            "max_retries": max(0, min(int(payload.get("max_retries", _DEFAULT_MAX_RETRIES) if payload.get("max_retries") is not None else _DEFAULT_MAX_RETRIES), _MAX_RETRIES_CAP)),
        }
        if payload.get("api_key"):
            values["api_key"] = payload["api_key"].strip()
        return values

    @staticmethod
    def _mask_api_key(api_key: Optional[str]) -> Optional[str]:
        """将密钥掩码为“首 3 位 + 星号 + 末 4 位”，供前端展示确认，不泄露完整密钥。"""
        if not api_key:
            return None
        if len(api_key) <= 8:
            return "*" * len(api_key)
        return f"{api_key[:3]}{'*' * (len(api_key) - 7)}{api_key[-4:]}"

    def _serialize_profile(self, profile: Dict[str, Any], preview: Dict[str, Any]) -> Dict[str, Any]:
        running_task = self.get_running_backfill(profile["id"])
        resolved_key = self._resolve_api_key(profile)
        return {
            "id": profile["id"],
            "name": profile.get("name") or "未命名配置",
            "api_profile_id": profile.get("api_profile_id"),
            "endpoint": profile.get("endpoint") or _DEFAULT_ENDPOINT,
            "model_name": profile.get("model_name") or "text-embedding-v4",
            "rpm_limit": int(profile.get("rpm_limit") or _DEFAULT_RPM_LIMIT),
            "max_retries": int(profile.get("max_retries") if profile.get("max_retries") is not None else _DEFAULT_MAX_RETRIES),
            "has_api_key": bool(resolved_key),
            "api_key_masked": self._mask_api_key(resolved_key),
            "is_active": bool(profile.get("is_active")),
            "created_at": profile.get("created_at"),
            "updated_at": profile.get("updated_at"),
            "total_papers": preview.get("total_papers", 0),
            "covered_papers": preview.get("covered_papers", 0),
            "pending_papers": preview.get("pending_papers", 0),
            "running_task_id": running_task.get("id") if running_task else None,
        }

    def _merged_config(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        config = dict(profile)
        config["profile_id"] = profile["id"]
        config["endpoint"] = str(config.get("endpoint") or _DEFAULT_ENDPOINT).strip()
        config["model_name"] = str(config.get("model_name") or "text-embedding-v4").strip()
        api_key = self._resolve_api_key(profile)
        if not api_key:
            raise ValueError("未配置向量 API Key；请填写 Embedding API Key 或选择已保存密钥的 API 配置档案")
        config["api_key"] = api_key
        return config

    def _merged_config_from_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """用于“测试连接”场景：直接使用表单当前值，必要时回退到已保存的档案密钥。"""
        values = self._normalize_payload(payload)
        if not values.get("api_key") and payload.get("profile_id"):
            try:
                saved = self.get_profile(str(payload["profile_id"]))
                values["api_key"] = saved.get("api_key")
                if not values.get("api_profile_id"):
                    values["api_profile_id"] = saved.get("api_profile_id")
            except ValueError:
                pass
        values["id"] = payload.get("profile_id") or "preview"
        return self._merged_config(values)

    def _resolve_api_key(self, config: Dict[str, Any]) -> Optional[str]:
        if config.get("api_key"):
            return str(config["api_key"])
        profile_id = config.get("api_profile_id")
        if profile_id:
            try:
                from app.services.settings_service import get_settings_service
                return get_settings_service().get_api_profile(str(profile_id)).get("api_key")
            except ValueError:
                return None
        return None

    @staticmethod
    def _paper_text(paper: Dict[str, Any]) -> str:
        return "\n".join(part for part in [paper.get("title", ""), paper.get("abstract", ""), paper.get("keywords", "")] if part).strip()

    def _content_hash(self, paper: Dict[str, Any]) -> str:
        return hashlib.sha256(self._paper_text(paper).encode("utf-8")).hexdigest()

    @staticmethod
    def _cosine(left: List[float], right: List[float]) -> float:
        if len(left) != len(right) or not left:
            return 0.0
        denominator = math.sqrt(sum(value * value for value in left)) * math.sqrt(sum(value * value for value in right))
        return sum(a * b for a, b in zip(left, right)) / denominator if denominator else 0.0

    @staticmethod
    def _embed_text(value: str, config: Dict[str, Any]) -> List[float]:
        # API 调用在后台线程执行；前台搜索的调用异常会自动退回 FTS。
        # 对 429（限流）与 5xx（服务端瞬时错误）做指数退避重试，避免全量回填时被网关拒绝。
        # 重试次数支持通过配置覆盖；请求前先经过滑动窗口限流器，主动控制 RPM，减少触发网关限流的概率。
        max_retries = int(config.get("max_retries", _DEFAULT_MAX_RETRIES))
        rpm_limit = int(config.get("rpm_limit", _DEFAULT_RPM_LIMIT))
        model_name = str(config.get("model_name", "embedding"))
        profile_id = str(config.get("profile_id", "default"))
        last_exc: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            # 限流键包含 profile_id，确保不同配置的 RPM 限速互相独立，互不挤占。
            if not get_rate_limiter().acquire(f"embedding:{profile_id}:{model_name}", rpm_limit, timeout=90.0):
                logger.warning(f"Embedding 限流等待超时（配置 {profile_id}，模型 {model_name}，RPM {rpm_limit}），仍尝试发起请求")
            try:
                response = httpx.post(
                    config["endpoint"], headers={"Authorization": f"Bearer {config['api_key']}", "Content-Type": "application/json"},
                    json={"input": value, "model": config["model_name"]}, timeout=60.0,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"重试触发：HTTP {response.status_code}", request=response.request, response=response,
                    )
                response.raise_for_status()
                payload = response.json()
                try:
                    vector = payload["data"][0]["embedding"]
                except (KeyError, IndexError, TypeError) as exc:
                    raise ValueError("Embedding API 返回格式缺少 data[0].embedding") from exc
                if not isinstance(vector, list) or not vector:
                    raise ValueError("Embedding API 返回的向量为空")
                return [float(value) for value in vector]
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                last_exc = exc
                is_retryable_status = isinstance(exc, httpx.HTTPStatusError) and (
                    exc.response.status_code == 429 or exc.response.status_code >= 500
                )
                is_retryable = is_retryable_status or isinstance(exc, httpx.TransportError)
                if not is_retryable or attempt >= max_retries:
                    raise
                # 429 时优先尊重服务端返回的 Retry-After，否则走指数退避。
                retry_after = None
                if isinstance(exc, httpx.HTTPStatusError):
                    retry_after = exc.response.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        delay = min(_RETRY_BACKOFF_BASE * (2 ** attempt), _RETRY_BACKOFF_MAX)
                else:
                    delay = min(_RETRY_BACKOFF_BASE * (2 ** attempt), _RETRY_BACKOFF_MAX)
                logger.warning(
                    f"Embedding 请求失败（第 {attempt + 1}/{max_retries} 次重试前等待 {delay:.1f}s）: {exc}"
                )
                time.sleep(delay)
        assert last_exc is not None
        raise last_exc


_vector_search_service = VectorSearchService()


def get_vector_search_service() -> VectorSearchService:
    return _vector_search_service
