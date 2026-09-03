"""
自定义 API Provider
通过配置自定义 HTTP 请求方式接入任意兼容的 LLM API
"""
import json
import time
from typing import Any

import httpx

from app.config import LLMConfig, settings
from app.logging_config import get_logger
from app.services.llm_providers import LLMNotConfiguredError, LLMProvider
from app.services.llm_usage_service import get_llm_usage_service

logger = get_logger(__name__)


class CustomProvider(LLMProvider):
    """
    自定义 API provider

    通过环境变量配置自定义 API 的调用方式：
    - LLM_BASE_URL: API 基础 URL
    - LLM_API_KEY: API Key
    - LLM_MODEL_NAME: 模型名称
    - LLM_CUSTOM_HEADERS: 自定义请求头（JSON 格式，可选）
    - LLM_CUSTOM_REQUEST_TEMPLATE: 请求体模板（JSON 格式，可选）
    - LLM_CUSTOM_RESPONSE_PATH: 响应内容提取路径（如 "choices.0.message.content"）
    """

    def __init__(self, config: LLMConfig | None = None):
        self.config = config or settings.llm
        self._client: httpx.Client | None = None

    def _get_client(self) -> httpx.Client:
        """获取 HTTP 客户端"""
        if self._client is None:
            if not self.config.base_url:
                raise LLMNotConfiguredError(
                    "LLM_BASE_URL 未配置，请在 .env 中设置"
                )

            headers = {
                "Content-Type": "application/json",
            }

            # 如果有 API Key，添加到请求头
            if self.config.api_key:
                headers["Authorization"] = f"Bearer {self.config.api_key}"

            # 加载自定义请求头
            custom_headers = getattr(self.config, 'custom_headers', None)
            if custom_headers:
                try:
                    custom = json.loads(custom_headers)
                    headers.update(custom)
                except json.JSONDecodeError:
                    logger.warning("LLM_CUSTOM_HEADERS 不是有效的 JSON，已忽略")

            self._client = httpx.Client(
                base_url=self.config.base_url,
                headers=headers,
                # 生成超长总结/长回复时模型耗时可能远超 60 秒：放宽整体超时，避免读取响应中途超时
                timeout=300.0,
            )
        return self._client

    def _build_request_body(
        self,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> dict:
        """构建请求体"""
        # 加载自定义请求模板
        template_str = getattr(self.config, 'custom_request_template', None)

        if template_str:
            try:
                template = json.loads(template_str)
                # 使用模板并填充变量
                body = template.copy()
                body["messages"] = messages
                body["temperature"] = temperature
                body["max_tokens"] = max_tokens
                body["model"] = self.config.model_name or "default"
                return body
            except json.JSONDecodeError:
                logger.warning("LLM_CUSTOM_REQUEST_TEMPLATE 不是有效的 JSON，使用默认格式")

        # 默认 OpenAI 兼容格式
        return {
            "model": self.config.model_name or "default",
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

    def _extract_response(self, data: dict) -> str:
        """从响应中提取内容"""
        response_path = getattr(self.config, 'custom_response_path', None)

        if response_path:
            # 按路径提取，如 "choices.0.message.content"
            keys = response_path.split(".")
            value = data
            for key in keys:
                if isinstance(value, dict):
                    value = value.get(key)
                elif isinstance(value, list) and key.isdigit():
                    value = value[int(key)]
                else:
                    value = None
                    break

            if value and isinstance(value, str):
                return value

            logger.warning(f"无法从路径 {response_path} 提取内容，尝试默认路径")

        # 默认路径（OpenAI 兼容格式）
        if "choices" in data and len(data["choices"]) > 0:
            choice = data["choices"][0]
            if "message" in choice:
                message = choice["message"]
                # DeepSeek 等推理模型可能把思考过程放在 reasoning_content，
                # content 为空时回退读取，避免误判为"空内容"。
                content = message.get("content") or message.get("reasoning_content") or ""
                if content:
                    return content
            elif "text" in choice:
                return choice["text"]

        # 直接返回 content 字段
        return data.get("content", "") or data.get("text", "")

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """调用自定义 API"""
        client = self._get_client()
        scenario = str(kwargs.get("usage_scenario") or "未标记调用")

        logger.info(
            f"Calling Custom API, messages={len(messages)}, "
            f"url={self.config.base_url}"
        )

        request_body = self._build_request_body(
            messages, temperature, max_tokens
        )

        # 支持自定义端点
        endpoint = getattr(self.config, 'custom_endpoint', '/v1/chat/completions')

        started_at = time.perf_counter()
        try:
            response = client.post(endpoint, json=request_body)
            response.raise_for_status()
            data = response.json()
            content = self._extract_response(data)
            if not content:
                # 不把整个响应体拼进异常消息：响应可能含超长推理内容与特殊字符，
                # 会撑爆日志并触发控制台 GBK 编码崩溃。
                resp_id = data.get("id", "") or ""
                finish = ""
                try:
                    finish = data["choices"][0].get("finish_reason", "") or ""
                except Exception:
                    pass
                raise RuntimeError(
                    f"自定义 API 返回空内容 (id={resp_id}, finish_reason={finish})；"
                    "请确认模型名/响应路径配置正确"
                )
            usage = data.get("usage") or {}
            get_llm_usage_service().record_call(
                provider="custom", model=self.config.model_name or "default", messages=messages,
                content=content.strip(), success=True,
                latency_ms=round((time.perf_counter() - started_at) * 1000),
                input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                cache_read_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                scenario=scenario,
            )
            return content.strip()
        except Exception as exc:
            get_llm_usage_service().record_call(
                provider="custom", model=self.config.model_name or "default", messages=messages,
                success=False, latency_ms=round((time.perf_counter() - started_at) * 1000), error=str(exc),
                scenario=scenario,
            )
            raise
