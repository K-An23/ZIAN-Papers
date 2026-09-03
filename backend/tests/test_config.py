"""
配置管理单元测试
验证 AppConfig / DatabaseConfig / ArxivConfig / SchedulerConfig 等
"""
import importlib
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import (
    AppConfig,
    ArxivConfig,
    DatabaseConfig,
    DifyConfig,
    LLMConfig,
    SchedulerConfig,
    settings,
)


class TestAppConfig:
    """AppConfig 主配置测试"""

    def test_default_values(self):
        """默认值验证"""
        config = AppConfig()
        assert config.app_name == "ZIAN Papers"
        assert config.app_version == "2.0.0"
        assert config.debug is False
        assert config.host == "0.0.0.0"
        assert config.port == 8000

    def test_app_environment_prefix_mapping(self, monkeypatch):
        """APP_* 环境变量映射到 AppConfig 字段。"""
        monkeypatch.setenv("APP_NAME", "Configured ZIAN")
        monkeypatch.setenv("APP_PORT", "9000")
        monkeypatch.setenv("APP_DEBUG", "true")

        config = AppConfig()

        assert config.app_name == "Configured ZIAN"
        assert config.port == 9000
        assert config.debug is True

    def test_log_level_validation(self):
        """日志级别必须是允许的值"""
        config = AppConfig(log_level="DEBUG")
        assert config.log_level == "DEBUG"

        config = AppConfig(log_level="info")
        assert config.log_level == "INFO"  # 自动转大写

        with pytest.raises(ValidationError):
            AppConfig(log_level="VERBOSE")

    def test_port_range(self):
        """端口范围验证"""
        config = AppConfig(port=3000)
        assert config.port == 3000

        with pytest.raises(ValidationError):
            AppConfig(port=0)

        with pytest.raises(ValidationError):
            AppConfig(port=70000)

    def test_cors_config(self):
        """CORS 配置"""
        config = AppConfig()
        assert "*" in config.cors_origins
        assert config.cors_allow_credentials is True

    def test_page_size_constraints(self):
        """分页大小约束"""
        config = AppConfig()
        assert config.default_page_size == 10
        assert config.max_page_size == 100

        with pytest.raises(ValidationError):
            AppConfig(default_page_size=0)

        with pytest.raises(ValidationError):
            AppConfig(default_page_size=200)

    def test_llm_config_property(self):
        """LLM 配置属性"""
        # AppConfig 使用 alias 读取环境变量，需要通过 alias 传入
        config = AppConfig(
            **{
                "LLM_PROVIDER": "openai",
                "LLM_API_KEY": "sk-test",
                "LLM_BASE_URL": "https://api.openai.com/v1",
                "LLM_MODEL_NAME": "gpt-4",
            }
        )
        llm = config.llm
        assert isinstance(llm, LLMConfig)
        assert llm.provider == "openai"
        assert llm.api_key == "sk-test"
        assert llm.base_url == "https://api.openai.com/v1"
        assert llm.model_name == "gpt-4"

    def test_base_dir_property(self):
        """base_dir 属性"""
        config = AppConfig()
        assert isinstance(config.base_dir, Path)
        assert config.base_dir.exists()


class TestPortableRuntimeSettingsPath:
    """运行时配置路径应可通过环境变量迁移到代码目录之外。"""

    def test_runtime_settings_path_can_be_overridden(self, monkeypatch, tmp_path):
        runtime_path = tmp_path / "runtime" / "runtime_settings.json"
        monkeypatch.setenv("ZIAN_RUNTIME_SETTINGS_PATH", str(runtime_path))

        import app.config as config_module

        reloaded_config = importlib.reload(config_module)
        try:
            assert reloaded_config.RUNTIME_SETTINGS_PATH == runtime_path
            assert runtime_path.parent.is_dir()
        finally:
            monkeypatch.delenv("ZIAN_RUNTIME_SETTINGS_PATH", raising=False)
            importlib.reload(config_module)


class TestDatabaseConfig:
    """数据库配置测试"""

    def test_default_paths(self):
        """默认数据库路径"""
        config = DatabaseConfig()
        assert "iclr.db" in str(config.iclr_path)
        assert "arxiv.db" in str(config.arxiv_path)
        assert "neurips.db" in str(config.neurips_path)

    def test_rejects_db_dir_with_single_database_override(self, monkeypatch, tmp_path):
        """数据目录策略不能与 DB_*_PATH 单库覆盖混用。"""
        monkeypatch.setenv("ZIAN_DB_DIR", str(tmp_path / "all_libraries"))
        monkeypatch.setenv("DB_ARXIV_PATH", str(tmp_path / "arxiv.db"))

        with pytest.raises(ValidationError, match="ZIAN_DB_DIR cannot be combined"):
            DatabaseConfig()

    def test_custom_libs_dir_creation(self):
        """自定义库目录自动创建"""
        config = DatabaseConfig()
        assert config.custom_libs_dir.exists()
        assert config.custom_libs_dir.is_dir()


class TestArxivConfig:
    """ArXiv 配置测试"""

    def test_default_values(self):
        config = ArxivConfig()
        assert config.base_url == "https://export.arxiv.org/api/query"
        assert config.request_delay == 3.0
        assert config.max_results_per_request == 100
        assert config.timeout == 30

    def test_request_delay_non_negative(self):
        with pytest.raises(ValidationError):
            ArxivConfig(request_delay=-1.0)

    def test_max_results_range(self):
        with pytest.raises(ValidationError):
            ArxivConfig(max_results_per_request=0)

        with pytest.raises(ValidationError):
            ArxivConfig(max_results_per_request=1001)


class TestSchedulerConfig:
    """调度器配置测试"""

    def test_default_values(self):
        config = SchedulerConfig()
        assert config.daily_crawl_hour == 2
        assert config.daily_crawl_minute == 0
        assert config.task_max_age_hours == 24

    def test_hour_range(self):
        with pytest.raises(ValidationError):
            SchedulerConfig(daily_crawl_hour=24)

    def test_minute_range(self):
        with pytest.raises(ValidationError):
            SchedulerConfig(daily_crawl_minute=60)


class TestGlobalSettings:
    """全局 settings 实例测试"""

    def test_settings_is_app_config(self):
        assert isinstance(settings, AppConfig)

    def test_settings_has_database(self):
        assert isinstance(settings.database, DatabaseConfig)

    def test_settings_has_arxiv(self):
        assert isinstance(settings.arxiv, ArxivConfig)

    def test_settings_has_scheduler(self):
        assert isinstance(settings.scheduler, SchedulerConfig)

    def test_settings_has_dify(self):
        assert isinstance(settings.dify, DifyConfig)
