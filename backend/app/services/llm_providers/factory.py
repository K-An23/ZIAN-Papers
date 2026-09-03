"""LLM Provider 注册与创建工厂。"""
import importlib
import pkgutil
from typing import Dict, List, Optional, Type

from app.config import LLMConfig
from app.logging_config import get_logger
from app.services.llm_providers import LLMNotConfiguredError, LLMProvider

logger = get_logger(__name__)


_BUILTIN_PROVIDERS: Dict[str, Dict[str, str]] = {
    "openai": {
        "label": "OpenAI",
        "module": "app.services.llm_providers.openai_provider",
        "class_name": "OpenAIProvider",
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "module": "app.services.llm_providers.anthropic_provider",
        "class_name": "AnthropicProvider",
    },
    "custom": {
        "label": "自定义兼容 API",
        "module": "app.services.llm_providers.custom_provider",
        "class_name": "CustomProvider",
    },
}


def _discover_plugin_providers() -> Dict[str, Dict[str, str]]:
    """发现 providers/ 下声明 PROVIDER_ID 的可插拔 Provider 模块。"""
    try:
        package = importlib.import_module("app.services.llm_providers.providers")
    except ModuleNotFoundError:
        return {}

    discovered: Dict[str, Dict[str, str]] = {}
    for module_info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"{package.__name__}.{module_info.name}")
        provider_id = getattr(module, "PROVIDER_ID", None)
        provider_class = getattr(module, "PROVIDER_CLASS", None)
        if not isinstance(provider_id, str) or provider_class is None:
            logger.warning("Skipping invalid provider plugin: %s", module_info.name)
            continue
        discovered[provider_id] = {
            "label": getattr(module, "PROVIDER_LABEL", provider_id),
            "module": module.__name__,
            "class_name": provider_class.__name__,
        }
    return discovered


def _provider_registry() -> Dict[str, Dict[str, str]]:
    return {**_BUILTIN_PROVIDERS, **_discover_plugin_providers()}


def get_available_providers() -> List[Dict[str, str]]:
    """返回内置及自动发现的 Provider 元信息。"""
    registry = _provider_registry()
    return [
        {"id": provider_id, "label": metadata["label"]}
        for provider_id, metadata in sorted(registry.items())
    ]


def create_llm_client(
    provider_name: str, config: Optional[LLMConfig] = None
) -> LLMProvider:
    """根据 Provider 标识创建客户端；支持 providers/ 目录自动发现。"""
    normalized_name = provider_name.lower()
    metadata = _provider_registry().get(normalized_name)
    if not metadata:
        available = ", ".join(item["id"] for item in get_available_providers())
        raise LLMNotConfiguredError(
            f"未知的 LLM provider: {provider_name}；可用 providers: {available}"
        )

    logger.info("Creating LLM client for provider: {}", normalized_name)
    try:
        module = importlib.import_module(metadata["module"])
    except ModuleNotFoundError as exc:
        missing_package = exc.name or "未知依赖"
        raise LLMNotConfiguredError(
            f"Provider '{metadata['label']}' 缺少依赖包 '{missing_package}'，"
            "请安装项目依赖后重试。"
        ) from exc
    provider_class: Type[LLMProvider] = getattr(module, metadata["class_name"])
    return provider_class(config=config)
