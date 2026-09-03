"""论文总结后自动提取与模型调用统计回归测试。"""
import json

from fastapi.testclient import TestClient

from app.config import LLMConfig
from app.services.llm_usage_service import LLMUsageService


def test_summary_automatically_extracts_with_selected_model(
    client: TestClient,
    populated_db,
    monkeypatch,
):
    """重新总结必须使用所选模型完成提取，并将提取字段返回给前端。"""
    async def fake_summary(**kwargs):
        assert kwargs["usage_scenario"] == "论文总结"
        assert kwargs["llm_config"].model_name == "test-model"
        return {"success": True, "data": {"raw_response": "新的论文总结"}}

    async def fake_extraction(**kwargs):
        assert kwargs["usage_scenario"] == "总结后自动提取"
        assert kwargs["llm_config"].model_name == "test-model"
        return {
            "success": True,
            "data": {
                "metadata": [{"datasets": ["test-dataset"]}],
                "core_question": "测试核心问题",
                "general_phenomena": ["测试现象"],
                "method_solutions": {"测试问题": "测试方案"},
            },
        }

    monkeypatch.setattr(
        "app.services.paper_summarizer.summarize_paper", fake_summary
    )
    monkeypatch.setattr(
        "app.services.paper_extractor.extract_paper_content", fake_extraction
    )
    monkeypatch.setattr(
        "app.services.settings_service.SettingsService.build_llm_config",
        lambda self, profile_id, model_name: LLMConfig(
            provider="custom",
            api_key="test-key",
            model_name=model_name,
        ),
    )

    response = client.post(
        "/api/v1/papers/test_001/summarize",
        params={"conference": "arxiv"},
        json={
            "api_profile_id": "test-profile",
            "model_name": "test-model",
            "force": True,
            # 单测环境不发真实网络请求：关闭“先下载 PDF 再全文总结”，
            # 仅验证总结→自动提取→写回与模型选择链路。
            "use_full_text": False,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["extraction"]["extraction_status"] == "completed"
    assert payload["data"]["extraction"]["core_question"] == "测试核心问题"

    paper = client.get(
        "/api/v1/papers/test_001", params={"conference": "arxiv"}
    ).json()["data"]
    assert paper["summary_model_name"] == "test-model"
    assert paper["extraction_status"] == "completed"
    assert paper["general_phenomena"] == '["测试现象"]'


def test_manual_reextract_requires_saved_summary_model(
    client: TestClient,
    populated_db,
):
    """旧论文无已保存总结模型时，手动提取必须给出重新总结指引而不是读取 ENV。"""
    response = client.post(
        "/api/v1/extraction/extract-paper",
        json={
            "paper_id": "test_001",
            "conference": "arxiv",
            "title": "Attention Is All You Need",
            "summary": "已有总结",
            "pdf_url": "https://arxiv.org/abs/1706.03762",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is False
    assert payload["code"] == "SUMMARY_MODEL_NOT_FOUND"


def test_conference_page_payload_matches_chat_contract(client: TestClient, populated_db, monkeypatch):
    """会议论文集发送的 message/history/API 配置字段应能被对话接口接受。"""
    async def fake_chat(**kwargs):
        assert kwargs["message"] == "这篇论文解决什么问题？"
        assert kwargs["llm_config"].model_name == "test-model"
        return {"success": True, "data": {"reply": "测试回复"}}

    monkeypatch.setattr("app.services.paper_summarizer.chat_about_paper", fake_chat)
    monkeypatch.setattr(
        "app.services.settings_service.SettingsService.build_llm_config",
        lambda self, profile_id, model_name: LLMConfig(
            provider="custom", api_key="test-key", model_name=model_name
        ),
    )

    response = client.post(
        "/api/v1/papers/test_001/chat",
        params={"conference": "arxiv"},
        json={
            "message": "这篇论文解决什么问题？",
            "history": [],
            "api_profile_id": "test-profile",
            "model_name": "test-model",
        },
    )

    assert response.status_code == 200
    assert response.json()["data"]["reply"] == "测试回复"


def test_usage_overview_groups_today_by_scenario(tmp_path):
    """调用统计应按当日业务位置聚合，并提供最近调用明细。"""
    service = LLMUsageService(database_path=tmp_path / "llm_usage.db")
    service.record_call(
        provider="custom",
        model="test-model",
        messages=[{"role": "user", "content": "总结请求"}],
        content="总结结果",
        success=True,
        latency_ms=100,
        scenario="论文总结",
    )
    service.record_call(
        provider="custom",
        model="test-model",
        messages=[{"role": "user", "content": "提取请求"}],
        content="提取结果",
        success=True,
        latency_ms=80,
        scenario="总结后自动提取",
    )

    overview = service.overview()
    assert overview["today"]["totals"]["requests"] == 2
    scenarios = {item["scenario"]: item for item in overview["today"]["scenarios"]}
    assert scenarios["论文总结"]["requests"] == 1
    assert scenarios["总结后自动提取"]["models"] == ["custom · test-model"]
    assert len(overview["today"]["recent_calls"]) == 2


def test_usage_events_persist_across_service_instances(tmp_path):
    """SQLite 账本应在新的服务实例中保留已提交调用。"""
    database_path = tmp_path / "llm_usage.db"
    LLMUsageService(database_path=database_path).record_call(
        provider="openai", model="gpt-test", messages=[], content="回复",
        success=True, latency_ms=10, input_tokens=3, output_tokens=2,
    )

    overview = LLMUsageService(database_path=database_path).overview()

    assert overview["totals"]["requests"] == 1
    assert overview["totals"]["total_tokens"] == 5


def test_legacy_json_is_imported_once_and_preserves_events(tmp_path):
    """首次打开 SQLite 账本时导入旧 JSON，之后不会重复导入。"""
    legacy_path = tmp_path / "llm_usage.json"
    legacy_path.write_text(json.dumps({"events": [
        {
            "timestamp": "2026-01-01T00:00:00+00:00", "type": "call",
            "provider": "anthropic", "model": "claude-test", "scenario": "论文总结",
            "success": True, "latency_ms": 20, "input_tokens": 4,
            "output_tokens": 5, "cache_read_tokens": 2, "cache_write_tokens": 1,
            "token_source": "provider",
        },
        {"timestamp": "2026-01-01T00:01:00+00:00", "type": "business_cache", "scenario": "daily_briefing_snapshot"},
    ]}), encoding="utf-8")
    database_path = tmp_path / "llm_usage.db"

    first = LLMUsageService(database_path=database_path, legacy_json_path=legacy_path)
    assert first.overview()["totals"]["requests"] == 1
    legacy_path.write_text(json.dumps({"events": []}), encoding="utf-8")

    second = LLMUsageService(database_path=database_path, legacy_json_path=legacy_path)
    overview = second.overview()
    assert overview["totals"]["requests"] == 1
    assert overview["totals"]["provider_cache_tokens"] == {"read_tokens": 2, "write_tokens": 1}
    assert overview["totals"]["business_cache"]["hits"] == 1


def test_cache_metrics_keep_business_and_provider_semantics_separate(tmp_path):
    """业务缓存命中率按查找次数计算，不混入 Provider cache Token。"""
    service = LLMUsageService(database_path=tmp_path / "llm_usage.db")
    service.record_call(
        provider="anthropic", model="claude-test", messages=[], content="结果",
        success=True, latency_ms=10, input_tokens=10, output_tokens=5,
        cache_read_tokens=7, cache_write_tokens=3,
    )
    service.record_business_cache(scenario="daily_briefing_snapshot")
    service.record_business_cache_miss(scenario="daily_briefing_snapshot")
    service.record_business_cache_miss(scenario="daily_briefing_snapshot")

    totals = service.overview()["totals"]
    assert totals["provider_cache_tokens"] == {"read_tokens": 7, "write_tokens": 3}
    assert totals["business_cache"] == {"hits": 1, "misses": 2, "lookups": 3, "hit_rate": 33.3}


def test_llm_usage_api_returns_split_cache_metrics(client: TestClient, tmp_path, monkeypatch):
    """设置接口应暴露 SQLite 聚合结果及两个互不混淆的缓存命名空间。"""
    service = LLMUsageService(database_path=tmp_path / "api_usage.db")
    service.record_business_cache(scenario="daily_briefing_snapshot")
    monkeypatch.setattr("app.api.v1.settings.get_llm_usage_service", lambda: service)

    response = client.get("/api/v1/settings/llm-usage")

    assert response.status_code == 200
    totals = response.json()["data"]["totals"]
    assert totals["business_cache"]["lookups"] == 1
    assert totals["provider_cache_tokens"] == {"read_tokens": 0, "write_tokens": 0}
