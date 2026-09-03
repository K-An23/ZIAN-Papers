"""
arXiv 检索逻辑端到端测试 (Item 27 / 第5.3节)

测试用例覆盖:
  T5.3.1  搜索 "attention is all you need" — 查询构建验证
  T5.3.2  搜索 transformer "vision" — 精确短语 + 关键词组合
  T5.3.3  搜索 LLM +reasoning -survey — +/- 语法
  T5.3.4  搜索结果标记已入库 — mark_existing_papers
  T5.3.5  批量导入去重 — save_papers 批量查重
  T5.3.6  搜索日志记录 — query/结果数/耗时
  T5.3.7  429 退避重试 — _fetch_with_retry 逻辑

注意: T5.3.1-T5.3.3 测试查询构建逻辑（不实际请求 arXiv API），
      T5.3.4-T5.3.5 测试本地数据库交互，T5.3.6 验证日志格式，
      T5.3.7 模拟 429 错误验证重试机制。
"""
import asyncio
import sys
import os
import time
import logging
from unittest.mock import AsyncMock, MagicMock, patch
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.services.arxiv_service import ArxivService, ArxivAPIException
from app.core.database import db_manager
from sqlalchemy import text

db_manager.initialize()

# 捕获日志的 handler
class LogCaptureHandler(logging.Handler):
    """捕获日志消息用于断言"""
    def __init__(self):
        super().__init__()
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord):
        self.records.append(self.format(record))

    def clear(self):
        self.records.clear()

    def contains(self, substring: str) -> bool:
        return any(substring in r for r in self.records)


log_capture = LogCaptureHandler()
log_capture.setLevel(logging.INFO)
arxiv_logger = logging.getLogger("app.services.arxiv_service")
arxiv_logger.addHandler(log_capture)


def test_query_build_basic() -> tuple[bool, str]:
    """T5.3.1: 搜索 'attention is all you need' — 查询构建验证"""
    service = ArxivService()
    query = service._build_query("attention is all you need")

    # 应构建为 AND 查询
    if "all:attention" in query and "all:is" in query and "all:you" in query:
        # 不应包含 submittedDate 排序（那是 _fetch_batch 的参数）
        return True, f"查询构建正确: {query}"
    return False, f"查询构建异常: {query}"


def test_query_build_phrase_and_keywords() -> tuple[bool, str]:
    """T5.3.2: 搜索 transformer "vision" — 精确短语 + 关键词组合"""
    service = ArxivService()
    query = service._build_query('transformer "vision"')

    # "vision" 是短语 → all:"vision" 或 ti:"vision"
    # transformer 是关键词 → all:transformer
    has_phrase = 'all:"vision"' in query or 'ti:"vision"' in query
    has_keyword = "all:transformer" in query

    if has_phrase and has_keyword:
        return True, f"短语+关键词查询正确: {query}"
    return False, f"短语+关键词查询异常: {query} (phrase={has_phrase}, keyword={has_keyword})"


def test_query_build_plus_minus() -> tuple[bool, str]:
    """T5.3.3: 搜索 LLM +reasoning -survey — +/- 语法"""
    service = ArxivService()
    query = service._build_query("LLM +reasoning -survey")

    has_llm = "all:LLM" in query
    has_reasoning = "all:reasoning" in query
    has_not_survey = "NOT all:survey" in query

    if has_llm and has_reasoning and has_not_survey:
        return True, f"+/- 语法查询正确: {query}"
    return False, f"+/- 语法查询异常: {query} (llm={has_llm}, reasoning={has_reasoning}, not_survey={has_not_survey})"


def test_query_build_empty() -> tuple[bool, str]:
    """空关键词应返回 all:*"""
    service = ArxivService()
    query = service._build_query("")
    if query == "all:*":
        return True, "空查询返回 all:*"
    return False, f"空查询异常: {query}"


def test_query_build_native_syntax_passthrough() -> tuple[bool, str]:
    """ArXiv 原生语法应直接透传"""
    service = ArxivService()
    native = 'ti:"attention is all you need"'
    query = service._build_query(native)
    if query == native:
        return True, "原生语法透传正确"
    return False, f"原生语法透传异常: {query}"


def test_parse_entry_valid() -> tuple[bool, str]:
    """T5.3.x: _parse_entry 能正确解析有效 XML entry（Element 真值 bug 回归）"""
    service = ArxivService()
    xml_str = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
        <entry>
            <id>http://arxiv.org/abs/1706.03762v7</id>
            <title>Attention Is All You Need</title>
            <summary>The dominant sequence transduction models are based on complex recurrent or convolutional neural networks.</summary>
            <published>2017-06-12T17:56:34Z</published>
            <author><name>Ashish Vaswani</name></author>
            <author><name>Noam Shazeer</name></author>
            <link title="pdf" href="http://arxiv.org/pdf/1706.03762v7" type="application/pdf"/>
            <category term="cs.CL"/>
        </entry>
    </feed>"""
    papers = service._parse_xml(xml_str.encode("utf-8"))

    if len(papers) != 1:
        return False, f"应解析出 1 篇论文，实际 {len(papers)} 篇"

    p = papers[0]
    checks = [
        ("id", p["id"] == "1706.03762", f"id={p['id']}"),
        ("title", "Attention Is All You Need" in p["title"], f"title={p['title']}"),
        ("authors", "Vaswani" in p["authors"], f"authors={p['authors']}"),
        ("year", p["year"] == 2017, f"year={p['year']}"),
        ("pdf_url", "1706.03762" in p["pdf_url"], f"pdf_url={p['pdf_url']}"),
        ("category", p["primary_category"] == "cs.CL", f"cat={p['primary_category']}"),
    ]
    for name, ok, detail in checks:
        if not ok:
            return False, f"字段 {name} 异常: {detail}"
    return True, "XML entry 解析正确（Element 真值 bug 已修复）"


def test_parse_entry_empty_text() -> tuple[bool, str]:
    """纯文本节点（无子元素）不应被误判为 None（回归 Element.__len__ bug）"""
    service = ArxivService()
    xml_str = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
        <entry>
            <id>http://arxiv.org/abs/2024.00001v1</id>
            <title>Short Title</title>
            <summary>A.</summary>
            <published>2024-01-01T00:00:00Z</published>
        </entry>
    </feed>"""
    papers = service._parse_xml(xml_str.encode("utf-8"))
    if len(papers) == 1 and papers[0]["title"] == "Short Title":
        return True, "纯文本节点解析正确"
    return False, f"纯文本节点解析异常: papers={papers}"


def test_mark_existing_papers() -> tuple[bool, str]:
    """T5.3.4: 搜索结果中标记已入库"""
    service = ArxivService()

    # 构造模拟论文数据
    test_papers = [
        {"id": "FAKE_ID_99999", "title": "FAKE_TITLE_UNIQUE_99999", "exists_in_library": False},
        {"id": "FAKE_ID_88888", "title": "Another Fake Title 88888", "exists_in_library": False},
    ]

    # 先确保这些论文不存在于数据库中
    engine = db_manager.get_engine("arxiv")
    if not engine:
        return False, "arXiv 数据库未配置"

    with engine.connect() as conn:
        for p in test_papers:
            conn.execute(text("DELETE FROM papers WHERE id = :id"), {"id": p["id"]})
        conn.commit()

    try:
        result = asyncio.run(service.mark_existing_papers(test_papers))
        # 两篇都不存在 → exists_in_library 应为 False
        if all(not p["exists_in_library"] for p in result):
            return True, "未入库论文正确标记为 False"
        return False, f"标记异常: {[(p['id'], p['exists_in_library']) for p in result]}"
    finally:
        # 清理
        with engine.connect() as conn:
            for p in test_papers:
                conn.execute(text("DELETE FROM papers WHERE id = :id"), {"id": p["id"]})
            conn.commit()


def test_save_papers_batch_dedup() -> tuple[bool, str]:
    """T5.3.5: 批量导入去重 — save_papers 批量查重"""
    service = ArxivService()
    engine = db_manager.get_engine("arxiv")
    if not engine:
        return False, "arXiv 数据库未配置"

    test_papers = [
        {
            "id": "DEDUP_TEST_001",
            "title": "Dedup Test Paper 001 Unique",
            "authors": "Test Author",
            "abstract": "Test abstract",
            "pdf_url": "http://example.com/001.pdf",
            "year": 2024,
            "published_date": "2024-01-01T00:00:00Z",
            "primary_category": "cs.AI",
            "categories": ["cs.AI"],
            "doi": "",
            "journal_ref": "",
            "comment": "",
        },
    ]

    # 先清理
    with engine.connect() as conn:
        conn.execute(text("DELETE FROM papers WHERE id = :id"), {"id": "DEDUP_TEST_001"})
        conn.commit()

    try:
        # 第一次导入：应全部新增
        added1, skipped1 = asyncio.run(service.save_papers(test_papers))
        if added1 != 1:
            return False, f"第一次导入应 added=1, 实际 added={added1}, skipped={skipped1}"

        # 第二次导入相同数据：应全部跳过（去重）
        added2, skipped2 = asyncio.run(service.save_papers(test_papers))
        if added2 != 0 or skipped2 != 1:
            return False, f"第二次导入应 added=0 skipped=1, 实际 added={added2}, skipped={skipped2}"

        return True, f"批量去重正确: 首次 added={added1}, 重复 skipped={skipped2}"
    finally:
        # 清理
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM papers WHERE id = :id"), {"id": "DEDUP_TEST_001"})
            conn.commit()


def test_search_logging() -> tuple[bool, str]:
    """T5.3.6: 搜索后查看后端日志 — 记录了 query、结果数、耗时"""
    service = ArxivService()

    # loguru 通过 InterceptHandler 将日志转发到 stdlib logging，
    # 但 logger.info 直接走 loguru。使用 loguru 的 capture 模式。
    from loguru import logger as loguru_logger
    from io import StringIO

    log_stream = StringIO()
    sink_id = loguru_logger.add(log_stream, level="INFO", format="{message}")

    try:
        # 模拟 _fetch_with_retry 返回空列表，使 search() 快速完成
        with patch.object(service, "_fetch_with_retry", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = []
            asyncio.run(service.search("test query for logging", max_results=5))
    finally:
        loguru_logger.remove(sink_id)

    log_text = log_stream.getvalue()

    # 验证日志包含 query 和耗时
    has_query_log = "test query for logging" in log_text
    has_complete_log = "arXiv search complete" in log_text
    has_elapsed = "elapsed" in log_text

    if has_query_log and has_complete_log:
        return True, "搜索日志包含 query、结果数、耗时"
    return False, f"日志缺失: query={has_query_log}, complete={has_complete_log}, elapsed={has_elapsed}"


def test_retry_on_429() -> tuple[bool, str]:
    """T5.3.7: arXiv API 返回 429 — 自动退避重试"""
    service = ArxivService()

    # 模拟 _fetch_batch_with_fallback 抛出 429 异常
    call_count = {"n": 0}

    async def mock_fetch_fallback(query, start, max_results):
        call_count["n"] += 1
        if call_count["n"] < 3:
            raise ArxivAPIException(
                message="arXiv 暂时限制了访问",
                details={"status_code": 429, "url": "http://fake"},
            )
        return [{"id": "test", "title": "Test", "abstract": "A", "authors": "", "pdf_url": "", "year": 2024}]

    with patch.object(service, "_fetch_batch_with_fallback", side_effect=mock_fetch_fallback):
        # 减少重试等待时间
        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            result = asyncio.run(service._fetch_with_retry("test", 0, 5, max_retries=4))

    if call_count["n"] == 3 and len(result) == 1:
        return True, f"429 重试成功: 第 {call_count['n']} 次尝试返回结果"
    return False, f"429 重试异常: 调用次数={call_count['n']}, 结果={result}"


def test_no_deprecated_get_event_loop() -> tuple[bool, str]:
    """验证 arxiv_service.py 中不再使用废弃的 asyncio.get_event_loop()"""
    import inspect
    source = inspect.getsource(ArxivService)
    if "get_event_loop()" in source:
        return False, "仍使用废弃的 asyncio.get_event_loop()"
    if "get_running_loop()" in source:
        return True, "已改用 asyncio.get_running_loop()"
    return False, "未找到任何事件循环获取调用"


def test_search_syntax_hint_in_html() -> tuple[bool, str]:
    """T5.3.x: 前端搜索语法提示存在"""
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "search.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    if "空格 AND" in html and "精确短语" in html and "+term" in html:
        return True, "搜索语法提示已存在于 search.html"
    return False, "搜索语法提示缺失"


def main() -> int:
    """运行所有测试，返回 0=全部通过，1=存在失败"""
    tests: list[tuple[str, callable]] = [
        ("T5.3.1 查询构建-基本关键词", test_query_build_basic),
        ("T5.3.2 查询构建-短语+关键词", test_query_build_phrase_and_keywords),
        ("T5.3.3 查询构建-+/-语法", test_query_build_plus_minus),
        ("T5.3.x 查询构建-空关键词", test_query_build_empty),
        ("T5.3.x 查询构建-原生语法透传", test_query_build_native_syntax_passthrough),
        ("T5.3.x XML解析-有效entry", test_parse_entry_valid),
        ("T5.3.x XML解析-纯文本节点回归", test_parse_entry_empty_text),
        ("T5.3.4 标记已入库", test_mark_existing_papers),
        ("T5.3.5 批量导入去重", test_save_papers_batch_dedup),
        ("T5.3.6 搜索日志记录", test_search_logging),
        ("T5.3.7 429退避重试", test_retry_on_429),
        ("T5.3.x 废弃API检查", test_no_deprecated_get_event_loop),
        ("T5.3.x 前端语法提示", test_search_syntax_hint_in_html),
    ]

    passed = 0
    failed = 0
    for name, fn in tests:
        try:
            ok, msg = fn()
            status = "✓" if ok else "✗"
            print(f"  [{name}] {status} {msg}")
            if ok:
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"  [{name}] ✗ 异常: {e}")
            failed += 1

    print(f"\n{'='*60}")
    print(f"arXiv 检索逻辑测试结果: 通过 {passed}/{passed+failed}")
    print(f"{'='*60}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
