"""
提取服务层
处理论文信息提取相关的业务逻辑
"""
import json
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from app.config import settings
from app.core.database import db_manager
from app.logging_config import get_logger
from app.models.extraction import (
    CheckPublishedResponse,
    ExtractionResult,
    PaperExtractionSummary,
    PaperPhenomenonBrief,
    PaperSolutionBrief,
    Phenomenon,
    ProblemSolution,
    PublishManualRequest,
)

logger = get_logger(__name__)


class ExtractionService:
    """提取服务"""

    def __init__(self) -> None:
        self.db_manager = db_manager

    def get_all_phenomena(self, search: Optional[str] = None) -> List[Phenomenon]:
        """获取所有实验现象"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return []

        try:
            with engine.connect() as conn:
                if search:
                    rows = conn.execute(
                        text(
                            """
                            SELECT * FROM general_phenomena
                            WHERE content LIKE :search
                            ORDER BY updated_at DESC
                        """
                        ),
                        {"search": f"%{search}%"},
                    ).fetchall()
                else:
                    rows = conn.execute(
                        text(
                            "SELECT * FROM general_phenomena ORDER BY updated_at DESC"
                        )
                    ).fetchall()

                return [Phenomenon.model_validate(dict(row._mapping)) for row in rows]
        except Exception as e:
            logger.error(f"获取实验现象失败: {e}")
            return []

    def create_phenomenon(
        self, content: str, paper_ids: Optional[List[str]] = None
    ) -> int:
        """创建实验现象"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            raise ValueError("ArXiv 数据库未配置")

        with engine.connect() as conn:
            result = conn.execute(
                text(
                    """
                    INSERT INTO general_phenomena (content, paper_ids, paper_titles, source, created_at, updated_at)
                    VALUES (:content, :paper_ids, '', 'manual', datetime('now'), datetime('now'))
                """
                ),
                {
                    "content": content,
                    "paper_ids": ",".join(paper_ids) if paper_ids else "",
                },
            )
            conn.commit()
            return result.lastrowid or 0

    def update_phenomenon(
        self,
        phenomenon_id: int,
        content: Optional[str] = None,
        paper_ids: Optional[List[str]] = None,
        paper_titles: Optional[List[str]] = None,
    ) -> bool:
        """更新实验现象内容或关联论文"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        set_clauses = ["updated_at = datetime('now')"]
        params: Dict[str, Any] = {"id": phenomenon_id}
        if content is not None:
            set_clauses.append("content = :content")
            params["content"] = content
        if paper_ids is not None:
            set_clauses.append("paper_ids = :paper_ids")
            params["paper_ids"] = ",".join(paper_ids)
        if paper_titles is not None:
            set_clauses.append("paper_titles = :paper_titles")
            params["paper_titles"] = ",".join(paper_titles)

        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text(
                        f"UPDATE general_phenomena SET {', '.join(set_clauses)} WHERE id = :id"
                    ),
                    params,
                )
                conn.commit()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"更新实验现象失败: {e}")
            return False

    def sync_global_knowledge_to_papers(self, paper_ids: List[str]) -> None:
        """将全局知识页编辑后的记录回写关联论文，维持两处展示同步。"""
        for paper_id in dict.fromkeys(value.strip() for value in paper_ids if value.strip()):
            summary = self.get_by_paper_id(paper_id)
            phenomena_json = json.dumps(
                [item.content for item in summary.phenomena], ensure_ascii=False
            )
            solutions_json = json.dumps(
                {item.problem: item.solution for item in summary.solutions}, ensure_ascii=False
            )
            for engine in self.db_manager.engines.values():
                try:
                    with engine.connect() as conn:
                        columns = {
                            row[1] for row in conn.execute(text("PRAGMA table_info(papers)")).fetchall()
                        }
                        if not {"general_phenomena", "method_solutions_json"}.issubset(columns):
                            continue
                        result = conn.execute(
                            text(
                                """
                                UPDATE papers
                                SET general_phenomena = :phenomena,
                                    method_solutions_json = :solutions,
                                    updated_at = CURRENT_TIMESTAMP
                                WHERE id = :paper_id
                                """
                            ),
                            {
                                "phenomena": phenomena_json,
                                "solutions": solutions_json,
                                "paper_id": paper_id,
                            },
                        )
                        if result.rowcount:
                            conn.commit()
                except Exception as exc:
                    logger.warning("同步全局知识到论文失败 [%s]: %s", paper_id, exc)

    def delete_phenomenon(self, phenomenon_id: int) -> bool:
        """删除实验现象"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text("DELETE FROM general_phenomena WHERE id = :id"),
                    {"id": phenomenon_id},
                )
                conn.commit()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"删除实验现象失败: {e}")
            return False

    def merge_phenomena(self, source_id: int, target_id: int) -> bool:
        """合并实验现象"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        try:
            with engine.connect() as conn:
                # 获取源和目标内容
                source = conn.execute(
                    text("SELECT * FROM general_phenomena WHERE id = :id"),
                    {"id": source_id},
                ).fetchone()

                target = conn.execute(
                    text("SELECT * FROM general_phenomena WHERE id = :id"),
                    {"id": target_id},
                ).fetchone()

                if not source or not target:
                    return False

                # 合并内容
                merged_content = f"{target[1]}\n{source[1]}"
                merged_paper_ids = ",".join(
                    filter(None, [target[2] or "", source[2] or ""])
                )

                # 更新目标
                conn.execute(
                    text(
                        """
                        UPDATE general_phenomena
                        SET content = :content, paper_ids = :paper_ids, updated_at = datetime('now')
                        WHERE id = :id
                    """
                    ),
                    {
                        "content": merged_content,
                        "paper_ids": merged_paper_ids,
                        "id": target_id,
                    },
                )

                # 删除源
                conn.execute(
                    text("DELETE FROM general_phenomena WHERE id = :id"),
                    {"id": source_id},
                )

                conn.commit()
                return True
        except Exception as e:
            logger.error(f"合并实验现象失败: {e}")
            return False

    def get_all_problem_solutions(
        self, search: Optional[str] = None
    ) -> List[ProblemSolution]:
        """获取所有问题-解决方案"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return []

        try:
            with engine.connect() as conn:
                if search:
                    rows = conn.execute(
                        text(
                            """
                            SELECT * FROM problem_solutions
                            WHERE problem LIKE :search
                            ORDER BY updated_at DESC
                        """
                        ),
                        {"search": f"%{search}%"},
                    ).fetchall()
                else:
                    rows = conn.execute(
                        text(
                            "SELECT * FROM problem_solutions ORDER BY updated_at DESC"
                        )
                    ).fetchall()

                return [ProblemSolution.model_validate(dict(row._mapping)) for row in rows]
        except Exception as e:
            logger.error(f"获取问题-解决方案失败: {e}")
            return []

    def create_problem_solution(
        self, problem: str, solutions: Dict[str, Any]
    ) -> int:
        """创建问题-解决方案"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            raise ValueError("ArXiv 数据库未配置")

        with engine.connect() as conn:
            result = conn.execute(
                text(
                    """
                    INSERT INTO problem_solutions (problem, solutions, source, created_at, updated_at)
                    VALUES (:problem, :solutions, 'manual', datetime('now'), datetime('now'))
                """
                ),
                {
                    "problem": problem,
                    "solutions": json.dumps(solutions, ensure_ascii=False),
                },
            )
            conn.commit()
            return result.lastrowid or 0

    def update_problem_solution(
        self,
        record_id: int,
        problem: Optional[str] = None,
        solutions: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None,
    ) -> bool:
        """更新问题-解决方案"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        set_clauses = ["updated_at = datetime('now')"]
        params: Dict[str, Any] = {"id": record_id}
        if problem is not None:
            set_clauses.append("problem = :problem")
            params["problem"] = problem
        if solutions is not None:
            set_clauses.append("solutions = :solutions")
            params["solutions"] = json.dumps(solutions, ensure_ascii=False)
        if status is not None:
            set_clauses.append("status = :status")
            params["status"] = status

        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text(
                        f"UPDATE problem_solutions SET {', '.join(set_clauses)} WHERE id = :id"
                    ),
                    params,
                )
                conn.commit()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"更新问题-解决方案失败: {e}")
            return False

    def delete_problem_solution(self, record_id: int) -> bool:
        """删除问题-解决方案"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        try:
            with engine.connect() as conn:
                result = conn.execute(
                    text("DELETE FROM problem_solutions WHERE id = :id"),
                    {"id": record_id},
                )
                conn.commit()
                return result.rowcount > 0
        except Exception as e:
            logger.error(f"删除问题-解决方案失败: {e}")
            return False

    def merge_problem_solutions(self, source_id: int, target_id: int) -> bool:
        """合并两条问题-解决方案记录：将源记录的 solutions 合并到目标记录中，并删除源记录"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return False

        try:
            with engine.connect() as conn:
                source = conn.execute(
                    text("SELECT * FROM problem_solutions WHERE id = :id"),
                    {"id": source_id},
                ).fetchone()
                target = conn.execute(
                    text("SELECT * FROM problem_solutions WHERE id = :id"),
                    {"id": target_id},
                ).fetchone()

                if not source or not target:
                    return False

                try:
                    source_solutions = json.loads(source._mapping["solutions"] or "{}")
                except json.JSONDecodeError:
                    source_solutions = {}
                try:
                    target_solutions = json.loads(target._mapping["solutions"] or "{}")
                except json.JSONDecodeError:
                    target_solutions = {}

                merged_solutions = {**target_solutions, **source_solutions}

                conn.execute(
                    text(
                        """
                        UPDATE problem_solutions
                        SET solutions = :solutions, updated_at = datetime('now')
                        WHERE id = :id
                    """
                    ),
                    {
                        "solutions": json.dumps(merged_solutions, ensure_ascii=False),
                        "id": target_id,
                    },
                )
                conn.execute(
                    text("DELETE FROM problem_solutions WHERE id = :id"),
                    {"id": source_id},
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"合并问题-解决方案失败: {e}")
            return False

    def _remove_paper_global_records(self, conn: Any, paper_id: str) -> None:
        """精确移除论文关联的全局记录，并保留仍关联其他论文的共享记录。"""
        phenomenon_rows = conn.execute(
            text("SELECT id, paper_ids, paper_titles FROM general_phenomena")
        ).fetchall()
        for row in phenomenon_rows:
            paper_ids = [value.strip() for value in (row.paper_ids or "").split(",") if value.strip()]
            if paper_id not in paper_ids:
                continue
            kept_indexes = [index for index, value in enumerate(paper_ids) if value != paper_id]
            if not kept_indexes:
                conn.execute(text("DELETE FROM general_phenomena WHERE id = :id"), {"id": row.id})
                continue
            titles = (row.paper_titles or "").split(",")
            kept_titles = [titles[index].strip() for index in kept_indexes if index < len(titles)]
            conn.execute(
                text("""
                    UPDATE general_phenomena
                    SET paper_ids = :paper_ids, paper_titles = :paper_titles, updated_at = datetime('now')
                    WHERE id = :id
                """),
                {
                    "id": row.id,
                    "paper_ids": ",".join(paper_ids[index] for index in kept_indexes),
                    "paper_titles": ",".join(kept_titles),
                },
            )

        solution_rows = conn.execute(
            text("SELECT id, solutions FROM problem_solutions")
        ).fetchall()
        for row in solution_rows:
            try:
                solutions = json.loads(row.solutions or "{}")
            except (json.JSONDecodeError, TypeError):
                logger.warning("跳过无法解析的问题-解决方案记录: id=%s", row.id)
                continue
            if not isinstance(solutions, dict):
                continue
            matched_keys = [
                key for key in solutions
                if paper_id == key or paper_id in (part.strip() for part in key.split(","))
            ]
            if not matched_keys:
                continue
            for key in matched_keys:
                del solutions[key]
            if not solutions:
                conn.execute(text("DELETE FROM problem_solutions WHERE id = :id"), {"id": row.id})
            else:
                conn.execute(
                    text("""
                        UPDATE problem_solutions
                        SET solutions = :solutions, updated_at = datetime('now')
                        WHERE id = :id
                    """),
                    {"id": row.id, "solutions": json.dumps(solutions, ensure_ascii=False)},
                )

    def publish_to_global_db(
        self, result: ExtractionResult, force: bool = False
    ) -> None:
        """发布提取结果到全局数据库"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            raise ValueError("ArXiv 数据库未配置")

        with engine.connect() as conn:
            # 精确按关联键移除旧数据，避免 LIKE 误删 ID 包含关系的其他论文记录。
            if force:
                self._remove_paper_global_records(conn, result.paper_id)

            # 插入实验现象
            for phenomenon in result.general_phenomena:
                conn.execute(
                    text(
                        """
                        INSERT INTO general_phenomena (content, paper_ids, paper_titles, source, created_at, updated_at)
                        VALUES (:content, :paper_ids, :paper_titles, 'auto', datetime('now'), datetime('now'))
                    """
                    ),
                    {
                        "content": phenomenon,
                        "paper_ids": result.paper_id,
                        "paper_titles": result.paper_title,
                    },
                )

            # 插入问题-解决方案
            for problem, solution in result.problem_solutions.items():
                solutions_json = json.dumps(
                    {result.paper_id: {"solution": solution, "title": result.paper_title}}
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO problem_solutions (problem, solutions, source, created_at, updated_at)
                        VALUES (:problem, :solutions, 'auto', datetime('now'), datetime('now'))
                    """
                    ),
                    {"problem": problem, "solutions": solutions_json},
                )

            conn.commit()

    def publish_manual_content(self, request: PublishManualRequest) -> None:
        """发布手动编辑内容"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            raise ValueError("ArXiv 数据库未配置")

        # 解析内容
        phenomena_list = [
            line.strip()
            for line in request.manual_phenomena.strip().split("\n")
            if line.strip()
        ]

        solutions_dict = {}
        if request.manual_solutions.strip():
            try:
                solutions_dict = json.loads(request.manual_solutions)
            except json.JSONDecodeError:
                raise ValueError("问题-解决手段格式错误，请使用 JSON 格式")

        with engine.connect() as conn:
            if request.force:
                self._remove_paper_global_records(conn, request.paper_id)

            # 插入实验现象
            for phenomenon in phenomena_list:
                conn.execute(
                    text(
                        """
                        INSERT INTO general_phenomena (content, paper_ids, paper_titles, source, created_at, updated_at)
                        VALUES (:content, :paper_ids, :paper_titles, 'manual', datetime('now'), datetime('now'))
                    """
                    ),
                    {
                        "content": phenomenon,
                        "paper_ids": request.paper_id,
                        "paper_titles": request.paper_title,
                    },
                )

            # 插入问题-解决方案
            for problem, solution in solutions_dict.items():
                solutions_json = json.dumps(
                    {request.paper_id: {"solution": solution, "title": request.paper_title}}
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO problem_solutions (problem, solutions, source, created_at, updated_at)
                        VALUES (:problem, :solutions, 'manual', datetime('now'), datetime('now'))
                    """
                    ),
                    {"problem": problem, "solutions": solutions_json},
                )

            conn.commit()

    def get_by_paper_id(self, paper_id: str) -> PaperExtractionSummary:
        """查询论文关联的所有实验现象和问题-解决方案"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return PaperExtractionSummary(paper_id=paper_id)

        try:
            with engine.connect() as conn:
                # 查询关联现象：paper_ids 字段以逗号分隔存储，LIKE 匹配
                phen_rows = conn.execute(
                    text(
                        """
                        SELECT id, content, source FROM general_phenomena
                        WHERE paper_ids LIKE :pattern
                        ORDER BY updated_at DESC
                        """
                    ),
                    {"pattern": f"%{paper_id}%"},
                ).fetchall()

                phenomena = [
                    PaperPhenomenonBrief(
                        id=row._mapping["id"],
                        content=row._mapping["content"],
                        source=row._mapping.get("source", "auto"),
                    )
                    for row in phen_rows
                ]

                # 查询关联解决方案：solutions 字段为 JSON，包含 paper_id 作为 key
                sol_rows = conn.execute(
                    text(
                        """
                        SELECT id, problem, solutions FROM problem_solutions
                        WHERE solutions LIKE :pattern
                        ORDER BY updated_at DESC
                        """
                    ),
                    {"pattern": f"%{paper_id}%"},
                ).fetchall()

                solutions: List[PaperSolutionBrief] = []
                for row in sol_rows:
                    problem = row._mapping["problem"]
                    solution_text = ""
                    try:
                        sol_dict = json.loads(row._mapping["solutions"] or "{}")
                        # 从字典中查找该 paper_id 对应的解决方案
                        if paper_id in sol_dict:
                            val = sol_dict[paper_id]
                            solution_text = val.get("solution", "") if isinstance(val, dict) else str(val)
                        else:
                            # paper_id 可能是逗号分隔中的一个，遍历查找
                            for key, val in sol_dict.items():
                                if key == paper_id or paper_id in key.split(","):
                                    solution_text = val.get("solution", "") if isinstance(val, dict) else str(val)
                                    break
                    except (json.JSONDecodeError, TypeError):
                        pass

                    solutions.append(
                        PaperSolutionBrief(
                            id=row._mapping["id"],
                            problem=problem,
                            solution=solution_text,
                        )
                    )

                return PaperExtractionSummary(
                    paper_id=paper_id,
                    phenomena=phenomena,
                    solutions=solutions,
                    phenomena_count=len(phenomena),
                    solutions_count=len(solutions),
                )
        except Exception as e:
            logger.error(f"查询论文关联提取结果失败: {e}")
            return PaperExtractionSummary(paper_id=paper_id)

    def check_published(self, paper_id: str) -> CheckPublishedResponse:
        """检查论文是否已发布"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return CheckPublishedResponse(
                published=False, count=0, phenomena_count=0, solutions_count=0
            )

        try:
            with engine.connect() as conn:
                phenomena_count = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM general_phenomena WHERE paper_ids LIKE :paper_id"
                    ),
                    {"paper_id": f"%{paper_id}%"},
                ).scalar()

                solutions_count = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM problem_solutions WHERE solutions LIKE :paper_id"
                    ),
                    {"paper_id": f"%{paper_id}%"},
                ).scalar()

                total = (phenomena_count or 0) + (solutions_count or 0)

                return CheckPublishedResponse(
                    published=total > 0,
                    count=total,
                    phenomena_count=phenomena_count or 0,
                    solutions_count=solutions_count or 0,
                )
        except Exception as e:
            # 表不存在或查询异常时（如全局库尚未初始化提取相关表），
            # 与 get_by_paper_id 保持一致的降级策略：返回"未发布"而不是让
            # 路由抛出未处理异常导致前端收到 500。
            logger.error(f"检查论文发布状态失败 [{paper_id}]: {e}")
            return CheckPublishedResponse(
                published=False, count=0, phenomena_count=0, solutions_count=0
            )


# 服务单例
_extraction_service: Optional[ExtractionService] = None


def get_extraction_service() -> ExtractionService:
    """获取提取服务实例"""
    global _extraction_service
    if _extraction_service is None:
        _extraction_service = ExtractionService()
    return _extraction_service
