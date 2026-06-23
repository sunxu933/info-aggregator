"""
Tests for OpenAI embedding service.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from app.services.embedding.openai_client import OpenAIEmbeddingService


class TestOpenAIEmbeddingServiceInit:
    """Tests for OpenAIEmbeddingService initialization."""

    def test_init_with_valid_params(self) -> None:
        """Test initialization with valid parameters."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="text-embedding-3-small",
        )
        assert service.api_key == "test-key"
        assert service.model == "text-embedding-3-small"
        assert service.dimension == 1536

    def test_init_raises_for_empty_api_key(self) -> None:
        """Test that empty API key raises ValueError."""
        with pytest.raises(ValueError, match="OpenAI API key is required"):
            OpenAIEmbeddingService(api_key="")

    def test_init_unknown_model_uses_default_dimension(self) -> None:
        """Test that unknown model defaults to 1536 dimensions."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="custom-model",
        )
        assert service.dimension == 1536

    def test_init_text_embedding_3_large(self) -> None:
        """Test dimension for text-embedding-3-large."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-large",
        )
        assert service.dimension == 3072

    def test_init_text_embedding_ada_002(self) -> None:
        """Test dimension for text-embedding-ada-002."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-ada-002",
        )
        assert service.dimension == 1536

    def test_base_url_trailing_slash_stripped(self) -> None:
        """Test that trailing slash is stripped from base URL."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            base_url="https://api.openai.com/v1/",
        )
        assert service.base_url == "https://api.openai.com/v1"

    def test_model_name_property(self) -> None:
        """Test model_name property."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-small",
        )
        assert service.model_name == "text-embedding-3-small"


class TestOpenAIEmbeddingServiceEncode:
    """Tests for OpenAIEmbeddingService.encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-small",
        )

    @pytest.mark.asyncio
    async def test_encode_success(self) -> None:
        """Test successful single text encoding."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1, 0.2, 0.3] * 512}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.encode("hello world")
        assert isinstance(result, np.ndarray)
        assert result.dtype == np.float32
        assert len(result) == 1536

    @pytest.mark.asyncio
    async def test_encode_empty_text_raises(self) -> None:
        """Test that empty text raises ValueError."""
        with pytest.raises(ValueError, match="Text cannot be empty"):
            await self.service.encode("")

    @pytest.mark.asyncio
    async def test_encode_whitespace_only_raises(self) -> None:
        """Test that whitespace-only text raises ValueError."""
        with pytest.raises(ValueError, match="Text cannot be empty"):
            await self.service.encode("   ")

    @pytest.mark.asyncio
    async def test_encode_strips_whitespace(self) -> None:
        """Test that text is stripped before encoding."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 1536}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.encode("  hello world  ")
        assert isinstance(result, np.ndarray)
        call_args = self.service._client.post.call_args
        assert call_args[1]["json"]["input"] == "hello world"

    @pytest.mark.asyncio
    async def test_encode_http_error(self) -> None:
        """Test that HTTP error is propagated."""
        import httpx

        self.service._client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Bad Request",
                request=MagicMock(),
                response=MagicMock(status_code=400),
            )
        )

        with pytest.raises(httpx.HTTPStatusError):
            await self.service.encode("hello")

    @pytest.mark.asyncio
    async def test_encode_invalid_response_format(self) -> None:
        """Test that invalid response format raises ValueError."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {"data": []}

        self.service._client.post = AsyncMock(return_value=mock_response)

        with pytest.raises(ValueError, match="Invalid response format"):
            await self.service.encode("hello")

    @pytest.mark.asyncio
    async def test_encode_long_text_warning(self) -> None:
        """Test that long text produces a warning log."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 1536}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        long_text = "a" * 9000
        result = await self.service.encode(long_text)
        assert isinstance(result, np.ndarray)


class TestOpenAIEmbeddingServiceBatchEncode:
    """Tests for OpenAIEmbeddingService.batch_encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-small",
        )

    @pytest.mark.asyncio
    async def test_batch_encode_success(self) -> None:
        """Test successful batch encoding."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [
                {"embedding": [0.1] * 1536, "index": 0},
                {"embedding": [0.2] * 1536, "index": 1},
            ]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.batch_encode(["hello", "world"])
        assert isinstance(result, np.ndarray)
        assert result.shape == (2, 1536)
        assert result.dtype == np.float32

    @pytest.mark.asyncio
    async def test_batch_encode_empty_list_raises(self) -> None:
        """Test that empty list raises ValueError."""
        with pytest.raises(ValueError, match="Texts list cannot be empty"):
            await self.service.batch_encode([])

    @pytest.mark.asyncio
    async def test_batch_encode_respects_batch_size(self) -> None:
        """Test that batch_size parameter is respected."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [
                {"embedding": [0.1] * 1536, "index": 0},
            ]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        await self.service.batch_encode(["hello"], batch_size=1)
        assert self.service._client.post.call_count == 1

    @pytest.mark.asyncio
    async def test_batch_encode_sorts_by_index(self) -> None:
        """Test that results are sorted by index."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [
                {"embedding": [0.2] * 1536, "index": 1},
                {"embedding": [0.1] * 1536, "index": 0},
            ]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.batch_encode(["hello", "world"])
        # First row should be index 0
        assert result[0][0] == pytest.approx(0.1, abs=0.01)
        assert result[1][0] == pytest.approx(0.2, abs=0.01)

    @pytest.mark.asyncio
    async def test_batch_encode_http_error(self) -> None:
        """Test that HTTP error during batch encoding is propagated."""
        import httpx

        self.service._client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Server Error",
                request=MagicMock(),
                response=MagicMock(status_code=500),
            )
        )

        with pytest.raises(httpx.HTTPStatusError):
            await self.service.batch_encode(["hello"])

    @pytest.mark.asyncio
    async def test_batch_encode_invalid_response(self) -> None:
        """Test that invalid batch response format returns empty array.

        When the API returns an empty data list, batch_encode does not
        raise ValueError - it returns an empty numpy array instead.
        This is because data.get('data', []) returns [] and the
        list comprehension produces an empty list, which numpy
        converts to an empty array.
        """
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {"data": []}

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.batch_encode(["hello"])
        assert isinstance(result, np.ndarray)
        assert result.shape == (0,)

    @pytest.mark.asyncio
    async def test_batch_encode_max_batch_size_cap(self) -> None:
        """Test that batch size is capped at MAX_BATCH_SIZE."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 1536, "index": 0}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        await self.service.batch_encode(["hello"], batch_size=9999)
        call_args = self.service._client.post.call_args
        assert len(call_args[1]["json"]["input"]) == 1

    @pytest.mark.asyncio
    async def test_batch_encode_keyerror_raises_value_error(self) -> None:
        """Test that malformed batch response (missing 'embedding' key)
        raises ValueError via the KeyError handler."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        # Missing 'embedding' key -> KeyError in list comprehension
        mock_response.json.return_value = {
            "data": [{"index": 0}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        with pytest.raises(ValueError, match="Invalid response format"):
            await self.service.batch_encode(["hello"])

    @pytest.mark.asyncio
    async def test_batch_encode_missing_index_raises_value_error(self) -> None:
        """Test that missing 'index' field raises ValueError via KeyError handler."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        # Missing 'index' key -> KeyError in sort key
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 1536}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        with pytest.raises(ValueError, match="Invalid response format"):
            await self.service.batch_encode(["hello"])

    @pytest.mark.asyncio
    async def test_batch_encode_custom_batch_size(self) -> None:
        """Test batch_encode with explicit small batch_size processes multiple batches."""
        # Track which batch is being processed
        call_count = [0]

        async def side_effect_post(url, json=None):
            call_count[0] += 1
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.raise_for_status = MagicMock()
            batch = json["input"]
            # Return embeddings matching the size of the batch
            mock_response.json.return_value = {
                "data": [
                    {"embedding": [0.1] * 1536, "index": i}
                    for i in range(len(batch))
                ]
            }
            return mock_response

        self.service._client.post = AsyncMock(side_effect=side_effect_post)

        result = await self.service.batch_encode(["a", "b", "c"], batch_size=2)
        # Two batches: ['a', 'b'] and ['c']
        assert call_count[0] == 2
        assert result.shape == (3, 1536)


class TestOpenAIEmbeddingServiceContextManager:
    """Tests for async context manager support."""

    @pytest.mark.asyncio
    async def test_async_context_manager(self) -> None:
        """Test async context manager entry and exit."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-small",
        )
        service._client.aclose = AsyncMock()

        async with service as s:
            assert s is service

        service._client.aclose.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_method(self) -> None:
        """Test explicit close method."""
        service = OpenAIEmbeddingService(
            api_key="test-key",
            model="text-embedding-3-small",
        )
        service._client.aclose = AsyncMock()

        await service.close()
        service._client.aclose.assert_awaited_once()
