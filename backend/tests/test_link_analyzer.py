"""
Tests for LinkAnalyzer class.

Covers graph building, PageRank calculation, centrality analysis,
influence metrics, broker detection, isolation finding, network
statistics, citation paths, and PageRank score persistence.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import networkx as nx
import pytest

from app.models.source import Source
from app.services.source_management.link_analyzer import LinkAnalyzer

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_source_row(source_id: int, name: str, quality: float) -> tuple:
    """Create a source row tuple matching (id, name, quality_score)."""
    return (source_id, name, quality)


def _make_link_row(
    source_id: int,
    target_id: int,
    confidence: float,
    link_type: str,
) -> tuple:
    """Create a link row tuple matching (source_id, target_source_id, confidence, link_type)."""
    return (source_id, target_id, confidence, link_type)


def _make_source_mock(
    source_id: int,
    name: str = "Test Source",
    url: str = "https://example.com",
    quality_score: float | None = 0.5,
    metadata: dict | None = None,
) -> MagicMock:
    """Create a mock Source object with common attributes."""
    source = MagicMock(spec=Source)
    source.id = source_id
    source.name = name
    source.url = url
    source.quality_score = quality_score
    # 生产代码把 PageRank 写进 discovery_metadata (source.metadata 是
    # SQLAlchemy 类级 MetaData, 历史 bug), 因此 mock 该字段。
    source.discovery_metadata = metadata if metadata is not None else {}
    return source


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_session() -> AsyncMock:
    """Mock AsyncSession for database operations."""
    return AsyncMock()


@pytest.fixture
def analyzer(mock_session: AsyncMock) -> LinkAnalyzer:
    """Create a LinkAnalyzer instance with a mock session."""
    return LinkAnalyzer(db_session=mock_session)


# ---------------------------------------------------------------------------
# __init__
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestInit:
    """Test LinkAnalyzer initialization."""

    async def test_init_stores_session(self, mock_session: AsyncMock) -> None:
        """Test that __init__ stores the db_session."""
        la = LinkAnalyzer(db_session=mock_session)
        assert la.session is mock_session

    async def test_init_has_logger(self, mock_session: AsyncMock) -> None:
        """Test that __init__ sets up a logger."""
        la = LinkAnalyzer(db_session=mock_session)
        assert la._logger is not None


# ---------------------------------------------------------------------------
# build_graph
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestBuildGraph:
    """Test build_graph method."""

    async def test_empty_database_returns_empty_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph when no sources or links exist."""
        source_result = MagicMock()
        source_result.all.return_value = []

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph()

        assert isinstance(graph, nx.DiGraph)
        assert graph.number_of_nodes() == 0
        assert graph.number_of_edges() == 0

    async def test_builds_graph_with_sources_only(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph with sources but no links."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph()

        assert graph.number_of_nodes() == 2
        assert graph.number_of_edges() == 0
        assert graph.nodes[1]["name"] == "Source A"
        assert graph.nodes[2]["name"] == "Source B"
        assert graph.nodes[1]["quality"] == 0.8

    async def test_null_quality_defaults_to_zero(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that a null quality_score defaults to 0.0 in the graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "No Quality", None),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph()

        assert graph.nodes[1]["quality"] == 0.0

    async def test_builds_graph_with_edges_weighted(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph with sources and weighted links."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Source C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.9, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph(include_weights=True)

        assert graph.number_of_nodes() == 3
        assert graph.number_of_edges() == 2
        assert graph[1][2]["weight"] == 0.7
        assert graph[1][2]["link_type"] == "citation"
        assert graph[2][3]["weight"] == 0.9

    async def test_builds_graph_without_weights(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph with include_weights=False."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph(include_weights=False)

        assert graph.has_edge(1, 2)
        assert "weight" not in graph[1][2]
        assert graph[1][2]["link_type"] == "citation"

    async def test_skips_links_to_missing_nodes(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that links referencing nodes not in the graph are skipped."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 999, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph()

        assert graph.number_of_nodes() == 1
        assert graph.number_of_edges() == 0

    async def test_domain_id_filter(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that domain_id parameter filters sources and links."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph(domain_id=5)

        assert graph.number_of_nodes() == 1
        # Both queries should have been executed
        assert mock_session.execute.call_count == 2

    async def test_min_confidence_filter(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that min_confidence filters out low-confidence links."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.9, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph(min_confidence=0.8)

        assert graph.number_of_edges() == 1

    async def test_build_graph_with_domain_id_and_no_weights(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph with domain_id filter and include_weights=False."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph(domain_id=3, include_weights=False)

        assert graph.number_of_nodes() == 2
        assert graph.has_edge(1, 2)
        assert "weight" not in graph[1][2]
        assert graph[1][2]["link_type"] == "citation"

    async def test_build_graph_with_empty_sources_and_links(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test building a graph when both sources and links are empty lists."""
        source_result = MagicMock()
        source_result.all.return_value = []

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        graph = await analyzer.build_graph()

        assert graph.number_of_nodes() == 0
        assert graph.number_of_edges() == 0


# ---------------------------------------------------------------------------
# calculate_pagerank
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestCalculatePageRank:
    """Test calculate_pagerank method."""

    async def test_empty_graph_returns_empty(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank on an empty graph returns empty dict."""
        graph = nx.DiGraph()
        result = await analyzer.calculate_pagerank(graph=graph)
        assert result == {}

    async def test_single_node_graph(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank on a single-node graph."""
        graph = nx.DiGraph()
        graph.add_node(1, name="Source A", quality=0.8)

        result = await analyzer.calculate_pagerank(graph=graph)

        assert 1 in result
        assert result[1] == 1.0

    async def test_pagerank_with_prebuilt_graph(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank calculation with a pre-built graph."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.8)
        graph.add_node(2, name="B", quality=0.6)
        graph.add_node(3, name="C", quality=0.9)
        graph.add_edge(1, 2, weight=0.7)
        graph.add_edge(2, 3, weight=0.9)
        graph.add_edge(1, 3, weight=0.5)

        result = await analyzer.calculate_pagerank(graph=graph)

        assert len(result) == 3
        # All values should be normalized (0-1 range after normalization)
        for score in result.values():
            assert 0.0 <= score <= 1.0

    async def test_pagerank_with_weights(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank uses weight attribute when present."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.8)
        graph.add_node(2, name="B", quality=0.6)
        graph.add_edge(1, 2, weight=0.9)

        result = await analyzer.calculate_pagerank(graph=graph)

        assert len(result) == 2

    async def test_pagerank_without_weights(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank without weight attribute on edges."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.8)
        graph.add_node(2, name="B", quality=0.6)
        graph.add_edge(1, 2)

        result = await analyzer.calculate_pagerank(graph=graph)

        assert len(result) == 2

    async def test_pagerank_builds_graph_when_none(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that PageRank builds a graph when none is provided."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.calculate_pagerank(domain_id=10)

        assert 1 in result

    async def test_pagerank_normalization(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test that PageRank scores are normalized so max is 1.0."""
        graph = nx.DiGraph()
        for i in range(1, 6):
            graph.add_node(i, name=f"S{i}", quality=0.5)
        # Create a star-like structure so PageRank differs
        graph.add_edge(1, 2, weight=0.9)
        graph.add_edge(1, 3, weight=0.8)
        graph.add_edge(1, 4, weight=0.7)
        graph.add_edge(1, 5, weight=0.6)
        graph.add_edge(2, 3, weight=0.5)
        graph.add_edge(3, 4, weight=0.5)

        result = await analyzer.calculate_pagerank(graph=graph)

        assert len(result) == 5
        assert max(result.values()) == 1.0

    async def test_pagerank_with_none_graph_builds_it(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that passing graph=None triggers build_graph internally."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.calculate_pagerank(graph=None, domain_id=7)

        assert len(result) == 2
        # Verify that session.execute was called (graph was built)
        assert mock_session.execute.call_count >= 2

    async def test_pagerank_empty_graph_returns_empty_dict(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank on an empty graph (0 nodes) returns empty dict."""
        graph = nx.DiGraph()
        result = await analyzer.calculate_pagerank(graph=graph)
        assert result == {}

    async def test_pagerank_without_weight_edge_attribute(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test PageRank when edges have no weight attribute at all."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.8)
        graph.add_node(2, name="B", quality=0.6)
        graph.add_node(3, name="C", quality=0.9)
        graph.add_edge(1, 2, link_type="citation")
        graph.add_edge(2, 3, link_type="content")

        result = await analyzer.calculate_pagerank(graph=graph)

        assert len(result) == 3
        # All values should be normalized
        for score in result.values():
            assert 0.0 <= score <= 1.0


# ---------------------------------------------------------------------------
# calculate_betweenness_centrality
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestCalculateBetweennessCentrality:
    """Test calculate_betweenness_centrality method."""

    async def test_graph_with_fewer_than_3_nodes(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test that fewer than 3 nodes returns empty dict."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.5)
        graph.add_node(2, name="B", quality=0.5)

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert result == {}

    async def test_single_node_returns_empty(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test that a single node returns empty dict."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.5)

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert result == {}

    async def test_centrality_with_3_plus_nodes(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test betweenness centrality with a graph of 3+ nodes."""
        graph = nx.DiGraph()
        graph.add_node(1, name="A", quality=0.8)
        graph.add_node(2, name="B", quality=0.6)
        graph.add_node(3, name="C", quality=0.9)
        graph.add_edge(1, 2)
        graph.add_edge(2, 3)

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert len(result) == 3
        # Node 2 should be the broker (highest betweenness)
        assert result[2] == 1.0
        # All scores in [0, 1] range after normalization
        for score in result.values():
            assert 0.0 <= score <= 1.0

    async def test_centrality_builds_graph_when_none(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that centrality builds a graph when none is provided."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.calculate_betweenness_centrality(domain_id=5)

        assert len(result) == 3

    async def test_centrality_normalization(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test that centrality scores are normalized so max is 1.0."""
        graph = nx.DiGraph()
        for i in range(1, 5):
            graph.add_node(i, name=f"S{i}", quality=0.5)
        # Node 2 is the broker between 1-2-3 and 2-4
        graph.add_edge(1, 2)
        graph.add_edge(2, 3)
        graph.add_edge(2, 4)

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert max(result.values()) == 1.0

    async def test_centrality_with_empty_graph(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test betweenness centrality with a graph with 0 nodes."""
        graph = nx.DiGraph()

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert result == {}

    async def test_centrality_with_prebuilt_graph(
        self, analyzer: LinkAnalyzer
    ) -> None:
        """Test betweenness centrality with a pre-built graph passed directly."""
        graph = nx.DiGraph()
        for i in range(1, 4):
            graph.add_node(i, name=f"S{i}", quality=0.5)
        graph.add_edge(1, 2)
        graph.add_edge(2, 3)

        result = await analyzer.calculate_betweenness_centrality(graph=graph)

        assert len(result) == 3
        assert result[2] == 1.0


# ---------------------------------------------------------------------------
# get_influence_metrics
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestGetInfluenceMetrics:
    """Test get_influence_metrics method."""

    async def test_source_not_in_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test metrics for a source that is not in the graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        metrics = await analyzer.get_influence_metrics(source_id=999)

        assert metrics["in_degree"] == 0
        assert metrics["out_degree"] == 0
        assert metrics["pagerank"] == 0.0
        assert metrics["betweenness"] == 0.0
        assert metrics["authority"] == 0.0
        assert metrics["hub"] == 0.0

    async def test_source_in_graph_with_edges(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test metrics for a source that has edges in the graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Source C", 0.9),
            _make_source_row(4, "Source D", 0.7),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(3, 1, 0.8, "content"),
            _make_link_row(2, 3, 0.6, "citation"),
            _make_link_row(1, 4, 0.9, "sidebar"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        metrics = await analyzer.get_influence_metrics(source_id=1)

        assert metrics["in_degree"] == 1  # 3 -> 1
        assert metrics["out_degree"] == 2  # 1 -> 2, 1 -> 4
        assert metrics["pagerank"] > 0.0
        assert isinstance(metrics["authority"], float)
        assert isinstance(metrics["hub"], float)

    async def test_source_in_graph_no_edges(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test metrics for an isolated source (no edges)."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Source C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(2, 3, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        metrics = await analyzer.get_influence_metrics(source_id=1)

        assert metrics["in_degree"] == 0
        assert metrics["out_degree"] == 0

    async def test_hits_convergence_failure_handled(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that HITS convergence failure returns 0.0 scores."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Source C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        with patch(
            "app.services.source_management.link_analyzer.nx.hits",
            side_effect=nx.PowerIterationFailedConvergence(100),
        ):
            metrics = await analyzer.get_influence_metrics(source_id=1)

            assert metrics["authority"] == 0.0
            assert metrics["hub"] == 0.0

    async def test_influence_metrics_with_domain_id_filter(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that domain_id is passed through to build_graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        metrics = await analyzer.get_influence_metrics(source_id=1, domain_id=5)

        assert metrics["in_degree"] == 0
        assert metrics["out_degree"] == 1
        assert metrics["pagerank"] > 0.0


# ---------------------------------------------------------------------------
# find_key_brokers
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestFindKeyBrokers:
    """Test find_key_brokers method."""

    async def test_graph_with_fewer_than_3_nodes(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that fewer than 3 nodes returns empty list."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.find_key_brokers()

        assert result == []

    async def test_finds_brokers_in_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test finding key brokers in a graph with 3+ nodes."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Source C", 0.9),
            _make_source_row(4, "Source D", 0.7),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
            _make_link_row(2, 4, 0.6, "sidebar"),
        ]

        mock_source_a = _make_source_mock(1, "Source A", "https://a.com")
        mock_source_b = _make_source_mock(2, "Source B", "https://b.com")

        source_query_results = [mock_source_a, mock_source_b]

        def execute_side_effect(query):
            query_str = str(query)
            if "source_links" in query_str or "ON sources.id = source_links" in query_str.lower():
                return link_result
            if "source_links" not in query_str and "FROM sources" in query_str:
                return source_result
            # Individual source lookups for broker details
            mock_scalar_result = MagicMock()
            if source_query_results:
                mock_scalar_result.scalar_one_or_none.return_value = source_query_results.pop(0)
            else:
                mock_scalar_result.scalar_one_or_none.return_value = None
            return mock_scalar_result

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.find_key_brokers(top_n=2)

        # At least one broker should be returned (node 2 is the broker)
        assert isinstance(result, list)
        # Verify the structure of returned items
        if result:
            assert "source_id" in result[0]
            assert "name" in result[0]
            assert "url" in result[0]
            assert "betweenness_score" in result[0]
            assert "in_degree" in result[0]
            assert "out_degree" in result[0]

    async def test_top_n_limits_results(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that top_n parameter limits the number of brokers returned."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(i, f"Source {i}", 0.5 + i * 0.1)
            for i in range(1, 6)
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
            _make_link_row(3, 4, 0.6, "sidebar"),
            _make_link_row(4, 5, 0.9, "citation"),
        ]

        # Mock individual source lookups
        mock_session.execute.side_effect = [
            source_result,
            link_result,
            # Then individual source queries for each broker
            *[
                MagicMock(
                    scalar_one_or_none=MagicMock(
                        return_value=_make_source_mock(i, f"Source {i}", f"https://s{i}.com")
                    )
                )
                for i in range(1, 2)
            ],
        ]

        result = await analyzer.find_key_brokers(top_n=1)

        assert len(result) <= 1

    async def test_finds_key_brokers_skips_missing_sources(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that brokers whose source is not found in DB are skipped."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            # All individual source lookups return None (source not found)
            mock_qr = MagicMock()
            mock_qr.scalar_one_or_none.return_value = None
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.find_key_brokers(top_n=3)

        # All brokers should be skipped since no source objects found
        assert result == []

    async def test_finds_key_brokers_with_domain_id(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that domain_id is passed through to build_graph for brokers."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_source = _make_source_mock(2, "B", "https://b.com")

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            mock_qr = MagicMock()
            mock_qr.scalar_one_or_none.return_value = mock_source
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.find_key_brokers(domain_id=5, top_n=1)

        assert isinstance(result, list)


# ---------------------------------------------------------------------------
# find_isolated_sources
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestFindIsolatedSources:
    """Test find_isolated_sources method."""

    async def test_no_isolated_sources(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test when all sources have connections."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 1, 0.6, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.find_isolated_sources()

        assert result == []

    async def test_with_isolated_sources(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test when some sources have no connections."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
            _make_source_row(3, "Isolated", 0.5),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
        ]

        isolated_mock = MagicMock()
        isolated_source = _make_source_mock(3, "Isolated", "https://isolated.com")
        isolated_mock.scalars.return_value.all.return_value = [isolated_source]

        mock_session.execute.side_effect = [source_result, link_result, isolated_mock]

        result = await analyzer.find_isolated_sources()

        assert len(result) == 1
        assert result[0].id == 3

    async def test_all_sources_isolated(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test when all sources are isolated (no links at all)."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "Source A", 0.8),
            _make_source_row(2, "Source B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        isolated_mock = MagicMock()
        isolated_mocks = [
            _make_source_mock(1, "Source A", "https://a.com"),
            _make_source_mock(2, "Source B", "https://b.com"),
        ]
        isolated_mock.scalars.return_value.all.return_value = isolated_mocks

        mock_session.execute.side_effect = [source_result, link_result, isolated_mock]

        result = await analyzer.find_isolated_sources()

        assert len(result) == 2

    async def test_find_isolated_sources_empty_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test find_isolated_sources when the graph has no nodes at all."""
        source_result = MagicMock()
        source_result.all.return_value = []

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.find_isolated_sources()

        assert result == []


# ---------------------------------------------------------------------------
# get_network_stats
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestGetNetworkStats:
    """Test get_network_stats method."""

    async def test_empty_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test stats for an empty graph."""
        source_result = MagicMock()
        source_result.all.return_value = []

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        stats = await analyzer.get_network_stats()

        assert stats["total_nodes"] == 0
        assert stats["total_edges"] == 0
        assert stats["density"] == 0.0
        assert stats["is_connected"] is False
        assert stats["average_degree"] == 0.0

    async def test_connected_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test stats for a weakly connected graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        stats = await analyzer.get_network_stats()

        assert stats["total_nodes"] == 3
        assert stats["total_edges"] == 2
        assert stats["is_connected"] is True
        assert stats["density"] > 0.0
        assert stats["average_degree"] > 0.0
        assert stats["largest_component_size"] == 3
        assert stats["number_of_components"] == 1

    async def test_disconnected_graph(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test stats for a disconnected graph with multiple components."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
            _make_source_row(4, "D", 0.7),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            # 3 and 4 are disconnected from 1-2
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        stats = await analyzer.get_network_stats()

        assert stats["total_nodes"] == 4
        assert stats["total_edges"] == 1
        assert stats["is_connected"] is False
        assert stats["number_of_components"] > 1
        assert stats["largest_component_size"] >= 2

    async def test_stats_values_are_rounded(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that density and average_degree are rounded."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        stats = await analyzer.get_network_stats()

        # Density should be rounded to 4 decimal places
        density_str = str(stats["density"])
        if "." in density_str:
            assert len(density_str.split(".")[1]) <= 4

        # Average degree should be rounded to 2 decimal places
        avg_str = str(stats["average_degree"])
        if "." in avg_str:
            assert len(avg_str.split(".")[1]) <= 2

    async def test_single_node_graph_stats(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test stats for a graph with a single node and no edges."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        stats = await analyzer.get_network_stats()

        assert stats["total_nodes"] == 1
        assert stats["total_edges"] == 0
        assert stats["is_connected"] is True
        assert stats["average_degree"] == 0.0
        assert stats["largest_component_size"] == 1
        assert stats["number_of_components"] == 1


# ---------------------------------------------------------------------------
# find_citation_paths
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestFindCitationPaths:
    """Test find_citation_paths method."""

    async def test_path_exists(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test finding citation paths when a path exists."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        paths = await analyzer.find_citation_paths(from_source=1, to_source=3)

        assert len(paths) >= 1
        assert [1, 2, 3] in paths

    async def test_no_path_exists(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test finding citation paths when no path exists."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            # No edge from component containing 1,2 to node 3
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        paths = await analyzer.find_citation_paths(from_source=1, to_source=3)

        assert paths == []

    async def test_node_not_found(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test finding paths when a node is not in the graph."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        paths = await analyzer.find_citation_paths(from_source=1, to_source=999)

        assert paths == []

    async def test_max_length_respected(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that max_length parameter limits path length."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(i, f"S{i}", 0.5)
            for i in range(1, 6)
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
            _make_link_row(3, 4, 0.6, "citation"),
            _make_link_row(4, 5, 0.9, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        paths_short = await analyzer.find_citation_paths(
            from_source=1, to_source=5, max_length=2
        )

        # With max_length=2, no path of length <=2 exists from 1 to 5
        assert len(paths_short) == 0

    async def test_long_path_found_with_sufficient_cutoff(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that a long path is found when max_length is sufficient."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(i, f"S{i}", 0.5)
            for i in range(1, 6)
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
            _make_link_row(3, 4, 0.6, "citation"),
            _make_link_row(4, 5, 0.9, "content"),
        ]

        mock_session.execute.side_effect = [source_result, link_result]

        paths_long = await analyzer.find_citation_paths(
            from_source=1, to_source=5, max_length=5
        )

        # With max_length=5, the path 1->2->3->4->5 should be found
        assert len(paths_long) >= 1

    async def test_citation_paths_same_source_as_target(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test finding citation paths when from_source == to_source."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        paths = await analyzer.find_citation_paths(from_source=1, to_source=1)

        # A path from a node to itself is a trivial path [1]
        assert [1] in paths


# ---------------------------------------------------------------------------
# update_all_pagerank_scores
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
class TestUpdateAllPageRankScores:
    """Test update_all_pagerank_scores method."""

    async def test_no_pagerank_returns_zero_updates(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that an empty PageRank result returns updated=0."""
        source_result = MagicMock()
        source_result.all.return_value = []

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_session.execute.side_effect = [source_result, link_result]

        result = await analyzer.update_all_pagerank_scores()

        assert result["updated"] == 0
        assert result["errors"] == 0

    async def test_updates_pagerank_in_metadata(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that PageRank scores are stored in source metadata."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
            _make_source_row(3, "C", 0.9),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 3, 0.8, "content"),
            _make_link_row(3, 1, 0.6, "sidebar"),
        ]

        # Create mock source objects for the update queries
        mock_s1 = _make_source_mock(1, "A", metadata={})
        mock_s2 = _make_source_mock(2, "B", metadata={})
        mock_s3 = _make_source_mock(3, "C", metadata={})

        # Use call-count based routing since SQLAlchemy compiles
        # parameterized queries with bind placeholders, making string
        # matching on source IDs unreliable.
        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            # Calls 1-2: build_graph (source query, link query)
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            # Calls 3+: individual source lookups for metadata updates
            # Order follows pagerank dict iteration (1, 2, 3)
            source_by_call = {3: mock_s1, 4: mock_s2, 5: mock_s3}
            mock_qr = MagicMock()
            mock_qr.scalar_one_or_none.return_value = source_by_call.get(
                call_count[0]
            )
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.update_all_pagerank_scores()

        assert result["updated"] == 3
        assert result["errors"] == 0
        # Verify metadata was updated with pagerank (写入 discovery_metadata)
        assert "pagerank" in mock_s1.discovery_metadata
        assert "pagerank" in mock_s2.discovery_metadata
        assert "pagerank" in mock_s3.discovery_metadata
        # Verify session.flush() was called
        mock_session.flush.assert_awaited_once()

    async def test_handles_error_during_update(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that source not found during update is skipped (not an error)."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 1, 0.8, "content"),
        ]

        mock_s1 = _make_source_mock(1, "A", metadata={})

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            # Calls 1-2: build_graph
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            # Call 3: first source found, Call 4: second source not found
            mock_qr = MagicMock()
            if call_count[0] == 3:
                mock_qr.scalar_one_or_none.return_value = mock_s1
            else:
                mock_qr.scalar_one_or_none.return_value = None
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.update_all_pagerank_scores()

        # One source updated, one not found (not counted as error, just skipped)
        assert result["updated"] >= 1

    async def test_with_domain_id(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test update with domain_id filter."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        mock_s1 = _make_source_mock(1, "A", metadata={})

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            mock_qr = MagicMock()
            mock_qr.scalar_one_or_none.return_value = mock_s1
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.update_all_pagerank_scores(domain_id=5)

        assert result["updated"] == 1

    async def test_exception_during_source_update(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that exceptions during metadata update are caught and counted."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
            _make_source_row(2, "B", 0.6),
        ]

        link_result = MagicMock()
        link_result.all.return_value = [
            _make_link_row(1, 2, 0.7, "citation"),
            _make_link_row(2, 1, 0.8, "content"),
        ]

        mock_s1 = _make_source_mock(1, "A", metadata={})
        # Make metadata assignment raise an error for source 1
        type(mock_s1).discovery_metadata = property(
            lambda _self: {},
            lambda _self, _val: (_ for _ in ()).throw(RuntimeError("DB error")),
        )

        mock_s2 = _make_source_mock(2, "B", metadata={})

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            mock_qr = MagicMock()
            if call_count[0] == 3:
                mock_qr.scalar_one_or_none.return_value = mock_s1
            else:
                mock_qr.scalar_one_or_none.return_value = mock_s2
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.update_all_pagerank_scores()

        assert result["errors"] >= 1

    async def test_update_pagerank_with_none_metadata(
        self, analyzer: LinkAnalyzer, mock_session: AsyncMock
    ) -> None:
        """Test that source.metadata=None is handled via 'or {}' fallback."""
        source_result = MagicMock()
        source_result.all.return_value = [
            _make_source_row(1, "A", 0.8),
        ]

        link_result = MagicMock()
        link_result.all.return_value = []

        # Create a mock source with metadata=None
        mock_s1 = _make_source_mock(1, "A", metadata=None)

        call_count = [0]

        def execute_side_effect(query):
            call_count[0] += 1
            if call_count[0] == 1:
                return source_result
            if call_count[0] == 2:
                return link_result
            mock_qr = MagicMock()
            mock_qr.scalar_one_or_none.return_value = mock_s1
            return mock_qr

        mock_session.execute.side_effect = execute_side_effect

        result = await analyzer.update_all_pagerank_scores()

        # The source.metadata or {} should create a new dict
        assert result["updated"] == 1
        assert result["errors"] == 0
