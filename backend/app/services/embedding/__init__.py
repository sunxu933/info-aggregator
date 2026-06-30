"""
Embedding service module.

Supports multiple embedding providers:
- jina: Jina AI (default, Chinese-optimized, 768 dimensions)
- zhipu: Zhipu AI embedding-3 (1024 dimensions)
- openai: OpenAI text-embedding-3-small (1536 dimensions)
"""
from app.services.embedding.factory import get_embedding_service

__all__ = ["get_embedding_service"]
