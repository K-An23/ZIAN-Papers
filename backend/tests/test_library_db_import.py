"""会议论文库数据库文件导入功能测试。

覆盖：
* lib_id → 数据库文件路径解析（含路径遍历防护）；
* 严格格式检查的各种失败场景（非 SQLite、缺 papers 表、缺列、类型不符、空关键字段）；
* 覆盖导入：备份原文件、替换内容、重建引擎并补齐全文索引；
* HTTP 端点：info / validate / import 的行为与错误提示。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.database import db_manager, init_database
from app.services.library_db_service import (
    InvalidLibraryIdError,
    LibraryNotFoundError,
    describe_library,
    import_database_file,
    validate_database_file,
)


# ──────────────────────────── 测试辅助 ────────────────────────────


def _make_valid_library(path: Path, papers: int = 2) -> Path:
    """生成一个结构完全正确的论文库文件（复用系统自己的初始化逻辑）。"""
    from sqlalchemy import create_engine, text

    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}", future=True)
    init_database(engine)
    if papers:
        with engine.connect() as conn:
            for index in range(papers):
                conn.execute(
                    text(
                        "INSERT INTO papers (id, title, authors, abstract, year, conference) "
                        "VALUES (:id, :title, :authors, :abstract, :year, :conference)"
                    ),
                    {
                        "id": f"ZZTEST_{index}",
                        "title": f"ZZTEST 论文标题 {index}",
                        "authors": "ZZTEST Author",
                        "abstract": "ZZTEST abstract",
                        "year": 2024,
                        "conference": "ZZTEST",
                    },
                )
            conn.commit()
    engine.dispose()
    return path


def _make_sqlite_without_papers(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE other (id TEXT)")
    conn.commit()
    conn.close()
    return path


def _make_library_with_missing_columns(path: Path) -> Path:
    """只有基础列、缺少提取/引用扩展列的旧式库文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE TABLE papers (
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
        """
    )
    conn.commit()
    conn.close()
    return path


def _error_codes(report: dict) -> set:
    return {item["code"] for item in report["errors"]}


def _warning_codes(report: dict) -> set:
    return {item["code"] for item in report["warnings"]}


# ──────────────────────────── 目标库解析 ────────────────────────────


class TestResolveTarget:
    def test_preset_library_resolves_to_db_dir(self, tmp_db_dir: Path):
        from app.services.library_db_service import resolve_library_target

        target = resolve_library_target("iclr")
        assert target.db_path.name == "iclr.db"
        assert target.is_custom is False
        assert target.display_name == "ICLR"

    @pytest.mark.parametrize("bad_id", ["../secrets", "a/b", "a\\b", "", "  ", "iclr.db"])
    def test_illegal_ids_are_rejected(self, bad_id: str):
        from app.services.library_db_service import resolve_library_target

        with pytest.raises(InvalidLibraryIdError):
            resolve_library_target(bad_id)

    def test_unknown_library_raises(self):
        from app.services.library_db_service import resolve_library_target

        with pytest.raises(LibraryNotFoundError):
            resolve_library_target("not_a_real_library")


# ──────────────────────────── 严格格式检查 ────────────────────────────


class TestValidateDatabaseFile:
    def test_system_generated_library_passes(self, tmp_path: Path):
        source = _make_valid_library(tmp_path / "src" / "good.db")
        report = validate_database_file(source)
        assert report["valid"] is True, report["errors"]
        assert report["errors"] == []
        assert report["stats"]["paper_count"] == 2
        assert report["stats"]["integrity"] == "ok"
        assert report["stats"]["missing_columns"] == []

    def test_non_sqlite_file_rejected(self, tmp_path: Path):
        bogus = tmp_path / "not_a_db.db"
        bogus.write_bytes(b"PK\x03\x04 this is a zip, not a database")
        report = validate_database_file(bogus)
        assert report["valid"] is False
        assert "NOT_SQLITE_FILE" in _error_codes(report)

    def test_empty_file_rejected(self, tmp_path: Path):
        empty = tmp_path / "empty.db"
        empty.write_bytes(b"")
        report = validate_database_file(empty)
        assert report["valid"] is False
        assert "EMPTY_FILE" in _error_codes(report)

    def test_missing_file_rejected(self, tmp_path: Path):
        report = validate_database_file(tmp_path / "nope.db")
        assert report["valid"] is False
        assert "FILE_MISSING" in _error_codes(report)

    def test_sqlite_without_papers_table_rejected(self, tmp_path: Path):
        path = _make_sqlite_without_papers(tmp_path / "other.db")
        report = validate_database_file(path)
        assert report["valid"] is False
        assert "MISSING_PAPERS_TABLE" in _error_codes(report)

    def test_missing_extension_columns_rejected(self, tmp_path: Path):
        path = _make_library_with_missing_columns(tmp_path / "old.db")
        report = validate_database_file(path)
        assert report["valid"] is False
        assert "MISSING_COLUMNS" in _error_codes(report)
        assert "extraction_status" in report["stats"]["missing_columns"]
        assert "citation_count" in report["stats"]["missing_columns"]

    def test_column_type_mismatch_rejected(self, tmp_path: Path):
        path = _make_valid_library(tmp_path / "typed.db")
        conn = sqlite3.connect(str(path))
        conn.execute("ALTER TABLE papers RENAME TO papers_old")
        conn.execute(
            "CREATE TABLE papers AS SELECT id, title, authors, abstract, pdf_url, "
            "CAST(year AS TEXT) AS year, summary, theme, published_date, conference, keywords, "
            "created_at, updated_at, extraction_status, extraction_error, metadata_json, "
            "core_question, general_phenomena, method_solutions_json, raw_summary_output, "
            "raw_method_output, manual_phenomena, manual_solutions, summary_api_profile_id, "
            "summary_provider, summary_model_name, global_sync_status, global_sync_error, "
            "global_synced_at, citation_count, influential_citation_count, doi, venue, "
            "citation_source, citation_updated_at FROM papers_old"
        )
        conn.commit()
        conn.close()

        report = validate_database_file(path)
        assert report["valid"] is False
        # CREATE TABLE AS 会丢掉主键与非空约束，至少必须命中类型不符中的 year
        assert "COLUMN_TYPE_MISMATCH" in _error_codes(report)

    def test_empty_title_and_relaxed_constraints_rejected(self, tmp_path: Path):
        path = tmp_path / "relaxed.db"
        conn = sqlite3.connect(str(path))
        conn.execute(
            """
            CREATE TABLE papers (
                id TEXT PRIMARY KEY, title TEXT, authors TEXT, abstract TEXT, pdf_url TEXT,
                year INTEGER, summary TEXT DEFAULT '', theme TEXT DEFAULT '',
                published_date TEXT, conference TEXT DEFAULT '', keywords TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                extraction_status TEXT, extraction_error TEXT, metadata_json TEXT,
                core_question TEXT, general_phenomena TEXT, method_solutions_json TEXT,
                raw_summary_output TEXT, raw_method_output TEXT, manual_phenomena TEXT,
                manual_solutions TEXT, summary_api_profile_id TEXT, summary_provider TEXT,
                summary_model_name TEXT, global_sync_status TEXT, global_sync_error TEXT,
                global_synced_at TIMESTAMP, citation_count INTEGER,
                influential_citation_count INTEGER, doi TEXT, venue TEXT,
                citation_source TEXT, citation_updated_at TIMESTAMP
            )
            """
        )
        conn.execute("INSERT INTO papers (id, title) VALUES ('ZZTEST_1', '   ')")
        conn.commit()
        conn.close()

        report = validate_database_file(path)
        assert report["valid"] is False
        codes = _error_codes(report)
        assert "TITLE_NOT_NULL_MISSING" in codes
        assert "EMPTY_TITLE_ROWS" in codes

    def test_empty_library_is_warning_not_error(self, tmp_path: Path):
        source = _make_valid_library(tmp_path / "empty_lib.db", papers=0)
        report = validate_database_file(source)
        assert report["valid"] is True
        assert "EMPTY_LIBRARY" in _warning_codes(report)

    def test_arxiv_import_requires_global_knowledge_tables(self, tmp_path: Path):
        """arxiv 库同时是全局知识库：缺全局表的 papers-only 文件必须被拒绝。"""
        source = _make_valid_library(tmp_path / "papers_only.db", papers=1)

        # 导入到普通会议库：没有问题
        assert validate_database_file(source, library_id="iclr")["valid"] is True

        # 导入到 arxiv：缺少全局表 → 拒绝
        report = validate_database_file(source, library_id="arxiv")
        assert report["valid"] is False
        assert "ARXIV_GLOBAL_TABLES_MISSING" in _error_codes(report)

        # 补上全局表后即可通过
        conn = sqlite3.connect(str(source))
        conn.execute("CREATE TABLE general_phenomena (id INTEGER PRIMARY KEY, content TEXT)")
        conn.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY, problem TEXT)")
        conn.execute("CREATE TABLE theme_analysis (id INTEGER PRIMARY KEY, theme TEXT)")
        conn.commit()
        conn.close()

        report = validate_database_file(source, library_id="arxiv")
        assert report["valid"] is True, report["errors"]


# ──────────────────────────── 覆盖导入 ────────────────────────────


class TestImportDatabaseFile:
    def test_import_replaces_file_and_backs_up(self, tmp_db_dir: Path, tmp_path: Path):
        iclr_path = tmp_db_dir / "db" / "iclr.db"
        assert iclr_path.exists(), "conftest 应当已在临时目录创建 iclr.db"

        source = _make_valid_library(tmp_path / "new_iclr.db", papers=3)
        with open(source, "rb") as handle:
            report = import_database_file("iclr", handle, file_name="new_iclr.db")

        assert report["valid"] is True, report["errors"]
        assert report["imported"] is True
        outcome = report["outcome"]
        assert outcome["engine_registered"] is True
        assert outcome["indexes_ready"] is True
        assert outcome["paper_count"] == 3

        # 原文件已备份
        assert outcome["backup_path"] is not None
        backup = Path(outcome["backup_path"])
        assert backup.exists()
        assert backup.parent.name == "backups"

        # 替换后的库可以被系统正常读取（引擎已重建）
        engine = db_manager.get_engine("iclr")
        assert engine is not None
        from sqlalchemy import text

        with engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM papers")).scalar()
            assert count == 3
            # 全文索引已补齐
            assert conn.execute(
                text("SELECT 1 FROM sqlite_master WHERE name='papers_fts'")
            ).scalar() is not None

        # 清理：把 iclr 库还原成空库，避免影响其它测试
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM papers WHERE id LIKE 'ZZTEST_%'"))
            conn.commit()

    def test_import_rejects_bad_file_without_touching_target(
        self, tmp_db_dir: Path, tmp_path: Path
    ):
        iclr_path = tmp_db_dir / "db" / "iclr.db"
        before = iclr_path.read_bytes()

        bogus = tmp_path / "bad.db"
        bogus.write_bytes(b"not a sqlite database at all")

        with open(bogus, "rb") as handle:
            report = import_database_file("iclr", handle, file_name="bad.db")

        assert report["valid"] is False
        assert report.get("imported") is not True
        assert iclr_path.read_bytes() == before

    def test_no_leftover_temp_files(self, tmp_db_dir: Path, tmp_path: Path):
        source = _make_valid_library(tmp_path / "good2.db", papers=1)
        with open(source, "rb") as handle:
            import_database_file("iclr", handle, file_name="good2.db")

        leftovers = list((tmp_db_dir / "db").glob(".upload-*"))
        assert leftovers == []


class TestCustomLibraryImport:
    """自定义库的导入路径。

    这里统一使用 ``get_library_service()`` 单例（而不是 conftest 的 ``library_service``
    fixture 新建实例），因为引擎缓存挂在实例上：只有同一个实例才能在删除时正确
    dispose 掉导入后重建的连接池，否则 Windows 上文件句柄未释放会导致删除失败。
    """

    def test_import_into_custom_library(self, tmp_path: Path):
        from app.services.library_service import get_library_service

        library_service = get_library_service()
        lib_id = library_service.create_library("ZZTEST 导入库", "ZZTEST")
        try:
            source = _make_valid_library(tmp_path / "custom_src.db", papers=2)
            with open(source, "rb") as handle:
                report = import_database_file(lib_id, handle, file_name="custom_src.db")

            assert report["valid"] is True, report["errors"]
            assert report["outcome"]["engine_registered"] is True
            assert report["outcome"]["paper_count"] == 2

            # metadata 中的计数同步刷新，且页面列表拿到的是新文件
            assert library_service.get_library(lib_id)["paper_count"] == 2
            result = library_service.get_papers(lib_id)
            assert result["total"] == 2
        finally:
            library_service.invalidate_engine(lib_id)
            library_service.delete_library(lib_id)

    def test_describe_custom_library_shows_real_path(self):
        from app.services.library_service import get_library_service

        library_service = get_library_service()
        lib_id = library_service.create_library("ZZTEST 路径库", "ZZTEST")
        try:
            info = describe_library(lib_id)
            assert info["db_path"].endswith(f"{lib_id}.db")
            assert info["is_custom"] is True
            assert info["kind_text"] == "自定义论文库"
            assert "id" in info["required_columns"]
        finally:
            library_service.invalidate_engine(lib_id)
            library_service.delete_library(lib_id)


# ──────────────────────────── HTTP 端点 ────────────────────────────


class TestLibraryDbApi:
    def test_info_returns_absolute_path(self, client: TestClient, tmp_db_dir: Path):
        response = client.get("/api/v1/library-db/iclr/info")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["library_id"] == "iclr"
        assert Path(data["db_path"]).is_absolute()
        assert data["db_path"].endswith("iclr.db")

    def test_info_unknown_library_returns_404(self, client: TestClient):
        assert client.get("/api/v1/library-db/zzz_nope/info").status_code == 404

    def test_validate_endpoint_accepts_valid_file(self, client: TestClient, tmp_path: Path):
        source = _make_valid_library(tmp_path / "api_good.db", papers=1)
        with open(source, "rb") as handle:
            response = client.post(
                "/api/v1/library-db/iclr/validate",
                files={"file": ("api_good.db", handle, "application/octet-stream")},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["data"]["valid"] is True

    def test_validate_endpoint_rejects_papers_only_arxiv_file(
        self, client: TestClient, tmp_path: Path
    ):
        source = _make_valid_library(tmp_path / "arxiv_like.db", papers=1)
        with open(source, "rb") as handle:
            response = client.post(
                "/api/v1/library-db/arxiv/validate",
                files={"file": ("arxiv_like.db", handle, "application/octet-stream")},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "ARXIV_GLOBAL_TABLES_MISSING"

    def test_validate_endpoint_reports_errors(self, client: TestClient, tmp_path: Path):
        bogus = tmp_path / "bad_upload.db"
        bogus.write_bytes(b"definitely not sqlite")
        with open(bogus, "rb") as handle:
            response = client.post(
                "/api/v1/library-db/iclr/validate",
                files={"file": ("bad_upload.db", handle, "application/octet-stream")},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is False
        assert body["data"]["valid"] is False
        assert body["data"]["errors"][0]["code"] == "NOT_SQLITE_FILE"

    def test_import_endpoint_rejects_invalid_file(self, client: TestClient, tmp_path: Path):
        bogus = tmp_path / "bad_import.db"
        bogus.write_bytes(b"still not sqlite")
        with open(bogus, "rb") as handle:
            response = client.post(
                "/api/v1/library-db/iclr/import",
                files={"file": ("bad_import.db", handle, "application/octet-stream")},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is False
        assert "格式检查未通过" in body["message"]

    def test_import_endpoint_accepts_valid_file(self, client: TestClient, tmp_path: Path):
        source = _make_valid_library(tmp_path / "import_ok.db", papers=2)
        with open(source, "rb") as handle:
            response = client.post(
                "/api/v1/library-db/iclr/import",
                files={"file": ("import_ok.db", handle, "application/octet-stream")},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True, body
        assert body["data"]["imported"] is True
        assert body["data"]["outcome"]["paper_count"] == 2

        # 导入后列表接口能读到新数据
        listing = client.get("/api/v1/papers/search?conference=iclr&page=1&size=50")
        assert listing.status_code == 200
        ids = {item["id"] for item in listing.json()["data"]["items"]}
        assert "ZZTEST_0" in ids

        # 清理导入进来的 ZZTEST 数据
        engine = db_manager.get_engine("iclr")
        from sqlalchemy import text

        with engine.connect() as conn:
            conn.execute(text("DELETE FROM papers WHERE id LIKE 'ZZTEST_%'"))
            conn.commit()
