"""
OpenAI Embedding service implementation.

Uses OpenAI's Embedding API for generating text embeddings.
Supports multiple models including text-embedding-3-small and text-embedding-3-large.
Also compatible with OpenAI-compatible APIs.
"""

from typing import Any

import httpx
import numpy as np

from app.utils.logger import get_logger

from .base import EmbeddingService

logger = get_logger(__name__)


class OpenAIEmbeddingService(EmbeddingService):
    """
    OpenAI Embedding service.

    Provides embeddings using OpenAI's API or any OpenAI-compatible API.
    Supports models like text-embedding-3-small (1536 dimensions) and
    text-embedding-3-large (3072 dimensions).
    """

    # Model configurations
    MODELS = {
        "text-embedding-3-small": 1536,
        "text-embedding-3-large": 3072,
        "text-embedding-ada-002": 1536,
    }

    # API limits
    MAX_BATCH_SIZE = 2048
    MAX_TEXT_LENGTH = 8191  # Max tokens

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "text-embedding-3-small",
        timeout: float = 60.0,
    ) -> None:
        """
        Initialize the OpenAI embedding service.

        Args:
            api_key: OpenAI API key.
            base_url: API base URL (for compatible APIs).
            model: Model name to use.
            timeout: Request timeout in seconds.
        """
        if not api_key:
            raise ValueError("OpenAI API key is required")

        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

        # Validate model
        if model not in self.MODELS:
            self._logger = logger
            self._logger.warning(
                f"Unknown model '{model}', using default dimension 1536"
            )
            self._dimension = 1536
        else:
            self._dimension = self.MODELS[model]

        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        self._logger = logger

    @property
    def dimension(self) -> int:
        """Get the embedding dimension."""
        return self._dimension

    @property
    def model_name(self) -> str:
        """Get the model name."""
        return self.model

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

        # Warn about long texts (OpenAI handles tokenization internally)
        if len(text) > self.MAX_TEXT_LENGTH:
            self._logger.warning(
                f"Text length ({len(text)}) may exceed token limit ({self.MAX_TEXT_LENGTH})"
            )

        try:
            response = await self._client.post(
                "/embeddings",
                json={
                    "model": self.model,
                    "input": text,
                },
            )
            response.raise_for_status()

            data = response.json()
            embedding = data["data"][0]["embedding"]

            return np.array(embedding, dtype=np.float32)

        except httpx.HTTPError as e:
            self._logger.error(f"OpenAI API error: {e}")
            raise
        except (KeyError, IndexError) as e:
            self._logger.error(f"Invalid response format from OpenAI API: {e}")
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

            try:
                response = await self._client.post(
                    "/embeddings",
                    json={
                        "model": self.model,
                        "input": batch,
                    },
                )
                response.raise_for_status()

                data = response.json()

                # Sort by index to ensure order
                sorted_data = sorted(data.get("data", []), key=lambda x: x["index"])
                batch_embeddings = [item["embedding"] for item in sorted_data]
                all_embeddings.extend(batch_embeddings)

            except httpx.HTTPError as e:
                self._logger.error(f"OpenAI API error in batch {i // batch_size}: {e}")
                raise
            except (KeyError, IndexError) as e:
                self._logger.error(f"Invalid response format from OpenAI API: {e}")
                raise ValueError("Invalid response format from embedding API")

        return np.array(all_embeddings, dtype=np.float32)

    async def __aenter__(self) -> "OpenAIEmbeddingService":
        """Async context manager entry."""
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Async context manager exit - close the HTTP client."""
        await self._client.aclose()

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()
