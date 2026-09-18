"""
应用配置管理
使用 Pydantic Settings 进行配置验证和管理
"""
import json
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录
BASE_DIR = Path(__file__).parent.parent

# 数据库目录：优先从环境变量 ZIAN_DB_DIR 读取，支持框架与数据分离部署
_db_dir_env = os.environ.get("ZIAN_DB_DIR")
DB_DIR = Path(_db_dir_env) if _db_dir_env else BASE_DIR / "db"
CACHE_DIR = BASE_DIR / "cache"
LOG_DIR = BASE_DIR / "logs"

# 页面保存的 API 档案、LLM 设置和提示词默认仍保存在 backend/runtime_settings.json。
# 部署时可通过 ZIAN_RUNTIME_SETTINGS_PATH 指向独立持久化目录，避免容器重建或
# 代码替换时丢失运行时配置；该文件包含可能敏感的 API Key，禁止提交到版本库。
_runtime_settings_path_env = os.environ.get("ZIAN_RUNTIME_SETTINGS_PATH")
RUNTIME_SETTINGS_PATH = (
    Path(_runtime_settings_path_env)
    if _runtime_settings_path_env
    else BASE_DIR / "runtime_settings.json"
)
_RUNTIME_SETTINGS_LOCK = threading.Lock()


def _load_runtime_settings() -> Dict[str, Any]:
    """读取本地运行时配置；配置文件损坏时不影响服务启动。"""
    if not RUNTIME_SETTINGS_PATH.exists():
        return {}
    try:
        data = json.loads(RUNTIME_SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


_runtime_settings: Dict[str, Any] = _load_runtime_settings()


# 确保必要目录存在。运行时配置文件的父目录也需提前创建，
# 以支持首次部署时将其挂载到一个尚不存在的宿主机目录。
for dir_path in [DB_DIR, CACHE_DIR, LOG_DIR, RUNTIME_SETTINGS_PATH.parent]:
    dir_path.mkdir(parents=True, exist_ok=True)


class DatabaseConfig(BaseSettings):
    """数据库配置"""
    model_config = SettingsConfigDict(
        env_prefix="DB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_db_directory_override(self) -> "DatabaseConfig":
        """Reject ambiguous mixing of ZIAN_DB_DIR and per-database DB_*_PATH overrides."""
        if os.environ.get("ZIAN_DB_DIR"):
            path_overrides = sorted(
                name for name in os.environ
                if name.startswith("DB_") and name.endswith("_PATH")
            )
            if path_overrides:
                raise ValueError(
                    "ZIAN_DB_DIR cannot be combined with per-database path overrides: "
                    f"{', '.join(path_overrides)}. Use one configuration strategy."
                )
        return self

    # SQLite 数据库路径
    iclr_path: Path = Field(default=DB_DIR / "iclr.db")
    neurips_path: Path = Field(default=DB_DIR / "neurips.db")
    icml_path: Path = Field(default=DB_DIR / "icml.db")
    aaai_path: Path = Field(default=DB_DIR / "aaai.db")
    cvpr_path: Path = Field(default=DB_DIR / "cvpr.db")
    iccv_path: Path = Field(default=DB_DIR / "iccv.db")
    eccv_path: Path = Field(default=DB_DIR / "eccv.db")
    colm_path: Path = Field(default=DB_DIR / "colm.db")
    acl_path: Path = Field(default=DB_DIR / "acl.db")
    arxiv_path: Path = Field(default=DB_DIR / "arxiv.db")

    # 自定义库目录
    custom_libs_dir: Path = Field(default=DB_DIR / "custom_libraries")

    @field_validator("custom_libs_dir")
    @classmethod
    def ensure_custom_libs_dir(cls, v: Path) -> Path:
        v.mkdir(parents=True, exist_ok=True)
        return v


class ArxivConfig(BaseSettings):
    """ArXiv 配置"""
    model_config = SettingsConfigDict(env_prefix="ARXIV_")

    # 请求配置
    base_url: str = Field(default="https://export.arxiv.org/api/query")
    request_delay: float = Field(default=3.0, ge=0.0)  # 请求间隔（秒）
    max_results_per_request: int = Field(default=100, ge=1, le=1000)
    timeout: int = Field(default=30, ge=1)

    # 限流退避配置：arXiv 触发 429 后的冷却窗口通常以分钟计，
    # 早期 5/10/20 秒的退避会在窗口内反复撞墙，导致整批抓取被判失败。
    retry_backoff_base: float = Field(default=20.0, ge=1.0, description="429 首次退避秒数")
    retry_backoff_max: float = Field(default=180.0, ge=1.0, description="单次退避上限秒数")
    max_retries: int = Field(default=3, ge=1, le=10, description="429/网络错误的最大重试次数")
    # 相邻两个主题（而非单次请求）之间的最小间隔，避免 16 个主题连续猛发请求。
    theme_interval: float = Field(default=10.0, ge=0.0, description="主题间抓取间隔秒数")

    # 爬取配置
    default_years: List[int] = Field(default=list(range(2020, 2026)))

    # SSL 配置（用于处理某些网络环境的 SSL 问题）
    disable_ssl_verify: bool = Field(default=False)

    # arXiv 专用代理（如 http://127.0.0.1:7890）。部分网络会对 export.arxiv.org /
    # arxiv.org 的直接连接直接重置（WinError 10054），配置代理后所有 arXiv 请求
    # 固定走该代理，不再依赖系统代理环境变量。
    proxy: Optional[str] = Field(default=None, description="arXiv 专用代理地址")


class SchedulerConfig(BaseSettings):
    """调度器配置"""
    model_config = SettingsConfigDict(env_prefix="SCHEDULER_")

    # 定时爬取时间
    daily_crawl_hour: int = Field(default=2, ge=0, le=23)
    daily_crawl_minute: int = Field(default=0, ge=0, le=59)

    # 任务保留时间
    task_max_age_hours: int = Field(default=24, ge=1)

    # 状态文件路径
    status_file: Path = Field(default=DB_DIR / "crawl_status.json")
    today_stats_file: Path = Field(default=DB_DIR / "today_stats.json")


class DifyConfig(BaseSettings):
    """Dify API 配置（用于论文总结）"""
    model_config = SettingsConfigDict(env_prefix="DIFY_")

    api_key: Optional[str] = Field(default=None)
    base_url: str = Field(default="https://api.dify.ai/v1")
    workflow_id: Optional[str] = Field(default=None)
    timeout: int = Field(default=120)


class LLMConfig(BaseModel):
    """LLM 配置（非环境变量模式，手动从 settings 读取）"""
    provider: str = Field(default="custom", description="LLM provider (custom/openai/anthropic)")
    api_key: Optional[str] = Field(default=None, description="API Key")
    base_url: Optional[str] = Field(default=None, description="API 基础 URL")
    model_name: Optional[str] = Field(default=None, description="模型名称")

    # 自定义 provider 的额外配置
    custom_headers: Optional[str] = Field(default=None, description="自定义请求头 (JSON 格式)")
    custom_request_template: Optional[str] = Field(default=None, description="自定义请求体模板 (JSON 格式)")
    custom_response_path: Optional[str] = Field(default=None, description="响应内容提取路径 (如 choices.0.message.content)")
    custom_endpoint: Optional[str] = Field(default="/v1/chat/completions", description="自定义 API 端点")


class AppConfig(BaseSettings):
    """应用主配置"""
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="APP_",
        populate_by_name=True,
        extra="ignore",
    )

    # 应用基本信息
    app_name: str = Field(default="ZIAN Papers", alias="APP_NAME")
    app_version: str = Field(default="2.0.0", alias="APP_VERSION")
    debug: bool = Field(default=False, alias="APP_DEBUG")

    # 服务器配置
    host: str = Field(default="0.0.0.0", alias="APP_HOST")
    port: int = Field(default=8000, alias="APP_PORT", ge=1, le=65535)

    # CORS 配置
    cors_origins: List[str] = Field(default=["*"], alias="APP_CORS_ORIGINS")
    cors_allow_credentials: bool = Field(default=True, alias="APP_CORS_ALLOW_CREDENTIALS")
    cors_allow_methods: List[str] = Field(default=["*"], alias="APP_CORS_ALLOW_METHODS")
    cors_allow_headers: List[str] = Field(default=["*"], alias="APP_CORS_ALLOW_HEADERS")

    # 日志配置
    log_level: str = Field(default="INFO", alias="APP_LOG_LEVEL")
    log_format: str = Field(
        alias="APP_LOG_FORMAT",
        default="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
                "<level>{message}</level>"
    )
    log_rotation: str = Field(default="1 day", alias="APP_LOG_ROTATION")
    log_retention: str = Field(default="30 days", alias="APP_LOG_RETENTION")

    # 桌面 agent 总结产物目录（投递箱）。
    # 抓取与 AI 总结已全部移交给桌面端 agent（WorkBuddy），本系统只读取其产出的
    # 总结文件用于可视化展示，自身不再抓取外部数据源、不再调用 LLM 生成日报。
    # 默认指向 backend/cache/agent/summary；换目录只需改这一个配置。
    agent_summary_dir: Optional[Path] = Field(default=None, alias="AGENT_SUMMARY_DIR")

    # RSS / 公网数据源配置。RSS_PROXY 为空时沿用系统 HTTP(S)_PROXY 环境变量或直连。
    rss_proxy: Optional[str] = Field(default=None, alias="RSS_PROXY")
    rss_timeout: float = Field(default=20.0, alias="RSS_TIMEOUT", ge=1.0, le=120.0)
    rss_retry_count: int = Field(default=2, alias="RSS_RETRY_COUNT", ge=0, le=5)

    # 分页配置
    default_page_size: int = Field(default=10, alias="DEFAULT_PAGE_SIZE", ge=1, le=100)
    max_page_size: int = Field(default=100, alias="MAX_PAGE_SIZE", ge=1, le=1000)

    # 子配置
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    arxiv: ArxivConfig = Field(default_factory=ArxivConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    dify: DifyConfig = Field(default_factory=DifyConfig)

    # LLM 配置（从环境变量读取）
    llm_provider: str = Field(default="custom", alias="LLM_PROVIDER")
    llm_api_key: Optional[str] = Field(default=None, alias="LLM_API_KEY")
    llm_base_url: Optional[str] = Field(default=None, alias="LLM_BASE_URL")
    llm_model_name: Optional[str] = Field(default=None, alias="LLM_MODEL_NAME")
    llm_custom_headers: Optional[str] = Field(default=None, alias="LLM_CUSTOM_HEADERS")
    llm_custom_request_template: Optional[str] = Field(default=None, alias="LLM_CUSTOM_REQUEST_TEMPLATE")
    llm_custom_response_path: Optional[str] = Field(default=None, alias="LLM_CUSTOM_RESPONSE_PATH")
    llm_custom_endpoint: Optional[str] = Field(default="/v1/chat/completions", alias="LLM_CUSTOM_ENDPOINT")

    @property
    def llm(self) -> LLMConfig:
        """获取已叠加页面运行时配置后的 LLM 配置。"""
        values: Dict[str, Any] = {
            "provider": self.llm_provider,
            "api_key": self.llm_api_key,
            "base_url": self.llm_base_url,
            "model_name": self.llm_model_name,
            "custom_headers": self.llm_custom_headers,
            "custom_request_template": self.llm_custom_request_template,
            "custom_response_path": self.llm_custom_response_path,
            "custom_endpoint": self.llm_custom_endpoint,
        }
        with _RUNTIME_SETTINGS_LOCK:
            values.update(_runtime_settings.get("llm", {}))
        return LLMConfig.model_validate(values)

    @property
    def base_dir(self) -> Path:
        """获取项目根目录"""
        return BASE_DIR

    @property
    def agent_summary_path(self) -> Path:
        """桌面 agent 总结产物目录的绝对路径。

        未显式配置 AGENT_SUMMARY_DIR 时，默认使用 backend/cache/agent/summary。
        仅做路径解析，不创建目录——目录由桌面 agent 负责创建与投递。
        """
        if self.agent_summary_dir:
            path = Path(self.agent_summary_dir).expanduser()
            return path if path.is_absolute() else (BASE_DIR / path)
        return CACHE_DIR / "agent" / "summary"

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        v_upper = v.upper()
        if v_upper not in allowed:
            raise ValueError(f"log_level must be one of {allowed}")
        return v_upper


@lru_cache()
def get_config() -> AppConfig:
    """获取应用配置（缓存）"""
    return AppConfig()


def get_runtime_paper_summary_prompt() -> Optional[str]:
    """返回页面保存的论文总结提示词；未覆盖时返回 None。"""
    with _RUNTIME_SETTINGS_LOCK:
        prompt = _runtime_settings.get("paper_summary_prompt")
    return prompt if isinstance(prompt, str) and prompt.strip() else None


def update_runtime_settings(updates: Dict[str, Any]) -> None:
    """原子写入运行时配置，不修改 .env。"""
    with _RUNTIME_SETTINGS_LOCK:
        _runtime_settings.update(updates)
        temp_path = RUNTIME_SETTINGS_PATH.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(_runtime_settings, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp_path.replace(RUNTIME_SETTINGS_PATH)
        os.chmod(RUNTIME_SETTINGS_PATH, 0o600)


def remove_runtime_paper_summary_prompt() -> None:
    """删除自定义提示词，使总结服务恢复内置模板。"""
    with _RUNTIME_SETTINGS_LOCK:
        _runtime_settings.pop("paper_summary_prompt", None)
        temp_path = RUNTIME_SETTINGS_PATH.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(_runtime_settings, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp_path.replace(RUNTIME_SETTINGS_PATH)
        os.chmod(RUNTIME_SETTINGS_PATH, 0o600)


# 全局配置实例
settings = get_config()
