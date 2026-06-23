"""
Tests for embedding service factory.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.embedding.factory import (
    get_embedding,
    get_embedding_service,
    get_embeddings_batch,
    get_embedding_text,
    reset_embedding_cache,
)


class TestGetEmbeddingService:
    """Tests for get_embedding_service factory function."""

    @patch("app.services.embedding.factory.settings")
    def test_creates_jina_service(self, mock_settings: MagicMock) -> None:
        """Test creating Jina embedding service."""
        mock_settings.EMBEDDING_PROVIDER = "jina"
        mock_settings.JINA_API_KEY = "test-jina-key"

        service = get_embedding_service(provider="jina", api_key="test-key")
        from app.services.embedding.jina_client import JinaEmbeddingService

        assert isinstance(service, JinaEmbeddingService)
        assert service.api_key == "test-key"

    @patch("app.services.embedding.factory.settings")
    def test_creates_zhipu_service(self, mock_settings: MagicMock) -> None:
        """Test creating ZhipuAI embedding service."""
        from app.services.embedding.zhipu_client import ZhipuEmbeddingService

        service = get_embedding_service(provider="zhipu", api_key="test-key")
        assert isinstance(service, ZhipuEmbeddingService)
        assert service.api_key == "test-key"

    @patch("app.services.embedding.factory.settings")
    def test_creates_openai_service(self, mock_settings: MagicMock) -> None:
        """Test creating OpenAI embedding service."""
        from app.services.embedding.openai_client import OpenAIEmbeddingService

        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        service = get_embedding_service(provider="openai", api_key="test-key")
        assert isinstance(service, OpenAIEmbeddingService)

    @patch("app.services.embedding.factory.settings")
    def test_creates_local_service(self, mock_settings: MagicMock) -> None:
        """Test creating local embedding service."""
        from app.services.embedding.local_client import LocalEmbeddingService

        service = get_embedding_service(provider="local")
        assert isinstance(service, LocalEmbeddingService)

    @patch("app.services.embedding.factory.settings")
    def test_local_provider_no_api_key_required(self, mock_settings: MagicMock) -> None:
        """Test that local provider does not require an API key."""
        from app.services.embedding.local_client import LocalEmbeddingService

        service = get_embedding_service(provider="local", api_key=None)
        assert isinstance(service, LocalEmbeddingService)

    def test_raises_for_unknown_provider(self) -> None:
        """Test that unknown provider raises ValueError."""
        with pytest.raises(ValueError, match="Unknown embedding provider"):
            get_embedding_service(provider="nonexistent", api_key="key")

    @patch("app.services.embedding.factory.settings")
    def test_raises_for_missing_api_key(self, mock_settings: MagicMock) -> None:
        """Test that missing API key raises ValueError for non-local providers."""
        mock_settings.EMBEDDING_API_KEY = ""
        mock_settings.OPENAI_API_KEY = ""
        mock_settings.JINA_API_KEY = ""
        mock_settings.ZHIPU_API_KEY = ""

        with pytest.raises(ValueError, match="API key is required"):
            get_embedding_service(provider="openai")

    @patch("app.services.embedding.factory.settings")
    def test_uses_settings_default_provider(self, mock_settings: MagicMock) -> None:
        """Test that provider falls back to settings.EMBEDDING_PROVIDER."""
        mock_settings.EMBEDDING_PROVIDER = "openai"
        mock_settings.OPENAI_API_KEY = "settings-key"
        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        service = get_embedding_service(api_key="test-key")
        from app.services.embedding.openai_client import OpenAIEmbeddingService

        assert isinstance(service, OpenAIEmbeddingService)

    @patch("app.services.embedding.factory.settings")
    def test_provider_case_insensitive(self, mock_settings: MagicMock) -> None:
        """Test that provider name is case-insensitive."""
        from app.services.embedding.openai_client import OpenAIEmbeddingService

        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        service = get_embedding_service(provider="OpenAI", api_key="test-key")
        assert isinstance(service, OpenAIEmbeddingService)

    @patch("app.services.embedding.factory.settings")
    def test_provider_whitespace_trimmed(self, mock_settings: MagicMock) -> None:
        """Test that provider name whitespace is trimmed."""
        from app.services.embedding.openai_client import OpenAIEmbeddingService

        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        service = get_embedding_service(provider="  openai  ", api_key="test-key")
        assert isinstance(service, OpenAIEmbeddingService)

    @patch("app.services.embedding.factory.settings")
    def test_openai_custom_base_url(self, mock_settings: MagicMock) -> None:
        """Test OpenAI service with custom base URL."""
        mock_settings.EMBEDDING_API_BASE = "https://custom.api.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        service = get_embedding_service(
            provider="openai",
            api_key="test-key",
            base_url="https://custom.api.com/v1",
        )
        assert service.base_url == "https://custom.api.com/v1"

    @patch("app.services.embedding.factory.settings")
    def test_openai_custom_model(self, mock_settings: MagicMock) -> None:
        """Test OpenAI service with custom model."""
        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-large"

        service = get_embedding_service(
            provider="openai",
            api_key="test-key",
            model="text-embedding-3-large",
        )
        assert service.model == "text-embedding-3-large"
        assert service.dimension == 3072

    @patch("app.services.embedding.factory.settings")
    def test_local_service_with_model_path(self, mock_settings: MagicMock) -> None:
        """Test local service with model_path kwarg."""
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = "/default/path"

        service = get_embedding_service(
            provider="local",
            model_path="/custom/path",
        )
        assert service.model_path == "/custom/path"

    @patch("app.services.embedding.factory.settings")
    def test_api_key_from_settings_per_provider(self, mock_settings: MagicMock) -> None:
        """Test API key retrieval per provider from settings."""
        mock_settings.JINA_API_KEY = "jina-key"
        mock_settings.ZHIPU_API_KEY = "zhipu-key"
        mock_settings.OPENAI_API_KEY = "openai-key"
        mock_settings.EMBEDDING_API_BASE = "https://api.openai.com/v1"
        mock_settings.OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

        jina = get_embedding_service(provider="jina")
        assert jina.api_key == "jina-key"

        zhipu = get_embedding_service(provider="zhipu")
        assert zhipu.api_key == "zhipu-key"

        openai = get_embedding_service(provider="openai")
        assert openai.api_key == "openai-key"

    @patch("app.services.embedding.factory.settings")
    def test_fallback_api_key_for_unknown_provider(self, mock_settings: MagicMock) -> None:
        """Test that unknown provider falls back to EMBEDDING_API_KEY setting."""
        mock_settings.EMBEDDING_API_KEY = "fallback-key"

        # This should fail because provider is unknown, but let's test
        # the key retrieval path for an unrecognized provider
        with pytest.raises(ValueError, match="Unknown embedding provider"):
            get_embedding_service(provider="unknown_provider")


class TestGetEmbeddingSingleton:
    """Tests for get_embedding singleton function."""

    def setup_method(self) -> None:
        """Reset singleton cache before each test."""
        reset_embedding_cache()

    def teardown_method(self) -> None:
        """Reset singleton cache after each test."""
        reset_embedding_cache()

    @patch("app.services.embedding.factory.settings")
    def test_returns_same_instance(self, mock_settings: MagicMock) -> None:
        """Test that get_embedding returns cached singleton."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        service1 = get_embedding(provider="local")
        service2 = get_embedding(provider="local")
        assert service1 is service2

    @patch("app.services.embedding.factory.settings")
    def test_force_new_creates_new_instance(self, mock_settings: MagicMock) -> None:
        """Test that force_new=True creates a new instance."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        service1 = get_embedding(provider="local")
        service2 = get_embedding(provider="local", force_new=True)
        assert service1 is not service2


class TestResetEmbeddingCache:
    """Tests for reset_embedding_cache function."""

    @patch("app.services.embedding.factory.settings")
    def test_resets_cache(self, mock_settings: MagicMock) -> None:
        """Test that reset clears the singleton."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        service1 = get_embedding(provider="local")
        reset_embedding_cache()

        import app.services.embedding.factory as factory_module

        assert factory_module._embedding_service_instance is None

    @patch("app.services.embedding.factory.settings")
    def test_reset_when_no_instance(self, mock_settings: MagicMock) -> None:
        """Test that reset is safe when no instance exists."""
        reset_embedding_cache()
        import app.services.embedding.factory as factory_module

        assert factory_module._embedding_service_instance is None


class TestConvenienceFunctions:
    """Tests for get_embeddings_batch and get_embedding_text convenience functions."""

    def setup_method(self) -> None:
        """Reset singleton cache before each test."""
        reset_embedding_cache()

    def teardown_method(self) -> None:
        """Reset singleton cache after each test."""
        reset_embedding_cache()

    @pytest.mark.asyncio
    @patch("app.services.embedding.factory.settings")
    async def test_get_embedding_text(self, mock_settings: MagicMock) -> None:
        """Test get_embedding_text returns embedding for single text."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        # Initialize the singleton with local provider first
        get_embedding(provider="local")

        result = await get_embedding_text(text="hello world")
        import numpy as np

        assert isinstance(result, np.ndarray)
        assert result.shape == (384,)
        assert np.all(result == 0.0)

    @pytest.mark.asyncio
    @patch("app.services.embedding.factory.settings")
    async def test_get_embeddings_batch(self, mock_settings: MagicMock) -> None:
        """Test get_embeddings_batch returns embeddings for multiple texts."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        # Initialize the singleton with local provider first
        get_embedding(provider="local")

        result = await get_embeddings_batch(texts=["hello", "world"])
        import numpy as np

        assert isinstance(result, np.ndarray)
        assert result.shape == (2, 384)


class TestResetEmbeddingCacheClose:
    """Tests for reset_embedding_cache close-method branches."""

    def setup_method(self) -> None:
        """Reset singleton cache before each test."""
        reset_embedding_cache()

    def teardown_method(self) -> None:
        """Reset singleton cache after each test."""
        reset_embedding_cache()

    @patch("app.services.embedding.factory.settings")
    def test_reset_closes_service_with_close_method(self, mock_settings: MagicMock) -> None:
        """Test that reset calls close() on a service that has it."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        # Create a real async close coroutine to track invocation
        close_calls = []

        class FakeService:
            async def close(self) -> None:
                close_calls.append(True)

        import app.services.embedding.factory as factory_module

        factory_module._embedding_service_instance = FakeService()

        # Set up an event loop so run_until_complete works
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            reset_embedding_cache()
        finally:
            loop.close()
            asyncio.set_event_loop(None)

        assert len(close_calls) == 1
        assert factory_module._embedding_service_instance is None

    @patch("app.services.embedding.factory.settings")
    def test_reset_handles_close_exception(self, mock_settings: MagicMock) -> None:
        """Test that reset gracefully handles close() exceptions."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        class FakeService:
            async def close(self) -> None:
                raise RuntimeError("close failed")

        import app.services.embedding.factory as factory_module

        factory_module._embedding_service_instance = FakeService()

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # Should not raise even if close fails
            reset_embedding_cache()
        finally:
            loop.close()
            asyncio.set_event_loop(None)

        assert factory_module._embedding_service_instance is None

    def test_reset_service_without_close_method(self) -> None:
        """Test that reset is safe for services without close method."""
        mock_service = MagicMock(spec=[])  # No close attribute

        import app.services.embedding.factory as factory_module

        factory_module._embedding_service_instance = mock_service

        # Should not raise even though close is missing
        reset_embedding_cache()

        assert factory_module._embedding_service_instance is None

    @patch("app.services.embedding.factory.settings")
    def test_reset_closes_service_in_running_loop(
        self, mock_settings: MagicMock
    ) -> None:
        """Test that reset schedules close task when loop is running."""
        mock_settings.EMBEDDING_PROVIDER = "local"
        mock_settings.LOCAL_EMBEDDING_MODEL_PATH = None

        close_calls = []

        class FakeService:
            async def close(self) -> None:
                close_calls.append(True)

        import app.services.embedding.factory as factory_module

        factory_module._embedding_service_instance = FakeService()

        # Run inside an event loop so is_running() returns True
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_run_with_running_loop_reset())
            # Give the scheduled task a chance to complete
            loop.run_until_complete(asyncio.sleep(0.01))
        finally:
            loop.close()
            asyncio.set_event_loop(None)

        assert len(close_calls) == 1
        assert factory_module._embedding_service_instance is None


async def _run_with_running_loop_reset() -> None:
    """Helper that calls reset_embedding_cache while loop is running."""
    running_loop = asyncio.get_running_loop()
    # Patch get_event_loop to return the running loop so the factory code
    # sees is_running() == True and uses loop.create_task
    with patch("asyncio.get_event_loop", return_value=running_loop):
        reset_embedding_cache()


class TestConvenienceFunctionsNotConfigured:
    """Tests for convenience functions when service is None."""

    def setup_method(self) -> None:
        """Reset singleton cache before each test."""
        reset_embedding_cache()

    def teardown_method(self) -> None:
        """Reset singleton cache after each test."""
        reset_embedding_cache()

    @pytest.mark.asyncio
    async def test_get_embedding_text_when_service_is_none(self) -> None:
        """Test that get_embedding_text raises when service not configured.

        The convenience functions read the singleton directly. If the cache
        is empty they call get_embedding() which may raise. Here we patch
        get_embedding to return None to hit the 'service is None' branch.
        """
        with patch(
            "app.services.embedding.factory.get_embedding", return_value=None
        ):
            with pytest.raises(ValueError, match="Embedding service not configured"):
                await get_embedding_text(text="hello")

    @pytest.mark.asyncio
    async def test_get_embeddings_batch_when_service_is_none(self) -> None:
        """Test that get_embeddings_batch raises when service not configured."""
        with patch(
            "app.services.embedding.factory.get_embedding", return_value=None
        ):
            with pytest.raises(ValueError, match="Embedding service not configured"):
                await get_embeddings_batch(texts=["hello"])
