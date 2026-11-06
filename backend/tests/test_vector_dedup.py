"""
Tests for Vector Deduplicator.

Covers cosine similarity, batch encoding, duplicate detection,
article deduplication, and edge cases.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from app.services.content_fetcher.deduplicator.vector_dedup import (
    VectorDeduplicator,
    create_vector_deduplicator,
)
from app.services.content_fetcher.models import ArticleData


@pytest.fixture
def mock_embedding_service():
    """Create a mock embedding service."""
    service = MagicMock()
    service.dimension = 384
    service.batch_encode = AsyncMock()
    return service


@pytest.fixture
def deduplicator(mock_embedding_service):
    """Create a VectorDeduplicator with mock embedding service."""
    return VectorDeduplicator(
        embedding_service=mock_embedding_service,
        threshold=0.90,
    )


@pytest.fixture
def deduplicator_no_service():
    """Create a VectorDeduplicator without embedding service."""
    return VectorDeduplicator(
        embedding_service=None,
        threshold=0.90,
    )


class TestVectorDeduplicatorInit:
    """Test initialization."""

    def test_init_with_service(self, mock_embedding_service):
        """Test initialization with embedding service."""
        dedup = VectorDeduplicator(
            embedding_service=mock_embedding_service,
            threshold=0.85,
        )

        assert dedup.embedding_service is mock_embedding_service
        assert dedup.threshold == 0.85

    def test_init_without_service(self):
        """Test initialization without embedding service."""
        dedup = VectorDeduplicator(embedding_service=None)

        assert dedup.embedding_service is None

    def test_init_invalid_threshold_low(self):
        """Test initialization with threshold below 0 raises ValueError."""
        with pytest.raises(ValueError, match="Threshold must be between 0 and 1"):
            VectorDeduplicator(threshold=-0.1)

    def test_init_invalid_threshold_high(self):
        """Test initialization with threshold above 1 raises ValueError."""
        with pytest.raises(ValueError, match="Threshold must be between 0 and 1"):
            VectorDeduplicator(threshold=1.5)

    def test_init_boundary_thresholds(self):
        """Test initialization with boundary threshold values."""
        dedup_low = VectorDeduplicator(threshold=0.0)
        dedup_high = VectorDeduplicator(threshold=1.0)

        assert dedup_low.threshold == 0.0
        assert dedup_high.threshold == 1.0


class TestCosineSimilarity:
    """Test cosine similarity calculation."""

    def test_identical_vectors(self, deduplicator):
        """Test similarity of identical vectors is 1.0."""
        vec = np.array([1.0, 0.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec, vec)
        assert abs(similarity - 1.0) < 0.001

    def test_orthogonal_vectors(self, deduplicator):
        """Test similarity of orthogonal vectors is 0.0."""
        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([0.0, 1.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        assert abs(similarity - 0.0) < 0.001

    def test_opposite_vectors(self, deduplicator):
        """Test similarity of opposite vectors is -1.0."""
        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([-1.0, 0.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        assert abs(similarity - (-1.0)) < 0.001

    def test_zero_vector(self, deduplicator):
        """Test similarity with zero vector returns 0.0."""
        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([0.0, 0.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        assert similarity == 0.0

    def test_both_zero_vectors(self, deduplicator):
        """Test similarity of two zero vectors returns 0.0."""
        vec1 = np.array([0.0, 0.0, 0.0])
        vec2 = np.array([0.0, 0.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        assert similarity == 0.0

    def test_2d_vectors(self, deduplicator):
        """Test similarity with 2D vectors."""
        vec1 = np.array([1.0, 1.0])
        vec2 = np.array([1.0, 0.0])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        expected = 1.0 / np.sqrt(2.0)
        assert abs(similarity - expected) < 0.001

    def test_flattens_2d_arrays(self, deduplicator):
        """Test that 2D arrays are flattened before calculation."""
        vec1 = np.array([[1.0, 0.0, 0.0]])
        vec2 = np.array([[0.0, 1.0, 0.0]])
        similarity = deduplicator.calculate_cosine_similarity(vec1, vec2)
        assert abs(similarity - 0.0) < 0.001

    def test_internal_alias(self, deduplicator):
        """Test that _cosine_similarity is an alias for calculate_cosine_similarity."""
        vec1 = np.array([1.0, 0.0])
        vec2 = np.array([0.0, 1.0])
        result1 = deduplicator.calculate_cosine_similarity(vec1, vec2)
        result2 = deduplicator._cosine_similarity(vec1, vec2)
        assert result1 == result2


class TestCheckVectorSimilarity:
    """Test check_vector_similarity method."""

    @pytest.mark.asyncio
    async def test_similar_content(self, deduplicator, mock_embedding_service):
        """Test checking similarity of similar content."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
        ])

        similarity = await deduplicator.check_vector_similarity(
            "Similar text one", "Similar text two"
        )

        assert similarity > 0.9

    @pytest.mark.asyncio
    async def test_dissimilar_content(self, deduplicator, mock_embedding_service):
        """Test checking similarity of dissimilar content."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        similarity = await deduplicator.check_vector_similarity(
            "Completely different text one", "Completely different text two"
        )

        assert similarity < 0.5

    @pytest.mark.asyncio
    async def test_no_embedding_service(self, deduplicator_no_service):
        """Test similarity check without embedding service returns 0.0."""
        similarity = await deduplicator_no_service.check_vector_similarity(
            "text1", "text2"
        )
        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_empty_content(self, deduplicator):
        """Test similarity check with empty content returns 0.0."""
        similarity = await deduplicator.check_vector_similarity("", "text2")
        assert similarity == 0.0

        similarity = await deduplicator.check_vector_similarity("text1", "")
        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_error_returns_zero(self, deduplicator, mock_embedding_service):
        """Test that errors during similarity check return 0.0."""
        mock_embedding_service.batch_encode.side_effect = Exception("API error")

        similarity = await deduplicator.check_vector_similarity("text1", "text2")
        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_check_similarity_alias(self, deduplicator, mock_embedding_service):
        """Test that check_similarity is an alias for check_vector_similarity."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0],
            [1.0, 0.0],
        ])

        result1 = await deduplicator.check_vector_similarity("a", "b")
        result2 = await deduplicator.check_similarity("a", "b")
        assert result1 == result2


class TestBatchEncode:
    """Test batch encoding."""

    @pytest.mark.asyncio
    async def test_batch_encode_success(self, deduplicator, mock_embedding_service):
        """Test successful batch encoding: rows aligned with input indices."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.batch_encode(["text1", "text2"])

        # A1 修复后返回与输入下标对齐的 list，非空位置是向量
        assert isinstance(result, list)
        assert len(result) == 2
        assert result[0] is not None and result[1] is not None
        assert np.allclose(result[0], [1.0, 0.0, 0.0])
        assert np.allclose(result[1], [0.0, 1.0, 0.0])

    @pytest.mark.asyncio
    async def test_batch_encode_empty_list(self, deduplicator, mock_embedding_service):
        """Test batch encoding with empty content list."""
        mock_embedding_service.batch_encode.return_value = np.array([])

        await deduplicator.batch_encode(["", "  ", "text"])

        # Should filter out empty/whitespace content (no empty request to API)
        mock_embedding_service.batch_encode.assert_called_once_with(["text"])

    @pytest.mark.asyncio
    async def test_batch_encode_placeholder_keeps_index_alignment(self, deduplicator, mock_embedding_service):
        """空内容占位 None，非空内容的向量与原始下标严格对齐。

        回归测试（A1）：旧实现把空内容过滤后才发请求，返回的向量序列
        与文章下标错位 —— pairwise 用文章下标取 embedding 时错配相似度、
        越界 IndexError 被吞成空结果，向量去重层整层失效。
        """
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.batch_encode(["text1", "", "text2"])

        assert len(result) == 3
        assert np.allclose(result[0], [1.0, 0.0, 0.0])   # text1 的向量
        assert result[1] is None                          # 空内容占位
        assert np.allclose(result[2], [0.0, 1.0, 0.0])   # text2 的向量

    @pytest.mark.asyncio
    async def test_find_duplicates_with_empty_content_article(self, deduplicator, mock_embedding_service):
        """含一篇空内容文章时，其余文章的去重判定仍正确（A1 回归）。

        旧实现：["A", "B", ""] 被过滤成 2 个向量，pairwise 用 3 个文章
        下标取 embeddings[2] → IndexError → except 吞成 [] → 整层 no-op。
        新实现：空内容占位 None 并跳过比较，A/B 正常判重。
        """
        articles = [
            ArticleData(title="AI advances in 2024", url="https://a.com/1"),
            ArticleData(title="AI advances in 2024", url="https://b.com/1"),
            ArticleData(title="", url="https://c.com/1"),  # 空内容文章
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
        ])

        duplicates = await deduplicator.find_duplicates(articles)

        assert len(duplicates) == 1
        assert duplicates[0][0].url == "https://a.com/1"
        assert duplicates[0][1].url == "https://b.com/1"

    @pytest.mark.asyncio
    async def test_batch_encode_all_empty(self, deduplicator, mock_embedding_service):
        """Test batch encoding with all empty content returns all-None placeholders."""
        result = await deduplicator.batch_encode(["", "  "])

        assert len(result) == 2
        assert all(entry is None for entry in result)
        # 不应给 API 发空请求
        mock_embedding_service.batch_encode.assert_not_called()

    @pytest.mark.asyncio
    async def test_batch_encode_no_service(self, deduplicator_no_service):
        """Test batch encoding without service raises RuntimeError."""
        with pytest.raises(RuntimeError, match="No embedding service"):
            await deduplicator_no_service.batch_encode(["text"])

    @pytest.mark.asyncio
    async def test_batch_encode_large_batch(self, deduplicator, mock_embedding_service):
        """Test batch encoding with large batch (split into chunks)."""
        # Create a batch larger than MAX_BATCH_SIZE
        texts = [f"text{i}" for i in range(150)]
        mock_embedding_service.batch_encode.return_value = np.random.rand(100, 384)

        with patch.object(deduplicator, 'MAX_BATCH_SIZE', 100):
            await deduplicator.batch_encode(texts)

            # Should be called twice (100 + 50)
            assert mock_embedding_service.batch_encode.call_count == 2

    @pytest.mark.asyncio
    async def test_batch_encode_error_fallback(self, deduplicator, mock_embedding_service):
        """A failed embedding call yields all-None placeholders, not zero vectors.

        Zero vectors made every cosine similarity 0.0, so the vector layer
        silently degraded into a no-op while still claiming to have run.
        None placeholders make every caller treat the layer as unavailable.
        """
        mock_embedding_service.batch_encode.side_effect = Exception("API error")

        result = await deduplicator.batch_encode(["text1", "text2"])

        assert len(result) == 2
        assert all(entry is None for entry in result)

    @pytest.mark.asyncio
    async def test_batch_encode_list_to_array(self, deduplicator, mock_embedding_service):
        """Test batch encoding converts list result rows to numpy arrays."""
        mock_embedding_service.batch_encode.return_value = [[1.0, 0.0], [0.0, 1.0]]

        result = await deduplicator.batch_encode(["text1", "text2"])

        assert all(isinstance(entry, np.ndarray) for entry in result)


class TestFindDuplicates:
    """Test finding duplicate articles."""

    @pytest.mark.asyncio
    async def test_find_duplicates_similar(self, deduplicator, mock_embedding_service):
        """Test finding duplicate articles with similar content."""
        articles = [
            ArticleData(title="AI advances in 2024", url="https://a.com/1"),
            ArticleData(title="AI advances in 2024", url="https://b.com/1"),
        ]

        # Very similar embeddings
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
        ])

        duplicates = await deduplicator.find_duplicates(articles)

        assert len(duplicates) == 1
        assert duplicates[0][0].url == "https://a.com/1"
        assert duplicates[0][1].url == "https://b.com/1"

    @pytest.mark.asyncio
    async def test_find_duplicates_dissimilar(self, deduplicator, mock_embedding_service):
        """Test no duplicates found for dissimilar content."""
        articles = [
            ArticleData(title="AI news", url="https://a.com/1"),
            ArticleData(title="Cooking tips", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        duplicates = await deduplicator.find_duplicates(articles)

        assert len(duplicates) == 0

    @pytest.mark.asyncio
    async def test_find_duplicates_too_few_articles(self, deduplicator):
        """Test find_duplicates with fewer than 2 articles returns empty."""
        articles = [ArticleData(title="Single", url="https://a.com/1")]

        result = await deduplicator.find_duplicates(articles)
        assert result == []

    @pytest.mark.asyncio
    async def test_find_duplicates_no_service(self, deduplicator_no_service):
        """Test find_duplicates without embedding service returns empty."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        result = await deduplicator_no_service.find_duplicates(articles)
        assert result == []


class TestFindDuplicateGroups:
    """Test finding duplicate article groups."""

    @pytest.mark.asyncio
    async def test_find_duplicate_groups(self, deduplicator, mock_embedding_service):
        """Test finding groups of similar articles."""
        articles = [
            ArticleData(title="AI news 1", url="https://a.com/1"),
            ArticleData(title="AI news 2", url="https://b.com/1"),
            ArticleData(title="Cooking", url="https://c.com/1"),
        ]

        # First two are similar, third is different
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
            [0.0, 1.0, 0.0],
        ])

        groups = await deduplicator.find_duplicate_groups(articles)

        # Should have one group with 2 articles
        assert len(groups) == 1
        assert len(groups[0]) == 2

    @pytest.mark.asyncio
    async def test_find_duplicate_groups_all_similar(self, deduplicator, mock_embedding_service):
        """Test finding groups when all articles are similar."""
        articles = [
            ArticleData(title=f"Article {i}", url=f"https://a.com/{i}")
            for i in range(3)
        ]

        # All similar
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
            [0.98, 0.02, 0.0],
        ])

        groups = await deduplicator.find_duplicate_groups(articles)

        assert len(groups) == 1
        assert len(groups[0]) == 3

    @pytest.mark.asyncio
    async def test_find_duplicate_groups_too_few(self, deduplicator):
        """Test find_duplicate_groups with fewer than 2 articles."""
        result = await deduplicator.find_duplicate_groups(
            [ArticleData(title="Single", url="https://a.com/1")]
        )
        assert result == []


class TestDeduplicateByContent:
    """Test content-based deduplication."""

    @pytest.mark.asyncio
    async def test_deduplicate_keeps_first(self, deduplicator, mock_embedding_service):
        """Test deduplication keeps the first article in each group."""
        articles = [
            ArticleData(title="AI news", url="https://a.com/1"),
            ArticleData(title="AI news duplicate", url="https://b.com/1"),
            ArticleData(title="Cooking", url="https://c.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.deduplicate_by_content(articles, keep_first=True)

        assert len(result) == 2
        assert result[0].url == "https://a.com/1"
        assert result[1].url == "https://c.com/1"

    @pytest.mark.asyncio
    async def test_deduplicate_no_duplicates(self, deduplicator, mock_embedding_service):
        """Test deduplication with no duplicates returns all articles."""
        articles = [
            ArticleData(title="AI news", url="https://a.com/1"),
            ArticleData(title="Cooking", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.deduplicate_by_content(articles)

        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_deduplicate_too_few_articles(self, deduplicator):
        """Test deduplication with fewer than 2 articles returns all."""
        articles = [ArticleData(title="Single", url="https://a.com/1")]

        result = await deduplicator.deduplicate_by_content(articles)
        assert result == articles

    @pytest.mark.asyncio
    async def test_deduplicate_no_service(self, deduplicator_no_service):
        """Test deduplication without service returns all articles."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        result = await deduplicator_no_service.deduplicate_by_content(articles)
        assert result == articles


class TestCheckArticleDuplicate:
    """Test single article duplicate check."""

    @pytest.mark.asyncio
    async def test_is_duplicate(self, deduplicator, mock_embedding_service):
        """Test detecting a duplicate article."""
        article = ArticleData(title="AI news", url="https://a.com/1")
        existing = [
            ArticleData(title="AI news similar", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
        ])

        is_dup = await deduplicator.check_article_duplicate(article, existing)
        assert is_dup is True

    @pytest.mark.asyncio
    async def test_not_duplicate(self, deduplicator, mock_embedding_service):
        """Test non-duplicate article."""
        article = ArticleData(title="AI news", url="https://a.com/1")
        existing = [
            ArticleData(title="Cooking tips", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        is_dup = await deduplicator.check_article_duplicate(article, existing)
        assert is_dup is False

    @pytest.mark.asyncio
    async def test_no_existing_articles(self, deduplicator):
        """Test with no existing articles returns False."""
        article = ArticleData(title="AI news", url="https://a.com/1")

        is_dup = await deduplicator.check_article_duplicate(article, [])
        assert is_dup is False

    @pytest.mark.asyncio
    async def test_no_service(self, deduplicator_no_service):
        """Test without embedding service returns False."""
        article = ArticleData(title="AI news", url="https://a.com/1")
        existing = [ArticleData(title="Other", url="https://b.com/1")]

        is_dup = await deduplicator_no_service.check_article_duplicate(article, existing)
        assert is_dup is False


class TestGetSimilarityMatrix:
    """Test similarity matrix generation."""

    @pytest.mark.asyncio
    async def test_similarity_matrix(self, deduplicator, mock_embedding_service):
        """Test generating a similarity matrix."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
            ArticleData(title="C", url="https://c.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [1.0, 0.0, 0.0],
        ])

        matrix = await deduplicator.get_similarity_matrix(articles)

        assert matrix.shape == (3, 3)
        # Off-diagonal elements should be filled (symmetric)
        assert abs(matrix[0, 1] - 0.0) < 0.001  # orthogonal
        assert abs(matrix[1, 0] - 0.0) < 0.001  # symmetric
        assert abs(matrix[0, 2] - 1.0) < 0.001  # identical

    @pytest.mark.asyncio
    async def test_similarity_matrix_too_few(self, deduplicator):
        """Test similarity matrix with fewer than 2 articles."""
        articles = [ArticleData(title="A", url="https://a.com/1")]

        matrix = await deduplicator.get_similarity_matrix(articles)
        assert len(matrix) == 0

    @pytest.mark.asyncio
    async def test_similarity_matrix_no_service(self, deduplicator_no_service):
        """Test similarity matrix without service returns empty."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        matrix = await deduplicator_no_service.get_similarity_matrix(articles)
        assert len(matrix) == 0


class TestPrepareArticleContent:
    """Test article content preparation."""

    def test_with_title_and_excerpt(self, deduplicator):
        """Test preparation with title and excerpt."""
        article = ArticleData(
            title="AI News",
            url="https://a.com/1",
            excerpt="Latest developments in AI",
        )

        content = deduplicator._prepare_article_content(article)
        assert "AI News" in content
        assert "Latest developments in AI" in content

    def test_with_title_only(self, deduplicator):
        """Test preparation with title only."""
        article = ArticleData(title="AI News", url="https://a.com/1")

        content = deduplicator._prepare_article_content(article)
        assert content == "AI News"

    def test_with_content_fallback(self, deduplicator):
        """Test preparation falls back to content when no title/excerpt."""
        article = ArticleData(
            title="",
            url="https://a.com/1",
            content="A" * 1000,
        )

        content = deduplicator._prepare_article_content(article)
        assert len(content) == 500  # First 500 chars

    def test_with_no_content(self, deduplicator):
        """Test preparation with no content returns empty string."""
        article = ArticleData(title="", url="https://a.com/1")

        content = deduplicator._prepare_article_content(article)
        assert content == ""


class TestFindConnectedComponents:
    """Test connected component finding."""

    def test_single_component(self, deduplicator):
        """Test finding a single connected component."""
        matrix = np.array([
            [1.0, 0.95, 0.0],
            [0.95, 1.0, 0.92],
            [0.0, 0.92, 1.0],
        ])

        components = deduplicator._find_connected_components(matrix, 0.90)

        assert len(components) == 1
        assert len(components[0]) == 3

    def test_two_components(self, deduplicator):
        """Test finding two separate components."""
        matrix = np.array([
            [1.0, 0.95, 0.0],
            [0.95, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ])

        components = deduplicator._find_connected_components(matrix, 0.90)

        assert len(components) == 2

    def test_no_connections(self, deduplicator):
        """Test finding no connections (all isolated)."""
        matrix = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ])

        components = deduplicator._find_connected_components(matrix, 0.90)

        assert len(components) == 3
        assert all(len(c) == 1 for c in components)


class TestGetEmbeddingDimension:
    """Test embedding dimension retrieval."""

    def test_with_service_dimension(self, deduplicator, mock_embedding_service):
        """Test getting dimension from embedding service."""
        mock_embedding_service.dimension = 768

        dim = deduplicator._get_embedding_dimension()
        assert dim == 768

    def test_without_service(self, deduplicator_no_service):
        """Test getting default dimension without service."""
        dim = deduplicator_no_service._get_embedding_dimension()
        assert dim == 384

    def test_service_without_dimension(self):
        """Test getting default dimension when service has no dimension attr."""
        service = MagicMock(spec=[])  # No attributes
        dedup = VectorDeduplicator(embedding_service=service)

        dim = dedup._get_embedding_dimension()
        assert dim == 384


class TestCreateVectorDeduplicator:
    """Test convenience factory function."""

    @pytest.mark.asyncio
    async def test_create_with_provider(self):
        """Test creating deduplicator with a provider."""
        with patch(
            "app.services.content_fetcher.deduplicator.vector_dedup.get_embedding_service"
        ) as mock_get:
            mock_service = MagicMock()
            mock_service.dimension = 768
            mock_get.return_value = mock_service

            dedup = await create_vector_deduplicator(
                provider="jina",
                threshold=0.85,
            )

            assert dedup.embedding_service is mock_service
            assert dedup.threshold == 0.85

    @pytest.mark.asyncio
    async def test_create_fallback_on_error(self):
        """Test creating deduplicator falls back when embedding service fails."""
        with patch(
            "app.services.content_fetcher.deduplicator.vector_dedup.get_embedding_service"
        ) as mock_get:
            mock_get.side_effect = Exception("Service unavailable")

            dedup = await create_vector_deduplicator()

            assert dedup.embedding_service is None
            assert dedup.threshold == VectorDeduplicator.DEFAULT_THRESHOLD


class TestEdgeCases:
    """Additional edge case tests to improve coverage."""

    @pytest.mark.asyncio
    async def test_check_vector_similarity_insufficient_embeddings(
        self, deduplicator, mock_embedding_service
    ):
        """Test similarity returns 0.0 when fewer than 2 embeddings returned (line 88)."""
        # Both contents are non-empty, but embedding service returns only 1 vector.
        # This bypasses the early return for empty content and reaches the
        # `len(embeddings) < 2` guard at line 87-88.
        mock_embedding_service.batch_encode.return_value = np.array([[1.0, 0.0, 0.0]])

        similarity = await deduplicator.check_vector_similarity("text1", "text2")

        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_check_vector_similarity_calculation_error(
        self, deduplicator, mock_embedding_service
    ):
        """Test similarity returns 0.0 when cosine calculation raises (lines 95-97)."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        with patch.object(
            deduplicator,
            "calculate_cosine_similarity",
            side_effect=Exception("calc error"),
        ):
            similarity = await deduplicator.check_vector_similarity("a", "b")

        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_find_duplicates_empty_embeddings(
        self, deduplicator, mock_embedding_service
    ):
        """Test find_duplicates returns [] when embeddings are empty (line 250)."""
        articles = [
            ArticleData(title="", url="https://a.com/1"),
            ArticleData(title="", url="https://b.com/1"),
        ]

        # Empty content gets filtered out, producing an empty embeddings array
        result = await deduplicator.find_duplicates(articles)

        assert result == []

    @pytest.mark.asyncio
    async def test_find_duplicates_calculation_error(
        self, deduplicator, mock_embedding_service
    ):
        """Test find_duplicates returns [] on internal exception (lines 271-273)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        with patch.object(
            deduplicator,
            "calculate_cosine_similarity",
            side_effect=Exception("calc error"),
        ):
            result = await deduplicator.find_duplicates(articles)

        assert result == []

    @pytest.mark.asyncio
    async def test_find_duplicate_groups_empty_embeddings(
        self, deduplicator, mock_embedding_service
    ):
        """Test find_duplicate_groups returns [] when embeddings empty (line 302)."""
        articles = [
            ArticleData(title="", url="https://a.com/1"),
            ArticleData(title="", url="https://b.com/1"),
        ]

        # All-empty content is filtered, yielding empty embeddings
        result = await deduplicator.find_duplicate_groups(articles)

        assert result == []

    @pytest.mark.asyncio
    async def test_find_duplicate_groups_calculation_error(
        self, deduplicator, mock_embedding_service
    ):
        """Test find_duplicate_groups returns [] on internal exception (lines 331-333)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        with patch.object(
            deduplicator,
            "calculate_cosine_similarity",
            side_effect=Exception("calc error"),
        ):
            result = await deduplicator.find_duplicate_groups(articles)

        assert result == []

    @pytest.mark.asyncio
    async def test_deduplicate_by_content_keep_last(
        self, deduplicator, mock_embedding_service
    ):
        """Test deduplication with keep_first=False removes all in each group (lines 433-442)."""
        articles = [
            ArticleData(title="AI news", url="https://a.com/1"),
            ArticleData(title="AI news duplicate", url="https://b.com/1"),
            ArticleData(title="Cooking", url="https://c.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.99, 0.01, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.deduplicate_by_content(articles, keep_first=False)

        # Both duplicate-group articles should be removed, leaving only Cooking
        assert len(result) == 1
        assert result[0].url == "https://c.com/1"

    @pytest.mark.asyncio
    async def test_deduplicate_by_content_keep_last_no_duplicates(
        self, deduplicator, mock_embedding_service
    ):
        """Test keep_first=False with no duplicates returns all articles."""
        articles = [
            ArticleData(title="AI news", url="https://a.com/1"),
            ArticleData(title="Cooking", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.deduplicate_by_content(articles, keep_first=False)

        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_get_similarity_matrix_empty_embeddings(
        self, deduplicator, mock_embedding_service
    ):
        """Test get_similarity_matrix returns empty when embeddings empty (line 511)."""
        articles = [
            ArticleData(title="", url="https://a.com/1"),
            ArticleData(title="", url="https://b.com/1"),
        ]

        result = await deduplicator.get_similarity_matrix(articles)

        assert len(result) == 0

    @pytest.mark.asyncio
    async def test_get_similarity_matrix_calculation_error(
        self, deduplicator, mock_embedding_service
    ):
        """Test get_similarity_matrix returns empty on internal exception (lines 524-526)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        with patch.object(
            deduplicator,
            "calculate_cosine_similarity",
            side_effect=Exception("calc error"),
        ):
            result = await deduplicator.get_similarity_matrix(articles)

        assert len(result) == 0

    @pytest.mark.asyncio
    async def test_batch_encode_single_batch_path(
        self, deduplicator, mock_embedding_service
    ):
        """Test batch_encode returns aligned rows for a single batch."""
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
        ])

        result = await deduplicator.batch_encode(["text1", "text2"])

        assert isinstance(result, list)
        assert len(result) == 2
        assert np.allclose(result[0], [1.0, 0.0, 0.0])

    @pytest.mark.asyncio
    async def test_batch_encode_multiple_batches_vstack(
        self, deduplicator, mock_embedding_service
    ):
        """Test batch_encode splits into chunks and aligns rows by request index."""
        texts = [f"text{i}" for i in range(250)]

        # Each call returns 100 rows of 384-dim vectors regardless of the
        # requested chunk size; the new implementation only consumes rows
        # that can be aligned to requested slots.
        mock_embedding_service.batch_encode.return_value = np.random.rand(100, 384)

        with patch.object(deduplicator, "MAX_BATCH_SIZE", 100):
            result = await deduplicator.batch_encode(texts)

        assert mock_embedding_service.batch_encode.call_count == 3
        # 250 个输入槽位全部回填（mock 每批返回 100 行，够填每个批次）
        assert len(result) == 250
        assert all(entry is not None for entry in result)

    @pytest.mark.asyncio
    async def test_find_duplicate_groups_isolated_articles(
        self, deduplicator, mock_embedding_service
    ):
        """Test group finding with no connections yields only singleton groups (filtered out)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
            ArticleData(title="C", url="https://c.com/1"),
        ]

        # All orthogonal -> no groups of size > 1
        mock_embedding_service.batch_encode.return_value = np.array([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ])

        groups = await deduplicator.find_duplicate_groups(articles)

        # No groups with size > 1, so result is empty
        assert groups == []

    def test_prepare_article_content_with_excerpt_only(self, deduplicator):
        """Test content preparation with excerpt but no title."""
        article = ArticleData(
            title="",
            url="https://a.com/1",
            excerpt="Just an excerpt",
        )

        content = deduplicator._prepare_article_content(article)

        assert content == "Just an excerpt"

    @pytest.mark.asyncio
    async def test_deduplicate_keep_first_missing_article(
        self, deduplicator, mock_embedding_service
    ):
        """Test keep_first handles ValueError when group article not in list (lines 433-434)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        # Group contains an article NOT in the input list, triggering ValueError
        orphan = ArticleData(title="Orphan", url="https://orphan.com/1")
        fake_groups = [[articles[0], articles[1], orphan]]

        with patch.object(
            deduplicator, "find_duplicate_groups", return_value=fake_groups
        ):
            result = await deduplicator.deduplicate_by_content(
                articles, keep_first=True
            )

        # Orphan is skipped via `except ValueError: continue`; only B removed
        assert len(result) == 1
        assert result[0].url == "https://a.com/1"

    @pytest.mark.asyncio
    async def test_deduplicate_keep_last_missing_article(
        self, deduplicator, mock_embedding_service
    ):
        """Test keep_last handles ValueError when group article not in list (lines 441-442)."""
        articles = [
            ArticleData(title="A", url="https://a.com/1"),
            ArticleData(title="B", url="https://b.com/1"),
        ]

        # Group contains an article NOT in the input list, triggering ValueError
        orphan = ArticleData(title="Orphan", url="https://orphan.com/1")
        fake_groups = [[articles[0], articles[1], orphan]]

        with patch.object(
            deduplicator, "find_duplicate_groups", return_value=fake_groups
        ):
            result = await deduplicator.deduplicate_by_content(
                articles, keep_first=False
            )

        # Orphan is skipped; both A and B removed (keep_last removes all in group)
        assert len(result) == 0
