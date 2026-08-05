"""
Embedding service base class — compatibility shim.

The real abstract base class lives in :mod:`app.services.embedding.factory`
(``EmbeddingService``), which exposes the unified ``embed()`` interface plus
``encode()`` and ``batch_encode()`` convenience helpers that return ``np.ndarray``.

This module is kept as a thin re-export so existing callers
(e.g. ``vector_dedup.py``) that import ``from app.services.embedding.base import
EmbeddingService`` continue to work after the factory-pattern consolidation.

Historical context: this file previously held a separate ``EmbeddingService``
ABC whose abstract methods were ``encode(text)`` / ``batch_encode(texts)``.
That interface is now satisfied by the helper methods on the factory's ABC.
"""
from app.services.embedding.factory import (  # noqa: F401  (re-export)
    EmbeddingResult,
    EmbeddingService,
    get_embedding_service,
)

__all__ = [
    "EmbeddingService",
    "EmbeddingResult",
    "get_embedding_service",
]
