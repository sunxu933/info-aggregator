"""
Embedding service factory.

Provides factory functions for creating embedding service instances
based on configuration settings.
"""

from typing import Union

from app.core.config import settings
from app.utils.logger import get_logger

from .jina_client import JinaEmbeddingService
from .local_client import LocalEmbeddingService
from .openai_client import OpenAIEmbeddingService
from .zhipu_client import ZhipuEmbeddingService

logger = get_logger(__name__)

# Type alias for all embedding services
EmbeddingServiceType = Union[
    JinaEmbeddingService,
    LocalEmbeddingService,
    OpenAIEmbeddingService,
    ZhipuEmbeddingService,
]


def get_embedding_service(
    provider: str | None = None,
    api_key: str | None = None,
    **kwargs: dict,
) -> EmbeddingServiceType:
    """
    Create an embedding service instance based on provider type.

    Args:
        provider: The embedding provider name (jina, zhipu, openai, local).
                 If None, reads from settings.EMBEDDING_PROVIDER.
        api_key: API key for the provider. If None, reads from settings.
        **kwargs: Additional provider-specific parameters.

    Returns:
        EmbeddingService: An instance of the appropriate embedding service.

    Raises:
        ValueError: If the provider is unknown or API key is missing.
    """
    if provider is None:
        # Try to get from settings, fallback to environment
        provider = getattr(settings, "EMBEDDING_PROVIDER", "openai")

    provider = provider.lower().strip()

    if api_key is None:
        # Try to get from settings based on provider
        if provider == "jina":
            api_key = getattr(settings, "JINA_API_KEY", "")
        elif provider == "zhipu":
            api_key = getattr(settings, "ZHIPU_API_KEY", "")
        elif provider == "openai":
            api_key = getattr(settings, "OPENAI_API_KEY", "")
        elif provider == "local":
            # Local provider doesn't require API key
            api_key = None
        else:
            api_key = getattr(settings, "EMBEDDING_API_KEY", "")

    if not api_key and provider != "local":
        raise ValueError(f"API key is required for provider '{provider}'")

    if provider == "jina":
        logger.info("Creating Jina embedding service")
        return JinaEmbeddingService(api_key=api_key, **kwargs)

    elif provider == "zhipu":
        logger.info("Creating ZhipuAI embedding service")
        return ZhipuEmbeddingService(api_key=api_key, **kwargs)

    elif provider == "openai":
        # Get base_url from kwargs or settings
        base_url = kwargs.pop(
            "base_url",
            getattr(settings, "EMBEDDING_API_BASE", "https://api.openai.com/v1"),
        )
        # Get model from kwargs or settings
        model = kwargs.pop(
            "model",
            getattr(settings, "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        )
        logger.info(f"Creating OpenAI embedding service with model '{model}'")
        return OpenAIEmbeddingService(
            api_key=api_key,
            base_url=base_url,
            model=model,
            **kwargs,
        )

    elif provider == "local":
        # Get model_path from kwargs or settings (for future use)
        model_path = kwargs.pop(
            "model_path",
            getattr(settings, "LOCAL_EMBEDDING_MODEL_PATH", None),
        )
        logger.info("Creating local embedding service (placeholder)")
        return LocalEmbeddingService(model_path=model_path, **kwargs)

    else:
        raise ValueError(
            f"Unknown embedding provider: '{provider}'. "
            f"Supported providers: jina, zhipu, openai, local"
        )


# Singleton instance cache
_embedding_service_instance: EmbeddingServiceType | None = None


def get_embedding(
    provider: str | None = None,
    api_key: str | None = None,
    force_new: bool = False,
    **kwargs: dict,
) -> EmbeddingServiceType:
    """
    Get a singleton embedding service instance.

    Args:
        provider: The embedding provider name.
        api_key: API key for the provider.
        force_new: If True, create a new instance even if cached.
        **kwargs: Additional provider-specific parameters.

    Returns:
        EmbeddingService: A cached or new embedding service instance.

    Raises:
        ValueError: If the provider is unknown or API key is missing.
    """
    global _embedding_service_instance

    if force_new or _embedding_service_instance is None:
        _embedding_service_instance = get_embedding_service(
            provider=provider,
            api_key=api_key,
            **kwargs,
        )

    return _embedding_service_instance


def reset_embedding_cache() -> None:
    """
    Reset the singleton embedding service cache.

    Useful for testing or when switching providers.
    """
    global _embedding_service_instance

    if _embedding_service_instance is not None:
        # Close the existing service if it has a close method
        if hasattr(_embedding_service_instance, "close"):
            import asyncio

            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # Create a task to close
                    loop.create_task(_embedding_service_instance.close())
                else:
                    loop.run_until_complete(_embedding_service_instance.close())
            except Exception as e:
                logger.warning(f"Error closing embedding service: {e}")

    _embedding_service_instance = None
    logger.info("Embedding service cache reset")


async def get_embeddings_batch(texts: list[str]) -> "numpy.ndarray":
    """
    Convenience function to get embeddings for a batch of texts.

    Uses the singleton embedding service.

    Args:
        texts: List of texts to encode.

    Returns:
        np.ndarray: Array of embedding vectors.

    Raises:
        ValueError: If texts list is empty or embedding service not configured.
    """
    service = get_embedding()

    if service is None:
        raise ValueError("Embedding service not configured")

    return await service.batch_encode(texts)


async def get_embedding_text(text: str) -> "numpy.ndarray":
    """
    Convenience function to get embedding for a single text.

    Uses the singleton embedding service.

    Args:
        text: The text to encode.

    Returns:
        np.ndarray: The embedding vector.

    Raises:
        ValueError: If text is empty or embedding service not configured.
    """
    service = get_embedding()

    if service is None:
        raise ValueError("Embedding service not configured")

    return await service.encode(text)
