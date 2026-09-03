"""
论文服务层单元测试
验证搜索、CRUD、统计等核心业务逻辑
"""
import pytest
from sqlalchemy import text

from app.exceptions import NotFoundException, ValidationException
from app.models.paper import PaperSearchParams, PaperUpdate


class TestPaperSearch:
    """论文搜索测试"""

    def test_search_with_keyword(self, populated_db, paper_service):
        """关键词搜索"""
        params = PaperSearchParams(q="attention", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total > 0
        assert any("Attention" in p.title for p in papers)

    def test_search_empty_query(self, populated_db, paper_service):
        """空查询返回所有论文"""
        params = PaperSearchParams(q=None, page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 3
        assert len(papers) <= 10

    def test_search_with_pagination(self, populated_db, paper_service):
        """分页搜索"""
        params = PaperSearchParams(q=None, page=1, size=2)
        total, papers = paper_service.search_papers(params)
        assert total >= 3
        assert len(papers) == 2

        params_page2 = PaperSearchParams(q=None, page=2, size=2)
        _, papers_page2 = paper_service.search_papers(params_page2)
        assert len(papers_page2) >= 1
        # 确保两页数据不重复
        page1_ids = {p.id for p in papers}
        page2_ids = {p.id for p in papers_page2}
        assert page1_ids.isdisjoint(page2_ids)

    def test_search_filter_by_conference(self, populated_db, paper_service):
        """按会议筛选"""
        params = PaperSearchParams(q=None, conference="arxiv", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 1

    def test_search_filter_by_year(self, populated_db, paper_service):
        """按年份筛选"""
        params = PaperSearchParams(q=None, year=2023, page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 1
        for p in papers:
            assert p.year == 2023

    def test_search_filter_by_theme(self, populated_db, paper_service):
        """按主题筛选（多主题分隔符匹配）"""
        params = PaperSearchParams(q=None, theme="Transformer", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 1

    def test_search_no_results(self, populated_db, paper_service):
        """搜索无结果"""
        params = PaperSearchParams(q="zzz_nonexistent_zzz", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total == 0
        assert len(papers) == 0

    def test_search_fts_query_builder(self, paper_service):
        """FTS 查询构建器"""
        query = paper_service._build_fts_query("attention mechanism")
        assert query is not None
        assert '"attention"' in query
        assert '"mechanism"' in query
        assert " AND " in query

    def test_search_fts_query_empty(self, paper_service):
        """FTS 查询构建器：空查询"""
        query = paper_service._build_fts_query("")
        assert query is None

    def test_search_fts_query_special_chars(self, paper_service):
        """FTS 查询构建器：特殊字符安全处理"""
        query = paper_service._build_fts_query("OR NOT NEAR")
        assert query is not None
        # 保留字应被短语字面量包裹
        assert '"OR"' in query

    def test_extract_quoted_strings(self, paper_service):
        """引号提取"""
        quoted, remaining = paper_service._extract_quoted_strings('"exact title" keyword')
        assert quoted == ["exact title"]
        assert "keyword" in remaining

    def test_search_sort_by_citations(self, populated_db, paper_service):
        """按引用数排序"""
        params = PaperSearchParams(q=None, sort_by="citations", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 1

    def test_search_sort_by_title(self, populated_db, paper_service):
        """按标题排序"""
        params = PaperSearchParams(q=None, sort_by="title", page=1, size=10)
        total, papers = paper_service.search_papers(params)
        assert total >= 1


class TestPaperCRUD:
    """论文 CRUD 测试"""

    def test_get_paper(self, populated_db, paper_service):
        """获取单篇论文"""
        paper = paper_service.get_paper("test_001", "arxiv")
        assert paper.id == "test_001"
        assert paper.title == "Attention Is All You Need"

    def test_get_paper_not_found(self, populated_db, paper_service):
        """论文不存在"""
        with pytest.raises(NotFoundException):
            paper_service.get_paper("nonexistent_id", "arxiv")

    def test_get_paper_wrong_db(self, populated_db, paper_service):
        """数据库不存在"""
        with pytest.raises(NotFoundException):
            paper_service.get_paper("test_001", "nonexistent_db")

    def test_update_paper_summary(self, populated_db, paper_service):
        """更新论文总结"""
        success = paper_service.update_paper_summary("test_001", "arxiv", "新总结")
        assert success is True
        paper = paper_service.get_paper("test_001", "arxiv")
        assert paper.summary == "新总结"

    def test_update_paper_theme(self, populated_db, paper_service):
        """更新论文主题"""
        success = paper_service.update_paper_theme("test_001", "arxiv", "新主题")
        assert success is True
        paper = paper_service.get_paper("test_001", "arxiv")
        assert paper.theme == "新主题"

    def test_update_paper(self, populated_db, paper_service):
        """更新论文信息"""
        update = PaperUpdate(title="Updated Title")
        paper = paper_service.update_paper("test_001", "arxiv", update)
        assert paper.title == "Updated Title"

    def test_update_paper_no_fields(self, populated_db, paper_service):
        """无更新字段"""
        update = PaperUpdate()
        with pytest.raises(ValidationException):
            paper_service.update_paper("test_001", "arxiv", update)

    def test_update_paper_not_found(self, populated_db, paper_service):
        """更新不存在的论文"""
        update = PaperUpdate(title="New")
        with pytest.raises(NotFoundException):
            paper_service.update_paper("nonexistent", "arxiv", update)


class TestPaperStatistics:
    """论文统计测试"""

    def test_get_statistics(self, populated_db, paper_service):
        """获取统计信息"""
        stats = paper_service.get_statistics()
        assert stats.total_count >= 3
        assert 2017 in stats.by_year or 2019 in stats.by_year or 2023 in stats.by_year
        assert stats.with_summary >= 2  # test_001 和 test_003 有总结
        assert stats.with_theme >= 3

    def test_statistics_by_conference(self, populated_db, paper_service):
        """按会议统计"""
        stats = paper_service.get_statistics()
        assert len(stats.by_conference) > 0


class TestPaperByTheme:
    """主题论文检索测试"""

    def test_get_papers_by_theme(self, populated_db, paper_service):
        """获取主题下论文"""
        papers = paper_service.get_papers_by_theme("Transformer")
        assert len(papers) >= 1
        assert any(p.id == "test_001" for p in papers)

    def test_get_papers_by_nonexistent_theme(self, populated_db, paper_service):
        """不存在的主题返回空"""
        papers = paper_service.get_papers_by_theme("不存在的主题")
        assert len(papers) == 0
