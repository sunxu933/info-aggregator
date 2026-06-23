"""
Local Embedding service implementation (placeholder).

This is a placeholder for a local embedding service that would run
models on the local machine without requiring external API calls.
Intended for future implementation using models like:
- sentence-transformers
- Local LLM embeddings
- ONNX Runtime embeddings
"""


import numpy as np

from app.utils.logger import get_logger

from .base import EmbeddingService

logger = get_logger(__name__)


class LocalEmbeddingService(EmbeddingService):
    """
    Local embedding service (placeholder).

    This is a placeholder implementation for a local embedding service.
    In a production environment, this would use libraries like:
    - sentence-transformers for models like all-MiniLM-L6-v2
    - ONNX Runtime for optimized inference
    - Custom local models

    For now, this returns zero vectors to maintain API compatibility
    while allowing the system to function without external dependencies.
    """

    # Model constants (placeholder values)
    MODEL_NAME = "local-placeholder"
    DIMENSION = 384  # Common dimension for small local models

    def __init__(self, model_path: str | None = None, **kwargs) -> None:
        """
        Initialize the local embedding service.

        Args:
            model_path: Path to the local model file (for future use).
            **kwargs: Additional parameters for future configuration.
        """
        self.model_path = model_path
        self._logger = logger
        self._logger.warning(
            "LocalEmbeddingService is a placeholder returning zero vectors. "
            "Implement actual model loading for production use."
        )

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
        Encode a single text into an embedding vector (placeholder).

        Args:
            text: The text to encode.

        Returns:
            np.ndarray: A zero vector as a placeholder embedding.

        Raises:
            ValueError: If the text is empty.
        """
        text = self._validate_text(text)
        self._logger.warning(
            f"Returning zero vector for text (length: {len(text)}). "
            "Implement actual embedding generation."
        )
        return np.zeros(self.DIMENSION, dtype=np.float32)

    async def batch_encode(
        self,
        texts: list[str],
        batch_size: int | None = None,
    ) -> np.ndarray:
        """
        Encode multiple texts into embedding vectors (placeholder).

        Args:
            texts: List of texts to encode.
            batch_size: Number of texts per batch (ignored in placeholder).

        Returns:
            np.ndarray: Array of zero vectors as placeholder embeddings.

        Raises:
            ValueError: If texts list is empty.
        """
        texts = self._validate_texts(texts)
        self._logger.warning(
            f"Returning {len(texts)} zero vectors. "
            "Implement actual batch embedding generation."
        )
        return np.zeros((len(texts), self.DIMENSION), dtype=np.float32)

    async def __aenter__(self) -> "LocalEmbeddingService":
        """Async context manager entry."""
        return self

    async def __aexit__(self, *args) -> None:
        """Async context manager exit."""
        pass

    async def close(self) -> None:
        """Close the service (no-op for placeholder)."""
        pass
