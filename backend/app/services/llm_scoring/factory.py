"""
LLM Client Factory

Factory pattern for creating LLM client instances.
"""

import logging
from enum import StrEnum
from typing import Any

from app.core.config import settings

from .base import LLMClient
from .deepseek_client import DeepSeekClient
from .glm_client import GLMClient
from .kimi_client import KimiClient

logger = logging.getLogger(__name__)


class LLMProvider(StrEnum):
    """LLM提供商枚举"""

    DEEPSEEK = "deepseek"
    KIMI = "kimi"
    GLM = "glm"


# 环境变量映射
API_KEY_ENV_MAP = {
    LLMProvider.DEEPSEEK: "DEEPSEEK_API_KEY",
    LLMProvider.KIMI: "KIMI_API_KEY",
    LLMProvider.GLM: "GLM_API_KEY"
}

# 兼容旧配置：SCORING_API_KEY 用于评分模块
SCORING_API_KEY_ENV = "SCORING_API_KEY"


def _provider_api_key(provider: LLMProvider) -> str | None:
    """
    Resolve the API key for one provider.

    The provider-specific key wins. ``SCORING_API_KEY`` is the shared key for
    the provider named by ``settings.scoring_provider`` -- it used to be used
    for *every* provider, which meant flipping ``SCORING_PROVIDER=glm`` sent
    the DeepSeek key to the GLM endpoint and failed in an opaque way.
    """
    specific = {
        LLMProvider.DEEPSEEK: settings.deepseek_api_key,
        LLMProvider.KIMI: settings.kimi_api_key,
        LLMProvider.GLM: settings.glm_api_key,
    }.get(provider)
    if specific:
        return specific

    configured = settings.scoring_provider.strip().lower()
    if provider.value == configured and settings.scoring_api_key:
        return settings.scoring_api_key
    return None


def create_llm_client(
    provider: str | LLMProvider,
    api_key: str | None = None,
    model: str | None = None,
    **kwargs: Any,
) -> LLMClient:
    """
    创建LLM客户端实例

    Args:
        provider: 提供商名称（"deepseek", "kimi", "glm"）或 LLMProvider 枚举
        api_key: API密钥，如果为None则从环境变量读取
        model: 模型名称，如果为None则使用提供商默认模型
        **kwargs: 其他参数（如 timeout）

    Returns:
        LLM客户端实例

    Raises:
        ValueError: 不支持的提供商或缺少API密钥

    Examples:
        >>> # 使用环境变量中的API密钥
        >>> client = create_llm_client("deepseek")

        >>> # 指定API密钥
        >>> client = create_llm_client("kimi", api_key="your-key")

        >>> # 指定模型
        >>> client = create_llm_client("glm", model="glm-4-flash")
    """
    # 标准化provider参数
    if isinstance(provider, str):
        try:
            provider = LLMProvider(provider.lower())
        except ValueError:
            raise ValueError(
                f"Unsupported LLM provider: {provider}. "
                f"Supported providers: {', '.join([p.value for p in LLMProvider])}"
            )

    # 获取API密钥
    if api_key is None:
        api_key = _provider_api_key(provider)
        if not api_key:
            raise ValueError(
                f"API key not found for {provider.value}. "
                f"Please provide api_key parameter, or set "
                f"{API_KEY_ENV_MAP.get(provider)} / {SCORING_API_KEY_ENV} "
                f"(the latter only applies to the provider named by "
                f"SCORING_PROVIDER, currently '{settings.scoring_provider}')."
            )

    # 创建客户端实例
    try:
        if provider == LLMProvider.DEEPSEEK:
            return DeepSeekClient(api_key=api_key, model=model, **kwargs)
        elif provider == LLMProvider.KIMI:
            return KimiClient(api_key=api_key, model=model, **kwargs)
        elif provider == LLMProvider.GLM:
            return GLMClient(api_key=api_key, model=model, **kwargs)
        else:  # pragma: no cover - LLMProvider enum only has 3 values, all handled above
            raise ValueError(f"Unsupported provider: {provider}")
    except Exception as e:
        logger.error(f"Failed to create LLM client for {provider.value}: {e}")
        raise


def create_client_from_config(config: dict) -> LLMClient:
    """
    从配置字典创建LLM客户端

    Args:
        config: 配置字典，包含 provider, api_key, model 等字段

    Returns:
        LLM客户端实例

    Examples:
        >>> config = {
        ...     "provider": "deepseek",
        ...     "api_key": "your-key",
        ...     "model": "deepseek-v4-pro",
        ...     "timeout": 120.0
        ... }
        >>> client = create_client_from_config(config)
    """
    provider = config.get("provider")
    if not provider:
        raise ValueError("Config must contain 'provider' field")

    api_key = config.get("api_key")
    model = config.get("model")
    kwargs = {k: v for k, v in config.items() if k not in ("provider", "api_key", "model")}

    return create_llm_client(provider, api_key, model, **kwargs)


def get_available_providers() -> list[str]:
    """
    获取所有可用的LLM提供商列表

    Returns:
        提供商名称列表
    """
    return [p.value for p in LLMProvider]


def check_provider_configured(provider: str | LLMProvider) -> bool:
    """
    检查指定提供商是否已配置（有API密钥）

    Args:
        provider: 提供商名称或枚举

    Returns:
        bool: 是否已配置
    """
    if isinstance(provider, str):
        try:
            provider = LLMProvider(provider.lower())
        except ValueError:
            return False

    env_key = API_KEY_ENV_MAP.get(provider)
    return bool(env_key and _provider_api_key(provider))
