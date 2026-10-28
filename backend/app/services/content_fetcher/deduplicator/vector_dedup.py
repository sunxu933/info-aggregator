"""
Vector-based deduplication using semantic similarity.

Uses embeddings to detect semantically similar content.
"""


import numpy as np

from app.services.embedding.base import EmbeddingService
from app.services.embedding.factory import get_embedding_service
from app.utils.logger import get_logger

from ..models import ArticleData

logger = get_logger(__name__)


class VectorDeduplicator:
    """
    Deduplicator based on vector similarity.

    Uses text embeddings to detect semantically similar content.
    """

    # Similarity threshold for considering content as duplicates
    DEFAULT_THRESHOLD = 0.90

    # Maximum batch size for encoding (to avoid API limits)
    MAX_BATCH_SIZE = 100

    # Default embedding dimension fallback
    DEFAULT_EMBEDDING_DIM = 384

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        """
        Initialize the vector deduplicator.

        Args:
            embedding_service: Service for generating embeddings
            threshold: Similarity threshold (0-1)
        """
        self.embedding_service = embedding_service
        self.threshold = threshold
        self._logger = logger

        # Validate threshold
        if not 0 <= threshold <= 1:
            raise ValueError(f"Threshold must be between 0 and 1, got {threshold}")

        # Warn if no embedding service
        if not embedding_service:
            self._logger.warning("No embedding service provided, vector deduplication disabled")

    async def check_vector_similarity(
        self,
        content1: str,
        content2: str,
    ) -> float:
        """
        Calculate semantic similarity between two texts.

        Public method for checking vector similarity.

        Args:
            content1: First content
            content2: Second content

        Returns:
            Similarity score (0-1)
        """
        if not self.embedding_service:
            self._logger.warning("Cannot check similarity: no embedding service")
            return 0.0

        if not content1 or not content2:
            return 0.0

        try:
            # Generate embeddings
            embeddings = await self.batch_encode([content1, content2])

            if len(embeddings) < 2:
                return 0.0

            # Calculate cosine similarity
            similarity = self.calculate_cosine_similarity(embeddings[0], embeddings[1])

            return round(similarity, 4)

        except Exception as e:
            self._logger.error(f"Error calculating vector similarity: {e}")
            return 0.0

    async def check_similarity(
        self,
        content1: str,
        content2: str,
    ) -> float:
        """
        Alias for check_vector_similarity for backward compatibility.

        Args:
            content1: First content
            content2: Second content

        Returns:
            Similarity score (0-1)
        """
        return await self.check_vector_similarity(content1, content2)

    def calculate_cosine_similarity(
        self,
        vec1: np.ndarray,
        vec2: np.ndarray,
    ) -> float:
        """
        Calculate cosine similarity between two vectors.

        Public method for vector similarity calculation.

        Args:
            vec1: First vector
            vec2: Second vector

        Returns:
            Similarity score (0-1)
        """
        # Flatten if needed
        v1 = vec1.flatten()
        v2 = vec2.flatten()

        # Calculate dot product and norms
        dot_product = np.dot(v1, v2)
        norm1 = np.linalg.norm(v1)
        norm2 = np.linalg.norm(v2)

        # Avoid division by zero
        if norm1 == 0 or norm2 == 0:
            return 0.0

        return float(dot_product / (norm1 * norm2))

    def _cosine_similarity(self, vec1: np.ndarray, vec2: np.ndarray) -> float:
        """
        Internal alias for calculate_cosine_similarity.

        Args:
            vec1: First vector
            vec2: Second vector

        Returns:
            Similarity score (0-1)
        """
        return self.calculate_cosine_similarity(vec1, vec2)

    async def batch_encode(
        self,
        contents: list[str],
    ) -> np.ndarray:
        """
        Generate embeddings for multiple texts.

        Handles large batches by splitting into smaller chunks.

        Args:
            contents: List of texts to encode

        Returns:
            Array of embeddings with shape (n, dimension)
        """
        if not self.embedding_service:
            raise RuntimeError("No embedding service available")

        # Filter out empty contents
        valid_contents = [c for c in contents if c and c.strip()]

        if not valid_contents:
            return np.array([])

        try:
            # Split into batches if needed
            all_embeddings = []

            for i in range(0, len(valid_contents), self.MAX_BATCH_SIZE):
                batch = valid_contents[i:i + self.MAX_BATCH_SIZE]
                embeddings = await self.embedding_service.batch_encode(batch)

                if isinstance(embeddings, list):
                    embeddings = np.array(embeddings)

                all_embeddings.append(embeddings)

            # Concatenate all batches
            if len(all_embeddings) > 1:
                return np.vstack(all_embeddings)

            return all_embeddings[0] if all_embeddings else np.array([])

        except Exception as e:
            self._logger.error(f"Error generating embeddings: {e}")

            # Returning zero vectors made every cosine similarity 0.0, so the
            # vector layer silently degraded into a no-op while still claiming
            # to have run. Return an empty result instead: every caller
            # treats "no embeddings" as "this layer is unavailable" and skips
            # it, which is the honest outcome.
            return np.array([])

    def _get_embedding_dimension(self) -> int:
        """
        Get the embedding dimension from the service or use default.

        Returns:
            int: The embedding dimension
        """
        if self.embedding_service and hasattr(self.embedding_service, 'dimension'):
            return self.embedding_service.dimension
        return self.DEFAULT_EMBEDDING_DIM

    async def find_duplicates(
        self,
        articles: list[ArticleData],
    ) -> list[tuple[ArticleData, ArticleData]]:
        """
        Find articles with semantically similar content.

        Args:
            articles: List of articles to check

        Returns:
            List of (article, duplicate) tuples
        """
        if not self.embedding_service or len(articles) < 2:
            return []

        try:
            # Prepare content for comparison
            # Use title + excerpt for efficiency
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            # Generate embeddings
            embeddings = await self.batch_encode(contents)

            if len(embeddings) == 0:
                return []

            # Find duplicates
            duplicates = []

            for i in range(len(articles)):
                for j in range(i + 1, len(articles)):
                    similarity = self.calculate_cosine_similarity(
                        embeddings[i],
                        embeddings[j],
                    )

                    if similarity >= self.threshold:
                        duplicates.append((articles[i], articles[j]))
                        self._logger.debug(
                            f"Found duplicate pair: {articles[i].title[:50]}... "
                            f"with similarity {similarity:.4f}"
                        )

            return duplicates

        except Exception as e:
            self._logger.error(f"Error finding vector duplicates: {e}")
            return []

    async def find_duplicate_groups(
        self,
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """
        Find groups of semantically similar articles.

        Args:
            articles: List of articles to group

        Returns:
            List of article groups
        """
        if not self.embedding_service or len(articles) < 2:
            return []

        try:
            # Prepare content
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            # Generate embeddings
            embeddings = await self.batch_encode(contents)

            if len(embeddings) == 0:
                return []

            # Build similarity matrix
            n = len(articles)
            similarity_matrix = np.zeros((n, n))

            for i in range(n):
                for j in range(i + 1, n):
                    sim = self.calculate_cosine_similarity(embeddings[i], embeddings[j])
                    similarity_matrix[i, j] = sim
                    similarity_matrix[j, i] = sim

            # Find connected components above threshold
            groups = self._find_connected_components(
                similarity_matrix,
                self.threshold,
            )

            # Convert to article groups
            article_groups = []
            for group_indices in groups:
                if len(group_indices) > 1:
                    article_groups.append([articles[i] for i in group_indices])
                    self._logger.debug(
                        f"Found duplicate group of size {len(group_indices)}"
                    )

            return article_groups

        except Exception as e:
            self._logger.error(f"Error finding duplicate groups: {e}")
            return []

    def _prepare_article_content(self, article: ArticleData) -> str:
        """
        Prepare article content for embedding.

        Args:
            article: Article to prepare

        Returns:
            Prepared content string
        """
        parts = []

        if article.title:
            parts.append(article.title)

        if article.excerpt:
            parts.append(article.excerpt)

        # Fallback to content if no excerpt
        if not parts and article.content:
            # Use first 500 chars for efficiency
            parts.append(article.content[:500])

        return " ".join(parts) if parts else ""

    def _find_connected_components(
        self,
        matrix: np.ndarray,
        threshold: float,
    ) -> list[list[int]]:
        """
        Find connected components in similarity matrix.

        Uses DFS to find clusters of similar articles.

        Args:
            matrix: Similarity matrix
            threshold: Threshold for edge connection

        Returns:
            List of connected component indices
        """
        n = matrix.shape[0]
        visited = [False] * n
        components = []

        def dfs(node: int, component: list[int]) -> None:
            visited[node] = True
            component.append(node)

            for neighbor in range(n):
                if not visited[neighbor] and matrix[node, neighbor] >= threshold:
                    dfs(neighbor, component)

        for i in range(n):
            if not visited[i]:
                component = []
                dfs(i, component)
                if component:
                    components.append(component)

        return components

    async def deduplicate_by_content(
        self,
        articles: list[ArticleData],
        keep_first: bool = True,
    ) -> list[ArticleData]:
        """
        Remove duplicates based on content similarity.

        Args:
            articles: List of articles to deduplicate
            keep_first: Whether to keep the first article in each duplicate group

        Returns:
            Deduplicated list of articles
        """
        if not self.embedding_service or len(articles) < 2:
            return articles

        # Find duplicate groups
        duplicate_groups = await self.find_duplicate_groups(articles)

        if not duplicate_groups:
            return articles

        # Collect indices to remove
        to_remove = set()

        for group in duplicate_groups:
            if keep_first:
                # Keep first, remove rest
                for article in group[1:]:
                    # Find index in original list
                    try:
                        idx = articles.index(article)
                        to_remove.add(idx)
                    except ValueError:
                        continue
            else:
                # Remove all (unlikely scenario)
                for article in group:
                    try:
                        idx = articles.index(article)
                        to_remove.add(idx)
                    except ValueError:
                        continue

        removed_count = len(to_remove)
        self._logger.info(f"Removed {removed_count} duplicate articles via vector deduplication")

        # Return filtered list
        return [
            article for i, article in enumerate(articles)
            if i not in to_remove
        ]

    async def check_article_duplicate(
        self,
        article: ArticleData,
        existing_articles: list[ArticleData],
    ) -> bool:
        """
        Check if an article is duplicate of any existing articles.

        Args:
            article: Article to check
            existing_articles: List of existing articles to compare against

        Returns:
            True if duplicate found
        """
        if not self.embedding_service or not existing_articles:
            return False

        for existing in existing_articles:
            similarity = await self.check_vector_similarity(
                self._prepare_article_content(article),
                self._prepare_article_content(existing),
            )

            if similarity >= self.threshold:
                self._logger.debug(
                    f"Article '{article.title[:50]}...' is duplicate of "
                    f"'{existing.title[:50]}...' (similarity: {similarity:.4f})"
                )
                return True

        return False

    async def get_similarity_matrix(
        self,
        articles: list[ArticleData],
    ) -> np.ndarray:
        """
        Get full similarity matrix for a list of articles.

        Args:
            articles: List of articles

        Returns:
            Similarity matrix (n x n)
        """
        if not self.embedding_service or len(articles) < 2:
            return np.array([])

        try:
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            embeddings = await self.batch_encode(contents)

            if len(embeddings) == 0:
                return np.array([])

            n = len(articles)
            similarity_matrix = np.zeros((n, n))

            for i in range(n):
                for j in range(i + 1, n):
                    sim = self.calculate_cosine_similarity(embeddings[i], embeddings[j])
                    similarity_matrix[i, j] = sim
                    similarity_matrix[j, i] = sim

            return similarity_matrix

        except Exception as e:
            self._logger.error(f"Error generating similarity matrix: {e}")
            return np.array([])


# Convenience function for creating a vector deduplicator
async def create_vector_deduplicator(
    provider: str | None = None,
    threshold: float = VectorDeduplicator.DEFAULT_THRESHOLD,
) -> VectorDeduplicator:
    """
    Create a VectorDeduplicator with an embedding service.

    Args:
        provider: Embedding provider name (jina, zhipu, openai)
        threshold: Similarity threshold

    Returns:
        Configured VectorDeduplicator instance
    """
    try:
        embedding_service = get_embedding_service()
        return VectorDeduplicator(
            embedding_service=embedding_service,
            threshold=threshold,
        )
    except Exception as e:
        logger.error(f"Failed to create vector deduplicator: {e}")
        # Return deduplicator without embedding service
        return VectorDeduplicator(embedding_service=None, threshold=threshold)
