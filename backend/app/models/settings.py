"""系统运行时 API 配置与论文总结设置相关的请求、响应模型。"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class APIProfilePayload(BaseModel):
    """一条可复用的 LLM API 配置档案。"""

    name: str = Field(..., min_length=1, max_length=100)
    provider: str = Field(..., min_length=1, max_length=100)
    base_url: Optional[str] = Field(default=None, max_length=1000)
    api_key: Optional[str] = Field(default=None, max_length=2000)
    models: List[str] = Field(default_factory=list, max_length=100)
    custom_headers: Optional[str] = Field(default=None, max_length=10000)
    custom_request_template: Optional[str] = Field(default=None, max_length=20000)
    custom_response_path: Optional[str] = Field(default=None, max_length=500)
    custom_endpoint: Optional[str] = Field(default=None, max_length=1000)

    @field_validator(
        "name", "provider", "base_url", "api_key", "custom_headers",
        "custom_request_template", "custom_response_path", "custom_endpoint",
        mode="before",
    )
    @classmethod
    def normalize_blank_strings(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("models", mode="before")
    @classmethod
    def normalize_models(cls, values: object) -> List[str]:
        if not isinstance(values, list):
            return []
        return list(dict.fromkeys(
            item.strip() for item in values if isinstance(item, str) and item.strip()
        ))


class APIProfileCreate(APIProfilePayload):
    """创建 API 配置档案请求。"""


class APIProfileUpdate(APIProfilePayload):
    """更新 API 配置档案请求；密钥留空时保留已有值。"""


class APIProfileView(BaseModel):
    """返回给前端的 API 档案，绝不包含 API Key 明文。"""

    id: str
    name: str
    provider: str
    base_url: Optional[str]
    api_key_masked: Optional[str]
    has_api_key: bool
    models: List[str]
    custom_headers: Optional[str]
    custom_request_template: Optional[str]
    custom_response_path: Optional[str]
    custom_endpoint: Optional[str]


class APIProfileTestRequest(BaseModel):
    """以临时表单内容测试 API，不持久化。

    name 字段为可选，因为测试连通性时通常不需要给临时配置命名。
    其余字段与 APIProfilePayload 一致。
    """

    name: Optional[str] = Field(default=None, max_length=100)
    provider: str = Field(..., min_length=1, max_length=100)
    base_url: Optional[str] = Field(default=None, max_length=1000)
    api_key: Optional[str] = Field(default=None, max_length=2000)
    models: List[str] = Field(default_factory=list, max_length=100)
    custom_headers: Optional[str] = Field(default=None, max_length=10000)
    custom_request_template: Optional[str] = Field(default=None, max_length=20000)
    custom_response_path: Optional[str] = Field(default=None, max_length=500)
    custom_endpoint: Optional[str] = Field(default=None, max_length=1000)
    profile_id: Optional[str] = Field(default=None, max_length=100)

    @field_validator(
        "name", "provider", "base_url", "api_key", "custom_headers",
        "custom_request_template", "custom_response_path", "custom_endpoint",
        mode="before",
    )
    @classmethod
    def normalize_blank_strings(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("models", mode="before")
    @classmethod
    def normalize_models(cls, values: object) -> List[str]:
        if not isinstance(values, list):
            return []
        return list(dict.fromkeys(
            item.strip() for item in values if isinstance(item, str) and item.strip()
        ))


class VectorSearchProfilePayload(BaseModel):
    """一条独立的向量检索（Embedding）配置档案。"""

    name: str = Field(..., min_length=1, max_length=100)
    api_profile_id: Optional[str] = Field(default=None, max_length=100)
    api_key: Optional[str] = Field(default=None, max_length=2000)
    endpoint: str = Field(default="https://aigc.sankuai.com/v1/openai/native/embeddings", max_length=1000)
    model_name: str = Field(default="text-embedding-v4", min_length=1, max_length=200)
    rpm_limit: int = Field(default=60, ge=1, le=600)
    max_retries: int = Field(default=5, ge=0, le=10)

    @field_validator("name", "api_profile_id", "api_key", "endpoint", "model_name", mode="before")
    @classmethod
    def normalize_blank_strings(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class VectorSearchProfileCreate(VectorSearchProfilePayload):
    """新增向量检索配置档案请求。"""


class VectorSearchProfileUpdate(VectorSearchProfilePayload):
    """更新向量检索配置档案请求；密钥留空时保留已有值。"""


class VectorSearchProfileView(BaseModel):
    """返回给前端的向量检索配置档案，绝不包含 API Key 明文。"""

    id: str
    name: str
    api_profile_id: Optional[str]
    endpoint: str
    model_name: str
    rpm_limit: int
    max_retries: int
    has_api_key: bool
    is_active: bool
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    total_papers: int = 0
    covered_papers: int = 0
    pending_papers: int = 0
    running_task_id: Optional[str] = None


class PromptUpdateRequest(BaseModel):
    """论文总结系统提示词更新请求。"""

    content: str = Field(..., min_length=1, max_length=50000)


class SummaryOptions(BaseModel):
    """一次论文总结所使用的模型和生成参数。"""

    api_profile_id: Optional[str] = Field(default=None, max_length=100)
    model_name: Optional[str] = Field(default=None, max_length=200)
    system_prompt: Optional[str] = Field(default=None, max_length=50000)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=16384, ge=128, le=131072)
    force: bool = False
    use_full_text: bool = Field(
        default=True,
        description="是否先下载 PDF 并基于全文总结；False 时仅使用标题+摘要",
    )


class DailyBriefingModelSettings(BaseModel):
    """AI 每日情报批量总结所使用的模型配置。"""

    api_profile_id: Optional[str] = Field(
        default=None, max_length=100, description="日报总结使用的 API 配置档案 ID"
    )
    model_name: str = Field(
        default="gemini-3.5-flash-lite",
        min_length=1,
        max_length=200,
        description="日报总结使用的模型名称",
    )
    rpm_limit: int = Field(
        default=10, ge=1, le=1000, description="该模型每分钟最多允许的请求次数"
    )

    @field_validator("model_name", mode="before")
    @classmethod
    def normalize_model_name(cls, value: Optional[str]) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return "gemini-3.5-flash-lite"


class DailyBriefingModelUpdate(BaseModel):
    """更新 AI 每日情报总结模型配置请求。"""

    api_profile_id: Optional[str] = Field(default=None, max_length=100)
    model_name: str = Field(default="gemini-3.5-flash-lite", min_length=1, max_length=200)
    rpm_limit: int = Field(default=10, ge=1, le=1000)


class UserPreferences(BaseModel):
    """用户设置页面「通知设置」的持久化配置。

    界面偏好（深色模式/动画效果）只影响当前浏览器的展示效果，仍由前端 localStorage 管理；
    这里持久化到服务端的是与后端行为相关、需要跨设备/跨会话保持一致的通知配置。
    """

    email_notifications: bool = Field(default=True, description="是否启用邮件通知")
    browser_notifications: bool = Field(default=False, description="是否启用浏览器桌面通知")
    task_notifications: bool = Field(default=True, description="任务完成时是否通知")
    error_notifications: bool = Field(default=True, description="系统错误时是否通知")
    notification_email: Optional[str] = Field(default=None, max_length=200, description="接收通知的邮箱地址")
    report_frequency: str = Field(
        default="weekly",
        description="报告发送频率：daily/weekly/monthly/never",
    )

    @field_validator("notification_email", mode="before")
    @classmethod
    def normalize_email(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("report_frequency")
    @classmethod
    def validate_report_frequency(cls, value: str) -> str:
        allowed = {"daily", "weekly", "monthly", "never"}
        if value not in allowed:
            raise ValueError(f"report_frequency 必须是 {allowed} 之一")
        return value


class UserPreferencesUpdate(UserPreferences):
    """更新用户通知设置请求，字段与 UserPreferences 一致。"""
