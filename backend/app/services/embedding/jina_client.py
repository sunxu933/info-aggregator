"""
Jina AI Embedding service implementation.

Uses Jina AI's Embedding v2 API for generating text embeddings.
Supports the jina-embeddings-v2-base-zh model optimized for Chinese text.
"""

from typing import Any

import httpx
import numpy as np

from app.utils.logger import get_logger

from .base import EmbeddingService

logger = get_logger(__name__)


class JinaEmbeddingService(EmbeddingService):
    """
    Jina AI Embedding v2 service.

    Provides embeddings using Jina AI's API with support for
    the jina-embeddings-v2-base-zh model optimized for Chinese text.
    """

    API_URL = "https://api.jina.ai/v1/embeddings"

    # Model constants
    MODEL_NAME = "jina-embeddings-v2-base-zh"
    DIMENSION = 768

    # API limits
    MAX_BATCH_SIZE = 100
    MAX_TEXT_LENGTH = 8192

    def __init__(self, api_key: str, timeout: float = 60.0) -> None:
        """
        Initialize the Jina embedding service.

        Args:
            api_key: Jina AI API key.
            timeout: Request timeout in seconds.
        """
        if not api_key:
            raise ValueError("Jina API key is required")

        self.api_key = api_key
        self._client = httpx.AsyncClient(
            base_url=self.API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        self._logger = logger

    @property
    def dimension(self) -> int:
        """Get the embedding dimension."""
        return self.DIMENSION

    @property
    def model_name(self) -> str:
        """Get the model name."""
        return self.MODEL_NAME

    async def encode(self, text: str) -> np.ndarray:
        """
        Encode a single text into an embedding vector.

        Args:
            text: The text to encode.

        Returns:
            np.ndarray: The embedding vector with shape (dimension,).

        Raises:
            ValueError: If the text is empty.
            httpx.HTTPError: If the API request fails.
        """
        text = self._validate_text(text)

        # Truncate if too long
        if len(text) > self.MAX_TEXT_LENGTH:
            self._logger.warning(
                f"Text length ({len(text)}) exceeds max ({self.MAX_TEXT_LENGTH}), truncating"
            )
            text = text[: self.MAX_TEXT_LENGTH]

        try:
            response = await self._client.post(
                "",
                json={
                    "model": self.model_name,
                    "input": [text],
                },
            )
            response.raise_for_status()

            data = response.json()
            embedding = data["data"][0]["embedding"]

            return np.array(embedding, dtype=np.float32)

        except httpx.HTTPError as e:
            self._logger.error(f"Jina API error: {e}")
            raise
        except (KeyError, IndexError) as e:
            self._logger.error(f"Invalid response format from Jina API: {e}")
            raise ValueError("Invalid response format from embedding API")

    async def batch_encode(
        self,
        texts: list[str],
        batch_size: int | None = None,
    ) -> np.ndarray:
        """
        Encode multiple texts into embedding vectors.

        Args:
            texts: List of texts to encode.
            batch_size: Number of texts per batch (default: MAX_BATCH_SIZE).

        Returns:
            np.ndarray: Array of embedding vectors with shape (n, dimension).

        Raises:
            ValueError: If texts list is empty.
            httpx.HTTPError: If the API request fails.
        """
        texts = self._validate_texts(texts)

        # Use default batch size if not specified
        if batch_size is None:
            batch_size = self.MAX_BATCH_SIZE

        batch_size = min(batch_size, self.MAX_BATCH_SIZE)

        # Process in batches
        all_embeddings = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]

            # Truncate texts if needed
            truncated_batch = [
                t[: self.MAX_TEXT_LENGTH] if len(t) > self.MAX_TEXT_LENGTH else t
                for t in batch
            ]

            try:
                response = await self._client.post(
                    "",
                    json={
                        "model": self.model_name,
                        "input": truncated_batch,
                    },
                )
                response.raise_for_status()

                data = response.json()
                batch_embeddings = [
                    item["embedding"] for item in data.get("data", [])
                ]
                all_embeddings.extend(batch_embeddings)

            except httpx.HTTPError as e:
                self._logger.error(f"Jina API error in batch {i // batch_size}: {e}")
                raise
            except (KeyError, IndexError) as e:
                self._logger.error(f"Invalid response format from Jina API: {e}")
                raise ValueError("Invalid response format from embedding API")

        return np.array(all_embeddings, dtype=np.float32)

    async def __aenter__(self) -> "JinaEmbeddingService":
        """Async context manager entry."""
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit - close the HTTP client."""
        await self._client.aclose()

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()
