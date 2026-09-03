"""
Anthropic Claude API Provider
"""
import time
from typing import Any

import httpx

from app.config import LLMConfig, settings
from app.logging_config import get_logger
from app.services.llm_providers import LLMNotConfiguredError, LLMProvider
from app.services.llm_usage_service import get_llm_usage_service

logger = get_logger(__name__)


class AnthropicProvider(LLMProvider):
    """Anthropic Claude API provider"""

    def __init__(self, config: LLMConfig | None = None):
        self.config = config or settings.llm
        self._client: httpx.Client | None = None

    def _get_client(self) -> httpx.Client:
        """获取 HTTP 客户端"""
        if self._client is None:
            if not self.config.api_key:
                raise LLMNotConfiguredError(
                    "LLM_API_KEY 未配置，请在 .env 中设置"
                )

            self._client = httpx.Client(
                base_url=self.config.base_url or "https://api.anthropic.com",
                headers={
                    "x-api-key": self.config.api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                # 生成超长总结/长回复时模型耗时可能远超 60 秒：放宽整体超时，避免读取响应中途超时
                timeout=300.0,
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
        """调用 Anthropic Claude API"""
        client = self._get_client()
        model_name = self.config.model_name or "claude-3-sonnet-20240229"
        scenario = str(kwargs.get("usage_scenario") or "未标记调用")

        logger.info(
            f"Calling Anthropic API, model={model_name}, messages={len(messages)}"
        )

        # 转换消息格式为 Claude 格式
        system_message = ""
        user_messages = []

        for msg in messages:
            if msg.get("role") == "system":
                system_message = msg.get("content", "")
            else:
                user_messages.append(msg)

        # 构建请求体
        request_body = {
            "model": model_name,
            "messages": user_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        if system_message:
            request_body["system"] = system_message

        started_at = time.perf_counter()
        try:
            response = client.post("/v1/messages", json=request_body)
            response.raise_for_status()
            data = response.json()
            content = data.get("content", [{}])[0].get("text", "")
            if not content:
                raise RuntimeError("Anthropic API 返回空内容")
            usage = data.get("usage") or {}
            cache = usage.get("cache_read_input_tokens", 0)
            get_llm_usage_service().record_call(
                provider="anthropic", model=model_name, messages=messages, content=content.strip(),
                success=True, latency_ms=round((time.perf_counter() - started_at) * 1000),
                input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                cache_read_tokens=cache, cache_write_tokens=usage.get("cache_creation_input_tokens"),
                scenario=scenario,
            )
            return content.strip()
        except Exception as exc:
            get_llm_usage_service().record_call(
                provider="anthropic", model=model_name, messages=messages, success=False,
                latency_ms=round((time.perf_counter() - started_at) * 1000), error=str(exc),
                scenario=scenario,
            )
            raise
