"""
Tests for OpenAIEmbeddingService.

OpenAI-compatible: httpx.AsyncClient POST {api_base}/embeddings with payload
``{model, input: [texts]}``, response ``{data: [{embedding}], usage}``.
Structurally identical to Jina but: dimension 1536, no proxy/trust_env on the
client, and api_base falls back to OpenAI when empty.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import numpy as np
import pytest

from app.services.embedding.factory import EmbeddingConfig, OpenAIEmbeddingService


def _make_config(**overrides) -> EmbeddingConfig:
    base = {
        "provider": "openai",
        "model": "text-embedding-3-small",
        "api_key": "test-openai-key",
        "api_base": "https://api.openai.com/v1",
        "proxy": "",
    }
    base.update(overrides)
    return EmbeddingConfig(**base)


def _fake_openai_response(vectors: list[list[float]], tokens: int = 10):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "data": [{"embedding": v} for v in vectors],
        "usage": {"total_tokens": tokens},
    }
    resp.raise_for_status = MagicMock()
    return resp


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestOpenAIInit:
    def test_reads_config(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())
        assert svc.api_key == "test-openai-key"
        assert svc.model == "text-embedding-3-small"
        assert svc.api_base == "https://api.openai.com/v1"

    def test_strips_trailing_slash(self) -> None:
        svc = OpenAIEmbeddingService(_make_config(api_base="https://api.openai.com/v1/"))
        assert svc.api_base == "https://api.openai.com/v1"

    def test_empty_api_base_falls_back(self) -> None:
        """Empty api_base falls back to the OpenAI default."""
        cfg = _make_config()
        cfg.api_base = ""
        svc = OpenAIEmbeddingService(cfg)
        assert svc.api_base == "https://api.openai.com/v1"

    def test_falls_back_to_default_model(self) -> None:
        cfg = _make_config()
        cfg.model = ""
        svc = OpenAIEmbeddingService(cfg)
        assert svc.model == OpenAIEmbeddingService.DEFAULT_MODEL

    def test_dimension_constant(self) -> None:
        assert OpenAIEmbeddingService.DIMENSION == 1536


# ---------------------------------------------------------------------------
# embed()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestOpenAIEmbed:
    @pytest.mark.asyncio
    async def test_embed_parses_response(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())
        vectors = [[0.1] * 1536, [0.2] * 1536]

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_openai_response(vectors, tokens=99)
            )
            mock_client_cls.return_value = mock_client

            results = await svc.embed(["a", "b"])

        assert len(results) == 2
        assert results[0].embedding == [0.1] * 1536
        assert results[0].usage == 99
        assert results[0].provider == "openai"

    @pytest.mark.asyncio
    async def test_embed_sends_correct_payload(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_openai_response([[0.0] * 1536])
            )
            mock_client_cls.return_value = mock_client

            await svc.embed(["hello"])

            _, kwargs = mock_client.post.call_args
            assert kwargs["json"] == {"model": "text-embedding-3-small", "input": ["hello"]}
            assert kwargs["headers"]["Authorization"] == "Bearer test-openai-key"

    @pytest.mark.asyncio
    async def test_embed_raises_on_http_error(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            resp = MagicMock()
            resp.raise_for_status.side_effect = httpx.HTTPStatusError(
                "err", request=MagicMock(), response=MagicMock()
            )
            mock_client.post = AsyncMock(return_value=resp)
            mock_client_cls.return_value = mock_client

            with pytest.raises(httpx.HTTPStatusError):
                await svc.embed(["hello"])


# ---------------------------------------------------------------------------
# encode() / batch_encode()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestOpenAIEncode:
    @pytest.mark.asyncio
    async def test_encode_returns_ndarray(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_openai_response([[float(i) for i in range(1536)]])
            )
            mock_client_cls.return_value = mock_client

            vec = await svc.encode("hi")

        assert isinstance(vec, np.ndarray)
        assert vec.dtype == np.float32
        assert vec.shape == (1536,)

    @pytest.mark.asyncio
    async def test_batch_encode_shape(self) -> None:
        svc = OpenAIEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_openai_response([[0.0] * 1536, [0.0] * 1536])
            )
            mock_client_cls.return_value = mock_client

            mat = await svc.batch_encode(["a", "b"])

        assert mat.shape == (2, 1536)
