"""
Tests for JinaEmbeddingService.

Jina uses httpx.AsyncClient: POST {api_base}/embeddings with payload
``{model, input: [texts]}``, response ``{data: [{embedding}], usage}``.
These tests mock the httpx layer (no real network) and verify payload shape,
response parsing, dimension handling, and error propagation.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import numpy as np
import pytest

from app.services.embedding.factory import EmbeddingConfig, JinaEmbeddingService


def _make_config(**overrides) -> EmbeddingConfig:
    """Build a Jina config with a fake key, optional overrides."""
    base = {
        "provider": "jina",
        "model": "jina-embeddings-v2-base-zh",
        "api_key": "test-jina-key",
        "api_base": "https://api.jina.ai/v1",
        "proxy": "",
    }
    base.update(overrides)
    return EmbeddingConfig(**base)


def _fake_jina_response(vectors: list[list[float]], tokens: int = 10):
    """Build a fake httpx.Response mimicking Jina's JSON shape."""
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
class TestJinaInit:
    """Test JinaEmbeddingService construction."""

    def test_reads_config(self) -> None:
        """Constructor copies api_key/model/api_base from config."""
        svc = JinaEmbeddingService(_make_config(model="custom-model"))
        assert svc.api_key == "test-jina-key"
        assert svc.model == "custom-model"
        assert svc.api_base == "https://api.jina.ai/v1"

    def test_strips_trailing_slash(self) -> None:
        """api_base trailing slash is stripped."""
        svc = JinaEmbeddingService(_make_config(api_base="https://api.jina.ai/v1/"))
        assert svc.api_base == "https://api.jina.ai/v1"

    def test_falls_back_to_default_model(self) -> None:
        """Empty model falls back to DEFAULT_MODEL."""
        cfg = _make_config()
        cfg.model = ""
        svc = JinaEmbeddingService(cfg)
        assert svc.model == JinaEmbeddingService.DEFAULT_MODEL

    def test_dimension_constant(self) -> None:
        """DIMENSION class constant is 768."""
        assert JinaEmbeddingService.DIMENSION == 768


# ---------------------------------------------------------------------------
# embed()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestJinaEmbed:
    """Test embed() HTTP call and response parsing."""

    @pytest.mark.asyncio
    async def test_embed_parses_response(self) -> None:
        """embed() returns one EmbeddingResult per input text."""
        svc = JinaEmbeddingService(_make_config())
        vectors = [[0.1] * 768, [0.2] * 768]

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(return_value=_fake_jina_response(vectors, tokens=42))
            mock_client_cls.return_value = mock_client

            results = await svc.embed(["hello", "world"])

        assert len(results) == 2
        assert results[0].embedding == [0.1] * 768
        assert results[0].model == "jina-embeddings-v2-base-zh"
        assert results[0].usage == 42
        assert results[0].provider == "jina"

    @pytest.mark.asyncio
    async def test_embed_sends_correct_payload(self) -> None:
        """embed() posts model + input list to /embeddings with Bearer auth."""
        svc = JinaEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(return_value=_fake_jina_response([[0.1] * 768]))
            mock_client_cls.return_value = mock_client

            await svc.embed(["hello"])

            mock_client.post.assert_called_once()
            _, kwargs = mock_client.post.call_args
            assert kwargs["json"] == {"model": "jina-embeddings-v2-base-zh", "input": ["hello"]}
            assert kwargs["headers"]["Authorization"] == "Bearer test-jina-key"
            assert kwargs["headers"]["Content-Type"] == "application/json"
            # URL is api_base + /embeddings
            assert "/embeddings" in kwargs.get("url", "") or "/embeddings" in str(mock_client.post.call_args)

    @pytest.mark.asyncio
    async def test_embed_raises_on_http_error(self) -> None:
        """embed() propagates httpx HTTPStatusError from raise_for_status."""
        svc = JinaEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            resp = MagicMock()
            resp.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Unauthorized", request=MagicMock(), response=MagicMock()
            )
            mock_client.post = AsyncMock(return_value=resp)
            mock_client_cls.return_value = mock_client

            with pytest.raises(httpx.HTTPStatusError):
                await svc.embed(["hello"])


# ---------------------------------------------------------------------------
# encode() / batch_encode() (inherited from ABC)
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestJinaEncode:
    """Test encode()/batch_encode() inherited from the ABC."""

    @pytest.mark.asyncio
    async def test_encode_returns_float32_ndarray(self) -> None:
        """encode() returns np.float32 ndarray shaped (dim,)."""
        svc = JinaEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_jina_response([[float(i) for i in range(768)]])
            )
            mock_client_cls.return_value = mock_client

            vec = await svc.encode("hello")

        assert isinstance(vec, np.ndarray)
        assert vec.dtype == np.float32
        assert vec.shape == (768,)

    @pytest.mark.asyncio
    async def test_encode_strips_whitespace(self) -> None:
        """encode() strips whitespace before calling embed."""
        svc = JinaEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_jina_response([[0.0] * 768])
            )
            mock_client_cls.return_value = mock_client

            await svc.encode("  hello  ")

            _, kwargs = mock_client.post.call_args
            # embed received the stripped text
            assert kwargs["json"]["input"] == ["hello"]

    @pytest.mark.asyncio
    async def test_batch_encode_shape(self) -> None:
        """batch_encode() returns (n, dim) ndarray."""
        svc = JinaEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_jina_response([[0.1] * 768, [0.2] * 768])
            )
            mock_client_cls.return_value = mock_client

            mat = await svc.batch_encode(["a", "b"])

        assert isinstance(mat, np.ndarray)
        assert mat.shape == (2, 768)
