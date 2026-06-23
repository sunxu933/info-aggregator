"""
Tests for local embedding service.
"""

import numpy as np
import pytest

from app.services.embedding.local_client import LocalEmbeddingService


class TestLocalEmbeddingServiceInit:
    """Tests for LocalEmbeddingService initialization."""

    def test_init_default(self) -> None:
        """Test initialization with default parameters."""
        service = LocalEmbeddingService()
        assert service.model_path is None
        assert service.dimension == 384
        assert service.model_name == "local-placeholder"

    def test_init_with_model_path(self) -> None:
        """Test initialization with model path."""
        service = LocalEmbeddingService(model_path="/path/to/model")
        assert service.model_path == "/path/to/model"

    def test_init_with_kwargs(self) -> None:
        """Test initialization with additional kwargs."""
        service = LocalEmbeddingService(model_path=None, custom_param="value")
        assert service.model_path is None

    def test_dimension_property(self) -> None:
        """Test dimension property returns 384."""
        service = LocalEmbeddingService()
        assert service.dimension == 384

    def test_model_name_property(self) -> None:
        """Test model_name property returns placeholder name."""
        service = LocalEmbeddingService()
        assert service.model_name == "local-placeholder"


class TestLocalEmbeddingServiceEncode:
    """Tests for LocalEmbeddingService.encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = LocalEmbeddingService()

    @pytest.mark.asyncio
    async def test_encode_returns_zero_vector(self) -> None:
        """Test that encode returns a zero vector."""
        result = await self.service.encode("hello world")
        assert isinstance(result, np.ndarray)
        assert result.dtype == np.float32
        assert result.shape == (384,)
        assert np.all(result == 0.0)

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
        """Test that text is stripped before processing."""
        result = await self.service.encode("  hello  ")
        assert isinstance(result, np.ndarray)
        assert result.shape == (384,)


class TestLocalEmbeddingServiceBatchEncode:
    """Tests for LocalEmbeddingService.batch_encode method."""

    def setup_method(self) -> None:
        """Create service instance for tests."""
        self.service = LocalEmbeddingService()

    @pytest.mark.asyncio
    async def test_batch_encode_returns_zero_vectors(self) -> None:
        """Test that batch_encode returns zero vectors."""
        result = await self.service.batch_encode(["hello", "world"])
        assert isinstance(result, np.ndarray)
        assert result.dtype == np.float32
        assert result.shape == (2, 384)
        assert np.all(result == 0.0)

    @pytest.mark.asyncio
    async def test_batch_encode_empty_list_raises(self) -> None:
        """Test that empty list raises ValueError."""
        with pytest.raises(ValueError, match="Texts list cannot be empty"):
            await self.service.batch_encode([])

    @pytest.mark.asyncio
    async def test_batch_encode_single_text(self) -> None:
        """Test batch encoding with single text."""
        result = await self.service.batch_encode(["hello"])
        assert result.shape == (1, 384)

    @pytest.mark.asyncio
    async def test_batch_encode_batch_size_ignored(self) -> None:
        """Test that batch_size parameter is ignored in placeholder."""
        result = await self.service.batch_encode(
            ["hello", "world"],
            batch_size=1,
        )
        assert result.shape == (2, 384)


class TestLocalEmbeddingServiceContextManager:
    """Tests for async context manager support."""

    @pytest.mark.asyncio
    async def test_async_context_manager(self) -> None:
        """Test async context manager entry and exit."""
        service = LocalEmbeddingService()
        async with service as s:
            assert s is service

    @pytest.mark.asyncio
    async def test_close_method(self) -> None:
        """Test close method is a no-op."""
        service = LocalEmbeddingService()
        await service.close()
