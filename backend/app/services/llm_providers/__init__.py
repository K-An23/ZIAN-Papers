"""
LLM Provider 模块

可插拔的 LLM 调用接口，支持多种 provider：
- openai: OpenAI 官方 API
- anthropic: Anthropic Claude API
- custom: 自定义 API 接口（兼容 OpenAI 协议，可接入 DeepSeek 等）

使用方式：
    from app.services.llm_providers import get_llm_client

    client = get_llm_client()
    response = client.chat(
        messages=[{"role": "user", "content": "Hello"}],
        temperature=0.7
    )
"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class LLMProvider(Protocol):
    """LLM Provider 接口协议"""

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        **kwargs
    ) -> str:
        """
        发送对话请求

        Args:
            messages: OpenAI 风格的消息列表
            temperature: 采样温度
            max_tokens: 最大生成 token 数

        Returns:
            模型生成的文本内容
        """
        ...


class LLMNotConfiguredError(RuntimeError):
    """LLM 未配置错误"""
    pass


# 延迟导入，避免循环依赖
_llm_client = None


def get_llm_client() -> LLMProvider:
    """获取全局 LLM 客户端实例"""
    global _llm_client

    if _llm_client is None:
        from app.config import settings
        from app.services.llm_providers.factory import create_llm_client

        _llm_client = create_llm_client(settings.llm.provider)

    return _llm_client


def reset_llm_client():
    """重置 LLM 客户端（用于切换 provider）"""
    global _llm_client
    _llm_client = None
