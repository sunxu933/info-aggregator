"""
Link analyzer for building and analyzing source citation graphs.

Provides tools for:
- Building citation graphs from source links
- Calculating network metrics (PageRank, centrality)
- Analyzing influence patterns
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.models.source_link import SourceLink
from app.utils.lazy_import import LazyModule
from app.utils.logger import get_logger

if TYPE_CHECKING:
    # networkx 未随包发布类型标注（也无 stubs），运行时仍走下面的 LazyModule；
    # 这里只是给注解一个可解析的名字。
    DiGraph = Any

logger = get_logger(__name__)

# networkx costs ~21 MB resident and is only needed by the link-analysis
# path; the proxy keeps it out of every worker's import-time footprint.
nx = LazyModule("networkx")


class LinkAnalyzer:
    """
    Analyzes citation relationships between information sources.

    Builds directed graphs from source links and calculates network
    metrics to understand influence and authority patterns.
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the link analyzer.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    async def build_graph(
        self,
        domain_id: int | None = None,
        min_confidence: float = 0.5,
        include_weights: bool = True,
    ) -> DiGraph:
        """
        Build a citation graph from source links.

        Args:
            domain_id: Optional domain filter
            min_confidence: Minimum confidence threshold for links
            include_weights: Whether to include edge weights

        Returns:
            NetworkX DiGraph representing the citation network
        """
        G = nx.DiGraph()

        # Get all relevant sources
        source_query = select(Source.id, Source.name, Source.quality_score)
        if domain_id:
            source_query = source_query.where(Source.domain_id == domain_id)

        source_result = await self.session.execute(source_query)
        sources = source_result.all()

        # Add nodes
        for source_id, name, quality in sources:
            G.add_node(
                source_id,
                name=name,
                quality=quality if quality else 0.0,
            )

        # Get links
        link_query = select(
            SourceLink.source_id,
            SourceLink.target_source_id,
            SourceLink.confidence,
            SourceLink.link_type,
        ).where(
            SourceLink.confidence >= min_confidence,
            SourceLink.target_source_id.isnot(None),
            SourceLink.source_id != SourceLink.target_source_id,
        )

        if domain_id:
            link_query = link_query.join(Source, Source.id == SourceLink.source_id).where(
                Source.domain_id == domain_id
            )

        link_result = await self.session.execute(link_query)
        links = link_result.all()

        # Add edges
        for source_id, target_id, confidence, link_type in links:
            if G.has_node(source_id) and G.has_node(target_id):
                if include_weights:
                    G.add_edge(
                        source_id,
                        target_id,
                        weight=confidence,
                        link_type=link_type,
                    )
                else:
                    G.add_edge(source_id, target_id, link_type=link_type)

        self._logger.info(
            f"Built citation graph: {G.number_of_nodes()} nodes, "
            f"{G.number_of_edges()} edges"
        )

        return G

    async def calculate_pagerank(
        self,
        graph: DiGraph | None = None,
        domain_id: int | None = None,
        alpha: float = 0.85,
        max_iter: int = 100,
    ) -> dict[int, float]:
        """
        Calculate PageRank for all nodes in the graph.

        Args:
            graph: Pre-built graph (optional, will build if None)
            domain_id: Domain filter (only used if graph is None)
            alpha: Damping parameter
            max_iter: Maximum iterations

        Returns:
            Dictionary mapping source_id to PageRank score
        """
        if graph is None:
            graph = await self.build_graph(domain_id=domain_id)

        if graph.number_of_nodes() == 0:
            return {}

        # Calculate PageRank with weights if available
        if nx.get_edge_attributes(graph, "weight"):
            pagerank = nx.pagerank(graph, weight="weight", alpha=alpha, max_iter=max_iter)
        else:
            pagerank = nx.pagerank(graph, alpha=alpha, max_iter=max_iter)

        # Normalize to 0-1
        if pagerank:
            max_pr = max(pagerank.values())
            if max_pr > 0:
                pagerank = {k: round(v / max_pr, 4) for k, v in pagerank.items()}

        # nx.pagerank 返回 {node_id: float}，经 LazyModule 推断为 Any —— 收窄
        return cast("dict[int, float]", pagerank)

    async def calculate_betweenness_centrality(
        self,
        graph: DiGraph | None = None,
        domain_id: int | None = None,
    ) -> dict[int, float]:
        """
        Calculate betweenness centrality for all nodes.

        Args:
            graph: Pre-built graph (optional)
            domain_id: Domain filter (only used if graph is None)

        Returns:
            Dictionary mapping source_id to centrality score
        """
        if graph is None:
            graph = await self.build_graph(domain_id=domain_id)

        if graph.number_of_nodes() < 3:
            return {}

        # Use undirected version for betweenness
        undirected = graph.to_undirected()
        centrality = nx.betweenness_centrality(undirected)

        # Normalize
        if centrality:
            max_c = max(centrality.values())
            if max_c > 0:
                centrality = {k: round(v / max_c, 4) for k, v in centrality.items()}

        # nx.betweenness_centrality 返回 {node_id: float}，经 LazyModule 推断为 Any —— 收窄
        return cast("dict[int, float]", centrality)

    async def get_influence_metrics(
        self, source_id: int, domain_id: int | None = None
    ) -> dict[str, Any]:
        """
        Get comprehensive influence metrics for a source.

        Args:
            source_id: Source ID to analyze
            domain_id: Optional domain filter

        Returns:
            Dictionary with influence metrics:
                - in_degree: Number of sources citing this one
                - out_degree: Number of sources this one cites
                - pagerank: PageRank score
                - betweenness: Betweenness centrality
                - authority: HITS authority score
                - hub: HITS hub score
        """
        graph = await self.build_graph(domain_id=domain_id)

        if source_id not in graph:
            return {
                "in_degree": 0,
                "out_degree": 0,
                "pagerank": 0.0,
                "betweenness": 0.0,
                "authority": 0.0,
                "hub": 0.0,
            }

        # Basic degree metrics
        in_degree = graph.in_degree(source_id)
        out_degree = graph.out_degree(source_id)

        # PageRank
        pagerank_scores = await self.calculate_pagerank(graph=graph)
        pagerank = pagerank_scores.get(source_id, 0.0)

        # Betweenness centrality
        centrality_scores = await self.calculate_betweenness_centrality(graph=graph)
        betweenness = centrality_scores.get(source_id, 0.0)

        # HITS scores
        try:
            hubs, authorities = nx.hits(graph, max_iter=100)
            authority = authorities.get(source_id, 0.0)
            hub = hubs.get(source_id, 0.0)
        except nx.PowerIterationFailedConvergence:
            authority = 0.0
            hub = 0.0

        return {
            "in_degree": in_degree,
            "out_degree": out_degree,
            "pagerank": pagerank,
            "betweenness": betweenness,
            "authority": round(authority, 4),
            "hub": round(hub, 4),
        }

    async def find_key_brokers(
        self, domain_id: int | None = None, top_n: int = 10
    ) -> list[dict[str, Any]]:
        """
        Find key broker sources in the citation network.

        Key brokers have high betweenness centrality, indicating
        they connect different parts of the network.

        Args:
            domain_id: Optional domain filter
            top_n: Number of top brokers to return

        Returns:
            List of dictionaries with broker information
        """
        graph = await self.build_graph(domain_id=domain_id)

        if graph.number_of_nodes() < 3:
            return []

        centrality = await self.calculate_betweenness_centrality(graph=graph)

        # Sort by centrality
        sorted_brokers = sorted(centrality.items(), key=lambda x: x[1], reverse=True)

        # Get source details
        broker_info = []
        for source_id, score in sorted_brokers[:top_n]:
            source = await self.session.execute(
                select(Source).where(Source.id == source_id)
            )
            source_obj = source.scalar_one_or_none()

            if source_obj:
                broker_info.append(
                    {
                        "source_id": source_id,
                        "name": source_obj.name,
                        "url": source_obj.url,
                        "betweenness_score": score,
                        "in_degree": graph.in_degree(source_id),
                        "out_degree": graph.out_degree(source_id),
                    }
                )

        return broker_info

    async def find_isolated_sources(
        self, domain_id: int | None = None
    ) -> list[Source]:
        """
        Find sources with no citation connections.

        Args:
            domain_id: Optional domain filter

        Returns:
            List of isolated Source instances
        """
        graph = await self.build_graph(domain_id=domain_id)

        isolated_ids = [n for n in graph.nodes() if graph.degree(n) == 0]

        if not isolated_ids:
            return []

        result = await self.session.execute(
            select(Source).where(Source.id.in_(isolated_ids))
        )

        return list(result.scalars().all())

    async def get_network_stats(
        self, domain_id: int | None = None
    ) -> dict[str, Any]:
        """
        Get overall network statistics.

        Args:
            domain_id: Optional domain filter

        Returns:
            Dictionary with network statistics
        """
        graph = await self.build_graph(domain_id=domain_id)

        if graph.number_of_nodes() == 0:
            return {
                "total_nodes": 0,
                "total_edges": 0,
                "density": 0.0,
                "is_connected": False,
                "average_degree": 0.0,
            }

        # Calculate various metrics
        is_connected = nx.is_weakly_connected(graph)
        density = nx.density(graph)
        avg_degree = sum(dict(graph.degree()).values()) / graph.number_of_nodes()

        # Find largest component
        if is_connected:
            largest_component_size = graph.number_of_nodes()
        else:
            components = list(nx.weakly_connected_components(graph))
            largest_component_size = max(len(c) for c in components) if components else 0

        return {
            "total_nodes": graph.number_of_nodes(),
            "total_edges": graph.number_of_edges(),
            "density": round(density, 4),
            "is_connected": is_connected,
            "average_degree": round(avg_degree, 2),
            "largest_component_size": largest_component_size,
            "number_of_components": nx.number_weakly_connected_components(graph),
        }

    async def find_citation_paths(
        self, from_source: int, to_source: int, max_length: int = 4
    ) -> list[list[int]]:
        """
        Find citation paths between two sources.

        Args:
            from_source: Starting source ID
            to_source: Target source ID
            max_length: Maximum path length

        Returns:
            List of paths (each path is a list of source IDs)
        """
        graph = await self.build_graph()

        try:
            paths = list(
                nx.all_simple_paths(graph, from_source, to_source, cutoff=max_length)
            )
            return paths
        except (nx.NodeNotFound, nx.NetworkXNoPath):
            return []

    async def update_all_pagerank_scores(
        self, domain_id: int | None = None
    ) -> dict[str, Any]:
        """
        Update PageRank scores for all sources.

        Args:
            domain_id: Optional domain filter

        Returns:
            Statistics about the update
        """
        pagerank = await self.calculate_pagerank(domain_id=domain_id)

        if not pagerank:
            return {"updated": 0, "errors": 0}

        updated = 0
        errors = 0

        for source_id, score in pagerank.items():
            try:
                # Store in metadata or a separate field
                result = await self.session.execute(
                    select(Source).where(Source.id == source_id)
                )
                source = result.scalar_one_or_none()

                if source:
                    # Update metadata with network metrics.
                    # 历史 bug: 读写的是 source.metadata —— SQLAlchemy 声明式的
                    # 类级 MetaData 对象, 不支持赋值/取值, 每个源都会 TypeError
                    # 被吞成 errors+1, PageRank 从来没写进去过。正确载体是
                    # discovery_metadata(JSON 列); 整体重新赋值以便变更被追踪。
                    base_meta = getattr(source, "discovery_metadata", None) or {}
                    source.discovery_metadata = {**base_meta, "pagerank": score}
                    updated += 1

            except Exception as e:
                self._logger.error(f"Error updating PageRank for source {source_id}: {e}")
                errors += 1

        await self.session.flush()

        return {"updated": updated, "errors": errors}
