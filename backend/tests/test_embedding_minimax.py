"""
Tests for MiniMaxEmbeddingService.

MiniMax differs from the other providers in several ways:
1. Uses synchronous ``requests`` (like Zhipu).
2. Payload uses ``texts`` (not ``input``) and includes ``type: "db"``.
3. Response uses ``vectors`` (not ``data[].embedding``) and ``base_resp`` for
   status — a non-zero status_code raises RuntimeError.
4. Returns 1536-dim vectors, truncated/padded to 768 for DB consistency.

API: https://api.minimax.chat/v1/embeddings
"""
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import requests

from app.services.embedding.factory import EmbeddingConfig, MiniMaxEmbeddingService


def _make_config(**overrides) -> EmbeddingConfig:
    base = dict(
        provider="minimax",
        model="embo-01",
        api_key="test-minimax-key",
        api_base="https://api.minimax.chat/v1",
        proxy="",
    )
    base.update(overrides)
    return EmbeddingConfig(**base)


def _fake_minimax_response(vectors: list[list[float]], tokens: int = 8, status: int = 0):
    """Fake requests.Response mimicking MiniMax's JSON shape."""
    resp = MagicMock()
    resp.json.return_value = {
        "base_resp": {"status_code": status, "status_msg": "ok" if status == 0 else "fail"},
        "vectors": vectors,
        "total_tokens": tokens,
    }
    resp.raise_for_status = MagicMock()
    return resp


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMiniMaxInit:
    def test_reads_config(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())
        assert svc.api_key == "test-minimax-key"
        # model is ALWAYS DEFAULT_MODEL, config.model is ignored
        assert svc.model == MiniMaxEmbeddingService.DEFAULT_MODEL

    def test_model_ignores_config(self) -> None:
        """MiniMax always uses embo-01 regardless of config.model."""
        svc = MiniMaxEmbeddingService(_make_config(model="ignored-model"))
        assert svc.model == "embo-01"

    def test_dimension_constant(self) -> None:
        """DIMENSION is 1536 (raw API size); truncation happens in embed()."""
        assert MiniMaxEmbeddingService.DIMENSION == 1536

    def test_api_base_constant(self) -> None:
        assert MiniMaxEmbeddingService.API_BASE == "https://api.minimax.chat/v1/embeddings"


# ---------------------------------------------------------------------------
# embed() — payload & response parsing
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMiniMaxEmbed:
    @pytest.mark.asyncio
    async def test_embed_parses_vectors(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())
        vecs = [[0.1] * 768, [0.2] * 768]

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response(vecs, tokens=16)):
            results = await svc.embed(["a", "b"])

        assert len(results) == 2
        assert results[0].embedding == [0.1] * 768
        assert results[0].model == "embo-01"
        assert results[0].provider == "minimax"
        # usage = total_tokens // num_vectors = 16 // 2 = 8
        assert results[0].usage == 8

    @pytest.mark.asyncio
    async def test_embed_sends_texts_and_type(self) -> None:
        """Payload uses 'texts' (not 'input') and includes type='db'."""
        svc = MiniMaxEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response([[0.0] * 768])) as mock_post:
            await svc.embed(["hello", "world"])

            _, kwargs = mock_post.call_args
            assert kwargs["json"] == {
                "model": "embo-01",
                "texts": ["hello", "world"],
                "type": "db",
            }
            assert kwargs["headers"]["Authorization"] == "Bearer test-minimax-key"
            # URL is the fixed API_BASE
            assert mock_post.call_args.args[0] == MiniMaxEmbeddingService.API_BASE

    @pytest.mark.asyncio
    async def test_embed_raises_on_nonzero_status(self) -> None:
        """A non-zero base_resp.status_code raises RuntimeError."""
        svc = MiniMaxEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response([], status=1001)):
            with pytest.raises(RuntimeError, match="MiniMax API error"):
                await svc.embed(["hello"])

    @pytest.mark.asyncio
    async def test_embed_truncates_1536_to_768(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())
        vec_1536 = [float(i) for i in range(1536)]

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response([vec_1536])):
            results = await svc.embed(["hello"])

        assert len(results[0].embedding) == 768
        assert results[0].embedding == [float(i) for i in range(768)]

    @pytest.mark.asyncio
    async def test_embed_raises_on_http_error(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"base_resp": {"status_code": 0}, "vectors": [], "total_tokens": 0}
            mock_resp.raise_for_status.side_effect = requests.HTTPError("500")
            mock_post.return_value = mock_resp

            with pytest.raises(requests.HTTPError):
                await svc.embed(["hello"])


# ---------------------------------------------------------------------------
# encode() / batch_encode()
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestMiniMaxEncode:
    @pytest.mark.asyncio
    async def test_encode_returns_768_ndarray(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())
        vec_1536 = [float(i) for i in range(1536)]

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response([vec_1536])):
            vec = await svc.encode("hi")

        assert isinstance(vec, np.ndarray)
        assert vec.dtype == np.float32
        assert vec.shape == (768,)

    @pytest.mark.asyncio
    async def test_batch_encode_shape(self) -> None:
        svc = MiniMaxEmbeddingService(_make_config())

        with patch("app.services.embedding.factory.requests.post", return_value=_fake_minimax_response([[0.0] * 768, [0.0] * 768])):
            mat = await svc.batch_encode(["a", "b"])

        assert mat.shape == (2, 768)
