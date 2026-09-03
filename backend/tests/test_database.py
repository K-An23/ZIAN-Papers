"""
DatabaseManager 单元测试
验证多引擎管理、FTS5 索引、会话管理、库发现
"""
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.database import (
    DatabaseManager,
    DatabaseMigrationError,
    DatabaseSession,
    ensure_papers_fts,
    init_arxiv_database,
    init_database,
)


class TestDatabaseManager:
    """DatabaseManager 核心功能测试"""

    def test_initialize_creates_engines(self, test_db_manager: DatabaseManager):
        """初始化后引擎非空"""
        assert len(test_db_manager.engines) >= 2
        assert "arxiv" in test_db_manager.engines
        assert "iclr" in test_db_manager.engines

    def test_get_engine(self, test_db_manager: DatabaseManager):
        """获取引擎"""
        engine = test_db_manager.get_engine("arxiv")
        assert engine is not None
        assert isinstance(engine, Engine)

    def test_get_engine_case_insensitive(self, test_db_manager: DatabaseManager):
        """库名大小写不敏感"""
        engine = test_db_manager.get_engine("ARXIV")
        assert engine is not None
        engine = test_db_manager.get_engine("Arxiv")
        assert engine is not None

    def test_get_engine_not_found(self, test_db_manager: DatabaseManager):
        """不存在的库返回 None"""
        engine = test_db_manager.get_engine("nonexistent")
        assert engine is None

    def test_get_session(self, test_db_manager: DatabaseManager):
        """获取会话"""
        session = test_db_manager.get_session("arxiv")
        assert isinstance(session, Session)
        session.close()

    def test_get_session_not_found(self, test_db_manager: DatabaseManager):
        """不存在的库抛出 ValueError"""
        with pytest.raises(ValueError, match="not found"):
            test_db_manager.get_session("nonexistent")

    def test_papers_table_exists(self, test_db_manager: DatabaseManager):
        """arxiv 库有 papers 表"""
        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='papers'")
            ).scalar()
            assert result == "papers"

    def test_fts_table_exists(self, test_db_manager: DatabaseManager):
        """FTS5 虚拟表存在"""
        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='papers_fts'")
            ).scalar()
            assert result == "papers_fts"

    def test_fts_triggers_exist(self, test_db_manager: DatabaseManager):
        """FTS5 触发器存在"""
        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            triggers = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'papers_fts_%'")
            ).fetchall()
            trigger_names = [t[0] for t in triggers]
            assert "papers_fts_ai" in trigger_names  # INSERT
            assert "papers_fts_au" in trigger_names  # UPDATE
            assert "papers_fts_ad" in trigger_names  # DELETE

    def test_global_tables_in_arxiv(self, test_db_manager: DatabaseManager):
        """arxiv 库包含全局表"""
        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert "general_phenomena" in tables
            assert "problem_solutions" in tables
            assert "theme_analysis" in tables

    def test_global_tables_not_in_other_db(self, test_db_manager: DatabaseManager):
        """非 arxiv 库不包含全局表"""
        engine = test_db_manager.get_engine("iclr")
        with engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert "general_phenomena" not in tables
            assert "problem_solutions" not in tables

    def test_get_libraries(self, test_db_manager: DatabaseManager):
        """获取库列表"""
        libs = test_db_manager.get_libraries()
        assert len(libs) >= 2
        lib_ids = [lib["id"] for lib in libs]
        assert "arxiv" in lib_ids
        assert "iclr" in lib_ids

    def test_library_metadata(self, test_db_manager: DatabaseManager):
        """库元数据结构"""
        libs = test_db_manager.get_libraries()
        for lib in libs:
            assert "id" in lib
            assert "name" in lib
            assert "file_name" in lib
            assert "paper_count" in lib
            assert "years" in lib
            assert "is_custom" in lib
            assert lib["is_custom"] is False

    def test_close_all(self, test_db_manager: DatabaseManager):
        """close_all 清空所有连接"""
        # 创建一个新的管理器测试 close
        mgr = DatabaseManager()
        arxiv_path = test_db_manager.database_paths["arxiv"]
        mgr._create_engine("test_lib", arxiv_path)
        assert len(mgr.engines) == 1
        mgr.close_all()
        assert len(mgr.engines) == 0
        assert mgr._initialized is False


class TestSchemaMigrations:
    """兼容迁移应在每一个 SQLite 库中独立记录。"""

    def test_migration_versions_are_recorded_per_library(self, tmp_path: Path):
        engine = create_engine(f"sqlite:///{tmp_path / 'library.db'}", future=True)
        init_database(engine)

        with engine.connect() as conn:
            versions = {
                row[0] for row in conn.execute(text("SELECT version FROM schema_migrations"))
            }
            errors = conn.execute(text("SELECT COUNT(*) FROM schema_migration_errors")).scalar()

        assert {"papers-base-v1", "papers-compatibility-v1"}.issubset(versions)
        assert errors == 0
        engine.dispose()

    def test_migration_failure_is_recorded_and_raised(self, tmp_path: Path):
        engine = create_engine(f"sqlite:///{tmp_path / 'broken.db'}", future=True)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE papers (id TEXT PRIMARY KEY)"))

        with pytest.raises(DatabaseMigrationError, match="papers-base-v1"):
            init_database(engine)

        with engine.connect() as conn:
            error = conn.execute(
                text("SELECT error FROM schema_migration_errors WHERE version = 'papers-base-v1'")
            ).scalar()
        assert error
        engine.dispose()


class TestDatabaseSession:
    """DatabaseSession 上下文管理器测试"""

    def test_session_commit(self, test_db_manager: DatabaseManager):
        """正常退出时自动 commit"""
        with DatabaseSession("arxiv") as session:
            session.execute(text("INSERT INTO papers (id, title) VALUES (:id, :title)"),
                            {"id": "test_sess_001", "title": "Test Paper"})

        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            result = conn.execute(text("SELECT title FROM papers WHERE id = 'test_sess_001'")).scalar()
            assert result == "Test Paper"
            # 清理
            conn.execute(text("DELETE FROM papers WHERE id = 'test_sess_001'"))
            conn.commit()

    def test_session_rollback(self, test_db_manager: DatabaseManager):
        """异常时自动 rollback"""
        with pytest.raises(RuntimeError):
            with DatabaseSession("arxiv") as session:
                session.execute(text("INSERT INTO papers (id, title) VALUES (:id, :title)"),
                                {"id": "test_sess_002", "title": "Should Rollback"})
                raise RuntimeError("Deliberate error")

        engine = test_db_manager.get_engine("arxiv")
        with engine.connect() as conn:
            result = conn.execute(text("SELECT COUNT(*) FROM papers WHERE id = 'test_sess_002'")).scalar()
            assert result == 0


class TestFTS5:
    """FTS5 全文检索测试"""

    def test_fts_insert_syncs(self, populated_db: DatabaseManager):
        """插入论文后 FTS 索引同步更新"""
        engine = populated_db.get_engine("arxiv")
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT COUNT(*) FROM papers_fts WHERE papers_fts MATCH 'attention'")
            ).scalar()
            assert result >= 1

    def test_fts_delete_syncs(self, populated_db: DatabaseManager):
        """删除论文后 FTS 索引同步更新"""
        engine = populated_db.get_engine("arxiv")
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM papers WHERE id = 'test_001'"))
            conn.commit()
            result = conn.execute(
                text("SELECT COUNT(*) FROM papers_fts WHERE papers_fts MATCH 'attention'")
            ).scalar()
            assert result == 0

    def test_fts_update_syncs(self, populated_db: DatabaseManager):
        """更新论文后 FTS 索引同步更新"""
        engine = populated_db.get_engine("arxiv")
        with engine.connect() as conn:
            conn.execute(
                text("UPDATE papers SET title = 'Updated Title Here' WHERE id = 'test_001'")
            )
            conn.commit()
            result = conn.execute(
                text("SELECT COUNT(*) FROM papers_fts WHERE papers_fts MATCH 'Updated'")
            ).scalar()
            assert result >= 1
