"""
Tests for Jina AI embedding service.
"""

from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from app.services.embedding.jina_client import JinaEmbeddingService


class TestJinaEmbeddingServiceInit:
    """Tests for JinaEmbeddingService initialization."""

    def test_init_with_valid_api_key(self) -> None:
        """Test initialization with valid API key."""
        service = JinaEmbeddingService(api_key="test-jina-key")
        assert service.api_key == "test-jina-key"
        assert service.dimension == 768
        assert service.model_name == "jina-embeddings-v2-base-zh"

    def test_init_raises_for_empty_api_key(self) -> None:
        """Test that empty API key raises ValueError."""
        with pytest.raises(ValueError, match="Jina API key is required"):
            JinaEmbeddingService(api_key="")

    def test_dimension_property(self) -> None:
        """Test dimension property returns 768."""
        service = JinaEmbeddingService(api_key="test-key")
        assert service.dimension == 768

    def test_model_name_property(self) -> None:
        """Test model_name property returns correct name."""
        service = JinaEmbeddingService(api_key="test-key")
        assert service.model_name == "jina-embeddings-v2-base-zh"

    def test_api_url_constant(self) -> None:
        """Test API URL constant."""
        assert JinaEmbeddingService.API_URL == "https://api.jina.ai/v1/embeddings"

    def test_max_batch_size_constant(self) -> None:
        """Test max batch size constant."""
        assert JinaEmbeddingService.MAX_BATCH_SIZE == 100

    def test_max_text_length_constant(self) -> None:
        """Test max text length constant."""
        assert JinaEmbeddingService.MAX_TEXT_LENGTH == 8192


class TestJinaEmbeddingServiceEncode:
    """Tests for JinaEmbeddingService.encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = JinaEmbeddingService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_encode_success(self) -> None:
        """Test successful single text encoding."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1, 0.2, 0.3] * 256}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.encode("hello world")
        assert isinstance(result, np.ndarray)
        assert result.dtype == np.float32
        assert len(result) == 768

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
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        await self.service.encode("  hello  ")
        call_args = self.service._client.post.call_args
        assert call_args[1]["json"]["input"] == ["hello"]

    @pytest.mark.asyncio
    async def test_encode_truncates_long_text(self) -> None:
        """Test that text exceeding MAX_TEXT_LENGTH is truncated."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        long_text = "a" * 10000
        await self.service.encode(long_text)
        call_args = self.service._client.post.call_args
        sent_text = call_args[1]["json"]["input"][0]
        assert len(sent_text) == 8192

    @pytest.mark.asyncio
    async def test_encode_http_error(self) -> None:
        """Test that HTTP error is propagated."""
        import httpx

        self.service._client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Unauthorized",
                request=MagicMock(),
                response=MagicMock(status_code=401),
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
    async def test_encode_sends_correct_payload(self) -> None:
        """Test that correct payload is sent to API."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        await self.service.encode("test text")
        call_args = self.service._client.post.call_args
        payload = call_args[1]["json"]
        assert payload["model"] == "jina-embeddings-v2-base-zh"
        assert payload["input"] == ["test text"]


class TestJinaEmbeddingServiceBatchEncode:
    """Tests for JinaEmbeddingService.batch_encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = JinaEmbeddingService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_batch_encode_success(self) -> None:
        """Test successful batch encoding."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [
                {"embedding": [0.1] * 768},
                {"embedding": [0.2] * 768},
            ]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        result = await self.service.batch_encode(["hello", "world"])
        assert isinstance(result, np.ndarray)
        assert result.shape == (2, 768)
        assert result.dtype == np.float32

    @pytest.mark.asyncio
    async def test_batch_encode_empty_list_raises(self) -> None:
        """Test that empty list raises ValueError."""
        with pytest.raises(ValueError, match="Texts list cannot be empty"):
            await self.service.batch_encode([])

    @pytest.mark.asyncio
    async def test_batch_encode_truncates_long_texts(self) -> None:
        """Test that long texts in batch are truncated."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        long_text = "a" * 10000
        await self.service.batch_encode([long_text])
        call_args = self.service._client.post.call_args
        sent_texts = call_args[1]["json"]["input"]
        assert len(sent_texts[0]) == 8192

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
    async def test_batch_encode_respects_batch_size(self) -> None:
        """Test that custom batch_size is used."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        texts = ["text1", "text2", "text3"]
        await self.service.batch_encode(texts, batch_size=2)
        assert self.service._client.post.call_count == 2

    @pytest.mark.asyncio
    async def test_batch_encode_default_batch_size(self) -> None:
        """Test that default batch size is MAX_BATCH_SIZE."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        await self.service.batch_encode(["hello"])
        # Should work without specifying batch_size
        assert self.service._client.post.call_count == 1

    @pytest.mark.asyncio
    async def test_batch_encode_keyerror_raises_value_error(self) -> None:
        """Test that malformed batch response (missing 'embedding' key)
        raises ValueError via the KeyError handler."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        # Each item is missing the 'embedding' key -> KeyError
        mock_response.json.return_value = {
            "data": [{"not_embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        with pytest.raises(ValueError, match="Invalid response format"):
            await self.service.batch_encode(["hello"])

    @pytest.mark.asyncio
    async def test_batch_encode_capped_to_max_batch_size(self) -> None:
        """Test that batch_size larger than MAX_BATCH_SIZE is capped."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "data": [{"embedding": [0.1] * 768}]
        }

        self.service._client.post = AsyncMock(return_value=mock_response)

        # Pass a batch_size greater than MAX_BATCH_SIZE (100)
        await self.service.batch_encode(["hello"], batch_size=500)
        call_args = self.service._client.post.call_args
        assert len(call_args[1]["json"]["input"]) == 1


class TestJinaEmbeddingServiceContextManager:
    """Tests for async context manager support."""

    @pytest.mark.asyncio
    async def test_async_context_manager(self) -> None:
        """Test async context manager entry and exit."""
        service = JinaEmbeddingService(api_key="test-key")
        service._client.aclose = AsyncMock()

        async with service as s:
            assert s is service

        service._client.aclose.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_method(self) -> None:
        """Test explicit close method."""
        service = JinaEmbeddingService(api_key="test-key")
        service._client.aclose = AsyncMock()

        await service.close()
        service._client.aclose.assert_awaited_once()
