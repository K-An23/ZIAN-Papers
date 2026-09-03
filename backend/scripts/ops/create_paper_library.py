#!/usr/bin/env python3
"""Create and validate SQLite paper libraries discoverable by ZIAN Papers."""

from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path
from typing import Sequence

REQUIRED_COLUMNS = {"id", "title"}
PAPERS_TABLE_SQL = """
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
"""


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Create or validate a paper library in backend/db."
    )
    parser.add_argument(
        "library_name",
        nargs="?",
        help="Library file name without .db, e.g. emnlp_2026.",
    )
    parser.add_argument(
        "--db-dir",
        type=Path,
        # 本文件位于 backend/scripts/ops/，parents[2] 才是 backend/
        default=Path(__file__).resolve().parents[2] / "db",
        help="Directory that stores discoverable .db files.",
    )
    parser.add_argument(
        "--validate",
        type=Path,
        help="Validate an existing database instead of creating one.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow creating indexes in an existing compatible database.",
    )
    return parser.parse_args()


def normalize_library_name(name: str) -> str:
    """Return a safe database file stem."""
    normalized = name.strip().lower()
    if normalized.endswith(".db"):
        normalized = normalized[:-3]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", normalized):
        raise ValueError(
            "库名只能包含小写字母、数字、下划线和连字符，且必须以字母或数字开头。"
        )
    return normalized


def get_columns(connection: sqlite3.Connection) -> set[str]:
    """Return column names from the papers table."""
    return {
        row[1]
        for row in connection.execute("PRAGMA table_info(papers)").fetchall()
    }


def validate_database(db_path: Path) -> tuple[bool, str]:
    """Validate that a database can be auto-discovered by the application."""
    if not db_path.is_file() or db_path.suffix != ".db":
        return False, "数据库文件不存在，或扩展名不是 .db。"

    try:
        with sqlite3.connect(db_path) as connection:
            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'papers'"
            ).fetchone()
            if not table_exists:
                return False, "缺少 papers 表。"

            missing_columns = REQUIRED_COLUMNS - get_columns(connection)
            if missing_columns:
                return False, f"papers 表缺少必要字段: {', '.join(sorted(missing_columns))}。"

            paper_count = connection.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
            years = [
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT year FROM papers "
                    "WHERE year IS NOT NULL ORDER BY year DESC"
                ).fetchall()
            ]
    except sqlite3.Error as exc:
        return False, f"无法读取 SQLite 数据库: {exc}"

    return True, f"校验通过：{paper_count} 篇论文，可用年份: {years or '无'}。"


def create_library(db_path: Path, force: bool) -> None:
    """Create the standard papers table and indexes."""
    if db_path.exists() and not force:
        is_valid, message = validate_database(db_path)
        if is_valid:
            raise FileExistsError(
                f"{db_path.name} 已存在且可用。若要补充标准索引，请使用 --force。"
            )
        raise FileExistsError(
            f"{db_path.name} 已存在但不兼容：{message} 请先处理该文件后再重试。"
        )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as connection:
        connection.execute(PAPERS_TABLE_SQL)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_papers_theme ON papers(theme)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_papers_title ON papers(title)"
        )
        connection.commit()


def main() -> int:
    """Create or validate a discoverable paper library."""
    args = parse_args()

    if args.validate:
        is_valid, message = validate_database(args.validate.resolve())
        print(message)
        return 0 if is_valid else 1

    if not args.library_name:
        raise ValueError("请提供库名，或使用 --validate 校验已有数据库。")

    library_name = normalize_library_name(args.library_name)
    db_path = (args.db_dir / f"{library_name}.db").resolve()
    create_library(db_path, args.force)
    is_valid, message = validate_database(db_path)
    if not is_valid:
        raise RuntimeError(message)

    print(f"论文库已创建: {db_path}")
    print(message)
    print("重启后端后，前端会议页会自动显示该论文库。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
