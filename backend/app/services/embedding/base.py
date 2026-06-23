"""
Embedding service base class.

Defines the abstract interface for all embedding service implementations.
"""

from abc import ABC, abstractmethod

import numpy as np


class EmbeddingService(ABC):
    """
    Abstract base class for embedding services.

    All embedding provider implementations must inherit from this class
    and implement the required methods.
    """

    @property
    @abstractmethod
    def dimension(self) -> int:
        """
        Get the vector dimension for embeddings.

        Returns:
            int: The dimension of the embedding vectors.
        """
        pass

    @property
    @abstractmethod
    def model_name(self) -> str:
        """
        Get the model name.

        Returns:
            str: The name of the embedding model.
        """
        pass

    @abstractmethod
    async def encode(self, text: str) -> np.ndarray:
        """
        Encode a single text into an embedding vector.

        Args:
            text: The text to encode.

        Returns:
            np.ndarray: The embedding vector.

        Raises:
            ValueError: If the text is empty or invalid.
        """
        pass

    @abstractmethod
    async def batch_encode(self, texts: list[str]) -> np.ndarray:
        """
        Encode multiple texts into embedding vectors.

        Args:
            texts: List of texts to encode.

        Returns:
            np.ndarray: Array of embedding vectors with shape (n, dimension).

        Raises:
            ValueError: If the texts list is empty.
        """
        pass

    def _validate_text(self, text: str) -> str:
        """
        Validate and clean text input.

        Args:
            text: The text to validate.

        Returns:
            str: The cleaned text.

        Raises:
            ValueError: If the text is empty or only whitespace.
        """
        if not text or not text.strip():
            raise ValueError("Text cannot be empty or only whitespace")
        return text.strip()

    def _validate_texts(self, texts: list[str]) -> list[str]:
        """
        Validate and clean multiple text inputs.

        Args:
            texts: List of texts to validate.

        Returns:
            List[str]: List of cleaned texts.

        Raises:
            ValueError: If the texts list is empty or all texts are invalid.
        """
        if not texts:
            raise ValueError("Texts list cannot be empty")

        cleaned = [self._validate_text(text) for text in texts if text]
        if not cleaned:
            raise ValueError("At least one valid text is required")

        return cleaned
