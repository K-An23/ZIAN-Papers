"""
OpenAI 官方 API Provider
"""
import time
from typing import Any

from openai import OpenAI

from app.config import LLMConfig, settings
from app.logging_config import get_logger
from app.services.llm_providers import LLMNotConfiguredError, LLMProvider
from app.services.llm_usage_service import get_llm_usage_service

logger = get_logger(__name__)


class OpenAIProvider(LLMProvider):
    """OpenAI 官方 API provider"""

    def __init__(self, config: LLMConfig | None = None):
        self.config = config or settings.llm
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI:
        """获取或创建 OpenAI 客户端"""
        if self._client is None:
            if not self.config.api_key:
                raise LLMNotConfiguredError(
                    "LLM_API_KEY 未配置，请在 .env 中设置"
                )

            self._client = OpenAI(
                api_key=self.config.api_key,
                base_url=self.config.base_url or None,
            )
        return self._client

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """调用 OpenAI API"""
        client = self._get_client()
        model_name = self.config.model_name or "gpt-4"
        scenario = str(kwargs.get("usage_scenario") or "未标记调用")

        logger.info(
            f"Calling OpenAI API, model={model_name}, messages={len(messages)}"
        )

        started_at = time.perf_counter()
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=messages,  # type: ignore[arg-type]
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = response.choices[0].message.content
            if not content:
                raise RuntimeError("OpenAI API 返回空内容")
            usage = response.usage
            get_llm_usage_service().record_call(
                provider="openai", model=model_name, messages=messages, content=content.strip(),
                success=True, latency_ms=round((time.perf_counter() - started_at) * 1000),
                input_tokens=usage.prompt_tokens if usage else None,
                output_tokens=usage.completion_tokens if usage else None,
                cache_read_tokens=(getattr(usage, "prompt_tokens_details", None).cached_tokens
                    if getattr(usage, "prompt_tokens_details", None) else None),
                scenario=scenario,
            )
            return content.strip()
        except Exception as exc:
            get_llm_usage_service().record_call(
                provider="openai", model=model_name, messages=messages, success=False,
                latency_ms=round((time.perf_counter() - started_at) * 1000), error=str(exc),
                scenario=scenario,
            )
            raise
