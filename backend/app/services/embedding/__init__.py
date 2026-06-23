"""
Embedding service module.

Provides a unified interface for multiple embedding service providers
including Jina AI, ZhipuAI, OpenAI-compatible APIs, and local embedding.
"""

from .base import EmbeddingService
from .factory import (
    get_embedding,
    get_embedding_service,
    get_embedding_text,
    get_embeddings_batch,
    reset_embedding_cache,
)
from .jina_client import JinaEmbeddingService
from .local_client import LocalEmbeddingService
from .openai_client import OpenAIEmbeddingService
from .zhipu_client import ZhipuEmbeddingService

__all__ = [
    # Base class
    "EmbeddingService",
    # Implementations
    "JinaEmbeddingService",
    "LocalEmbeddingService",
    "OpenAIEmbeddingService",
    "ZhipuEmbeddingService",
    # Factory functions
    "get_embedding_service",
    "get_embedding",
    "get_embeddings_batch",
    "get_embedding_text",
    "reset_embedding_cache",
]
