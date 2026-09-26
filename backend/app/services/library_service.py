"""
自定义库服务层
处理自定义论文库的管理
"""
import json
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.config import settings
from app.core.database import db_manager
from app.logging_config import get_logger

logger = get_logger(__name__)

# create_library 生成的 lib_id 固定形如 custom_<timestamp>_<8位hex>，
# 用作白名单校验，防止路径拼接时出现 "../" 等路径遍历字符。
_LIB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class LibraryService:
    """自定义库服务"""

    def __init__(self) -> None:
        self.libs_dir = settings.database.custom_libs_dir
        self.metadata_file = self.libs_dir / "libraries_metadata.json"
        # 保护 metadata 文件的读取-修改-写入这一组合操作，避免并发请求
        # （如同时创建/删除/重命名/更新计数）互相覆盖对方的修改。
        self._metadata_lock = threading.Lock()
        # 缓存各库的 Engine，避免每次请求都新建连接池；
        # key 为 lib_id，delete_library 时会一并清理对应缓存。
        self._engine_cache: Dict[str, Engine] = {}
        self._engine_cache_lock = threading.Lock()

    def _load_metadata(self) -> List[Dict[str, Any]]:
        """加载库元数据"""
        if not self.metadata_file.exists():
            return []
        try:
            with open(self.metadata_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"加载库元数据失败: {e}")
            return []

    def _save_metadata(self, metadata: List[Dict[str, Any]]) -> None:
        """保存库元数据"""
        try:
            self.libs_dir.mkdir(parents=True, exist_ok=True)
            with open(self.metadata_file, "w", encoding="utf-8") as f:
                json.dump(metadata, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存库元数据失败: {e}")

    def create_library(self, name: str, description: str = "") -> str:
        """创建新库"""
        lib_id = f"custom_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:8]}"

        with self._metadata_lock:
            metadata = self._load_metadata()

            # 检查名称是否重复
            if any(lib["name"] == name for lib in metadata):
                raise ValueError(f"库名称 '{name}' 已存在")

            # 添加元数据
            metadata.append({
                "id": lib_id,
                "name": name,
                "description": description,
                "created_at": datetime.now().isoformat(),
                "paper_count": 0,
            })

            self._save_metadata(metadata)

        # 创建数据库文件并初始化表结构
        db_path = self.libs_dir / f"{lib_id}.db"
        engine = create_engine(f"sqlite:///{db_path}", future=True)

        try:
            with engine.connect() as conn:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS papers (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        authors TEXT,
                        abstract TEXT,
                        pdf_url TEXT,
                        year INTEGER,
                        conference TEXT DEFAULT '',
                        summary TEXT DEFAULT '',
                        theme TEXT DEFAULT '',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """))
                conn.commit()
        finally:
            # 必须显式释放连接池：Windows 上未关闭的 SQLite 句柄会锁住文件，
            # 导致紧随其后的「删除库」「导入 .db 覆盖替换」直接失败。
            engine.dispose()

        logger.info(f"创建自定义库: {name} ({lib_id})")
        return lib_id

    def get_libraries(self) -> List[Dict[str, Any]]:
        """获取所有库（均带有 is_custom: True 标记）"""
        libs = self._load_metadata()
        for lib in libs:
            lib["is_custom"] = True
        return libs

    def get_library(self, lib_id: str) -> Optional[Dict[str, Any]]:
        """获取单个库信息"""
        metadata = self._load_metadata()
        for lib in metadata:
            if lib["id"] == lib_id:
                return lib
        return None

    def rename_library(
        self, lib_id: str, name: Optional[str] = None, description: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """重命名库或更新描述"""
        with self._metadata_lock:
            metadata = self._load_metadata()
            target = None
            for lib in metadata:
                if lib["id"] == lib_id:
                    target = lib
                    break
            if not target:
                return None

            if name is not None and name != target["name"]:
                if any(lib["id"] != lib_id and lib["name"] == name for lib in metadata):
                    raise ValueError(f"库名称 '{name}' 已存在")
                target["name"] = name
            if description is not None:
                target["description"] = description
            target["updated_at"] = datetime.now().isoformat()

            self._save_metadata(metadata)
        logger.info(f"更新自定义库: {lib_id}")
        return target

    def delete_library(self, lib_id: str) -> bool:
        """删除库"""
        with self._metadata_lock:
            metadata = self._load_metadata()
            lib_to_delete = None

            for lib in metadata:
                if lib["id"] == lib_id:
                    lib_to_delete = lib
                    break

            if not lib_to_delete:
                return False

            # 删除元数据
            metadata.remove(lib_to_delete)
            self._save_metadata(metadata)

        # 释放并清理该库的缓存引擎，避免删除后残留连接句柄占用文件
        with self._engine_cache_lock:
            cached_engine = self._engine_cache.pop(lib_id, None)
        if cached_engine is not None:
            cached_engine.dispose()

        # 删除数据库文件
        db_path = self.libs_dir / f"{lib_id}.db"
        if db_path.exists():
            db_path.unlink()

        logger.info(f"删除自定义库: {lib_to_delete['name']} ({lib_id})")
        return True

    def get_engine(self, lib_id: str) -> Optional[Engine]:
        """获取库的引擎（带缓存，避免每次请求都新建连接池）。

        lib_id 会被拼入文件路径，因此这里做白名单字符校验防止路径遍历
        （如 "../../etc/passwd"）；正常业务流程中 lib_id 均由
        create_library 内部生成，不会出现非法字符。
        """
        if not _LIB_ID_PATTERN.match(lib_id):
            logger.warning(f"非法的 lib_id，拒绝访问: {lib_id!r}")
            return None

        with self._engine_cache_lock:
            cached = self._engine_cache.get(lib_id)
            if cached is not None:
                return cached

            db_path = self.libs_dir / f"{lib_id}.db"
            if not db_path.exists():
                return None
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            self._engine_cache[lib_id] = engine
            return engine

    def invalidate_engine(self, lib_id: str) -> None:
        """释放并移除某个库的缓存引擎。

        页面直接导入 .db 覆盖替换库文件时调用：必须先关掉旧的连接池，
        否则 Windows 上文件被占用无法替换，且替换后旧连接指向的仍是旧文件。
        """
        with self._engine_cache_lock:
            cached_engine = self._engine_cache.pop(lib_id, None)
        if cached_engine is not None:
            cached_engine.dispose()

    def refresh_paper_count(self, lib_id: str) -> Optional[int]:
        """重新统计库内论文数并写回 metadata，返回最新条数。"""
        engine = self.get_engine(lib_id)
        if not engine:
            return None
        try:
            with engine.connect() as conn:
                count = int(conn.execute(text("SELECT COUNT(*) FROM papers")).scalar() or 0)
        except Exception as e:
            logger.error(f"统计论文数量失败 [{lib_id}]: {e}")
            return None

        with self._metadata_lock:
            metadata = self._load_metadata()
            for lib in metadata:
                if lib["id"] == lib_id:
                    lib["paper_count"] = count
                    break
            self._save_metadata(metadata)
        return count

    def add_paper(self, lib_id: str, paper: Dict[str, Any]) -> bool:
        """添加论文到库"""
        engine = self.get_engine(lib_id)
        if not engine:
            return False

        payload = {
            "id": paper.get("id") or f"manual_{uuid.uuid4().hex[:12]}",
            "title": paper.get("title", ""),
            "authors": paper.get("authors"),
            "abstract": paper.get("abstract"),
            "pdf_url": paper.get("pdf_url"),
            "year": paper.get("year"),
            "conference": paper.get("conference", ""),
            "summary": paper.get("summary", ""),
            "theme": paper.get("theme", ""),
        }

        try:
            with engine.connect() as conn:
                conn.execute(
                    text("""
                        INSERT OR REPLACE INTO papers
                        (id, title, authors, abstract, pdf_url, year, conference, summary, theme)
                        VALUES (:id, :title, :authors, :abstract, :pdf_url, :year, :conference, :summary, :theme)
                    """),
                    payload,
                )
                conn.commit()

            # 更新统计
            self._update_paper_count(lib_id)
            return True
        except Exception as e:
            logger.error(f"添加论文失败: {e}")
            return False

    def get_papers(
        self,
        lib_id: str,
        page: int = 1,
        page_size: int = 9,
        keywords: Optional[str] = None,
    ) -> Dict[str, Any]:
        """分页获取库内论文，可选按标题/摘要/作者关键词过滤"""
        engine = self.get_engine(lib_id)
        if not engine:
            return {"papers": [], "total": 0}

        where_clause = "1=1"
        params: Dict[str, Any] = {}
        if keywords:
            where_clause = (
                "(title LIKE :kw OR abstract LIKE :kw OR authors LIKE :kw)"
            )
            params["kw"] = f"%{keywords}%"

        try:
            with engine.connect() as conn:
                total = conn.execute(
                    text(f"SELECT COUNT(*) FROM papers WHERE {where_clause}"), params
                ).scalar() or 0

                offset = max(page - 1, 0) * page_size
                rows = conn.execute(
                    text(
                        f"""
                        SELECT * FROM papers WHERE {where_clause}
                        ORDER BY year DESC, created_at DESC
                        LIMIT :limit OFFSET :offset
                        """
                    ),
                    {**params, "limit": page_size, "offset": offset},
                ).fetchall()

                papers = [dict(row._mapping) for row in rows]
                for p in papers:
                    p["source_lib"] = lib_id
                    p["conf"] = lib_id
                return {"papers": papers, "total": total}
        except Exception as e:
            logger.error(f"获取自定义库论文失败: {e}")
            return {"papers": [], "total": 0}

    def update_paper(
        self, lib_id: str, paper_id: str, update: Dict[str, Any]
    ) -> bool:
        """更新自定义库内单篇论文的部分字段"""
        engine = self.get_engine(lib_id)
        if not engine:
            return False

        allowed_fields = {
            "title", "authors", "abstract", "pdf_url", "year",
            "conference", "summary", "theme",
        }
        update_data = {k: v for k, v in update.items() if k in allowed_fields and v is not None}
        if not update_data:
            return False

        set_clauses = [f"{key} = :{key}" for key in update_data]
        update_data["id"] = paper_id

        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = :id"),
                    update_data,
                )
                conn.commit()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"更新自定义库论文失败: {e}")
            return False

    def remove_paper(self, lib_id: str, paper_id: str) -> bool:
        """从自定义论文库中移除单篇论文。

        仅删除该库对应 SQLite 数据库中的记录，不影响其他库（如 arxiv）的同名论文。
        返回 True 表示删除成功，False 表示论文不存在或库不存在。
        """
        engine = self.get_engine(lib_id)
        if not engine:
            return False
        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text("DELETE FROM papers WHERE id = :id"),
                    {"id": paper_id},
                )
                conn.commit()
                if result.rowcount > 0:
                    self._update_paper_count(lib_id)
                    return True
                return False
        except Exception as e:
            logger.error(f"移除自定义库论文失败 [{lib_id}/{paper_id}]: {e}")
            return False

    def _update_paper_count(self, lib_id: str) -> None:
        """更新库的论文数量统计（内部入口，逻辑统一委托给 refresh_paper_count）。"""
        self.refresh_paper_count(lib_id)


# 服务单例
_library_service: Optional[LibraryService] = None


def get_library_service() -> LibraryService:
    """获取库服务实例"""
    global _library_service
    if _library_service is None:
        _library_service = LibraryService()
    return _library_service
