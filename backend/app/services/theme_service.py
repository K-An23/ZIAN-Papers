"""
主题服务层
处理主题相关的业务逻辑
"""
import asyncio
import json
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import text

from app.config import settings
from app.core.database import db_manager
from app.core.theme_tags import (
    remove_theme,
    rename_theme_in,
    split_themes,
    theme_match_param,
    theme_match_sql,
    validate_theme_name,
)
from app.logging_config import get_logger
from app.models.theme import (
    MetadataItemCount,
    MetadataItemPaperRef,
    ThemeAnalysisResponse,
    ThemeGroup,
    ThemeGroupTree,
    ThemeMetadataStatsExtended,
    ThemeRelationshipGraph,
    ThemeRelationshipLink,
    ThemeRelationshipNode,
    ThemeStatistics,
    ThemeWithKeywords,
)

logger = get_logger(__name__)

# 元数据统计支持的四个维度，与 paper_extractor.METADATA_TYPES 保持一致
_METADATA_TYPE_TO_FIELD = {
    "experimental_model": "experimental_models",
    "baseline_method": "baseline_methods",
    "evaluation_metric": "evaluation_metrics",
    "dataset": "datasets",
}


class ThemeService:
    """主题服务"""

    def __init__(self) -> None:
        self.db_manager = db_manager
        self.keywords_file = settings.database.custom_libs_dir / "theme_keywords.json"
        self.groups_file = settings.database.custom_libs_dir / "theme_groups.json"

    def _load_keywords(self) -> Dict[str, List[str]]:
        """加载主题关键词"""
        if not self.keywords_file.exists():
            return {}
        try:
            with open(self.keywords_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"加载主题关键词失败: {e}")
            return {}

    def _save_keywords(self, keywords: Dict[str, List[str]]) -> None:
        """保存主题关键词"""
        try:
            with open(self.keywords_file, "w", encoding="utf-8") as f:
                json.dump(keywords, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存主题关键词失败: {e}")

    def get_all_themes(self) -> List[ThemeWithKeywords]:
        """获取所有主题，含近 30 天增长率统计。

        theme 字段为分隔符多值存储（如 "A|B"），需在 Python 层拆分后统计，
        一篇跨主题论文会计入其归属的每一个主题（这是有意为之，而非重复计数错误）。
        """
        theme_counts: Dict[str, int] = {}
        # 近 30 天的论文数和上 30 天的论文数，用于计算 growth_rate
        theme_recent: Dict[str, int] = {}    # 近 30 天（day 0~29）
        theme_prev: Dict[str, int] = {}      # 上 30 天（day 30~59）

        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    rows = conn.execute(
                        text(
                            """
                            SELECT theme
                            FROM papers
                            WHERE theme IS NOT NULL AND theme != ''
                        """
                        )
                    ).fetchall()
                    for row in rows:
                        for theme_name in split_themes(row[0]):
                            theme_counts[theme_name] = theme_counts.get(theme_name, 0) + 1

                    # 近 30 天新增论文（按 published_date 或 created_at 判断）
                    columns = {r[1] for r in conn.execute(text("PRAGMA table_info(papers)")).fetchall()}
                    date_col = "published_date" if "published_date" in columns else None
                    if date_col:
                        recent_rows = conn.execute(text(f"""
                            SELECT theme, julianday('now') - julianday({date_col}) AS days_ago
                            FROM papers
                            WHERE theme IS NOT NULL AND theme != ''
                            AND {date_col} IS NOT NULL
                            AND julianday('now') - julianday({date_col}) <= 59
                        """)).fetchall()
                        for row in recent_rows:
                            days_ago = row[1] or 999
                            for theme_name in split_themes(row[0]):
                                if days_ago <= 29:
                                    theme_recent[theme_name] = theme_recent.get(theme_name, 0) + 1
                                else:
                                    theme_prev[theme_name] = theme_prev.get(theme_name, 0) + 1
            except Exception as e:
                logger.error(f"获取主题失败 [{db_name}]: {e}")
                continue

        # 加载关键词
        keywords_map = self._load_keywords()

        # 构建结果
        themes = []
        for name, count in sorted(theme_counts.items()):
            recent = theme_recent.get(name, 0)
            prev = theme_prev.get(name, 0)
            # growth_rate: (recent - prev) / max(prev, 1)，上限 ±5.0 避免除以极小值时失真
            if prev > 0:
                growth_rate = round(min(max((recent - prev) / prev, -5.0), 5.0), 4)
            elif recent > 0:
                growth_rate = 1.0   # 上期为 0、本期有新增，视为 100% 增长
            else:
                growth_rate = 0.0
            theme = ThemeWithKeywords(
                id=len(themes) + 1,
                name=name,
                paper_count=count,
                keywords=keywords_map.get(name, []),
                growth_rate=growth_rate,
                monthly_trend=float(recent),
            )
            themes.append(theme)

        return themes

    def get_theme_statistics(self, theme_name: str) -> ThemeStatistics:
        """获取主题统计"""
        by_year: Dict[int, int] = {}
        by_conference: Dict[str, int] = {}
        total = 0
        recent = 0
        current_year = datetime.now().year

        theme_filter = theme_match_sql("theme", "theme")
        theme_param = theme_match_param(theme_name)
        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    # 按年份统计
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT year, COUNT(*) as cnt
                            FROM papers
                            WHERE {theme_filter} AND year IS NOT NULL
                            GROUP BY year
                        """
                        ),
                        {"theme": theme_param},
                    ).fetchall()
                    for row in rows:
                        year, cnt = row[0], row[1]
                        by_year[year] = by_year.get(year, 0) + cnt
                        total += cnt
                        if year >= current_year - 1:
                            recent += cnt

                    # 按会议统计（使用 LOWER() 聚合消除大小写差异，Python 层再归一化为标准名称）
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT LOWER(conference) as conf_lower, COUNT(*) as cnt
                            FROM papers
                            WHERE {theme_filter}
                            AND conference IS NOT NULL AND conference != ''
                            GROUP BY LOWER(conference)
                        """
                        ),
                        {"theme": theme_param},
                    ).fetchall()
                    for row in rows:
                        conf_lower, cnt = row[0], row[1]
                        # 归一化：arxiv → arXiv，其他会议转为大写
                        if conf_lower == "arxiv":
                            conf_normalized = "arXiv"
                        else:
                            conf_normalized = conf_lower.upper()
                        by_conference[conf_normalized] = by_conference.get(conf_normalized, 0) + cnt

            except Exception as e:
                logger.error(f"获取主题统计失败 [{db_name}]: {e}")
                continue

        # 检查是否有分析
        has_analysis = self.get_theme_analysis(theme_name) is not None

        return ThemeStatistics(
            theme_name=theme_name,
            total_papers=total,
            by_year=by_year,
            by_conference=by_conference,
            recent_papers=recent,
            has_analysis=has_analysis,
        )

    def set_keywords_for_theme(self, theme: str, keywords: Optional[List[str]]) -> None:
        """设置主题关键词"""
        keywords_map = self._load_keywords()
        if keywords:
            keywords_map[theme] = keywords
        else:
            keywords_map.pop(theme, None)
        self._save_keywords(keywords_map)

    def get_keywords_for_theme(self, theme: str) -> Optional[List[str]]:
        """获取主题关键词"""
        keywords_map = self._load_keywords()
        return keywords_map.get(theme)

    def get_theme_analysis(self, theme: str) -> Optional[ThemeAnalysisResponse]:
        """获取主题分析"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return None

        try:
            with engine.connect() as conn:
                row = conn.execute(
                    text(
                        "SELECT * FROM theme_analysis WHERE theme = :theme"
                    ),
                    {"theme": theme},
                ).fetchone()

                if row:
                    return ThemeAnalysisResponse(
                        theme=row[1],
                        analysis_content=row[2],
                        created_at=row[3],
                        updated_at=row[4],
                    )
        except Exception as e:
            logger.error(f"获取主题分析失败: {e}")

        return None

    def get_theme_metadata_stats(self, theme: str) -> ThemeMetadataStatsExtended:
        """从主题下所有论文的 metadata_json 中聚合出实验模型/对比方法/评估指标/数据集的频次统计，
        并记录每个统计项关联的论文列表，供前端图表点击下钻展示。"""
        counts: Dict[str, Dict[str, int]] = {field: {} for field in _METADATA_TYPE_TO_FIELD.values()}
        paper_refs: Dict[str, Dict[str, List[MetadataItemPaperRef]]] = {
            field: {} for field in _METADATA_TYPE_TO_FIELD.values()
        }
        extracted_papers = 0

        theme_filter = theme_match_sql("theme", "theme")
        theme_param = theme_match_param(theme)
        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT id, title, year, metadata_json FROM papers
                            WHERE {theme_filter}
                            AND metadata_json IS NOT NULL AND metadata_json != ''
                            AND extraction_status = 'completed'
                            """
                        ),
                        {"theme": theme_param},
                    ).fetchall()
            except Exception as e:
                logger.error(f"获取主题元数据统计失败 [{db_name}]: {e}")
                continue

            for row in rows:
                paper_id, title, year, raw = row[0], row[1], row[2], row[3]
                if not raw:
                    continue
                try:
                    items = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                if not isinstance(items, list):
                    continue
                extracted_papers += 1
                # 同一篇论文同一维度的重复项只计一次，避免虚高频次
                seen_fields_in_paper: set = set()
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    item_type = item.get("type")
                    name = str(item.get("name", "")).strip()
                    field = _METADATA_TYPE_TO_FIELD.get(item_type)
                    if not (field and name):
                        continue
                    dedup_key = (field, name)
                    if dedup_key not in seen_fields_in_paper:
                        seen_fields_in_paper.add(dedup_key)
                        counts[field][name] = counts[field].get(name, 0) + 1
                    paper_refs[field].setdefault(name, []).append(
                        MetadataItemPaperRef(
                            paper_id=str(paper_id),
                            title=title or "",
                            conf=db_name,
                            year=year,
                            value=name,
                        )
                    )

        def to_count_map(field: str) -> Dict[str, MetadataItemCount]:
            d = counts[field]
            # 按频次从高到低排序，便于图表直接使用
            sorted_items = sorted(d.items(), key=lambda kv: kv[1], reverse=True)
            return {
                name: MetadataItemCount(count=cnt, papers=paper_refs[field].get(name, []))
                for name, cnt in sorted_items
            }

        return ThemeMetadataStatsExtended(
            theme=theme,
            extracted_papers=extracted_papers,
            experimental_models=to_count_map("experimental_models"),
            baseline_methods=to_count_map("baseline_methods"),
            evaluation_metrics=to_count_map("evaluation_metrics"),
            datasets=to_count_map("datasets"),
        )

    async def generate_theme_analysis(
        self,
        theme: str,
        api_profile_id: Optional[str] = None,
        model_name: Optional[str] = None,
        temperature: float = 0.4,
        max_tokens: int = 4096,
    ) -> str:
        """调用 LLM，基于该主题下的论文标题/摘要/总结，生成主题趋势分析 Markdown 内容并保存。"""
        from app.services.paper_service import get_paper_service
        from app.services.llm_providers import get_llm_client, LLMNotConfiguredError
        from app.services.llm_providers.factory import create_llm_client
        from app.services.settings_service import get_settings_service

        papers = get_paper_service().get_papers_by_theme(theme)
        if not papers:
            raise ValueError(f"主题「{theme}」下暂无论文，无法生成趋势分析")

        # 按年份倒序，最多取 40 篇避免上下文过长
        sorted_papers = sorted(papers, key=lambda p: p.year or 0, reverse=True)[:40]
        lines = []
        for idx, p in enumerate(sorted_papers, start=1):
            year = p.year or "未知年份"
            summary_snippet = (p.summary or p.abstract or "").strip()
            if len(summary_snippet) > 300:
                summary_snippet = summary_snippet[:300] + "..."
            lines.append(f"{idx}. [{year}] {p.title}\n   {summary_snippet}")
        papers_context = "\n".join(lines)

        system_prompt = (
            "你是一位学术领域研究趋势分析专家。请基于给定主题下的一批论文标题与摘要/总结，"
            "撰写该主题的研究趋势分析报告，使用 Markdown 格式输出，中文撰写。"
            "报告应包含：1）该主题的研究背景与核心问题；2）主要技术路线与方法演进；"
            "3）近年的关键趋势变化；4）当前面临的挑战与未来可能的研究方向。"
            "内容需紧扣给出的论文列表，不要编造未提及的信息。总字数控制在 800-1200 字。"
        )
        user_content = f"主题名称：{theme}\n\n论文列表（最多展示 40 篇，按年份倒序）：\n{papers_context}"

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        try:
            if api_profile_id:
                llm_config = get_settings_service().build_llm_config(api_profile_id, model_name)
                client = create_llm_client(llm_config.provider, config=llm_config)
            else:
                client = get_llm_client()
            # LLM 调用是同步 HTTP 请求（内部含重试退避，最坏耗时可达分钟级），
            # 放到线程池中执行，避免阻塞事件循环导致整个后端假死。
            loop = asyncio.get_running_loop()
            content = await loop.run_in_executor(
                None,
                lambda: client.chat(messages=messages, temperature=temperature, max_tokens=max_tokens),
            )
        except LLMNotConfiguredError as e:
            raise ValueError(f"LLM 未配置: {e}") from e

        self.update_theme_analysis(theme, content)
        return content

    def rename_theme(self, old_name: str, new_name: str) -> int:
        """重命名主题：将所有数据库中包含该主题的论文，把 theme 字段里对应的分隔符片段
        替换为新名称，并同步迁移关键词与趋势分析记录。

        主题在本系统中并非独立实体，而是论文表 theme 字段（分隔符多值存储）的取值，
        因此"重命名"本质上是一次跨库的批量字段更新——且必须只替换匹配的那一个片段，
        不能整字段覆盖，否则会把同时属于其他主题的论文也一并改名、误伤其他主题标签。

        Returns:
            实际被更新的论文数量。
        """
        old_name = validate_theme_name(old_name)
        new_name = validate_theme_name(new_name)
        if old_name == new_name:
            raise ValueError("新旧主题名称相同，无需重命名")

        # ── P0 修复：重命名前必须检查目标名称是否已存在，否则会导致
        #    论文主题标签被合并、原主题关键词丢失、数据不可逆损坏 ──
        new_theme_filter = theme_match_sql("theme", "check_name")
        new_theme_param = theme_match_param(new_name)
        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    conflict = conn.execute(
                        text(f"SELECT 1 FROM papers WHERE {new_theme_filter} LIMIT 1"),
                        {"check_name": new_theme_param},
                    ).fetchone()
                    if conflict:
                        raise ValueError(
                            f"主题名「{new_name}」已存在，"
                            f"重命名将导致数据合并，请选择其他名称"
                        )
            except ValueError:
                raise
            except Exception as e:
                logger.error(f"检查主题名冲突失败 [{db_name}]: {e}")
                continue

        theme_filter = theme_match_sql("theme", "old_theme")
        theme_param = theme_match_param(old_name)
        updated_count = 0
        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    rows = conn.execute(
                        text(f"SELECT id, theme FROM papers WHERE {theme_filter}"),
                        {"old_theme": theme_param},
                    ).fetchall()
                    for paper_id, raw_theme in rows:
                        new_theme_value = rename_theme_in(raw_theme, old_name, new_name)
                        conn.execute(
                            text("UPDATE papers SET theme = :theme WHERE id = :id"),
                            {"theme": new_theme_value, "id": paper_id},
                        )
                    conn.commit()
                    updated_count += len(rows)
            except Exception as e:
                logger.error(f"重命名主题失败 [{db_name}]: {e}")
                continue

        if updated_count == 0:
            raise ValueError(f"主题「{old_name}」不存在或已无关联论文")

        # 迁移关键词：若目标主题已有关键词，保留目标主题原有配置，不覆盖
        keywords_map = self._load_keywords()
        if old_name in keywords_map:
            old_keywords = keywords_map.pop(old_name)
            keywords_map.setdefault(new_name, old_keywords)
            self._save_keywords(keywords_map)

        # 迁移趋势分析记录：新主题若已有分析内容则保留，否则将旧分析迁移过去
        engine = self.db_manager.get_engine("arxiv")
        if engine:
            try:
                with engine.connect() as conn:
                    existing_new = conn.execute(
                        text("SELECT 1 FROM theme_analysis WHERE theme = :theme"),
                        {"theme": new_name},
                    ).fetchone()
                    if not existing_new:
                        conn.execute(
                            text(
                                """
                                UPDATE theme_analysis SET theme = :new_name, updated_at = datetime('now')
                                WHERE theme = :old_name
                                """
                            ),
                            {"new_name": new_name, "old_name": old_name},
                        )
                    else:
                        conn.execute(
                            text("DELETE FROM theme_analysis WHERE theme = :old_name"),
                            {"old_name": old_name},
                        )
                    conn.commit()
            except Exception as e:
                logger.error(f"迁移主题分析记录失败: {e}")

        return updated_count

    def delete_theme(self, theme: str) -> int:
        """删除主题：从所有数据库中包含该主题的论文里，摘除 theme 字段中对应的分隔符片段
        （论文本身不会被删除，同一篇论文若还归属其他主题，其他主题标签会被保留），
        并移除对应的关键词配置与趋势分析记录。

        Returns:
            实际被移除该主题标签的论文数量。
        """
        theme = validate_theme_name(theme)

        theme_filter = theme_match_sql("theme", "theme")
        theme_param = theme_match_param(theme)
        updated_count = 0
        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    rows = conn.execute(
                        text(f"SELECT id, theme FROM papers WHERE {theme_filter}"),
                        {"theme": theme_param},
                    ).fetchall()
                    for paper_id, raw_theme in rows:
                        new_theme_value = remove_theme(raw_theme, theme)
                        conn.execute(
                            text("UPDATE papers SET theme = :theme WHERE id = :id"),
                            {"theme": new_theme_value, "id": paper_id},
                        )
                    conn.commit()
                    updated_count += len(rows)
            except Exception as e:
                logger.error(f"删除主题失败 [{db_name}]: {e}")
                continue

        # 清理关键词配置
        keywords_map = self._load_keywords()
        if theme in keywords_map:
            keywords_map.pop(theme, None)
            self._save_keywords(keywords_map)

        # 清理趋势分析记录
        engine = self.db_manager.get_engine("arxiv")
        if engine:
            try:
                with engine.connect() as conn:
                    conn.execute(
                        text("DELETE FROM theme_analysis WHERE theme = :theme"),
                        {"theme": theme},
                    )
                    conn.commit()
            except Exception as e:
                logger.error(f"删除主题分析记录失败: {e}")

        return updated_count

    def update_theme_analysis(self, theme: str, content: str) -> None:
        """更新主题分析"""
        engine = self.db_manager.get_engine("arxiv")
        if not engine:
            return

        try:
            with engine.connect() as conn:
                # 使用 INSERT OR REPLACE
                conn.execute(
                    text(
                        """
                        INSERT INTO theme_analysis (theme, analysis_content, updated_at)
                        VALUES (:theme, :content, datetime('now'))
                        ON CONFLICT(theme) DO UPDATE SET
                            analysis_content = excluded.analysis_content,
                            updated_at = datetime('now')
                    """
                    ),
                    {"theme": theme, "content": content},
                )
                conn.commit()
        except Exception as e:
            logger.error(f"更新主题分析失败: {e}")
            raise

    # ──────────────────────────────────────────────
    # 主题分组（子树目录）管理
    # ──────────────────────────────────────────────

    def _load_groups(self) -> List[ThemeGroup]:
        """从 theme_groups.json 加载分组配置"""
        if not self.groups_file.exists():
            return []
        try:
            with open(self.groups_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            groups = data.get("groups", [])
            return [ThemeGroup(**g) for g in groups]
        except Exception as e:
            logger.error(f"加载主题分组失败: {e}")
            return []

    def _save_groups(self, groups: List[ThemeGroup]) -> None:
        """保存分组配置到 theme_groups.json"""
        try:
            with open(self.groups_file, "w", encoding="utf-8") as f:
                json.dump(
                    {"groups": [g.model_dump() for g in groups]},
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception as e:
            logger.error(f"保存主题分组失败: {e}")

    def get_groups_tree(self) -> ThemeGroupTree:
        """获取分组树结构（含未分组主题）"""
        groups = self._load_groups()
        # 获取所有已知主题名
        all_themes = {t.name for t in self.get_all_themes()}
        # 收集已分配到分组的主题
        assigned: set = set()
        for g in groups:
            # 只保留当前仍然存在的主题名
            g.theme_names = [t for t in g.theme_names if t in all_themes]
            assigned.update(g.theme_names)
        # 未分组 = 全部主题 - 已分配
        ungrouped = sorted(all_themes - assigned)
        return ThemeGroupTree(groups=groups, ungrouped=ungrouped)

    def create_group(self, name: str, parent_id: Optional[str] = None) -> ThemeGroup:
        """创建新分组（parent_id 非空时创建为某文件夹下的子文件夹）"""
        import uuid

        groups = self._load_groups()
        if parent_id:
            if not any(g.id == parent_id for g in groups):
                raise ValueError("父分组不存在，无法创建子分组")
        group = ThemeGroup(
            id=f"group_{uuid.uuid4().hex[:8]}",
            name=name,
            theme_names=[],
            parent_id=parent_id,
        )
        groups.append(group)
        self._save_groups(groups)
        return group

    @staticmethod
    def _collect_subtree_ids(groups: List[ThemeGroup], group_id: str) -> List[str]:
        """收集分组及其所有后代分组的 ID（用于删除文件夹时级联删除子树）。"""
        ids = [group_id]
        changed = True
        while changed:
            changed = False
            for g in groups:
                if g.parent_id in ids and g.id not in ids:
                    ids.append(g.id)
                    changed = True
        return ids

    def update_group(self, group_id: str, name: str) -> Optional[ThemeGroup]:
        """更新分组名称"""
        groups = self._load_groups()
        for g in groups:
            if g.id == group_id:
                g.name = name
                self._save_groups(groups)
                return g
        return None

    def delete_group(self, group_id: str) -> bool:
        """删除分组（组内主题自动移入未分组；子分组会随父文件夹一并删除）"""
        groups = self._load_groups()
        ids_to_delete = set(self._collect_subtree_ids(groups, group_id))
        new_groups = [g for g in groups if g.id not in ids_to_delete]
        if len(new_groups) == len(groups):
            return False
        self._save_groups(new_groups)
        return True

    def assign_theme_to_group(self, theme_name: str, group_id: Optional[str]) -> bool:
        """将主题移入指定分组（group_id=None 表示移入未分组）"""
        groups = self._load_groups()
        # 先从所有分组中移除该主题
        for g in groups:
            if theme_name in g.theme_names:
                g.theme_names.remove(theme_name)
        # 如果指定了目标分组，添加进去
        if group_id:
            for g in groups:
                if g.id == group_id:
                    if theme_name not in g.theme_names:
                        g.theme_names.append(theme_name)
                    break
        self._save_groups(groups)
        return True

    # ──────────────────────────────────────────────
    # 主题关联分析（关系图）
    # ──────────────────────────────────────────────

    @staticmethod
    def _keyword_similarity_edges(
        theme_names: List[str], top_n: int = 50, min_sim: float = 0.15
    ) -> Dict[tuple, int]:
        """当共现数据为空时，基于主题名称词汇 Jaccard 相似度计算 fallback 边。

        算法：
        - 对每个主题名称分词（中文按字符 bigram，英文按空格/下划线拆分）
        - 两两计算 Jaccard 相似度 = |A ∩ B| / |A ∪ B|
        - 相似度超过 min_sim 的主题对生成边，权重 = round(sim * 100)
        - 限制最多返回 top_n 条边（按相似度降序）

        Returns:
            co_occurrence-like dict: {(themeA, themeB): weight}
        """
        import re
        from itertools import combinations

        def tokenize(name: str) -> set:
            """将主题名称分解为 token 集合（同时支持中英文）。"""
            # 英文词：按非字母数字分割
            english_words = set(re.findall(r"[a-zA-Z]+", name.lower()))
            # 中文 bigram：连续中文字符按 2-gram 滑窗切分
            chinese_chars = re.sub(r"[^\u4e00-\u9fff]", "", name)
            chinese_bigrams = {chinese_chars[i:i+2] for i in range(len(chinese_chars) - 1)}
            single_chars = set(chinese_chars)
            return english_words | chinese_bigrams | single_chars

        token_map = {name: tokenize(name) for name in theme_names}
        sim_list = []
        for a, b in combinations(theme_names, 2):
            ta, tb = token_map[a], token_map[b]
            union = len(ta | tb)
            if union == 0:
                continue
            sim = len(ta & tb) / union
            if sim >= min_sim:
                key = tuple(sorted([a, b]))
                sim_list.append((key, sim))

        # 按相似度降序，限制返回数量
        sim_list.sort(key=lambda x: x[1], reverse=True)
        return {key: max(1, round(sim * 100)) for key, sim in sim_list[:top_n]}

    def get_theme_relationships(
        self, min_co_occurrence: int = 1, top_n_links: int = 200
    ) -> ThemeRelationshipGraph:
        """计算主题间的关联度，基于真实共现数据。

        关联度定义：两主题同时出现在同一篇论文的 theme 字段中的频率。
        - 扫描所有论文的 theme 字段（pipe-delimited 多值存储）
        - 统计每对主题的共现次数
        - 归一化为 0-1 的关联强度（共现次数 / 最大共现次数）
        - 过滤掉共现次数低于 min_co_occurrence 的边
        - 限制返回边数为 top_n_links，避免图过于密集

        Returns:
            ThemeRelationshipGraph，包含 nodes 和 links
        """
        from collections import defaultdict
        from itertools import combinations

        # 1. 收集所有论文的主题列表，同时统计每个主题的论文数
        theme_paper_count: Dict[str, int] = defaultdict(int)
        # co_occurrence[(themeA, themeB)] = 共现次数
        co_occurrence: Dict[tuple, int] = defaultdict(int)

        for db_name, engine in self.db_manager.engines.items():
            try:
                with engine.connect() as conn:
                    rows = conn.execute(
                        text(
                            """
                            SELECT theme FROM papers
                            WHERE theme IS NOT NULL AND theme != ''
                            """
                        )
                    ).fetchall()
                    for row in rows:
                        themes_in_paper = list(split_themes(row[0]))
                        if not themes_in_paper:
                            continue
                        # 每个主题的论文计数 +1
                        for t in themes_in_paper:
                            theme_paper_count[t] += 1
                        # 两两组合统计共现（combinations 保证有序对，避免重复）
                        for pair in combinations(sorted(set(themes_in_paper)), 2):
                            co_occurrence[pair] += 1
            except Exception as e:
                logger.error(f"获取主题关联数据失败 [{db_name}]: {e}")
                continue

        # 2. 构建节点列表（按论文数降序）
        sorted_themes = sorted(
            theme_paper_count.items(), key=lambda kv: kv[1], reverse=True
        )
        nodes = [
            ThemeRelationshipNode(name=name, paper_count=count)
            for name, count in sorted_themes
        ]

        # 3. 构建边列表，过滤并归一化
        # 如果没有共现数据（所有论文均为单主题），使用关键词名称相似度作为 fallback
        if not co_occurrence:
            co_occurrence = self._keyword_similarity_edges(list(theme_paper_count.keys()))

        if not co_occurrence:
            return ThemeRelationshipGraph(nodes=nodes, links=[])

        max_co = max(co_occurrence.values())
        if max_co == 0:
            return ThemeRelationshipGraph(nodes=nodes, links=[])

        # 过滤低于阈值的边，按共现次数降序排列
        filtered_links = [
            (pair, count)
            for pair, count in co_occurrence.items()
            if count >= min_co_occurrence
        ]
        filtered_links.sort(key=lambda x: x[1], reverse=True)

        # 限制返回边数
        filtered_links = filtered_links[:top_n_links]

        links = [
            ThemeRelationshipLink(
                source=pair[0],
                target=pair[1],
                strength=round(count / max_co, 4),
                co_occurrence=count,
            )
            for pair, count in filtered_links
        ]

        # 4. 过滤孤立节点（有边时移除无连线的节点减少视觉噪声；无边时保留所有节点展示分布）
        if links:
            linked_themes: set = set()
            for link in links:
                linked_themes.add(link.source)
                linked_themes.add(link.target)
            nodes = [n for n in nodes if n.name in linked_themes]

        return ThemeRelationshipGraph(nodes=nodes, links=links)


# 服务单例
_theme_service: Optional[ThemeService] = None


def get_theme_service() -> ThemeService:
    """获取主题服务实例"""
    global _theme_service
    if _theme_service is None:
        _theme_service = ThemeService()
    return _theme_service
