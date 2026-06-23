"""
Tests for EmbeddingService base class validation methods.

Covers _validate_text, _validate_texts, abstract property enforcement.
"""
import numpy as np
import pytest

from app.services.embedding.base import EmbeddingService


class ConcreteEmbeddingService(EmbeddingService):
    """Concrete implementation for testing abstract base class."""

    def __init__(self, dim: int = 768):
        self._dimension = dim

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return "test-model"

    async def encode(self, text: str) -> np.ndarray:
        return np.zeros(self._dimension, dtype=np.float32)

    async def batch_encode(self, texts: list[str]) -> np.ndarray:
        return np.zeros((len(texts), self._dimension), dtype=np.float32)


@pytest.mark.unit
class TestValidateText:
    """Test _validate_text method."""

    def test_valid_text(self) -> None:
        """Test valid text is returned stripped."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_text("  hello world  ")
        assert result == "hello world"

    def test_empty_string_raises(self) -> None:
        """Test empty string raises ValueError."""
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_text("")

    def test_whitespace_only_raises(self) -> None:
        """Test whitespace-only string raises ValueError."""
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_text("   \t\n  ")

    def test_none_raises(self) -> None:
        """Test None raises ValueError."""
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_text(None)

    def test_valid_text_no_extra_whitespace(self) -> None:
        """Test text without extra whitespace passes through."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_text("hello world")
        assert result == "hello world"

    def test_text_with_internal_whitespace(self) -> None:
        """Test internal whitespace is preserved."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_text("hello   world")
        assert result == "hello   world"


@pytest.mark.unit
class TestValidateTexts:
    """Test _validate_texts method."""

    def test_valid_list(self) -> None:
        """Test valid list of texts."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_texts(["hello", "world"])
        assert result == ["hello", "world"]

    def test_empty_list_raises(self) -> None:
        """Test empty list raises ValueError."""
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_texts([])

    def test_list_with_empty_strings_filters(self) -> None:
        """Test list with empty strings filters out empty but raises on whitespace-only.

        Note: _validate_texts filters out falsy items (like empty strings '')
        via `if text`, but whitespace-only strings like '  ' are truthy and
        pass the filter, causing _validate_text to raise ValueError.
        """
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_texts(["hello", "", "world", "  "])

    def test_list_all_empty_raises(self) -> None:
        """Test list of all empty/whitespace strings raises ValueError.

        Note: _validate_texts filters out falsy items (empty strings ''),
        but whitespace-only strings pass the filter and _validate_text
        raises 'Text cannot be empty or only whitespace' before the
        'At least one valid text' check is reached.
        """
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="cannot be empty"):
            svc._validate_texts(["", "  ", "\n"])

    def test_list_with_whitespace_stripped(self) -> None:
        """Test whitespace is stripped from each text."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_texts(["  hello  ", "  world  "])
        assert result == ["hello", "world"]

    def test_list_all_falsy_raises_at_least_one(self) -> None:
        """List of all falsy items triggers 'At least one valid' check (line 109)."""
        svc = ConcreteEmbeddingService()
        with pytest.raises(ValueError, match="At least one valid text"):
            svc._validate_texts(["", "", ""])

    def test_single_item_list(self) -> None:
        """Test single-item list works."""
        svc = ConcreteEmbeddingService()
        result = svc._validate_texts(["hello"])
        assert result == ["hello"]


@pytest.mark.unit
class TestAbstractInterface:
    """Test that EmbeddingService cannot be instantiated directly."""

    def test_cannot_instantiate_abstract(self) -> None:
        """Test that abstract class cannot be instantiated."""
        with pytest.raises(TypeError):
            EmbeddingService()

    def test_concrete_class_works(self) -> None:
        """Test concrete implementation works."""
        svc = ConcreteEmbeddingService(dim=128)
        assert svc.dimension == 128
        assert svc.model_name == "test-model"


@pytest.mark.unit
class TestConcreteEncode:
    """Test concrete implementation encode/batch_encode."""

    @pytest.mark.asyncio
    async def test_encode_returns_ndarray(self) -> None:
        """Test encode returns numpy array."""
        svc = ConcreteEmbeddingService(dim=128)
        result = await svc.encode("hello")
        assert isinstance(result, np.ndarray)
        assert result.shape == (128,)

    @pytest.mark.asyncio
    async def test_batch_encode_returns_ndarray(self) -> None:
        """Test batch_encode returns numpy array."""
        svc = ConcreteEmbeddingService(dim=128)
        result = await svc.batch_encode(["hello", "world"])
        assert isinstance(result, np.ndarray)
        assert result.shape == (2, 128)
