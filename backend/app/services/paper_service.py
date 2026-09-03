"""
论文服务层
处理论文相关的业务逻辑
"""
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import settings
from app.core.database import DatabaseSession, db_manager
from app.core.theme_tags import split_themes, theme_match_param, theme_match_sql
from app.exceptions import DatabaseException, NotFoundException, ValidationException
from app.logging_config import get_logger
from app.services.vector_search_service import get_vector_search_service
from app.models.paper import (
    Paper,
    PaperCreate,
    PaperListItem,
    PaperSearchParams,
    PaperStatistics,
    PaperUpdate,
)

logger = get_logger(__name__)


class PaperService:
    """论文服务"""

    def __init__(self) -> None:
        self.db_manager = db_manager

    def _row_to_paper(
        self, row: Any, source_db: str = "", source_lib: str = ""
    ) -> Paper:
        """将数据库行转换为 Paper 模型"""
        data = dict(row._mapping)
        paper = Paper.model_validate(data)
        paper.source_db = source_db
        paper.source_lib = source_lib
        return paper

    def _row_to_list_item(
        self, row: Any, source_db: str = "", display_conf: str = ""
    ) -> PaperListItem:
        """将数据库行转换为 PaperListItem"""
        data = dict(row._mapping)
        item = PaperListItem.model_validate(data)
        item.source_db = source_db
        item.display_conf = display_conf
        return item

    def _build_filter_clause(
        self, params: PaperSearchParams, columns: List[str], table: str = "p",
    ) -> Tuple[str, Dict[str, Any]]:
        """构建与搜索实现无关的结构化筛选条件。"""
        conditions = ["1=1"]
        sql_params: Dict[str, Any] = {}
        if params.year:
            conditions.append(f"{table}.year = :year")
            sql_params["year"] = params.year
        if params.theme:
            # theme 字段为分隔符多值存储（如 "A|B"），用哨兵包裹匹配避免前缀误伤
            # （"记忆安全" 不应命中 "记忆安全评测"），同时能命中跨主题论文。
            conditions.append(theme_match_sql(f"{table}.theme", "theme"))
            sql_params["theme"] = theme_match_param(params.theme)
        if params.has_summary is not None:
            operator = "!=" if params.has_summary else "="
            conditions.append(f"COALESCE({table}.summary, '') {operator} ''")
        if params.has_theme is not None:
            operator = "!=" if params.has_theme else "="
            conditions.append(f"COALESCE({table}.theme, '') {operator} ''")
        return " AND ".join(conditions), sql_params

    def _build_fts_query(self, query: str) -> Optional[str]:
        """将非引号部分的自然语言安全转换为 FTS5 AND 查询。

        引号内内容保持既有的“标题精确匹配”语义，由查询方法单独添加过滤条件。
        """
        _, remaining = self._extract_quoted_strings(query)
        terms = re.findall(r"[\w]+", remaining, flags=re.UNICODE)
        # 用短语字面量包裹每个词，避免 OR / NOT / NEAR 等 FTS5 保留字被解释成操作符。
        return " AND ".join(f'"{term}"' for term in terms) if terms else None

    @staticmethod
    def _result_fields(columns: List[str], table: str = "p") -> str:
        fields = ["id", "title", "authors", "abstract", "pdf_url", "year", "summary", "theme"]
        if "published_date" in columns:
            fields.append("published_date")
        if "conference" in columns:
            fields.append("conference")
        # 引用数和创建时间用于前端排序（sort_by=citations/recent）
        if "citation_count" in columns:
            fields.append("citation_count")
        if "created_at" in columns:
            fields.append("created_at")
        return ", ".join(f"{table}.{field}" for field in fields)

    def _search_with_fts(
        self, conn: Any, params: PaperSearchParams, columns: List[str], limit: int,
    ) -> Tuple[int, List[Any]]:
        """使用 FTS5 和加权 BM25 搜索；调用方负责在失败时降级。"""
        query = self._build_fts_query(params.q or "")
        if not query:
            raise ValueError("FTS query is empty")
        where_clause, sql_params = self._build_filter_clause(params, columns)
        quoted, _ = self._extract_quoted_strings(params.q or "")
        if quoted:
            exact_conditions = []
            for index, title in enumerate(quoted):
                key = f"title_{index}"
                exact_conditions.append(f"p.title = :{key}")
                sql_params[key] = title.strip()
            where_clause += " AND (" + " OR ".join(exact_conditions) + ")"
        sql_params["fts_query"] = query
        fields = self._result_fields(columns)
        source = "papers_fts JOIN papers p ON p.rowid = papers_fts.rowid"
        count_sql = f"SELECT COUNT(*) FROM {source} WHERE papers_fts MATCH :fts_query AND {where_clause}"
        total = conn.execute(text(count_sql), sql_params).scalar() or 0
        sql_params["limit"] = limit
        rows = conn.execute(text(f"""
            SELECT {fields}, -bm25(papers_fts, 10.0, 3.0, 1.0) AS search_score
            FROM {source}
            WHERE papers_fts MATCH :fts_query AND {where_clause}
            ORDER BY search_score DESC, p.year DESC, p.id
            LIMIT :limit
        """), sql_params).fetchall()
        return total, rows

    def _search_with_like(
        self, conn: Any, params: PaperSearchParams, columns: List[str], limit: int,
    ) -> Tuple[int, List[Any]]:
        """FTS5 不可用时的兼容降级：多字段 AND 检索及相关性排序。"""
        where_clause, sql_params = self._build_filter_clause(params, columns)
        quoted, remaining = self._extract_quoted_strings(params.q or "")
        title_conditions: List[str] = []
        keyword_conditions: List[str] = []
        score_parts: List[str] = []
        for index, title in enumerate(quoted):
            key = f"title_{index}"
            title_conditions.append(f"p.title = :{key}")
            sql_params[key] = title.strip()
            score_parts.append(f"CASE WHEN p.title = :{key} THEN 30 ELSE 0 END")
        searchable = ["title", "abstract"] + (["keywords"] if "keywords" in columns else [])
        for index, keyword in enumerate(re.findall(r"[\w]+", remaining, flags=re.UNICODE)):
            key = f"kw_{index}"
            sql_params[key] = f"%{keyword.lower()}%"
            fields = [f"LOWER(COALESCE(p.{field}, '')) LIKE :{key}" for field in searchable]
            keyword_conditions.append("(" + " OR ".join(fields) + ")")
            score_parts.extend([
                f"CASE WHEN LOWER(COALESCE(p.title, '')) LIKE :{key} THEN 10 ELSE 0 END",
                f"CASE WHEN LOWER(COALESCE(p.abstract, '')) LIKE :{key} THEN 3 ELSE 0 END",
            ])
        query_conditions = []
        if title_conditions:
            query_conditions.append("(" + " OR ".join(title_conditions) + ")")
        if keyword_conditions:
            query_conditions.append("(" + " AND ".join(keyword_conditions) + ")")
        if query_conditions:
            where_clause += " AND " + " AND ".join(query_conditions)
        fields = self._result_fields(columns)
        score_sql = " + ".join(score_parts) if score_parts else "0"
        count_sql = f"SELECT COUNT(*) FROM papers p WHERE {where_clause}"
        total = conn.execute(text(count_sql), sql_params).scalar() or 0
        sql_params["limit"] = limit
        rows = conn.execute(text(f"""
            SELECT {fields}, ({score_sql}) AS search_score
            FROM papers p WHERE {where_clause}
            ORDER BY search_score DESC, p.year DESC, p.id LIMIT :limit
        """), sql_params).fetchall()
        return total, rows

    def _extract_quoted_strings(self, text_str: str) -> Tuple[List[str], str]:
        """提取引号括住的字符串"""
        import re

        # 匹配英文和中文引号
        pattern = r'[""]([^""]+)[""]'
        matches = re.findall(pattern, text_str)

        # 移除引号内容获取剩余文本
        remaining = re.sub(pattern, "", text_str)
        remaining = re.sub(r"[,;]+", " ", remaining).strip()

        return matches, remaining

    def search_papers(
        self, params: PaperSearchParams
    ) -> Tuple[int, List[PaperListItem]]:
        """搜索论文"""
        all_papers: List[Tuple[float, PaperListItem]] = []
        total = 0

        # 确定要搜索的数据库
        if params.conference and params.conference != "all":
            dbs_to_search = [params.conference.lower()]
        else:
            dbs_to_search = list(self.db_manager.engines.keys())

        # 多库检索时先从每个库取足够的候选记录，再统一排序、分页。
        # 单库场景也采用相同策略，确保 total 与当前页数据相互独立。
        result_limit = max(params.offset + params.size, 100) if params.q else params.offset + params.size

        for db_name in dbs_to_search:
            engine = self.db_manager.get_engine(db_name)
            if not engine:
                continue

            try:
                with engine.connect() as conn:
                    # 获取表结构
                    result = conn.execute(
                        text("PRAGMA table_info(papers)")
                    ).fetchall()
                    columns = [row[1] for row in result]

                    # FTS5 是主路径：提供词干还原、短语匹配和 BM25 相关性排序。
                    # FTS 表尚未建立或 SQLite 不支持 FTS5 时，自动降级到多字段 LIKE 搜索。
                    if params.q and self._build_fts_query(params.q):
                        try:
                            db_total, rows = self._search_with_fts(
                                conn, params, columns, result_limit
                            )
                        except Exception as exc:
                            logger.warning(
                                "FTS search failed for {}; falling back to LIKE: {}", db_name, exc
                            )
                            db_total, rows = self._search_with_like(
                                conn, params, columns, result_limit
                            )
                    else:
                        db_total, rows = self._search_with_like(
                            conn, params, columns, result_limit
                        )
                    total += db_total

                    for row in rows:
                        display_conf = row._mapping.get("conference", "")
                        if not display_conf:
                            display_conf = db_name.upper()
                        item = self._row_to_list_item(row, db_name, display_conf.upper())
                        item.source_lib = db_name
                        # 保留数据库计算出的分数，用于跨库合并后的全局排序。
                        all_papers.append((float(row._mapping.get("search_score", 0)), item))

            except Exception as e:
                logger.error(f"搜索数据库 {db_name} 失败: {e}")
                continue

        # 跨库合并后按相关性优先；启用向量检索时以 RRF 融合 BM25 与语义排名。
        if params.q:
            lexical_rank = {
                (item.source_lib or item.source_db, item.id): rank
                for rank, (_, item) in enumerate(
                    sorted(all_papers, key=lambda pair: (-pair[0], -(pair[1].year or 0), pair[1].id)), start=1
                )
            }
            semantic_scores = get_vector_search_service().search_similar(params.q, None, limit=result_limit)
            semantic_rank = {
                key: rank for rank, (key, _) in enumerate(semantic_scores.items(), start=1)
            }
            rrf_k = 60
            sort_by = getattr(params, 'sort_by', 'default') or 'default'
            # RRF 相关性为主排序；sort_by=citations 时以引用数作为相关性相同时的二级排序
            all_papers.sort(key=lambda pair: (
                -(
                    1 / (rrf_k + lexical_rank.get((pair[1].source_lib or pair[1].source_db, pair[1].id), rrf_k * 100))
                    + 1 / (rrf_k + semantic_rank.get((pair[1].source_lib or pair[1].source_db, pair[1].id), rrf_k * 100))
                ),
                -(pair[1].citation_count or 0) if sort_by == "citations" else -(pair[1].year or 0),
                pair[1].id,
            ))
        else:
            # 非搜索场景：根据 sort_by 参数选择排序模式
            sort_by = getattr(params, 'sort_by', 'default') or 'default'
            if sort_by == "citations":
                all_papers.sort(key=lambda pair: (
                    -(pair[1].citation_count or 0),
                    -(pair[1].year or 0),
                    pair[1].id,
                ))
            elif sort_by == "recent":
                # 最近添加：按 created_at DESC（如果可用），否则回退到 year DESC
                all_papers.sort(key=lambda pair: (
                    -(pair[1].year or 0),  # 简化：使用 year 作为近似
                    pair[1].id,
                ))
            elif sort_by == "title":
                all_papers.sort(key=lambda pair: (
                    pair[1].title or '',
                ))
            else:
                # 默认：year DESC, id
                all_papers.sort(key=lambda pair: (-(pair[1].year or 0), pair[1].id))

        start = params.offset
        end = start + params.size
        paginated_papers = [item for _, item in all_papers[start:end]]

        return total, paginated_papers

    def get_paper(self, paper_id: str, conference: str) -> Paper:
        """获取单篇论文详情"""
        engine = self.db_manager.get_engine(conference)
        if not engine:
            raise NotFoundException(
                message=f"数据库不存在: {conference}",
                resource_type="Database",
                resource_id=conference,
            )

        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT * FROM papers WHERE id = :id"),
                {"id": paper_id},
            ).fetchone()

            if not row:
                raise NotFoundException(
                    message=f"论文不存在: {paper_id}",
                    resource_type="Paper",
                    resource_id=paper_id,
                )

            return self._row_to_paper(row, conference, conference)

    def update_paper(
        self, paper_id: str, conference: str, update: PaperUpdate
    ) -> Paper:
        """更新论文信息"""
        engine = self.db_manager.get_engine(conference)
        if not engine:
            raise NotFoundException(
                message=f"数据库不存在: {conference}",
                resource_type="Database",
                resource_id=conference,
            )

        # 构建更新字段
        update_data = update.model_dump(exclude_unset=True)
        if not update_data:
            raise ValidationException(message="没有提供要更新的字段")

        set_clauses = []
        params = {"id": paper_id}
        for key, value in update_data.items():
            set_clauses.append(f"{key} = :{key}")
            params[key] = value

        sql = f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = :id"

        with engine.connect() as conn:
            result = conn.execute(text(sql), params)
            conn.commit()

            if result.rowcount == 0:
                raise NotFoundException(
                    message=f"论文不存在: {paper_id}",
                    resource_type="Paper",
                    resource_id=paper_id,
                )

        return self.get_paper(paper_id, conference)

    def update_paper_summary(
        self, paper_id: str, conference: str, summary: str
    ) -> bool:
        """更新论文总结"""
        try:
            engine = self.db_manager.get_engine(conference)
            if not engine:
                return False

            with engine.connect() as conn:
                result = conn.execute(
                    text("UPDATE papers SET summary = :summary, updated_at = CURRENT_TIMESTAMP WHERE id = :id"),
                    {"summary": summary, "id": paper_id},
                )
                conn.commit()
                if result.rowcount > 0:
                    # 总结状态变更影响仪表盘统计，清除缓存
                    from app.services.dashboard_service import DashboardService
                    DashboardService.invalidate_cache()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"更新论文总结失败: {e}")
            return False

    def update_paper_theme(
        self, paper_id: str, conference: str, theme: str
    ) -> bool:
        """更新论文主题（覆盖式）：调用方（前端主题编辑框）传入的即为该论文的全部主题，
        多个主题以分隔符 "|" 拼接。这是用户显式编辑场景，语义上与 Agent 推送时的
        幂等追加（见 theme_ingest_service._assign_theme）不同——用户输入什么就存什么。
        """
        try:
            engine = self.db_manager.get_engine(conference)
            if not engine:
                return False

            with engine.connect() as conn:
                result = conn.execute(
                    text("UPDATE papers SET theme = :theme, updated_at = CURRENT_TIMESTAMP WHERE id = :id"),
                    {"theme": theme, "id": paper_id},
                )
                conn.commit()
                if result.rowcount > 0:
                    # 主题变更影响仪表盘统计，清除缓存
                    from app.services.dashboard_service import DashboardService
                    DashboardService.invalidate_cache()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"更新论文主题失败: {e}")
            return False

    def get_papers_by_theme(self, theme: str) -> List[Paper]:
        """获取指定主题的所有论文"""
        papers: List[Paper] = []

        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    # 检查表结构
                    result = conn.execute(
                        text("PRAGMA table_info(papers)")
                    ).fetchall()
                    columns = [row[1] for row in result]

                    # 构建查询字段
                    base_fields = [
                        "id",
                        "title",
                        "authors",
                        "abstract",
                        "pdf_url",
                        "year",
                        "summary",
                        "theme",
                    ]
                    if "published_date" in columns:
                        base_fields.append("published_date")
                    if "extraction_status" in columns:
                        base_fields.extend([
                            "extraction_status",
                            "extraction_error",
                            "metadata_json",
                            "core_question",
                            "method_solutions_json",
                            "raw_summary_output",
                            "raw_method_output",
                            "general_phenomena",
                        ])
                    # 引用数和创建时间用于前端排序
                    if "citation_count" in columns:
                        base_fields.append("citation_count")
                    if "created_at" in columns:
                        base_fields.append("created_at")

                    fields_str = ", ".join(base_fields)
                    theme_filter = theme_match_sql("theme", "theme")
                    rows = conn.execute(
                        text(f"""
                            SELECT {fields_str}
                            FROM papers
                            WHERE {theme_filter}
                            ORDER BY year DESC, id
                        """),
                        {"theme": theme_match_param(theme)},
                    ).fetchall()

                    for row in rows:
                        paper = self._row_to_paper(row, db_name, db_name)
                        # 确保提取相关字段存在
                        if not hasattr(paper, "extraction_status"):
                            paper.extraction_status = "pending"
                        papers.append(paper)

            except Exception as e:
                logger.error(f"获取主题论文失败 [{db_name}]: {e}")
                continue

        return papers

    def get_statistics(self) -> PaperStatistics:
        """获取论文统计信息"""
        stats = PaperStatistics(
            total_count=0,
            by_year={},
            by_conference={},
            by_theme={},
            with_summary=0,
            with_theme=0,
        )

        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    # 总数
                    total = conn.execute(
                        text("SELECT COUNT(*) FROM papers")
                    ).scalar()
                    stats.total_count += total or 0

                    # 按年份统计
                    rows = conn.execute(
                        text("""
                            SELECT year, COUNT(*) as cnt
                            FROM papers
                            WHERE year IS NOT NULL
                            GROUP BY year
                        """)
                    ).fetchall()
                    for row in rows:
                        year, cnt = row[0], row[1]
                        stats.by_year[year] = stats.by_year.get(year, 0) + cnt

                    # 按主题统计：theme 字段为分隔符多值存储（如 "A|B"），需在 Python 层
                    # 拆分后统计，一篇跨主题论文会计入其归属的每一个主题。
                    rows = conn.execute(
                        text("""
                            SELECT theme
                            FROM papers
                            WHERE theme IS NOT NULL AND theme != ''
                        """)
                    ).fetchall()
                    for row in rows:
                        for theme_name in split_themes(row[0]):
                            stats.by_theme[theme_name] = stats.by_theme.get(theme_name, 0) + 1

                    # 有总结的论文数
                    summary_count = conn.execute(
                        text("""
                            SELECT COUNT(*) FROM papers
                            WHERE summary IS NOT NULL AND summary != ''
                        """)
                    ).scalar()
                    stats.with_summary += summary_count or 0

                    # 有主题的论文数（之前漏统计）
                    theme_count = conn.execute(
                        text("""
                            SELECT COUNT(*) FROM papers
                            WHERE theme IS NOT NULL AND theme != ''
                        """)
                    ).scalar()
                    stats.with_theme += theme_count or 0

                    # 按会议统计（之前未统计，导致 by_conference 始终为空）
                    conf_rows = conn.execute(
                        text("""
                            SELECT COALESCE(conference, :db_name) AS conf, COUNT(*) AS cnt
                            FROM papers
                            GROUP BY conference
                        """),
                        {"db_name": db_name.upper()},
                    ).fetchall()
                    for row in conf_rows:
                        conf_key = (row[0] or db_name).upper()
                        stats.by_conference[conf_key] = stats.by_conference.get(conf_key, 0) + row[1]

            except Exception as e:
                logger.error(f"获取统计信息失败 [{db_name}]: {e}")
                continue

        return stats


# 服务单例
_paper_service: Optional[PaperService] = None


def get_paper_service() -> PaperService:
    """获取论文服务实例"""
    global _paper_service
    if _paper_service is None:
        _paper_service = PaperService()
    return _paper_service
