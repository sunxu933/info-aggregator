"""
Embedding service factory.

Provides a unified interface for generating text embeddings via configurable
providers (Jina AI, Zhipu AI, MiniMax, DashScope, OpenAI).

Configuration comes from :class:`app.core.config.Settings` -- the single
source of truth for the whole application. This module used to read
``os.getenv`` directly while ``Settings`` also declared the same fields,
which meant two places to change and silent divergence when the process ran
with a different working directory.
"""
from abc import ABC, abstractmethod
from typing import cast

import httpx
import numpy as np
import requests
from pydantic import BaseModel, Field

from app.core.config import settings


class EmbeddingConfig(BaseModel):
    """Embedding service configuration."""

    provider: str = Field(default_factory=lambda: settings.embedding_provider)
    model: str = Field(default_factory=lambda: settings.embedding_model)
    api_key: str = Field(default_factory=lambda: settings.embedding_api_key)
    api_base: str = Field(
        default_factory=lambda: settings.embedding_api_base
        or "https://api.jina.ai/v1",
    )
    proxy: str = Field(default_factory=lambda: settings.embedding_proxy)
    dimension: int = 768  # Jina default; overridden per provider

    def validate_config(self) -> None:
        """Validate that required config is present."""
        if not self.api_key:
            raise ValueError(
                f"EMBEDDING_API_KEY is not set. "
                f"Get your free API key at https://jina.ai/embeddings/ "
                f"Current provider: {self.provider}"
            )


class EmbeddingResult(BaseModel):
    """Result from a single embedding call."""

    embedding: list[float]
    model: str
    usage: int  # tokens used
    provider: str


class EmbeddingService(ABC):
    """Abstract base class for embedding services.

    Subclasses MUST implement :meth:`embed` (batch-oriented, returns ``EmbeddingResult``).
    The convenience helpers :meth:`encode` (single) and :meth:`batch_encode` are
    derived from ``embed`` and return ``np.ndarray`` for backward compatibility with
    callers (relevance_scorer, vector_dedup) that pre-date the factory pattern.
    """

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """
        Generate embeddings for a batch of texts.

        Args:
            texts: List of text strings to embed (max batch size depends on provider)

        Returns:
            List of EmbeddingResult, one per input text
        """
        ...

    async def encode(self, text: str) -> np.ndarray:
        """
        Encode a single text into an embedding vector (ndarray).

        Convenience wrapper over :meth:`embed`. Returns np.float32 array shaped
        ``(dimension,)``.

        Raises:
            ValueError: If ``text`` is empty / whitespace-only.
        """
        if not text or not text.strip():
            raise ValueError("Text cannot be empty or only whitespace")
        cleaned = text.strip()
        results = await self.embed([cleaned])
        if not results:
            raise RuntimeError(f"{type(self).__name__}.embed() returned no result")
        return np.asarray(results[0].embedding, dtype=np.float32)

    async def batch_encode(self, texts: list[str]) -> np.ndarray:
        """
        Encode multiple texts into an embedding matrix (ndarray of shape ``(n, dim)``).

        Splits large inputs into MAX_BATCH_SIZE-sized chunks to avoid provider rate
        limits. Empty / whitespace-only inputs are filtered out before the call.
        """
        if not texts:
            raise ValueError("Texts list cannot be empty")

        cleaned = [t.strip() for t in texts if t and t.strip()]
        if not cleaned:
            raise ValueError("At least one valid (non-empty) text is required")

        all_embeddings: list[list[float]] = []
        batch_size = 100  # safe default; jina_client.MAX_BATCH_SIZE was 100
        for i in range(0, len(cleaned), batch_size):
            chunk = cleaned[i : i + batch_size]
            results = await self.embed(chunk)
            all_embeddings.extend(r.embedding for r in results)

        return np.asarray(all_embeddings, dtype=np.float32)


# ---------------------------------------------------------------------------
# Jina AI implementation
# ---------------------------------------------------------------------------


class JinaEmbeddingService(EmbeddingService):
    """
    Jina AI embedding service.

    Model: jina-embeddings-v2-base-zh
    Dimensions: 768
    Free tier: 1,000,000 tokens/month
    API: https://api.jina.ai/v1/embeddings
    """

    DEFAULT_MODEL = "jina-embeddings-v2-base-zh"
    DIMENSION = 768

    def __init__(self, config: EmbeddingConfig) -> None:
        self.api_key = config.api_key
        self.model = config.model or self.DEFAULT_MODEL
        self.api_base = config.api_base.rstrip("/")
        self.proxy = config.proxy or None  # None = no proxy
        self.trust_env = False  # Disable reading HTTP_PROXY/HTTPS_PROXY env vars

    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """Call Jina AI embeddings API."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": texts,
        }

        async with httpx.AsyncClient(timeout=60.0, proxy=self.proxy, trust_env=self.trust_env) as client:
            response = await client.post(
                f"{self.api_base}/embeddings",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        results = []
        for item in data.get("data", []):
            results.append(
                EmbeddingResult(
                    embedding=item["embedding"],
                    model=self.model,
                    usage=data.get("usage", {}).get("total_tokens", 0),
                    provider="jina",
                )
            )
        return results


# ---------------------------------------------------------------------------
# Zhipu AI implementation (placeholder - same interface)
# ---------------------------------------------------------------------------


class ZhipuEmbeddingService(EmbeddingService):
    """
    Zhipu AI embedding service (embedding-3).

    Dimensions: 1024
    API: https://open.bigmodel.cn/api/paas/v4/embeddings
    Docs: https://open.bigmodel.cn/dev/api#embedding
    """

    DEFAULT_MODEL = "embedding-3"
    DIMENSION = 1024
    API_BASE = "https://open.bigmodel.cn/api/paas/v4"

    def __init__(self, config: EmbeddingConfig) -> None:
        self.api_key = config.api_key
        self.model = config.model or self.DEFAULT_MODEL
        self.api_base = self.API_BASE
        self.proxy = config.proxy or None  # None = bypass proxy (trust_env behavior)
        self.trust_env = False  # Critical: must be False to bypass corporate proxy

    def _sync_embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """
        Synchronous embed using requests (avoids httpx/SQLAlchemy SSL conflict in
        corporate environment where importing SQLAlchemy breaks httpx TLS).
        """
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": texts,
        }

        # requests respects NO_PROXY; use it to bypass corporate proxy for embedding API
        resp = requests.post(
            f"{self.api_base}/embeddings",
            headers=headers,
            json=payload,
            timeout=60,
            # requests 运行时接受 None 值（= 该协议不走代理），typeshed 只声明 str
            proxies=cast("dict[str, str]", {"http": None, "https": None})
            if not self.proxy
            else None,
        )
        resp.raise_for_status()
        data = resp.json()

        results = []
        for item in data.get("data", []):
            embedding = item["embedding"]
            # Zhipu returns 1024-dim; normalize to 768 for DB consistency
            if len(embedding) > 768:
                embedding = embedding[:768]
            elif len(embedding) < 768:
                embedding = embedding + [0.0] * (768 - len(embedding))
            results.append(
                EmbeddingResult(
                    embedding=embedding,
                    model=self.model,
                    usage=data.get("usage", {}).get("total_tokens", 0),
                    provider="zhipu",
                )
            )
        return results

    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """
        Async wrapper that runs the synchronous requests call.
        Always runs directly (the sync call is non-blocking for our use case).
        ThreadPoolExecutor is NOT used because it can deadlock in some Windows
        environments with SSL/requests interaction in async event loops.
        """
        return self._sync_embed(texts)


# ---------------------------------------------------------------------------
# MiniMax embedding implementation
# ---------------------------------------------------------------------------


class MiniMaxEmbeddingService(EmbeddingService):
    """
    MiniMax embedding service (embo-01).

    Dimensions: 1536 (truncated to 768 for DB consistency)
    API: https://api.minimax.chat/v1/embeddings?GroupId={group_id}
    Docs: https://platform.minimax.com/document/embeddings
    """

    DEFAULT_MODEL = "embo-01"
    DIMENSION = 1536
    API_BASE = "https://api.minimax.chat/v1/embeddings"

    def __init__(self, config: EmbeddingConfig) -> None:
        self.api_key = config.api_key
        self.model = self.DEFAULT_MODEL  # Always use embo-01, not the global default
        self.proxy = config.proxy or None

    def _sync_embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """Synchronous embed using requests (avoids httpx/SQLAlchemy SSL conflict)."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "texts": texts,
            "type": "db",  # "db" = stored vectors (for articles/domains)
        }

        resp = requests.post(
            self.API_BASE,
            headers=headers,
            json=payload,
            timeout=60,
            # requests 运行时接受 None 值（= 该协议不走代理），typeshed 只声明 str
            proxies=cast("dict[str, str]", {"http": None, "https": None})
            if not self.proxy
            else None,
        )
        resp.raise_for_status()
        data = resp.json()

        # MiniMax uses base_resp for status
        base_resp = data.get("base_resp", {})
        if base_resp.get("status_code", 0) != 0:
            raise RuntimeError(
                f"MiniMax API error: {base_resp.get('status_code')} "
                f"- {base_resp.get('status_msg', 'unknown')}"
            )

        vectors = data.get("vectors", [])
        total_tokens = data.get("total_tokens", 0)

        results = []
        for embedding in vectors:
            # MiniMax returns 1536-dim; truncate to 768 for DB consistency
            if len(embedding) > 768:
                embedding = embedding[:768]
            elif len(embedding) < 768:
                embedding = embedding + [0.0] * (768 - len(embedding))
            results.append(
                EmbeddingResult(
                    embedding=embedding,
                    model=self.model,
                    usage=total_tokens // max(len(vectors), 1),
                    provider="minimax",
                )
            )
        return results

    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        return self._sync_embed(texts)


# ---------------------------------------------------------------------------
# Alibaba DashScope embedding implementation
# ---------------------------------------------------------------------------


class DashScopeEmbeddingService(EmbeddingService):
    """
    Alibaba DashScope embedding service.

    Dimensions: 1536 (text-embedding-v1) or 1024 (text-embedding-v2)
    API: https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding
    Free tier:有一定免费额度
    """

    DEFAULT_MODEL = "text-embedding-v2"
    DIMENSION = 1024

    def __init__(self, config: EmbeddingConfig) -> None:
        self.api_key = config.api_key
        self.model = config.model or self.DEFAULT_MODEL
        self.api_base = config.api_base.rstrip("/") or "https://dashscope.aliyuncs.com/api/v1"
        self.proxy = config.proxy or None
        self.trust_env = False

    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """Call Alibaba DashScope embeddings API."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # DashScope uses a different payload format
        payload = {
            "model": self.model,
            "input": {"texts": texts},
        }

        async with httpx.AsyncClient(timeout=60.0, proxy=self.proxy, trust_env=self.trust_env) as client:
            response = await client.post(
                f"{self.api_base}/services/embeddings/text-embedding/text-embedding",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        results = []
        output_data = data.get("data", [])
        for item in output_data:
            embedding = item["embedding"]
            # Normalize to 768-dim for DB consistency
            if len(embedding) > 768:
                embedding = embedding[:768]
            elif len(embedding) < 768:
                embedding = embedding + [0.0] * (768 - len(embedding))
            results.append(
                EmbeddingResult(
                    embedding=embedding,
                    model=self.model,
                    usage=data.get("usage", {}).get("input_tokens", 0),
                    provider="dashscope",
                )
            )
        return results


# ---------------------------------------------------------------------------
# OpenAI-compatible implementation (placeholder)
# ---------------------------------------------------------------------------


class OpenAIEmbeddingService(EmbeddingService):
    """
    OpenAI-compatible embedding service (e.g. text-embedding-3-small).

    Dimensions: 1536
    """

    DEFAULT_MODEL = "text-embedding-3-small"
    DIMENSION = 1536

    def __init__(self, config: EmbeddingConfig) -> None:
        self.api_key = config.api_key
        self.model = config.model or self.DEFAULT_MODEL
        self.api_base = config.api_base.rstrip("/") or "https://api.openai.com/v1"

    async def embed(self, texts: list[str]) -> list[EmbeddingResult]:
        """Call OpenAI-compatible embeddings API."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": texts,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{self.api_base}/embeddings",
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        results = []
        for item in data.get("data", []):
            results.append(
                EmbeddingResult(
                    embedding=item["embedding"],
                    model=self.model,
                    usage=data.get("usage", {}).get("total_tokens", 0),
                    provider="openai",
                )
            )
        return results


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

# 显式标注为具体实现的联合类型：标注成 type[EmbeddingService] 会让 mypy 在
# get_embedding_service() 里报"抽象类不可实例化"
_PROVIDER_CLASSES: dict[
    str,
    type[JinaEmbeddingService]
    | type[ZhipuEmbeddingService]
    | type[MiniMaxEmbeddingService]
    | type[DashScopeEmbeddingService]
    | type[OpenAIEmbeddingService],
] = {
    "jina": JinaEmbeddingService,
    "zhipu": ZhipuEmbeddingService,
    "minimax": MiniMaxEmbeddingService,
    "dashscope": DashScopeEmbeddingService,
    "openai": OpenAIEmbeddingService,
}


def get_embedding_service() -> EmbeddingService:
    """
    Create an embedding service instance based on environment configuration.

    Environment variables:
        EMBEDDING_PROVIDER: jina | zhipu | openai  (default: jina)
        EMBEDDING_MODEL: model name  (default: jina-embeddings-v2-base-zh)
        EMBEDDING_API_KEY: API key  (required)
        EMBEDDING_API_BASE: API base URL  (optional)
    """
    config = EmbeddingConfig()
    provider = config.provider.lower()

    if provider not in _PROVIDER_CLASSES:
        raise ValueError(
            f"Unknown EMBEDDING_PROVIDER: {provider}. "
            f"Supported: {list(_PROVIDER_CLASSES.keys())}"
        )

    return _PROVIDER_CLASSES[provider](config)
