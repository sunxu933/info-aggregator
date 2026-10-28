"""
Tests for DashScopeEmbeddingService (Alibaba).

DashScope uses httpx.AsyncClient but with a distinct payload/response shape:
- Payload: ``{model, input: {texts: [...]}}`` (input is an object, not a list).
- Response: ``{data: [{embedding}], usage: {input_tokens}}`` (note input_tokens,
  not total_tokens).
- Returns 1024-dim vectors, truncated/padded to 768 for DB consistency.

API: {api_base}/services/embeddings/text-embedding/text-embedding
"""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import numpy as np
import pytest

from app.services.embedding.factory import DashScopeEmbeddingService, EmbeddingConfig


def _make_config(**overrides) -> EmbeddingConfig:
    base = {
        "provider": "dashscope",
        "model": "text-embedding-v2",
        "api_key": "test-dashscope-key",
        "api_base": "https://dashscope.aliyuncs.com/api/v1",
        "proxy": "",
    }
    base.update(overrides)
    return EmbeddingConfig(**base)


def _fake_dashscope_response(vectors: list[list[float]], tokens: int = 5):
    """Fake httpx.Response mimicking DashScope's JSON shape."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "data": [{"embedding": v} for v in vectors],
        "usage": {"input_tokens": tokens},
    }
    resp.raise_for_status = MagicMock()
    return resp


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDashScopeInit:
    def test_reads_config(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())
        assert svc.api_key == "test-dashscope-key"
        assert svc.model == "text-embedding-v2"
        assert svc.api_base == "https://dashscope.aliyuncs.com/api/v1"

    def test_strips_trailing_slash(self) -> None:
        svc = DashScopeEmbeddingService(
            _make_config(api_base="https://dashscope.aliyuncs.com/api/v1/")
        )
        assert svc.api_base == "https://dashscope.aliyuncs.com/api/v1"

    def test_empty_api_base_falls_back(self) -> None:
        cfg = _make_config()
        cfg.api_base = ""
        svc = DashScopeEmbeddingService(cfg)
        assert svc.api_base == "https://dashscope.aliyuncs.com/api/v1"

    def test_falls_back_to_default_model(self) -> None:
        cfg = _make_config()
        cfg.model = ""
        svc = DashScopeEmbeddingService(cfg)
        assert svc.model == DashScopeEmbeddingService.DEFAULT_MODEL

    def test_dimension_constant(self) -> None:
        assert DashScopeEmbeddingService.DIMENSION == 1024


# ---------------------------------------------------------------------------
# embed() — payload & response parsing
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDashScopeEmbed:
    @pytest.mark.asyncio
    async def test_embed_parses_response(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())
        vecs = [[0.1] * 768, [0.2] * 768]

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_dashscope_response(vecs, tokens=20)
            )
            mock_client_cls.return_value = mock_client

            results = await svc.embed(["a", "b"])

        assert len(results) == 2
        assert results[0].embedding == [0.1] * 768
        assert results[0].model == "text-embedding-v2"
        assert results[0].usage == 20  # input_tokens
        assert results[0].provider == "dashscope"

    @pytest.mark.asyncio
    async def test_embed_sends_nested_input_payload(self) -> None:
        """Payload uses input: {texts: [...]} (nested object, not a bare list)."""
        svc = DashScopeEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_dashscope_response([[0.0] * 768])
            )
            mock_client_cls.return_value = mock_client

            await svc.embed(["hello", "world"])

            _, kwargs = mock_client.post.call_args
            assert kwargs["json"] == {
                "model": "text-embedding-v2",
                "input": {"texts": ["hello", "world"]},
            }
            assert kwargs["headers"]["Authorization"] == "Bearer test-dashscope-key"
            # URL ends with the dashscope-specific path
            url = mock_client.post.call_args.args[0] if mock_client.post.call_args.args else kwargs.get("url", "")
            assert "text-embedding" in str(url)

    @pytest.mark.asyncio
    async def test_embed_truncates_1024_to_768(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())
        vec_1024 = [float(i) for i in range(1024)]

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_dashscope_response([vec_1024])
            )
            mock_client_cls.return_value = mock_client

            results = await svc.embed(["hello"])

        assert len(results[0].embedding) == 768
        assert results[0].embedding == [float(i) for i in range(768)]

    @pytest.mark.asyncio
    async def test_embed_raises_on_http_error(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())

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
class TestDashScopeEncode:
    @pytest.mark.asyncio
    async def test_encode_returns_768_ndarray(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())
        vec_1024 = [float(i) for i in range(1024)]

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_dashscope_response([vec_1024])
            )
            mock_client_cls.return_value = mock_client

            vec = await svc.encode("hi")

        assert isinstance(vec, np.ndarray)
        assert vec.dtype == np.float32
        assert vec.shape == (768,)

    @pytest.mark.asyncio
    async def test_batch_encode_shape(self) -> None:
        svc = DashScopeEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.__aexit__.return_value = None
            mock_client.post = AsyncMock(
                return_value=_fake_dashscope_response([[0.0] * 768, [0.0] * 768])
            )
            mock_client_cls.return_value = mock_client

            mat = await svc.batch_encode(["a", "b"])

        assert mat.shape == (2, 768)
