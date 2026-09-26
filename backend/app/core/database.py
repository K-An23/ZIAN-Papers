"""
数据库连接和会话管理
使用 SQLAlchemy 2.0 的异步支持
"""
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Sequence

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)

# 论文库 id 会被拼进文件名（<lib_id>.db），只允许白名单字符，防止路径遍历。
LIBRARY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class DatabaseManager:
    """数据库管理器"""

    def __init__(self) -> None:
        self.engines: Dict[str, Engine] = {}
        self.session_makers: Dict[str, sessionmaker] = {}
        self.database_paths: Dict[str, Path] = {}
        self.migration_errors: Dict[str, str] = {}
        self._initialized = False

    def initialize(self) -> None:
        """初始化所有数据库连接"""
        if self._initialized:
            return

        # 保留 arXiv 作为系统全局数据存储；其余论文库由 backend/db/*.db
        # 自动发现。仅包含 papers 表的文件会被注册，避免空数据库出现在前端。
        arxiv_path = settings.database.arxiv_path
        if not arxiv_path.exists():
            self._create_engine("arxiv", arxiv_path)

        self.discover_databases()
        for library_id, engine in self.engines.items():
            try:
                if library_id == "arxiv":
                    init_arxiv_database(engine)
                else:
                    init_database(engine)
            except DatabaseMigrationError as exc:
                self.migration_errors[library_id] = str(exc)
                logger.exception("Migration failed for database %s", library_id)

        if self.migration_errors:
            failed_libraries = ", ".join(sorted(self.migration_errors))
            raise DatabaseMigrationError(
                f"Database migration failed for: {failed_libraries}. "
                "Inspect schema_migration_errors in the affected database(s)."
            )

        self._initialized = True
        logger.info(f"Initialized {len(self.engines)} paper database engines")

    def _create_engine(self, name: str, db_path: Path) -> Engine:
        """创建单个数据库引擎"""
        # 确保目录存在
        db_path.parent.mkdir(parents=True, exist_ok=True)

        engine = create_engine(
            f"sqlite:///{db_path}",
            future=True,
            echo=settings.debug and settings.log_level == "DEBUG",
            pool_pre_ping=True,  # 连接前检查连接是否有效
            pool_recycle=3600,  # 连接回收时间
        )

        # 添加 SQLite 优化配置
        @event.listens_for(engine, "connect")
        def set_sqlite_pragma(dbapi_conn, connection_record):
            """设置 SQLite 优化参数"""
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")  # WAL 模式提高并发性能
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA cache_size=10000")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.close()

        self.engines[name] = engine
        self.database_paths[name] = db_path
        self.session_makers[name] = sessionmaker(
            bind=engine,
            class_=Session,
            expire_on_commit=False,
        )

        return engine

    def _has_papers_table(self, db_path: Path) -> bool:
        """检查 SQLite 文件是否是系统可读取的论文库。"""
        try:
            with create_engine(f"sqlite:///{db_path}", future=True).connect() as conn:
                return conn.execute(
                    text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'papers'")
                ).scalar() is not None
        except Exception as exc:
            logger.warning(f"Skipping unreadable database {db_path.name}: {exc}")
            return False

    def discover_databases(self) -> None:
        """扫描 backend/db 下包含 papers 表的 .db 文件并注册为论文库。"""
        db_dir = settings.database.arxiv_path.parent
        for db_path in sorted(db_dir.glob("*.db")):
            library_id = db_path.stem.lower()
            if library_id in self.engines:
                continue
            if self._has_papers_table(db_path):
                self._create_engine(library_id, db_path)
                logger.info(f"Discovered paper database: {library_id} ({db_path.name})")

    def get_libraries(self) -> List[Dict[str, Any]]:
        """返回当前已发现论文库的元数据，供 API 和前端动态加载。"""
        libraries: List[Dict[str, Any]] = []
        for library_id, engine in self.engines.items():
            try:
                with engine.connect() as conn:
                    paper_count = conn.execute(text("SELECT COUNT(*) FROM papers")).scalar() or 0
                    years = [
                        row[0]
                        for row in conn.execute(
                            text("SELECT DISTINCT year FROM papers WHERE year IS NOT NULL ORDER BY year DESC")
                        ).fetchall()
                    ]
                libraries.append(
                    {
                        "id": library_id,
                        "name": "arXiv" if library_id == "arxiv" else library_id.upper(),
                        "file_name": self.database_paths[library_id].name,
                        "paper_count": paper_count,
                        "years": years,
                        "is_custom": False,
                    }
                )
            except Exception as exc:
                logger.warning(f"Unable to read library metadata for {library_id}: {exc}")
        return libraries

    def get_engine(self, name: str) -> Optional[Engine]:
        """获取指定数据库引擎"""
        return self.engines.get(name.lower())

    def library_db_path(self, library_id: str) -> Optional[Path]:
        """解析某个论文库对应的 SQLite 文件路径。

        优先使用已注册的路径；未注册时回退到 DatabaseConfig 中对应的
        ``<lib_id>_path`` 配置（支持 DB_*_PATH 环境变量覆盖）。
        非法 id / 未配置的库返回 None。
        """
        name = (library_id or "").lower()
        if not LIBRARY_ID_PATTERN.match(name):
            return None
        if name in self.database_paths:
            return self.database_paths[name]
        field_name = f"{name}_path"
        model_fields = getattr(type(settings.database), "model_fields", {})
        if field_name in model_fields:
            return Path(getattr(settings.database, field_name))
        return None

    def library_has_fts(self, library_id: str) -> bool:
        """判断某个论文库是否已具备 papers_fts 全文索引。"""
        engine = self.get_engine(library_id)
        if engine is None:
            return False
        try:
            with engine.connect() as conn:
                return conn.execute(
                    text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='papers_fts'")
                ).scalar() is not None
        except Exception as exc:  # noqa: BLE001 - 探测性查询，失败即视为不具备
            logger.warning("检查 FTS 索引失败 [%s]: %s", library_id, exc)
            return False

    def detach_library(self, library_id: str) -> None:
        """释放并注销某个论文库的引擎，使其数据库文件可以被替换。

        导入新数据库文件前必须调用：先 checkpoint 把 WAL 内容落盘（否则备份文件会
        丢掉最近写入的数据），再 dispose 关闭连接池，否则 Windows 上文件被占用、
        替换会直接失败。
        """
        name = (library_id or "").lower()
        engine = self.engines.pop(name, None)
        self.session_makers.pop(name, None)
        self.database_paths.pop(name, None)
        self.migration_errors.pop(name, None)
        if engine is None:
            return
        try:
            with engine.connect() as conn:
                conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        except Exception as exc:  # noqa: BLE001 - checkpoint 失败不阻断替换流程
            logger.warning("WAL checkpoint 失败 [%s]: %s", name, exc)
        engine.dispose()
        logger.debug("已注销论文库引擎: %s", name)

    def reload_library(self, library_id: str) -> Optional[Engine]:
        """重新加载某个论文库的引擎，并补齐缺失的迁移与全文索引。

        数据库文件被整体替换（如页面导入 .db）之后调用：注销旧引擎 → 依据
        ``<lib_id>_path`` 或默认 ``db 目录/<lib_id>.db`` 重新建引擎并执行初始化迁移。
        文件不存在或已不含 papers 表时返回 None。
        """
        name = (library_id or "").lower()
        if not LIBRARY_ID_PATTERN.match(name):
            logger.warning("非法的 library_id，拒绝重载: %r", library_id)
            return None

        self.detach_library(name)

        db_path = self.library_db_path(name)
        if db_path is None:
            logger.warning("无法解析论文库路径，跳过重载: %s", name)
            return None
        if not db_path.exists() or not self._has_papers_table(db_path):
            logger.warning("论文库文件不可用或不含 papers 表，跳过重载: %s", db_path)
            return None

        engine = self._create_engine(name, db_path)
        try:
            if name == "arxiv":
                init_arxiv_database(engine)
            else:
                init_database(engine)
        except DatabaseMigrationError as exc:
            self.migration_errors[name] = str(exc)
            logger.exception("重载论文库迁移失败: %s", name)
        return engine

    def get_session_maker(self, name: str) -> Optional[sessionmaker]:
        """获取指定数据库的会话工厂"""
        return self.session_makers.get(name.lower())

    def get_session(self, name: str) -> Session:
        """获取指定数据库的会话"""
        session_maker = self.get_session_maker(name)
        if not session_maker:
            raise ValueError(f"Database '{name}' not found")
        return session_maker()

    def create_custom_engine(self, db_path: Path) -> Engine:
        """为自定义库创建引擎"""
        return create_engine(
            f"sqlite:///{db_path}",
            future=True,
            pool_pre_ping=True,
        )

    def close_all(self) -> None:
        """关闭所有数据库连接"""
        for name, engine in self.engines.items():
            engine.dispose()
            logger.debug(f"Closed database engine: {name}")
        self.engines.clear()
        self.session_makers.clear()
        self.database_paths.clear()
        self.migration_errors.clear()
        self._initialized = False

    def print_schema(self) -> Dict[str, Any]:
        """打印并返回所有数据库的完整结构信息（表、列、索引、触发器）。

        用于启动时日志输出和 API 端点 /api/v1/system/db-schema。
        """
        result: Dict[str, Any] = {}
        for db_name, engine in self.engines.items():
            db_info: Dict[str, Any] = {
                "file_path": str(self.database_paths.get(db_name, "")),
                "tables": {},
                "indexes": [],
                "triggers": [],
                "migration_error": self.migration_errors.get(db_name),
            }
            try:
                with engine.connect() as conn:
                    # 所有表
                    tables = conn.execute(
                        text("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")
                    ).fetchall()
                    for table_name, table_type in tables:
                        if table_name.startswith("papers_fts_"):
                            continue
                        columns = []
                        for row in conn.execute(text(f'PRAGMA table_info("{table_name}")')).fetchall():
                            columns.append({
                                "name": row[1],
                                "type": row[2],
                                "notnull": bool(row[3]),
                                "default": row[4],
                                "pk": bool(row[5]),
                            })
                        try:
                            count = conn.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar() or 0
                        except Exception:
                            count = -1
                        db_info["tables"][table_name] = {
                            "type": table_type,
                            "count": count,
                            "columns": columns,
                        }
                    # 所有索引
                    for row in conn.execute(
                        text("SELECT name, tbl_name FROM sqlite_master WHERE type='index' ORDER BY name")
                    ).fetchall():
                        db_info["indexes"].append({"name": row[0], "table": row[1]})
                    # 所有触发器
                    for row in conn.execute(
                        text("SELECT name, tbl_name FROM sqlite_master WHERE type='trigger' ORDER BY name")
                    ).fetchall():
                        db_info["triggers"].append({"name": row[0], "table": row[1]})
            except Exception as exc:
                db_info["error"] = str(exc)
                logger.warning(f"Failed to read schema for {db_name}: {exc}")
            result[db_name] = db_info
            # 日志输出
            logger.info(f"DB schema [{db_name}]: {len(db_info['tables'])} tables, {len(db_info['indexes'])} indexes, {len(db_info['triggers'])} triggers")
        return result


class DatabaseMigrationError(RuntimeError):
    """Raised when a per-library compatibility migration cannot be completed."""


# 全局数据库管理器实例
db_manager = DatabaseManager()


# 依赖注入用的会话获取函数
def get_db_session(db_name: str = "arxiv") -> Session:
    """获取数据库会话（用于依赖注入）"""
    return db_manager.get_session(db_name)


@asynccontextmanager
async def get_async_db_session(
    db_name: str = "arxiv",
) -> AsyncGenerator[Session, None]:
    """异步上下文管理器获取数据库会话"""
    session = db_manager.get_session(db_name)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class DatabaseSession:
    """数据库会话上下文管理器"""

    def __init__(self, db_name: str = "arxiv"):
        self.db_name = db_name
        self.session: Optional[Session] = None

    def __enter__(self) -> Session:
        self.session = db_manager.get_session(self.db_name)
        return self.session

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.session:
            if exc_type:
                self.session.rollback()
            else:
                self.session.commit()
            self.session.close()


# 表结构定义 SQL（用于初始化） - 每个列表元素是一个单独执行的语句
INIT_SQL = {
    "papers": [
        """
        CREATE TABLE IF NOT EXISTS papers (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            authors TEXT,
            abstract TEXT,
            pdf_url TEXT,
            year INTEGER,
            summary TEXT DEFAULT '',
            theme TEXT DEFAULT '',
            published_date TEXT,
            conference TEXT DEFAULT '',
            keywords TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year)",
        "CREATE INDEX IF NOT EXISTS idx_papers_theme ON papers(theme)",
        "CREATE INDEX IF NOT EXISTS idx_papers_title ON papers(title)",
    ],
    "extraction_fields": [
        "ALTER TABLE papers ADD COLUMN extraction_status TEXT DEFAULT 'pending'",
        "ALTER TABLE papers ADD COLUMN extraction_error TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN metadata_json TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN core_question TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN general_phenomena TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN method_solutions_json TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN raw_summary_output TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN raw_method_output TEXT DEFAULT ''",
        # 会议论文集页面"手动编辑"标签页的草稿字段：用户在发布到全局现象/方案库之前，
        # 可在此暂存实验现象（按行分隔）与问题-解决方案（JSON 字符串），供下次打开时继续编辑。
        "ALTER TABLE papers ADD COLUMN manual_phenomena TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN manual_solutions TEXT DEFAULT ''",
        # 最近一次成功总结所使用的模型配置；手动重新提取时复用，杜绝回退到 ENV。
        "ALTER TABLE papers ADD COLUMN summary_api_profile_id TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN summary_provider TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN summary_model_name TEXT DEFAULT ''",
        # 全局知识库发布结果。提取成功和全局同步是两个独立阶段，失败可重试。
        "ALTER TABLE papers ADD COLUMN global_sync_status TEXT DEFAULT 'pending'",
        "ALTER TABLE papers ADD COLUMN global_sync_error TEXT DEFAULT ''",
        "ALTER TABLE papers ADD COLUMN global_synced_at TIMESTAMP",
    ],
    # 论文引用次数字段（ZIAN_SYSTEM_MASTER_PLAN.md D 部分方案）：
    # citation_count/influential_citation_count 来自 Semantic Scholar；
    # doi/venue 是查询过程中顺带回填的关联键，citation_source 记录数据来源，
    # citation_updated_at 用于判断是否需要定期刷新（引用数会持续变化）。
    "citation_fields": [
        "ALTER TABLE papers ADD COLUMN citation_count INTEGER",
        "ALTER TABLE papers ADD COLUMN influential_citation_count INTEGER",
        "ALTER TABLE papers ADD COLUMN doi TEXT",
        "ALTER TABLE papers ADD COLUMN venue TEXT",
        "ALTER TABLE papers ADD COLUMN citation_source TEXT",
        "ALTER TABLE papers ADD COLUMN citation_updated_at TIMESTAMP",
    ],
    "general_phenomena": [
        """
        CREATE TABLE IF NOT EXISTS general_phenomena (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            paper_ids TEXT,
            paper_titles TEXT,
            source TEXT DEFAULT 'auto',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_phenomena_content ON general_phenomena(content)",
    ],
    "problem_solutions": [
        """
        CREATE TABLE IF NOT EXISTS problem_solutions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            problem TEXT NOT NULL,
            solutions TEXT NOT NULL,
            paper_ids TEXT DEFAULT '',
            paper_titles TEXT DEFAULT '',
            source TEXT DEFAULT 'auto',
            status TEXT DEFAULT 'open',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_problem ON problem_solutions(problem)",
        # 迁移：已存在的表补充 status 列（SQLite 的 ADD COLUMN IF NOT EXISTS 不支持，用 try/except 规避）
        "ALTER TABLE problem_solutions ADD COLUMN status TEXT DEFAULT 'open'",
        # 迁移：补充论文关联列（与 general_phenomena.paper_ids 对齐），
        # 使“问题-解决方案”同样可按论文 ID 归属与撤销。
        "ALTER TABLE problem_solutions ADD COLUMN paper_ids TEXT DEFAULT ''",
        "ALTER TABLE problem_solutions ADD COLUMN paper_titles TEXT DEFAULT ''",
    ],
    "theme_analysis": [
        """
        CREATE TABLE IF NOT EXISTS theme_analysis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            theme TEXT UNIQUE NOT NULL,
            analysis_content TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_theme_analysis ON theme_analysis(theme)",
    ],
}


def ensure_papers_fts(engine: Engine) -> bool:
    """为论文库创建并维护 SQLite FTS5 全文索引。

    索引覆盖标题、摘要和关键词；触发器确保任何 INSERT/UPDATE/DELETE（包括主题导入）
    都会自动同步。若运行环境的 SQLite 未编译 FTS5，调用方可继续使用 LIKE 搜索降级。
    """
    try:
        with engine.connect() as conn:
            columns = {
                row[1] for row in conn.execute(text("PRAGMA table_info(papers)")).fetchall()
            }
            if not {"id", "title"}.issubset(columns):
                return False
            abstract_expr = "COALESCE(abstract, '')" if "abstract" in columns else "''"
            keywords_expr = "COALESCE(keywords, '')" if "keywords" in columns else "''"
            abstract_new = "COALESCE(new.abstract, '')" if "abstract" in columns else "''"
            keywords_new = "COALESCE(new.keywords, '')" if "keywords" in columns else "''"

            exists = conn.execute(text("""
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'papers_fts'
            """)).scalar() is not None
            conn.execute(text("""
                CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
                    id UNINDEXED, title, abstract, keywords,
                    tokenize = 'porter unicode61'
                )
            """))
            if not exists:
                conn.execute(text(f"""
                    INSERT INTO papers_fts(rowid, id, title, abstract, keywords)
                    SELECT rowid, id, title, {abstract_expr}, {keywords_expr}
                    FROM papers
                """))

            conn.execute(text(f"""
                CREATE TRIGGER IF NOT EXISTS papers_fts_ai AFTER INSERT ON papers BEGIN
                    INSERT INTO papers_fts(rowid, id, title, abstract, keywords)
                    VALUES (new.rowid, new.id, new.title, {abstract_new}, {keywords_new});
                END
            """))
            conn.execute(text(f"""
                CREATE TRIGGER IF NOT EXISTS papers_fts_au AFTER UPDATE ON papers BEGIN
                    DELETE FROM papers_fts WHERE rowid = old.rowid;
                    INSERT INTO papers_fts(rowid, id, title, abstract, keywords)
                    VALUES (new.rowid, new.id, new.title, {abstract_new}, {keywords_new});
                END
            """))
            conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS papers_fts_ad AFTER DELETE ON papers BEGIN
                    DELETE FROM papers_fts WHERE rowid = old.rowid;
                END
            """))
            conn.commit()
        return True
    except Exception as exc:
        logger.warning("Unable to initialize papers FTS index; using LIKE fallback: %s", exc)
        return False


def _ensure_migration_tables(conn: Any) -> None:
    """Create local migration metadata tables in each independently managed SQLite file."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS schema_migration_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            version TEXT NOT NULL,
            error TEXT NOT NULL,
            occurred_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """))


def _record_migration_error(conn: Any, version: str, exc: Exception) -> None:
    conn.execute(
        text("INSERT INTO schema_migration_errors (version, error) VALUES (:version, :error)"),
        {"version": version, "error": str(exc)},
    )
    conn.commit()


def _apply_migration(conn: Any, version: str, statements: Sequence[str]) -> None:
    """Apply and durably record one idempotent migration for a single library."""
    applied = conn.execute(
        text("SELECT 1 FROM schema_migrations WHERE version = :version"), {"version": version}
    ).scalar()
    if applied:
        return
    try:
        for statement in statements:
            conn.execute(text(statement))
        conn.execute(text("INSERT INTO schema_migrations (version) VALUES (:version)"), {"version": version})
        conn.commit()
    except Exception as exc:
        conn.rollback()
        try:
            _record_migration_error(conn, version, exc)
        except Exception:
            logger.exception("Unable to record failed migration %s", version)
        raise DatabaseMigrationError(f"Migration {version} failed: {exc}") from exc


def _missing_column_statements(conn: Any, statements: Sequence[str], table_name: str) -> List[str]:
    existing_columns = {
        row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    }
    return [
        statement for statement in statements
        if statement.split(" ADD COLUMN ", 1)[1].split()[0] not in existing_columns
    ]


def init_database(engine: Engine) -> None:
    """Apply recorded compatibility migrations to one paper library independently."""
    with engine.connect() as conn:
        _ensure_migration_tables(conn)
        _apply_migration(conn, "papers-base-v1", INIT_SQL["papers"])
        extraction_statements = _missing_column_statements(conn, INIT_SQL["extraction_fields"], "papers")
        citation_statements = _missing_column_statements(conn, INIT_SQL["citation_fields"], "papers")
        _apply_migration(
            conn,
            "papers-compatibility-v1",
            [
                *extraction_statements,
                *citation_statements,
                "CREATE INDEX IF NOT EXISTS idx_papers_citation ON papers(citation_count DESC)",
            ],
        )
    if not ensure_papers_fts(engine):
        logger.warning("FTS migration is unavailable; library will use LIKE search fallback")
    logger.debug("Initialized database schema")


def init_arxiv_database(engine: Engine) -> None:
    """Apply paper-library and arXiv-global migrations to the arXiv database."""
    init_database(engine)
    with engine.connect() as conn:
        _ensure_migration_tables(conn)
        global_statements = [
            *INIT_SQL["general_phenomena"],
            INIT_SQL["problem_solutions"][0],
            INIT_SQL["problem_solutions"][1],
            *INIT_SQL["theme_analysis"],
        ]
        _apply_migration(conn, "arxiv-global-base-v1", global_statements)
        status_statements = _missing_column_statements(
            conn, [INIT_SQL["problem_solutions"][2]], "problem_solutions"
        )
        _apply_migration(conn, "arxiv-problem-status-v1", status_statements)
        paper_link_statements = _missing_column_statements(
            conn,
            [INIT_SQL["problem_solutions"][3], INIT_SQL["problem_solutions"][4]],
            "problem_solutions",
        )
        _apply_migration(conn, "arxiv-problem-paper-links-v1", paper_link_statements)
    logger.info("Initialized arXiv database with global tables")
