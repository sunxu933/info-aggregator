"""
Influence evaluator for information sources.

Evaluates the influence of a source based on internal citation graph:
- How many times this source is cited by others
- Quality of sources citing this source
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.models.source_link import SourceLink
from app.utils.lazy_import import LazyModule
from app.utils.logger import get_logger

logger = get_logger(__name__)

# networkx costs ~21 MB resident and is only needed by the PageRank path.
nx = LazyModule("networkx")


class InfluenceEvaluator:
    """
    Evaluates source influence based on citation patterns.

    Influence score is calculated using the internal citation graph:
    - Citation count score (0-0.7 points): based on number of incoming citations
    - Quality-weighted score (0-0.3 points): weighted by quality of citers
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the influence evaluator.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    async def calculate_influence_score(self, source: Source) -> float:
        """
        Calculate influence score for a source.

        Args:
            source: Source instance

        Returns:
            Influence score between 0 and 1
        """
        scores: dict[str, float] = {}

        # Citation count score
        cited_by_count = await self.get_cited_by_count(source)
        scores["citation_count"] = min(cited_by_count / 50.0, 0.7)

        # Quality-weighted citation score
        quality_weighted = await self.calculate_quality_weighted_cites(source)
        scores["quality_weighted"] = min(quality_weighted, 0.3)

        total_score = sum(scores.values())

        self._logger.debug(f"Influence scores for {source.name}: {scores}")

        return round(total_score, 4)

    async def get_cited_by_count(self, source: Source) -> int:
        """
        Get number of sources that cite this source.

        Args:
            source: Source instance

        Returns:
            Number of incoming citations
        """
        result = await self.session.execute(
            select(func.count(func.distinct(SourceLink.source_id)))
            .where(SourceLink.target_source_id == source.id)
            .where(SourceLink.source_id != source.id)  # Exclude self-references
            .where(SourceLink.confidence >= 0.5)  # Only high-confidence links
        )

        return result.scalar() or 0

    async def get_citation_details(self, source: Source) -> dict[str, Any]:
        """
        Get detailed citation information.

        Args:
            source: Source instance

        Returns:
            Dictionary with citation details:
                - total_citations: Total number of citations
                - unique_citers: Number of unique sources citing
                - citation_sources: List of citing source IDs
                - avg_confidence: Average confidence of citations
        """
        result = await self.session.execute(
            select(
                func.count(SourceLink.id).label("total"),
                func.count(func.distinct(SourceLink.source_id)).label("unique"),
                func.avg(SourceLink.confidence).label("avg_conf"),
            )
            .where(SourceLink.target_source_id == source.id)
            .where(SourceLink.source_id != source.id)
        )

        row = result.one()

        # Get list of citing sources
        citers_result = await self.session.execute(
            select(SourceLink.source_id)
            .where(SourceLink.target_source_id == source.id)
            .where(SourceLink.source_id != source.id)
            .distinct()
        )

        citation_sources = [row[0] for row in citers_result.all()]

        return {
            "total_citations": row.total or 0,
            "unique_citers": row.unique or 0,
            "citation_sources": citation_sources,
            "avg_confidence": float(row.avg_conf) if row.avg_conf else 0.0,
        }

    async def calculate_quality_weighted_cites(self, source: Source) -> float:
        """
        Calculate quality-weighted citation score.

        Citations from high-quality sources count more than citations
        from low-quality sources.

        Args:
            source: Source instance

        Returns:
            Quality-weighted score (0-1)
        """
        # Get all citations with source quality
        query = (
            select(
                SourceLink,
                Source.quality_score.label("citer_quality"),
            )
            .join(Source, SourceLink.source_id == Source.id)
            .where(SourceLink.target_source_id == source.id)
            .where(SourceLink.source_id != source.id)
            .where(SourceLink.confidence >= 0.5)
        )

        result = await self.session.execute(query)
        citations = result.all()

        if not citations:
            return 0.0

        # Calculate weighted sum
        weighted_sum = 0.0
        for citation, citer_quality in citations:
            # Weight by both citation confidence and source quality
            quality = citer_quality if citer_quality else 0.5
            weight = citation.confidence * quality
            weighted_sum += weight

        # Normalize: 10 high-quality citations = full score
        return min(weighted_sum / 10.0, 1.0)

    async def get_citation_sources(self, source: Source, limit: int = 20) -> list[dict]:
        """
        Get list of sources that cite this source.

        Args:
            source: Source instance
            limit: Maximum number of results

        Returns:
            List of dictionaries with citation information
        """
        from sqlalchemy import desc

        query = (
            select(
                Source.id,
                Source.name,
                Source.url,
                Source.quality_score,
                func.count(SourceLink.id).label("citation_count"),
            )
            .join(SourceLink, Source.id == SourceLink.source_id)
            .where(SourceLink.target_source_id == source.id)
            .where(SourceLink.source_id != source.id)
            .group_by(Source.id)
            .order_by(desc("citation_count"))
            .limit(limit)
        )

        result = await self.session.execute(query)

        return [
            {
                "source_id": row.id,
                "name": row.name,
                "url": row.url,
                "quality_score": row.quality_score,
                "citation_count": row.citation_count,
            }
            for row in result.all()
        ]

    async def get_citation_outbound(self, source: Source) -> dict[str, Any]:
        """
        Get outbound citation statistics (who this source cites).

        Args:
            source: Source instance

        Returns:
            Dictionary with outbound citation stats
        """
        result = await self.session.execute(
            select(
                func.count(func.distinct(SourceLink.target_source_id)).label(
                    "unique_targets"
                ),
                func.count(SourceLink.id).label("total_links"),
            )
            .where(SourceLink.source_id == source.id)
            .where(SourceLink.target_source_id.isnot(None))
            .where(SourceLink.target_source_id != source.id)
        )

        row = result.one()

        return {
            "unique_sources_cited": row.unique_targets or 0,
            "total_outbound_links": row.total_links or 0,
        }

    async def update_source_influence(
        self, source: Source, force: bool = False
    ) -> Source:
        """
        Update influence score for a source.

        Args:
            source: Source instance
            force: Force recalculation

        Returns:
            Updated Source instance
        """
        score = await self.calculate_influence_score(source)

        # Get citation count for confidence
        citation_details = await self.get_citation_details(source)
        confidence = min(citation_details["unique_citers"] / 10.0, 1.0)

        source.impact_score = score
        source.impact_confidence = confidence

        return source

    async def calculate_pagerank_score(
        self, domain_id: int | None = None
    ) -> dict[int, float]:
        """
        Calculate PageRank scores for sources.

        Uses NetworkX to calculate PageRank based on citation graph.

        Args:
            domain_id: Optional domain filter

        Returns:
            Dictionary mapping source_id to PageRank score
        """
        # Build the citation graph
        G = nx.DiGraph()

        # Add all sources as nodes
        source_query = select(Source.id, Source.quality_score)
        if domain_id:
            source_query = source_query.where(Source.domain_id == domain_id)

        source_result = await self.session.execute(source_query)
        sources = source_result.all()

        for source_id, quality in sources:
            G.add_node(source_id, quality=quality or 0.5)

        # Add edges (citations)
        link_query = select(
            SourceLink.source_id,
            SourceLink.target_source_id,
            SourceLink.confidence,
        ).where(
            SourceLink.target_source_id.isnot(None),
            SourceLink.source_id != SourceLink.target_source_id,
        )

        if domain_id:
            link_query = link_query.join(Source, Source.id == SourceLink.source_id).where(
                Source.domain_id == domain_id
            )

        link_result = await self.session.execute(link_query)
        links = link_result.all()

        for source_id, target_id, confidence in links:
            if G.has_node(source_id) and G.has_node(target_id):
                # Weight by confidence
                G.add_edge(source_id, target_id, weight=confidence)

        # Calculate PageRank
        if G.number_of_nodes() == 0:
            return {}

        pagerank = nx.pagerank(G, weight="weight", alpha=0.85)

        # Normalize to 0-1 range
        if pagerank:
            max_pr = max(pagerank.values())
            if max_pr > 0:
                pagerank = {k: v / max_pr for k, v in pagerank.items()}

        # nx.pagerank 返回 {node_id: float}，经 LazyModule 推断为 Any —— 收窄
        return cast("dict[int, float]", pagerank)
