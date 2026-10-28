"""
Tests for ZhipuEmbeddingService.

Zhipu differs from Jina/OpenAI in two key ways:
1. Uses the synchronous ``requests`` library (not httpx async) — wrapped by an
   async ``embed()``.
2. The API returns 1024-dim vectors, but the service **truncates/pads to 768**
   for DB consistency. This dimension normalization is the core behavior tested.

Payload: ``{model, input: [texts]}`` to {API_BASE}/embeddings.
Response: ``{data: [{embedding}], usage: {total_tokens}}``.
"""
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import requests

from app.services.embedding.factory import EmbeddingConfig, ZhipuEmbeddingService


def _make_config(**overrides) -> EmbeddingConfig:
    base = {
        "provider": "zhipu",
        "model": "embedding-3",
        "api_key": "test-zhipu-key",
        "api_base": "https://open.bigmodel.cn/api/paas/v4",
        "proxy": "",
    }
    base.update(overrides)
    return EmbeddingConfig(**base)


def _fake_zhipu_response(vectors: list[list[float]], tokens: int = 10):
    """Fake requests.Response mimicking Zhipu's JSON shape."""
    resp = MagicMock()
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
class TestZhipuInit:
    def test_reads_config(self) -> None:
        svc = ZhipuEmbeddingService(_make_config())
        assert svc.api_key == "test-zhipu-key"
        assert svc.model == "embedding-3"
        # api_base is the fixed API_BASE, not config.api_base
        assert svc.api_base == ZhipuEmbeddingService.API_BASE

    def test_api_base_is_fixed_constant(self) -> None:
        """api_base always uses the class API_BASE, ignoring config.api_base."""
        svc = ZhipuEmbeddingService(_make_config(api_base="https://ignored.example.com"))
        assert svc.api_base == "https://open.bigmodel.cn/api/paas/v4"

    def test_falls_back_to_default_model(self) -> None:
        cfg = _make_config()
        cfg.model = ""
        svc = ZhipuEmbeddingService(cfg)
        assert svc.model == ZhipuEmbeddingService.DEFAULT_MODEL

    def test_dimension_constants(self) -> None:
        """DIMENSION is 1024 (the raw API size); truncation happens in embed()."""
        assert ZhipuEmbeddingService.DIMENSION == 1024


# ---------------------------------------------------------------------------
# embed() — dimension normalization (the key Zhipu behavior)
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestZhipuEmbedNormalization:
    """Zhipu truncates/pads embeddings to 768 for DB consistency."""

    @pytest.mark.asyncio
    async def test_truncates_1024_to_768(self) -> None:
        """A 1024-dim API response is truncated to 768."""
        svc = ZhipuEmbeddingService(_make_config())
        vec_1024 = [float(i) for i in range(1024)]

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([vec_1024])):
            results = await svc.embed(["hello"])

        assert len(results) == 1
        assert len(results[0].embedding) == 768
        # First 768 values preserved
        assert results[0].embedding == [float(i) for i in range(768)]

    @pytest.mark.asyncio
    async def test_pads_short_to_768(self) -> None:
        """A sub-768-dim response is zero-padded to 768."""
        svc = ZhipuEmbeddingService(_make_config())
        vec_short = [0.1, 0.2, 0.3]  # only 3 dims

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([vec_short])):
            results = await svc.embed(["hello"])

        assert len(results[0].embedding) == 768
        assert results[0].embedding[:3] == [0.1, 0.2, 0.3]
        assert results[0].embedding[3:] == [0.0] * 765

    @pytest.mark.asyncio
    async def test_exactly_768_unchanged(self) -> None:
        """A 768-dim response passes through unchanged."""
        svc = ZhipuEmbeddingService(_make_config())
        vec_768 = [0.5] * 768

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([vec_768])):
            results = await svc.embed(["hello"])

        assert results[0].embedding == [0.5] * 768


# ---------------------------------------------------------------------------
# embed() — payload & response parsing
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestZhipuEmbed:
    @pytest.mark.asyncio
    async def test_embed_returns_results_with_metadata(self) -> None:
        svc = ZhipuEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([[0.0] * 768], tokens=33)):
            results = await svc.embed(["a"])

        assert len(results) == 1
        assert results[0].model == "embedding-3"
        assert results[0].provider == "zhipu"
        assert results[0].usage == 33

    @pytest.mark.asyncio
    async def test_embed_sends_correct_payload(self) -> None:
        svc = ZhipuEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([[0.0] * 768])) as mock_post:
            await svc.embed(["hello", "world"])

            _, kwargs = mock_post.call_args
            assert kwargs["json"] == {"model": "embedding-3", "input": ["hello", "world"]}
            assert kwargs["headers"]["Authorization"] == "Bearer test-zhipu-key"
            # URL is api_base + /embeddings
            assert mock_post.call_args.args[0].endswith("/embeddings")

    @pytest.mark.asyncio
    async def test_embed_raises_on_http_error(self) -> None:
        svc = ZhipuEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.raise_for_status.side_effect = requests.HTTPError("403 Forbidden")
            mock_post.return_value = mock_resp

            with pytest.raises(requests.HTTPError):
                await svc.embed(["hello"])


# ---------------------------------------------------------------------------
# encode() / batch_encode()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestZhipuEncode:
    @pytest.mark.asyncio
    async def test_encode_returns_768_ndarray(self) -> None:
        """encode() returns a 768-dim ndarray (post-truncation)."""
        svc = ZhipuEmbeddingService(_make_config())
        vec_1024 = [float(i) for i in range(1024)]

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([vec_1024])):
            vec = await svc.encode("hi")

        assert isinstance(vec, np.ndarray)
        assert vec.dtype == np.float32
        assert vec.shape == (768,)

    @pytest.mark.asyncio
    async def test_batch_encode_shape(self) -> None:
        svc = ZhipuEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_zhipu_response([[0.0] * 768, [0.0] * 768])):
            mat = await svc.batch_encode(["a", "b"])

        assert mat.shape == (2, 768)
