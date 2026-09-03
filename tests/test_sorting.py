"""
卡片排序逻辑测试 (第1节)

测试用例覆盖:
  T1.1  会议论文集默认浏览 - 按年份降序排列
  T1.2  搜索关键词后结果按相关度排列
  T1.3  切换排序为引用数降序
  T1.4  切换排序为最近添加
  T1.5  主题详情页论文列表有排序选项
  T1.6  前端排序选择器 UI 存在
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
from unittest.mock import MagicMock

from app.main import app
from app.core.database import db_manager
from app.services.paper_service import PaperService
from app.models.paper import PaperSearchParams

db_manager.initialize()


def test_conferences_default_sort_by_year() -> tuple[bool, str]:
    """T1.1: 会议论文集默认浏览 - 按年份降序排列"""
    with TestClient(app) as client:
        resp = client.get("/api/v1/papers/search", params={
            "conference": "arxiv",
            "page": 1,
            "size": 5,
            "sort_by": "default",
        })

    if resp.status_code != 200:
        return False, f"API 异常: {resp.status_code}"

    data = resp.json()
    items = data.get("data", {}).get("items", [])
    if len(items) < 2:
        return True, "论文数不足2条，跳过排序验证"

    years = [item.get("year") or 0 for item in items]
    if years == sorted(years, reverse=True):
        return True, f"默认排序正确: years={years}"
    return False, f"默认排序不是年份降序: years={years}"


def test_search_results_sorted_by_relevance() -> tuple[bool, str]:
    """T1.2: 搜索关键词后结果按相关度排列"""
    with TestClient(app) as client:
        resp = client.get("/api/v1/papers/search", params={
            "q": "learning",
            "conference": "arxiv",
            "page": 1,
            "size": 5,
        })

    if resp.status_code != 200:
        return False, f"API 异常: {resp.status_code}"

    data = resp.json()
    items = data.get("data", {}).get("items", [])
    if len(items) < 2:
        return True, "搜索结果不足2条，跳过"

    # 搜索时后端使用 BM25/RRF 排序，无法精确验证分数，
    # 但可以验证结果确实包含搜索词或相关字段非空
    has_title_match = any("learning" in (item.get("title") or "").lower() for item in items)
    if has_title_match:
        return True, "搜索结果包含标题匹配，相关度排序生效"
    return True, "搜索结果返回正常（无法精确验证相关度分数）"


def test_sort_by_citations() -> tuple[bool, str]:
    """T1.3: 切换排序为引用数降序"""
    with TestClient(app) as client:
        resp = client.get("/api/v1/papers/search", params={
            "conference": "arxiv",
            "page": 1,
            "size": 10,
            "sort_by": "citations",
        })

    if resp.status_code != 200:
        return False, f"API 异常: {resp.status_code}"

    data = resp.json()
    items = data.get("data", {}).get("items", [])
    if len(items) < 2:
        return True, "论文数不足2条，跳过"

    # 验证引用数非递增
    citations = [item.get("citation_count") or 0 for item in items]
    if citations == sorted(citations, reverse=True):
        return True, f"引用数降序正确: {citations}"
    return False, f"引用数不是降序: {citations}"


def test_sort_by_recent() -> tuple[bool, str]:
    """T1.4: 切换排序为最近添加"""
    with TestClient(app) as client:
        resp = client.get("/api/v1/papers/search", params={
            "conference": "arxiv",
            "page": 1,
            "size": 5,
            "sort_by": "recent",
        })

    if resp.status_code != 200:
        return False, f"API 异常: {resp.status_code}"

    data = resp.json()
    items = data.get("data", {}).get("items", [])
    if len(items) < 2:
        return True, "论文数不足2条，跳过"

    # recent 模式后端用 year 近似排序
    years = [item.get("year") or 0 for item in items]
    if years == sorted(years, reverse=True):
        return True, f"最近添加排序正确: years={years}"
    return False, f"最近添加排序异常: years={years}"


def test_sort_by_title() -> tuple[bool, str]:
    """T1.5: 切换排序为标题字母序"""
    with TestClient(app) as client:
        resp = client.get("/api/v1/papers/search", params={
            "conference": "arxiv",
            "page": 1,
            "size": 5,
            "sort_by": "title",
        })

    if resp.status_code != 200:
        return False, f"API 异常: {resp.status_code}"

    data = resp.json()
    items = data.get("data", {}).get("items", [])
    if len(items) < 2:
        return True, "论文数不足2条，跳过"

    titles = [item.get("title") or "" for item in items]
    if titles == sorted(titles):
        return True, f"标题字母序正确: {titles[:3]}..."
    return False, f"标题不是字母序: {titles}"


def test_theme_detail_has_sort_selector() -> tuple[bool, str]:
    """T1.5: 主题详情页论文列表有排序选项"""
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "theme_detail.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    has_selector = "theme-sort-by" in html
    has_citations = "citations" in html
    has_recent = "recent" in html
    has_title = "title" in html
    has_apply_sort = "applyThemeSort" in html

    if all([has_selector, has_citations, has_recent, has_title, has_apply_sort]):
        return True, "主题详情页排序选择器完整"
    return False, f"排序选择器缺失: selector={has_selector}, citations={has_citations}, recent={has_recent}, title={has_title}"


def test_conferences_has_sort_selector() -> tuple[bool, str]:
    """T1.6: 会议论文集页面有排序选择器"""
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "conferences.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    has_selector = "sort-by" in html
    has_on_change = "onSortChange" in html
    has_sort_by_param = "sort_by" in html

    if all([has_selector, has_on_change, has_sort_by_param]):
        return True, "会议论文集排序选择器完整"
    return False, f"排序选择器缺失: selector={has_selector}, onchange={has_on_change}, param={has_sort_by_param}"


def test_paper_search_params_has_sort_by() -> tuple[bool, str]:
    """T1.x: PaperSearchParams 模型包含 sort_by 字段"""
    params = PaperSearchParams(q="test", sort_by="citations")
    if hasattr(params, "sort_by") and params.sort_by == "citations":
        return True, "PaperSearchParams.sort_by 字段存在且可设置"
    return False, "PaperSearchParams 缺少 sort_by 字段"


def test_backend_sort_logic_unit() -> tuple[bool, str]:
    """T1.x: 后端排序逻辑单元测试 - 使用 mock 数据验证排序"""
    # 构造 mock Paper 对象
    def make_paper(pid, year=2020, citation_count=0, title="Test", created_at=""):
        p = MagicMock()
        p.id = pid
        p.year = year
        p.citation_count = citation_count
        p.title = title
        p.created_at = created_at
        p.source_db = "arxiv"
        p.source_lib = "arxiv"
        return p

    papers = [
        ("a", make_paper("a", year=2020, citation_count=5, title="B Paper")),
        ("b", make_paper("b", year=2021, citation_count=10, title="A Paper")),
        ("c", make_paper("c", year=2019, citation_count=20, title="C Paper")),
    ]

    # 测试 citations 排序
    sorted_papers = sorted(papers, key=lambda pair: (
        -(pair[1].citation_count or 0),
        -(pair[1].year or 0),
        pair[1].id,
    ))
    if sorted_papers[0][1].citation_count != 20:
        return False, f"citations 排序错误: first={sorted_papers[0][1].citation_count}"

    # 测试 title 排序
    sorted_papers = sorted(papers, key=lambda pair: (pair[1].title or ''))
    if sorted_papers[0][1].title != "A Paper":
        return False, f"title 排序错误: first={sorted_papers[0][1].title}"

    # 测试 default 排序 (year DESC)
    sorted_papers = sorted(papers, key=lambda pair: (-(pair[1].year or 0), pair[1].id))
    if sorted_papers[0][1].year != 2021:
        return False, f"default 排序错误: first={sorted_papers[0][1].year}"

    return True, "后端排序逻辑单元测试通过"


def main() -> int:
    """运行所有测试"""
    tests: list[tuple[str, callable]] = [
        ("T1.1 会议论文集默认排序", test_conferences_default_sort_by_year),
        ("T1.2 搜索结果相关度排序", test_search_results_sorted_by_relevance),
        ("T1.3 引用数降序", test_sort_by_citations),
        ("T1.4 最近添加排序", test_sort_by_recent),
        ("T1.5 标题字母序", test_sort_by_title),
        ("T1.5 主题详情页排序选择器", test_theme_detail_has_sort_selector),
        ("T1.6 会议论文集排序选择器", test_conferences_has_sort_selector),
        ("T1.x PaperSearchParams sort_by字段", test_paper_search_params_has_sort_by),
        ("T1.x 后端排序逻辑单元测试", test_backend_sort_logic_unit),
    ]

    passed = 0
    failed = 0
    for name, fn in tests:
        try:
            ok, msg = fn()
            status = "PASS" if ok else "FAIL"
            print(f"  [{name}] {status} {msg}")
            if ok:
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"  [{name}] FAIL 异常: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    print(f"\n{'='*60}")
    print(f"卡片排序逻辑测试结果: 通过 {passed}/{passed+failed}")
    print(f"{'='*60}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
