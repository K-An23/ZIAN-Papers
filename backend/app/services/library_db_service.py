"""会议论文库数据库文件导入服务。

背景
----
系统里每个论文库都是一个独立的 SQLite 文件：

* 预设会议库（iclr / neurips / icml / aaai / cvpr / iccv / eccv / colm / acl / arxiv）
  → ``backend/db/<lib_id>.db``
* 自定义论文库（📚 标签）
  → ``backend/db/custom_libraries/<lib_id>.db``

本模块负责在页面上直接上传一个 ``.db`` 文件并导入为指定会议库的数据库：

1. :func:`resolve_library_target` 把 lib_id 解析成真实文件路径（并拒绝路径遍历字符）；
2. :func:`validate_database_file` 对上传文件做**严格**格式检查——必须是合法 SQLite、
   必须存在结构完整（表结构 + 列类型 + 主键/非空约束）的 ``papers`` 表、且关键字段
   不允许存在空值；检查结果以结构化报告返回，绝不静默修补；
3. :func:`commit_import` 仅在检查全部通过后才覆盖替换目标文件，替换前自动备份原文件，
   随后重建数据库引擎并补齐索引 / FTS 全文索引。

严格检查意味着：只要是本系统自己导出的库文件（表结构由 ``app.core.database.INIT_SQL``
定义）一定能通过；而缺列、列类型不符、缺 papers 表、文件不是 SQLite 等情况都会给出
明确的错误提示，且不会改动任何现有数据。
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

from app.config import DB_DIR, settings
from app.core.database import INIT_SQL, db_manager, init_database
from app.logging_config import get_logger
from app.services.library_service import get_library_service

logger = get_logger(__name__)

# lib_id 会被拼进文件路径，必须做白名单校验，杜绝 "../" 之类的路径遍历。
_LIB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")

# SQLite 文件头（前 16 字节），用于在打开连接前就快速识别非 SQLite 文件。
_SQLITE_HEADER = b"SQLite format 3\x00"

# 单个备份库最多保留的历史版本数；超出后按时间从旧到新删除。
_MAX_BACKUPS_PER_LIBRARY = 10

# 上传文件体积上限（4 GiB）。上传内容由 FastAPI 落到临时文件，超限直接拒绝，
# 避免把磁盘写满。
_MAX_UPLOAD_BYTES = 4 * 1024 ** 3

# 完整性检查上限：quick_check 会全表扫描，超大库上耗时可能达到分钟级，
# 超过该体积时跳过完整性检查并给出提示（结构检查仍然照常执行）。
_INTEGRITY_CHECK_MAX_BYTES = 1024 ** 3

# 上传的临时文件名前缀：写成隐藏的 .tmp 文件，避免被 debug 时的目录浏览当成数据库。
_UPLOAD_TMP_PREFIX = ".upload-"

# arxiv 库不只是论文库，它同时是系统的全局知识库（实验现象 / 问题解决方案 /
# 主题分析）。导入 arxiv 库时这三张表必须存在，否则全局知识页会瞬间变空。
_ARXIV_GLOBAL_TABLES = ("general_phenomena", "problem_solutions", "theme_analysis")


class LibraryDbError(Exception):
    """库文件导入相关的可预期错误基类。"""


class InvalidLibraryIdError(LibraryDbError):
    """lib_id 含非法字符。"""


class LibraryNotFoundError(LibraryDbError):
    """lib_id 既不是预设会议库也不是已登记的自定义库。"""


@dataclass(frozen=True)
class LibraryDbTarget:
    """一个论文库对应的数据库文件目标信息。"""

    library_id: str
    display_name: str
    db_path: Path
    is_custom: bool

    @property
    def backup_dir(self) -> Path:
        return DB_DIR / "backups"


@dataclass(frozen=True)
class ExpectedColumn:
    """papers 表的期望列定义（由 INIT_SQL 派生，避免与迁移逻辑脱钩）。"""

    name: str
    declared_type: str
    affinity: str
    primary_key: bool
    not_null: bool


def sqlite_affinity(declared_type: Optional[str]) -> str:
    """按 SQLite 官方规则计算声明类型的「类型亲和性」。

    使用亲和性而不是字面比较，是为了让 ``VARCHAR(64)`` / ``TEXT``、
    ``INT`` / ``INTEGER``、``DATETIME`` / ``TIMESTAMP`` 这类等价写法都能通过，
    同时仍能拦住 ``year TEXT`` 这种真正的类型错误。
    """
    text = (declared_type or "").upper()
    if "INT" in text:
        return "INTEGER"
    if any(token in text for token in ("CHAR", "CLOB", "TEXT")):
        return "TEXT"
    if not text or "BLOB" in text:
        return "BLOB"
    if any(token in text for token in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    return "NUMERIC"


def _split_sql_list(body: str) -> List[str]:
    """按顶层逗号切分 SQL 括号内的定义列表（忽略嵌套括号里的逗号）。"""
    items: List[str] = []
    depth = 0
    current: List[str] = []
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    if current:
        items.append("".join(current))
    return [item.strip() for item in items if item.strip()]


_CREATE_PAPERS_PATTERN = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+papers\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_ALTER_ADD_COLUMN_PATTERN = re.compile(
    r"ALTER\s+TABLE\s+papers\s+ADD\s+COLUMN\s+([A-Za-z_][A-Za-z0-9_]*)\s+([A-Za-z]+)",
    re.IGNORECASE,
)
_CONSTRAINT_KEYWORDS = ("PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "CONSTRAINT")


def expected_papers_columns() -> Dict[str, ExpectedColumn]:
    """从 ``app.core.database.INIT_SQL`` 派生出 papers 表的完整期望列定义。

    这样只要迁移逻辑新增列，格式检查的期望值会自动同步，不会出现
    「系统能用的库文件被判为格式错误」的漂移问题。
    """
    columns: Dict[str, ExpectedColumn] = {}

    create_statement = INIT_SQL["papers"][0]
    match = _CREATE_PAPERS_PATTERN.search(create_statement)
    if not match:
        raise RuntimeError("无法从 INIT_SQL 解析 papers 建表语句，格式检查无法初始化")

    for item in _split_sql_list(match.group(1)):
        tokens = item.split()
        if not tokens:
            continue
        if tokens[0].upper() in _CONSTRAINT_KEYWORDS:
            continue
        name = tokens[0].strip('"')
        declared_type = tokens[1] if len(tokens) > 1 else ""
        upper = item.upper()
        columns[name] = ExpectedColumn(
            name=name,
            declared_type=declared_type,
            affinity=sqlite_affinity(declared_type),
            primary_key="PRIMARY KEY" in upper,
            not_null="NOT NULL" in upper,
        )

    for group in ("extraction_fields", "citation_fields"):
        for statement in INIT_SQL.get(group, []):
            alter_match = _ALTER_ADD_COLUMN_PATTERN.search(statement)
            if not alter_match:
                continue
            name = alter_match.group(1)
            declared_type = alter_match.group(2)
            columns[name] = ExpectedColumn(
                name=name,
                declared_type=declared_type,
                affinity=sqlite_affinity(declared_type),
                primary_key=False,
                not_null=False,
            )

    return columns


_EXPECTED_COLUMNS_CACHE: Optional[Dict[str, ExpectedColumn]] = None


def _expected_columns() -> Dict[str, ExpectedColumn]:
    global _EXPECTED_COLUMNS_CACHE
    if _EXPECTED_COLUMNS_CACHE is None:
        _EXPECTED_COLUMNS_CACHE = expected_papers_columns()
    return _EXPECTED_COLUMNS_CACHE


def _preset_library_path(library_id: str) -> Optional[Path]:
    """取预设会议库的数据库文件路径；不是预设库时返回 None。"""
    field_name = f"{library_id.lower()}_path"
    model_fields = getattr(type(settings.database), "model_fields", {})
    if field_name not in model_fields:
        return None
    return Path(getattr(settings.database, field_name))


def resolve_library_target(lib_id: str) -> LibraryDbTarget:
    """把 lib_id 解析为对应的数据库文件路径。

    非法字符 → :class:`InvalidLibraryIdError`；既非预设会议库、也未登记为自定义库
    → :class:`LibraryNotFoundError`。
    """
    candidate = (lib_id or "").strip()
    if not candidate or not _LIB_ID_PATTERN.match(candidate):
        raise InvalidLibraryIdError(f"非法的论文库标识: {lib_id!r}")

    library_service = get_library_service()
    custom = library_service.get_library(candidate)
    if custom:
        return LibraryDbTarget(
            library_id=candidate,
            display_name=custom.get("name") or candidate,
            db_path=Path(settings.database.custom_libs_dir) / f"{candidate}.db",
            is_custom=True,
        )

    preset_path = _preset_library_path(candidate)
    if preset_path is not None:
        name = "arXiv" if candidate.lower() == "arxiv" else candidate.upper()
        return LibraryDbTarget(
            library_id=candidate.lower(),
            display_name=name,
            db_path=preset_path,
            is_custom=False,
        )

    raise LibraryNotFoundError(f"论文库不存在: {lib_id}")


def _count_papers(db_path: Path) -> Optional[int]:
    """读取某库当前的论文条数；文件不存在或不可读时返回 None。"""
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return int(conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0])
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - 展示用信息，读不到就返回 None
        logger.warning("读取论文库条数失败 [%s]: %s", db_path.name, exc)
        return None


def describe_library(lib_id: str) -> Dict[str, Any]:
    """返回导入弹窗需要的目标库信息（名称、类型、绝对路径、当前条数）。"""
    target = resolve_library_target(lib_id)
    expected = _expected_columns()
    return {
        "library_id": target.library_id,
        "display_name": target.display_name,
        "is_custom": target.is_custom,
        "kind_text": "自定义论文库" if target.is_custom else "预设会议库",
        "db_path": str(target.db_path),
        "db_file_name": target.db_path.name,
        "db_exists": target.db_path.exists(),
        "db_size_bytes": target.db_path.stat().st_size if target.db_path.exists() else 0,
        "paper_count": _count_papers(target.db_path),
        "backup_dir": str(target.backup_dir),
        "required_columns": sorted(expected.keys()),
        "required_column_count": len(expected),
    }


def stage_upload(target: LibraryDbTarget, upload: BinaryIO) -> Path:
    """把上传内容流式写入目标库同目录下的临时文件。

    放在目标同目录是为了让最终的 ``Path.replace`` 成为同分区的原子替换。
    """
    target.db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.db_path.parent / (
        f"{_UPLOAD_TMP_PREFIX}{target.library_id}-{uuid.uuid4().hex[:8]}.tmp"
    )
    with open(tmp_path, "wb") as destination:
        shutil.copyfileobj(upload, destination, length=1024 * 1024)
    return tmp_path


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


def _error(code: str, message: str) -> Dict[str, str]:
    return {"code": code, "message": message}


def _warning(code: str, message: str) -> Dict[str, str]:
    return {"code": code, "message": message}


def _read_papers_schema(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """读取 papers 表的列定义：{列名: {type, notnull, pk}}。"""
    schema: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute("PRAGMA table_info(papers)").fetchall():
        # PRAGMA table_info 的列顺序：cid, name, type, notnull, dflt_value, pk
        schema[row[1]] = {
            "declared_type": row[2] or "",
            "affinity": sqlite_affinity(row[2]),
            "not_null": bool(row[3]),
            "primary_key": bool(row[5]),
        }
    return schema


def _check_table_existence(conn: sqlite3.Connection) -> Tuple[bool, str, List[Dict[str, str]]]:
    """确认 papers 表以普通表形式存在。"""
    row = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = 'papers'"
    ).fetchone()
    if row is None:
        return False, "missing", [
            _error(
                "MISSING_PAPERS_TABLE",
                "文件中不存在 papers 表：这不是本系统的论文库数据库（论文库必须包含 papers 表）。",
            )
        ]
    if row[0] != "table":
        return False, f"wrong_type:{row[0]}", [
            _error(
                "PAPERS_NOT_A_TABLE",
                f"papers 存在但类型是 {row[0]}，不是普通数据表，无法作为论文库使用。",
            )
        ]
    return True, "ok", []


def _check_columns(
    actual: Dict[str, Dict[str, Any]],
) -> Tuple[List[str], List[str], List[Dict[str, str]], List[Dict[str, str]]]:
    """比对实际列与期望列，返回 (缺失列, 多余列, 错误, 警告)。"""
    expected = _expected_columns()
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    missing = [name for name in expected if name not in actual]
    extra = [name for name in actual if name not in expected]

    if missing:
        shown = "、".join(missing[:12]) + ("…" if len(missing) > 12 else "")
        errors.append(
            _error(
                "MISSING_COLUMNS",
                f"papers 表缺少 {len(missing)} 个必需列：{shown}。"
                "该文件不是完整格式的论文库数据库（本系统不会自动补列，请使用结构正确的库文件）。",
            )
        )

    type_mismatches: List[str] = []
    for name, spec in expected.items():
        if name not in actual:
            continue
        actual_affinity = actual[name]["affinity"]
        if actual_affinity != spec.affinity:
            type_mismatches.append(
                f"{name}（期望 {spec.declared_type}/{spec.affinity}，实际 "
                f"{actual[name]['declared_type'] or '未声明'}/{actual_affinity}）"
            )
    if type_mismatches:
        errors.append(
            _error(
                "COLUMN_TYPE_MISMATCH",
                f"以下列的数据类型与系统要求不一致：{'；'.join(type_mismatches[:8])}"
                + ("…" if len(type_mismatches) > 8 else ""),
            )
        )

    id_spec = expected.get("id")
    if id_spec and id_spec.name in actual and not actual["id"]["primary_key"]:
        errors.append(
            _error(
                "ID_NOT_PRIMARY_KEY",
                "id 列不是主键：论文库要求 id 为主键以保证论文唯一性。",
            )
        )

    title_spec = expected.get("title")
    if title_spec and title_spec.name in actual and not actual["title"]["not_null"]:
        errors.append(
            _error(
                "TITLE_NOT_NULL_MISSING",
                "title 列缺少 NOT NULL 约束：论文库要求标题必填。",
            )
        )

    if extra:
        shown = "、".join(extra[:12]) + ("…" if len(extra) > 12 else "")
        warnings.append(
            _warning("EXTRA_COLUMNS", f"文件包含 {len(extra)} 个系统未定义的额外列，将原样保留：{shown}")
        )

    return missing, extra, errors, warnings


def _collect_stats(
    conn: sqlite3.Connection,
    actual: Dict[str, Dict[str, Any]],
    db_path: Path,
) -> Dict[str, Any]:
    """采集数据层面的统计与数据质量检查，返回 {stats, errors, warnings}。"""
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    paper_count = int(conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0])

    empty_id_rows = 0
    empty_title_rows = 0
    if "id" in actual:
        empty_id_rows = int(
            conn.execute(
                "SELECT COUNT(*) FROM papers WHERE id IS NULL OR TRIM(CAST(id AS TEXT)) = ''"
            ).fetchone()[0]
        )
    if "title" in actual:
        empty_title_rows = int(
            conn.execute(
                "SELECT COUNT(*) FROM papers WHERE title IS NULL OR TRIM(CAST(title AS TEXT)) = ''"
            ).fetchone()[0]
        )

    if empty_id_rows:
        errors.append(
            _error(
                "EMPTY_ID_ROWS",
                f"有 {empty_id_rows} 条记录的 id 为空：论文 id 是唯一标识，不允许为空。",
            )
        )
    if empty_title_rows:
        errors.append(
            _error(
                "EMPTY_TITLE_ROWS",
                f"有 {empty_title_rows} 条记录的 title 为空：论文标题必填，不允许为空。",
            )
        )

    null_year_rows = 0
    years: List[int] = []
    if "year" in actual:
        null_year_rows = int(
            conn.execute("SELECT COUNT(*) FROM papers WHERE year IS NULL").fetchone()[0]
        )
        years = [
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT year FROM papers WHERE year IS NOT NULL ORDER BY year DESC"
            ).fetchall()
            if isinstance(row[0], int)
        ]
        if null_year_rows:
            warnings.append(
                _warning("NULL_YEAR_ROWS", f"有 {null_year_rows} 条记录没有年份，年份筛选时不会出现。")
            )

    if paper_count == 0:
        warnings.append(
            _warning("EMPTY_LIBRARY", "文件中的 papers 表没有任何记录：导入后该库会是空的。")
        )

    integrity = "skipped"
    file_size = db_path.stat().st_size if db_path.exists() else 0
    if file_size <= _INTEGRITY_CHECK_MAX_BYTES:
        try:
            result = conn.execute("PRAGMA quick_check").fetchone()
            integrity = "ok" if result and str(result[0]).lower() == "ok" else "failed"
        except sqlite3.DatabaseError as exc:
            integrity = "failed"
            errors.append(_error("INTEGRITY_CHECK_FAILED", f"数据库完整性检查出错：{exc}"))
        if integrity == "failed" and not any(
            item["code"] == "INTEGRITY_CHECK_FAILED" for item in errors
        ):
            errors.append(
                _error("INTEGRITY_CHECK_FAILED", "数据库完整性检查未通过：文件已损坏，请重新导出。")
            )
    else:
        warnings.append(
            _warning(
                "INTEGRITY_CHECK_SKIPPED",
                f"文件超过 {_human_size(_INTEGRITY_CHECK_MAX_BYTES)}，已跳过完整性检查（结构检查正常执行）。",
            )
        )

    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'papers_fts'"
    ).fetchone():
        warnings.append(
            _warning("MISSING_FTS_INDEX", "文件没有 papers_fts 全文索引，导入后系统会自动重建。")
        )

    stats = {
        "paper_count": paper_count,
        "distinct_years": years[:50],
        "empty_id_rows": empty_id_rows,
        "empty_title_rows": empty_title_rows,
        "null_year_rows": null_year_rows,
        "integrity": integrity,
        "file_size_bytes": file_size,
    }
    return {"stats": stats, "errors": errors, "warnings": warnings}


def validate_database_file(
    db_path: Path, file_name: Optional[str] = None, library_id: Optional[str] = None
) -> Dict[str, Any]:
    """对上传/暂存的数据库文件执行严格格式检查，返回结构化报告。

    报告结构::

        {
          "valid": bool,
          "errors":   [{"code": ..., "message": ...}],
          "warnings": [{"code": ..., "message": ...}],
          "stats": {...},
        }

    ``library_id`` 用于库特有的额外校验（目前只有 arxiv：它同时是全局知识库，
    缺少全局表会被判定为不合格）。

    本函数只读，不会修改被检查的文件。
    """
    display_name = file_name or db_path.name
    report: Dict[str, Any] = {
        "valid": False,
        "file_name": display_name,
        "errors": [],
        "warnings": [],
        "stats": {
            "file_size_bytes": db_path.stat().st_size if db_path.exists() else 0,
            "file_size_text": "",
            "paper_count": 0,
            "columns": {"matched": 0, "expected": len(_expected_columns())},
            "missing_columns": [],
            "extra_columns": [],
            "distinct_years": [],
            "integrity": "skipped",
        },
    }

    if not db_path.exists():
        report["errors"].append(_error("FILE_MISSING", "上传的文件不存在或已被清理，请重新选择。"))
        return report

    file_size = db_path.stat().st_size
    report["stats"]["file_size_text"] = _human_size(file_size)

    if file_size == 0:
        report["errors"].append(_error("EMPTY_FILE", "文件大小为 0 字节，不是有效的数据库文件。"))
        return report
    if file_size > _MAX_UPLOAD_BYTES:
        report["errors"].append(
            _error(
                "FILE_TOO_LARGE",
                f"文件大小 {_human_size(file_size)} 超过上限 {_human_size(_MAX_UPLOAD_BYTES)}。",
            )
        )
        return report

    with open(db_path, "rb") as handle:
        header = handle.read(len(_SQLITE_HEADER))
    if header != _SQLITE_HEADER:
        report["errors"].append(
            _error(
                "NOT_SQLITE_FILE",
                "文件头不是 SQLite 格式（应为 'SQLite format 3'）：请确认上传的是 .db 数据库文件，"
                "而不是压缩包、Excel 或 CSV 文件。",
            )
        )
        return report

    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        report["errors"].append(_error("CANNOT_OPEN", f"无法打开数据库文件：{exc}"))
        return report

    try:
        ok, _, errors = _check_table_existence(conn)
        report["errors"].extend(errors)
        if not ok:
            return report

        if (library_id or "").lower() == "arxiv":
            existing_tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            missing_global = [name for name in _ARXIV_GLOBAL_TABLES if name not in existing_tables]
            if missing_global:
                report["errors"].append(
                    _error(
                        "ARXIV_GLOBAL_TABLES_MISSING",
                        "arxiv 库同时保存系统全局知识（实验现象 / 问题解决方案 / 主题分析），"
                        f"但该文件缺少全局表：{'、'.join(missing_global)}。"
                        "直接导入会让全局知识页变空，因此被拒绝；请改用完整的 arxiv 库文件。",
                    )
                )
            report["stats"]["arxiv_global_tables_ok"] = not missing_global

        actual = _read_papers_schema(conn)
        missing, extra, column_errors, column_warnings = _check_columns(actual)
        report["errors"].extend(column_errors)
        report["warnings"].extend(column_warnings)
        report["stats"]["columns"]["matched"] = len(_expected_columns()) - len(missing)
        report["stats"]["missing_columns"] = missing
        report["stats"]["extra_columns"] = extra

        # 数据层面的检查（空 id / 空 title / 年份缺失）不依赖扩展列，即使表结构不完整
        # 也要跑一遍，这样用户能一次性看到「结构不对」和「数据不对」两类问题。
        # _collect_stats 内部对每个列都做了存在性判断，缺列时不会抛 SQL 错误。
        collected = _collect_stats(conn, actual, db_path)
        report["stats"].update(collected["stats"])
        report["errors"].extend(collected["errors"])
        report["warnings"].extend(collected["warnings"])
    except sqlite3.DatabaseError as exc:
        report["errors"].append(
            _error("DATABASE_CORRUPTED", f"数据库文件无法读取或已损坏：{exc}")
        )
        return report
    finally:
        conn.close()

    report["valid"] = not report["errors"]
    return report


def _prune_backups(backup_dir: Path, library_id: str) -> None:
    """只保留最近若干份备份，避免长期导入把磁盘占满。"""
    backups = sorted(
        backup_dir.glob(f"{library_id}.*.db"), key=lambda item: item.name, reverse=True
    )
    for stale in backups[_MAX_BACKUPS_PER_LIBRARY:]:
        try:
            stale.unlink()
        except OSError as exc:
            logger.warning("清理旧备份失败 [%s]: %s", stale, exc)


def _backup_existing(target: LibraryDbTarget) -> Optional[Path]:
    """把现有库文件复制到备份目录，返回备份文件路径（原文件不存在时返回 None）。"""
    if not target.db_path.exists():
        return None
    backup_dir = target.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = backup_dir / f"{target.library_id}.{timestamp}.db"
    shutil.copy2(target.db_path, backup_path)
    _prune_backups(backup_dir, target.library_id)
    logger.info("已备份论文库文件: %s -> %s", target.db_path.name, backup_path.name)
    return backup_path


def _reload_library(target: LibraryDbTarget) -> Dict[str, Any]:
    """替换完成后重建引擎、补齐索引与 FTS，并刷新自定义库的论文计数。

    预设会议库由 ``db_manager`` 统一管理（引擎 + 迁移 + FTS）；
    自定义库走 ``library_service`` 的独立引擎缓存，需要在这里显式跑一次
    ``init_database`` 才能补上索引与全文索引。
    """
    library_service = get_library_service()
    result: Dict[str, Any] = {
        "engine_registered": False,
        "indexes_ready": False,
        "paper_count": 0,
    }

    if target.is_custom:
        library_service.invalidate_engine(target.library_id)
        engine = library_service.get_engine(target.library_id)
        if engine is not None:
            result["engine_registered"] = True
            try:
                init_database(engine)
                result["indexes_ready"] = True
            except Exception as exc:  # noqa: BLE001 - 迁移失败不回滚已导入的数据，仅提示
                logger.warning("自定义库导入后初始化索引失败 [%s]: %s", target.library_id, exc)
    else:
        engine = db_manager.reload_library(target.library_id)
        if engine is not None:
            result["engine_registered"] = True
            result["indexes_ready"] = db_manager.library_has_fts(target.library_id)

    count = _count_papers(target.db_path)
    result["paper_count"] = count if count is not None else 0

    if target.is_custom:
        library_service.refresh_paper_count(target.library_id)
    return result


def commit_import(target: LibraryDbTarget, staged_path: Path) -> Dict[str, Any]:
    """校验通过后覆盖替换目标库文件。

    步骤：释放旧引擎句柄 → 备份旧文件 → 原子替换 → 重建引擎与索引。
    调用方必须已经用 :func:`validate_database_file` 确认过 ``valid=True``。
    """
    backup_path = _backup_existing(target)

    # 先把旧库的引擎句柄全部释放，否则 Windows 上文件被占用无法替换。
    get_library_service().invalidate_engine(target.library_id)
    db_manager.detach_library(target.library_id)

    # 旧库可能残留 WAL / SHM 边车文件；它们属于旧数据库，必须一并清理，
    # 否则会和替换进来的新文件错配，导致数据库看起来损坏。
    for suffix in ("-wal", "-shm"):
        sidecar = target.db_path.with_name(target.db_path.name + suffix)
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError as exc:
                logger.warning("清理 WAL 边车文件失败 [%s]: %s", sidecar, exc)

    target.db_path.parent.mkdir(parents=True, exist_ok=True)
    staged_path.replace(target.db_path)

    reload_info = _reload_library(target)
    logger.info(
        "导入论文库数据库成功: %s -> %s (%s 篇论文)",
        target.library_id,
        target.db_path,
        reload_info["paper_count"],
    )
    return {
        "db_path": str(target.db_path),
        "backup_path": str(backup_path) if backup_path else None,
        **reload_info,
    }


def import_database_file(
    lib_id: str, upload: BinaryIO, file_name: Optional[str] = None
) -> Dict[str, Any]:
    """完整导入流程：写临时文件 → 严格校验 → 通过则覆盖导入，否则返回失败报告。"""
    target = resolve_library_target(lib_id)
    staged_path = stage_upload(target, upload)
    try:
        report = validate_database_file(
            staged_path, file_name=file_name, library_id=target.library_id
        )
        report["target"] = {
            "library_id": target.library_id,
            "display_name": target.display_name,
            "is_custom": target.is_custom,
            "db_path": str(target.db_path),
        }
        if not report["valid"]:
            return report

        outcome = commit_import(target, staged_path)
        report["imported"] = True
        report["outcome"] = outcome
        return report
    finally:
        if staged_path.exists():
            try:
                staged_path.unlink()
            except OSError as exc:
                logger.warning("清理上传临时文件失败 [%s]: %s", staged_path, exc)
