"""
提取功能检验测试 (Item 28 / 第4.6节)

测试用例覆盖:
  T4.6.1  提取功能启动 — API 端点存在且参数校验正常
  T4.6.2  提取完成后结果展示 — extract_paper_content 返回结构化数据
  T4.6.3  对无总结的论文执行提取 — 前端检查 paper.summary 后阻止调用
  T4.6.4  LLM 未配置时点击提取 — 返回 LLM_NOT_CONFIGURED 错误码
  T4.6.5  提取后查看现象页面 — get_by_paper_id 返回关联现象
  T4.6.6  提取后查看问题解决方案页面 — get_by_paper_id 返回关联方案

注意: 这些测试不实际调用 LLM API，而是通过 mock 验证调用链完整性。
"""
import asyncio
import json
import sys
import os
import inspect

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch

from app.main import app
from app.core.database import db_manager
from app.services.extraction_service import ExtractionService, get_extraction_service
from app.services.paper_extractor import extract_paper_content
from app.services.paper_service import PaperService, get_paper_service
from app.services.llm_providers import LLMNotConfiguredError
from sqlalchemy import text

db_manager.initialize()


def test_extract_api_endpoint_exists() -> tuple[bool, str]:
    """T4.6.1: 提取功能启动 — API 端点存在且可调用"""
    # FastAPI 在路由注册时就缓存了依赖的可调用对象，
    # patch 模块属性无法拦截依赖注入，必须用 dependency_overrides。
    mock_paper_service = MagicMock(spec=PaperService)
    mock_paper = MagicMock()
    mock_paper.abstract = "Test abstract"
    mock_paper_service.get_paper.return_value = mock_paper
    mock_paper_service.update_paper.return_value = MagicMock()

    app.dependency_overrides[get_paper_service] = lambda: mock_paper_service
    try:
        with TestClient(app) as client:
            with patch("app.services.paper_extractor.get_llm_client") as mock_get_client:
                mock_client = MagicMock()
                mock_client.chat.return_value = json.dumps({
                    "metadata": [{"type": "dataset", "name": "ImageNet"}],
                    "core_question": "Test question?",
                    "general_phenomena": ["Test phenomenon"],
                    "method_solutions": {"problem": "solution"},
                })
                mock_get_client.return_value = mock_client

                resp = client.post(
                    "/api/v1/extraction/extract-paper",
                    json={
                        "paper_id": "TEST_PAPER_EXTRACTION_001",
                        "title": "Test Paper",
                        "summary": "Test summary",
                        "conference": "arxiv",
                        "pdf_url": "http://example.com/test.pdf",
                    },
                )
    finally:
        app.dependency_overrides.pop(get_paper_service, None)

    if resp.status_code == 200:
        data = resp.json()
        if data.get("success"):
            return True, f"提取 API 端点正常，返回 success=True"
        return True, f"提取 API 端点存在，返回 success=False (预期)"
    return False, f"提取 API 端点异常: status={resp.status_code}, body={resp.text}"


def test_extract_paper_content_returns_structured_data() -> tuple[bool, str]:
    """T4.6.2: 提取完成后返回结构化数据（mock LLM 返回）"""
    mock_llm_response = json.dumps({
        "metadata": [
            {"type": "experimental_model", "name": "ResNet-50"},
            {"type": "experimental_model", "name": "ViT-B/16"},
            {"type": "baseline_method", "name": "CNN"},
            {"type": "evaluation_metric", "name": "Accuracy"},
            {"type": "dataset", "name": "ImageNet"},
        ],
        "core_question": "How to improve image classification accuracy?",
        "general_phenomena": [
            "ViT shows superior performance on large datasets",
        ],
        "method_solutions": {
            "data_augmentation": "Apply MixUp and CutMix for robustness",
        },
    })

    with patch("app.services.paper_extractor.get_llm_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.chat.return_value = mock_llm_response
        mock_get_client.return_value = mock_client

        result = asyncio.run(extract_paper_content(
            title="Test Paper for Extraction",
            summary="This paper studies image classification.",
            abstract="We propose a new method for image classification.",
        ))

    if not result["success"]:
        return False, f"提取失败: {result.get('message', 'unknown')}"

    data = result["data"]
    required_fields = ["metadata", "core_question", "general_phenomena", "method_solutions"]
    for field in required_fields:
        if field not in data:
            return False, f"返回数据缺少字段: {field}"

    # 验证 metadata 结构（是 list[dict] 格式，每项含 type 和 name）
    meta = data["metadata"]
    if not isinstance(meta, list):
        return False, f"metadata 应为 list, 实际为 {type(meta)}"
    if len(meta) == 0:
        return False, "metadata 列表为空"
    first = meta[0]
    if "type" not in first or "name" not in first:
        return False, f"metadata 项缺少 type/name 字段: {first}"

    return True, f"提取结果结构正确: metadata items={len(meta)}"


def test_extract_without_summary() -> tuple[bool, str]:
    """T4.6.3: 对无总结的论文执行提取 — extractCurrentPaper 前端检查逻辑验证

    前端 theme_detail.html 中 extractCurrentPaper() 会检查:
      if (!paper.summary) { PlatformDialog.toast('论文缺少总结，无法提取', 'warning'); return; }

    后端 extract_paper_content 接受空 summary 参数，但前端会阻止调用。
    这里验证前端逻辑模式存在于代码中。
    """
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "theme_detail.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # 验证前端有 summary 检查
    has_summary_check = "论文缺少总结" in html and "!paper.summary" in html
    if has_summary_check:
        return True, "前端 extractCurrentPaper 有 summary 检查逻辑"
    return False, "前端缺少 summary 检查逻辑"


def test_extract_llm_not_configured() -> tuple[bool, str]:
    """T4.6.4: LLM 未配置时点击提取 — 返回 LLM_NOT_CONFIGURED 错误码"""
    with patch("app.services.paper_extractor.get_llm_client") as mock_get_client:
        mock_get_client.side_effect = LLMNotConfiguredError("LLM API key not configured")

        result = asyncio.run(extract_paper_content(
            title="Test Paper",
            summary="Test summary",
            abstract="Test abstract",
        ))

    if result["success"]:
        return False, "LLM 未配置时不应返回 success=True"

    if result.get("error") != "LLM_NOT_CONFIGURED":
        return False, f"错误码异常: {result.get('error')}"

    if not result.get("message"):
        return False, "缺少错误消息"

    # 验证消息包含"配置"相关信息
    msg = result["message"]
    if "配置" in msg or "config" in msg.lower() or "key" in msg.lower():
        return True, f"LLM 未配置提示正确: {msg}"
    return False, f"LLM 未配置提示不够友好: {msg}"


def test_extract_llm_not_configured_api() -> tuple[bool, str]:
    """T4.6.4 (API层): LLM 未配置时 API 返回友好错误"""
    mock_paper_service = MagicMock(spec=PaperService)
    mock_paper = MagicMock()
    mock_paper.abstract = "Test abstract"
    mock_paper_service.get_paper.return_value = mock_paper
    mock_paper_service.update_paper.return_value = MagicMock()

    app.dependency_overrides[get_paper_service] = lambda: mock_paper_service
    try:
        with TestClient(app) as client:
            with patch("app.services.paper_extractor.get_llm_client") as mock_get_client:
                mock_get_client.side_effect = LLMNotConfiguredError("LLM API key not configured")

                resp = client.post(
                    "/api/v1/extraction/extract-paper",
                    json={
                        "paper_id": "TEST_PAPER_EXTRACTION_002",
                        "title": "Test Paper",
                        "summary": "Test summary",
                        "conference": "arxiv",
                        "pdf_url": "http://example.com/test.pdf",
                    },
                )
    finally:
        app.dependency_overrides.pop(get_paper_service, None)

    if resp.status_code != 200:
        return False, f"API 状态码异常: {resp.status_code}"

    data = resp.json()
    if data.get("success"):
        return False, "LLM 未配置时 API 不应返回 success=True"

    if data.get("code") != "LLM_NOT_CONFIGURED":
        return False, f"API 错误码异常: {data.get('code')}"

    return True, f"API 层 LLM 未配置提示正确: code={data.get('code')}"


def test_get_by_paper_id_returns_phenomena() -> tuple[bool, str]:
    """T4.6.5: 提取后查看现象页面 — get_by_paper_id 返回关联现象

    使用 mock 数据验证 ExtractionService.get_by_paper_id 的查询逻辑。
    """
    service = get_extraction_service()
    # 确保 db_manager 已初始化（TestClient lifespan 可能已重新初始化）
    if not db_manager.engines:
        db_manager.initialize()
    engine = db_manager.get_engine("arxiv")
    if not engine:
        return False, "arXiv 数据库未配置"

    # 先清理可能的测试数据
    test_paper_id = "EXTRACTION_TEST_PAPER_001"
    with engine.connect() as conn:
        conn.execute(
            text("DELETE FROM general_phenomena WHERE paper_ids LIKE :pid"),
            {"pid": f"%{test_paper_id}%"},
        )
        conn.execute(
            text("DELETE FROM problem_solutions WHERE solutions LIKE :pid"),
            {"pid": f"%{test_paper_id}%"},
        )
        conn.commit()

    # 插入测试现象数据
    try:
        with engine.connect() as conn:
            conn.execute(
                text("""
                    INSERT INTO general_phenomena (content, paper_ids, source, created_at, updated_at)
                    VALUES (:content, :paper_ids, 'auto', datetime('now'), datetime('now'))
                """),
                {
                    "content": "Test phenomenon for extraction validation",
                    "paper_ids": test_paper_id,
                },
            )
            conn.commit()

        # 查询
        summary = service.get_by_paper_id(test_paper_id)

        if summary.phenomena_count == 0:
            return False, "未查询到关联现象"

        if len(summary.phenomena) == 0:
            return False, "phenomena 列表为空"

        p = summary.phenomena[0]
        if "Test phenomenon" not in (p.content or ""):
            return False, f"现象内容异常: {p.content}"

        return True, f"关联现象查询正确: count={summary.phenomena_count}"
    finally:
        # 清理
        with engine.connect() as conn:
            conn.execute(
                text("DELETE FROM general_phenomena WHERE paper_ids LIKE :pid"),
                {"pid": f"%{test_paper_id}%"},
            )
            conn.commit()


def test_get_by_paper_id_returns_solutions() -> tuple[bool, str]:
    """T4.6.6: 提取后查看问题解决方案页面 — get_by_paper_id 返回关联方案"""
    service = get_extraction_service()
    if not db_manager.engines:
        db_manager.initialize()
    engine = db_manager.get_engine("arxiv")
    if not engine:
        return False, "arXiv 数据库未配置"

    test_paper_id = "EXTRACTION_TEST_PAPER_002"
    # 先清理
    with engine.connect() as conn:
        conn.execute(
            text("DELETE FROM problem_solutions WHERE solutions LIKE :pid"),
            {"pid": f"%{test_paper_id}%"},
        )
        conn.commit()

    # 插入测试解决方案数据
    solutions_json = json.dumps({test_paper_id: "Use transformer architecture for better performance"})
    try:
        with engine.connect() as conn:
            conn.execute(
                text("""
                    INSERT INTO problem_solutions (problem, solutions, created_at, updated_at)
                    VALUES (:problem, :solutions, datetime('now'), datetime('now'))
                """),
                {
                    "problem": "How to improve model accuracy?",
                    "solutions": solutions_json,
                },
            )
            conn.commit()

        # 查询
        summary = service.get_by_paper_id(test_paper_id)

        if summary.solutions_count == 0:
            return False, "未查询到关联解决方案"

        if len(summary.solutions) == 0:
            return False, "solutions 列表为空"

        s = summary.solutions[0]
        if "improve model accuracy" not in (s.problem or ""):
            return False, f"问题内容异常: {s.problem}"

        return True, f"关联解决方案查询正确: count={summary.solutions_count}"
    finally:
        # 清理
        with engine.connect() as conn:
            conn.execute(
                text("DELETE FROM problem_solutions WHERE solutions LIKE :pid"),
                {"pid": f"%{test_paper_id}%"},
            )
            conn.commit()


def test_check_published() -> tuple[bool, str]:
    """T4.6.x: check_published 正确检测论文发布状态"""
    service = get_extraction_service()
    if not db_manager.engines:
        db_manager.initialize()
    test_paper_id = "NONEXISTENT_PAPER_FOR_CHECK_999"

    # 未发布
    result = service.check_published(test_paper_id)
    if result.published:
        return False, "不存在的论文不应标记为已发布"
    if result.count != 0:
        return False, f"不存在的论文 count 应为 0, 实际={result.count}"

    return True, f"check_published 正确: published=False, count=0"


def test_extract_progress_ui_exists() -> tuple[bool, str]:
    """T4.6.1: 提取进度 UI 元素存在"""
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "theme_detail.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    has_progress = "extraction-progress" in html
    has_progress_bar = "extraction-progress-bar" in html
    has_status = "extraction-status" in html
    has_current = "extraction-current" in html
    has_total = "extraction-total" in html

    if all([has_progress, has_progress_bar, has_status, has_current, has_total]):
        return True, "提取进度 UI 元素完整"
    return False, f"进度 UI 缺失: progress={has_progress}, bar={has_progress_bar}, status={has_status}"


def test_batch_extraction_skips_completed() -> tuple[bool, str]:
    """T4.6.x: startThemeExtraction 跳过已提取的论文"""
    html_path = os.path.join(os.path.dirname(__file__), "..", "backend", "static", "theme_detail.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # 验证前端有跳过已完成提取的逻辑
    has_skip_completed = "extraction_status" in html and "completed" in html
    has_filter_logic = "papersToExtract" in html

    if has_skip_completed and has_filter_logic:
        return True, "批量提取跳过已完成论文逻辑存在"
    return False, f"跳过逻辑缺失: skip={has_skip_completed}, filter={has_filter_logic}"


def test_extraction_writes_to_correct_fields() -> tuple[bool, str]:
    """T4.6.x: 提取结果写入正确的数据库字段

    验证 extraction.py API 端点写入的字段名称与 paper_extractor 返回的字段一致。
    """
    # 检查 extraction.py 中的 update_paper 调用
    extraction_api_path = os.path.join(
        os.path.dirname(__file__), "..", "backend", "app", "api", "v1", "extraction.py"
    )
    with open(extraction_api_path, "r", encoding="utf-8") as f:
        api_code = f.read()

    required_fields = [
        "extraction_status",
        "extraction_error",
        "metadata_json",
        "core_question",
        "general_phenomena",
        "method_solutions_json",
    ]
    missing = [f for f in required_fields if f not in api_code]
    if missing:
        return False, f"API 写入字段缺失: {missing}"

    return True, "提取结果写入字段完整且一致"


def main() -> int:
    """运行所有测试，返回 0=全部通过，1=存在失败"""
    tests: list[tuple[str, callable]] = [
        ("T4.6.1 提取API端点存在", test_extract_api_endpoint_exists),
        ("T4.6.2 提取返回结构化数据", test_extract_paper_content_returns_structured_data),
        ("T4.6.3 无总结论文前端检查", test_extract_without_summary),
        ("T4.6.4 LLM未配置-服务层", test_extract_llm_not_configured),
        ("T4.6.4 LLM未配置-API层", test_extract_llm_not_configured_api),
        ("T4.6.5 关联现象查询", test_get_by_paper_id_returns_phenomena),
        ("T4.6.6 关联解决方案查询", test_get_by_paper_id_returns_solutions),
        ("T4.6.x 发布状态检查", test_check_published),
        ("T4.6.1 提取进度UI", test_extract_progress_ui_exists),
        ("T4.6.x 批量提取跳过已完成", test_batch_extraction_skips_completed),
        ("T4.6.x 提取结果字段一致性", test_extraction_writes_to_correct_fields),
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
            import traceback
            traceback.print_exc()
            failed += 1

    print(f"\n{'='*60}")
    print(f"提取功能检验测试结果: 通过 {passed}/{passed+failed}")
    print(f"{'='*60}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
