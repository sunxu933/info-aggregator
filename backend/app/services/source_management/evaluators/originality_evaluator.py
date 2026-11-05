"""
Originality evaluator for information sources.

Evaluates the originality of content from a source based on:
- Canonical URL ratio (indicates original vs republished content)
- Text overlap with other sources (measures uniqueness)
- Aggregate/republishing keywords
"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)


# Aggregate/republishing keywords
AGGREGATE_KEYWORDS = {
    "syndicated",
    "reposted",
    "republished",
    "curated",
    "aggregated",
    "from our partners",
    "content partner",
    "via",
    "source:",
    "originally appeared",
    "credit:",
}

# Low-value phrases indicating non-original content
LOW_VALUE_PHRASES = {
    "click here for more",
    "read more at",
    "see original",
    "source link",
}


class OriginalityEvaluator:
    """
    Evaluates source originality.

    Originality score is calculated as:
    - Canonical ratio (0-0.4 points): proportion of articles with canonical URLs
    - Text overlap (0-0.4 points): inverse of overlap with other sources
    - Aggregate detection (0-0.2 points): penalty for aggregate keywords
    """

    # Sample size for analysis
    SAMPLE_SIZE = 50

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the originality evaluator.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    async def calculate_originality_score(self, source: Source) -> float:
        """
        Calculate originality score for a source.

        Args:
            source: Source instance

        Returns:
            Originality score between 0 and 1
        """
        scores: dict[str, float] = {}

        # Canonical ratio score
        canonical_ratio = await self.check_canonical_ratio(source)
        scores["canonical"] = canonical_ratio * 0.4

        # Text overlap score (inverse of overlap)
        overlap_ratio = await self.calculate_text_overlap(source)
        scores["overlap"] = (1.0 - overlap_ratio) * 0.4

        # Aggregate keywords score (penalty)
        aggregate_score = await self.detect_aggregate_keywords(source)
        scores["aggregate"] = (1.0 - aggregate_score) * 0.2

        total_score = sum(scores.values())

        self._logger.debug(f"Originality scores for {source.name}: {scores}")

        return round(max(0.0, total_score), 4)

    async def check_canonical_ratio(self, source: Source) -> float:
        """
        Calculate the ratio of articles with canonical URLs.

        Original articles typically have canonical URLs pointing to themselves.
        Republished content often points elsewhere or lacks canonical tags.

        Args:
            source: Source instance

        Returns:
            Ratio of articles with proper canonical setup (0-1)
        """
        # Get sample of articles from this source
        result = await self.session.execute(
            select(Article)
            .where(Article.source_id == source.id)
            .where(Article.content.isnot(None))
            .limit(self.SAMPLE_SIZE)
        )

        articles = result.scalars().all()

        if not articles:
            return 0.5  # Neutral score if no data

        # Check metadata for canonical information
        canonical_count = 0
        for article in articles:
            # 注意：不能用 article.metadata —— 那是 SQLAlchemy 声明模型的
            # 保留属性（类级 MetaData 对象，恒为真值），.get() 会抛
            # 'MetaData' object has no attribute 'get'。真正的 JSON 列叫
            # extra_metadata（app/models/article.py）。
            metadata = article.extra_metadata or {}

            # Check if article has canonical URL in metadata
            canonical_url = metadata.get("canonical_url")

            if not canonical_url:
                # No canonical URL might mean original content
                canonical_count += 1
            elif article.url and canonical_url in article.url:
                # Canonical points to self (original content)
                canonical_count += 1
            # If canonical points elsewhere, it's likely republished

        return canonical_count / len(articles)

    async def calculate_text_overlap(self, source: Source) -> float:
        """
        Calculate text overlap with other sources.

        Measures how much content from this source appears elsewhere.
        High overlap suggests republished content.

        Args:
            source: Source instance

        Returns:
            Overlap ratio (0-1, where 1 means complete duplication)
        """
        # Get recent articles from this source
        result = await self.session.execute(
            select(Article)
            .where(Article.source_id == source.id)
            .where(Article.content.isnot(None))
            .where(Article.content != "")
            .limit(self.SAMPLE_SIZE)
        )

        articles = result.scalars().all()

        if not articles:
            return 0.0

        # For each article, check for similar content in other sources
        total_overlap = 0.0
        checked_count = 0

        for article in articles:
            # Simple similarity check using excerpt
            if not article.excerpt or len(article.excerpt) < 50:
                continue

            # Look for articles with similar excerpts from other sources
            excerpt_sample = article.excerpt[:100]

            similar_result = await self.session.execute(
                select(func.count(Article.id))
                .where(Article.id != article.id)
                .where(Article.source_id != source.id)
                .where(Article.excerpt.isnot(None))
                .where(Article.excerpt.contains(excerpt_sample[:50]))
            )

            similar_count = similar_result.scalar() or 0

            if similar_count > 0:
                # Found similar content elsewhere
                total_overlap += 1.0

            checked_count += 1

        if checked_count == 0:
            return 0.0

        return total_overlap / checked_count

    async def detect_aggregate_keywords(self, source: Source) -> float:
        """
        Detect aggregate/republishing keywords in source content.

        Args:
            source: Source instance

        Returns:
            Aggregate indicator score (0-1, higher means more aggregating)
        """
        # Get sample of article titles and excerpts
        result = await self.session.execute(
            select(Article.title, Article.excerpt)
            .where(Article.source_id == source.id)
            .where(Article.title.isnot(None))
            .limit(self.SAMPLE_SIZE)
        )

        articles = result.all()

        if not articles:
            return 0.0

        aggregate_count = 0
        total_checked = 0

        for title, excerpt in articles:
            text = f"{title or ''} {excerpt or ''}".lower()

            # Check for aggregate keywords
            found_keywords = sum(1 for keyword in AGGREGATE_KEYWORDS if keyword in text)

            if found_keywords >= 2:  # Threshold for aggregate detection
                aggregate_count += 1

            total_checked += 1

        if total_checked == 0:  # pragma: no cover - loop above always runs when reached (early return guards empty)
            return 0.0

        return aggregate_count / total_checked

    async def check_syndication_signals(
        self, source: Source
    ) -> dict[str, Any]:
        """
        Check for various syndication/republishing signals.

        Args:
            source: Source instance

        Returns:
            Dictionary with signal analysis
        """
        signals = {
            "has_syndication_keywords": False,
            "has_repost_credits": False,
            "has_partner_attribution": False,
            "syndication_score": 0.0,
        }

        # Get sample content
        result = await self.session.execute(
            select(Article.title, Article.excerpt, Article.content)
            .where(Article.source_id == source.id)
            .where(Article.title.isnot(None))
            .limit(20)
        )

        articles = result.all()

        syndication_count = 0

        for title, excerpt, content in articles:
            text = f"{title or ''} {excerpt or ''} {content or ''}".lower()

            # Check for syndication patterns
            if any(keyword in text for keyword in AGGREGATE_KEYWORDS):
                signals["has_syndication_keywords"] = True

            # Check for credit/source patterns
            credit_patterns = ["credit:", "source:", "via ", "originally from"]
            if any(pattern in text for pattern in credit_patterns):
                signals["has_repost_credits"] = True

            # Check for partner attribution
            partner_patterns = ["partner", "syndicated", "reprinted with permission"]
            if any(pattern in text for pattern in partner_patterns):
                signals["has_partner_attribution"] = True

            if signals["has_syndication_keywords"] or signals["has_repost_credits"]:
                syndication_count += 1

        # Calculate syndication score
        if articles:
            signals["syndication_score"] = syndication_count / len(articles)

        return signals

    async def update_source_originality(
        self, source: Source, force: bool = False
    ) -> Source:
        """
        Update originality score for a source.

        Args:
            source: Source instance
            force: Force recalculation

        Returns:
            Updated Source instance
        """
        score = await self.calculate_originality_score(source)

        # Update confidence based on sample size
        article_count = await self.session.execute(
            select(func.count(Article.id)).where(Article.source_id == source.id)
        )
        count = article_count.scalar() or 0

        confidence = min(count / self.SAMPLE_SIZE, 1.0)

        source.originality_score = score
        source.originality_confidence = confidence

        return source

    async def get_content_uniqueness_stats(
        self, source: Source
    ) -> dict[str, Any]:
        """
        Get statistics about content uniqueness.

        Args:
            source: Source instance

        Returns:
            Dictionary with uniqueness statistics
        """
        # Get total articles
        total_result = await self.session.execute(
            select(func.count(Article.id)).where(Article.source_id == source.id)
        )
        total_articles = total_result.scalar() or 0

        # Check for duplicates within source
        duplicate_result = await self.session.execute(
            select(func.count(Article.id))
            .where(Article.source_id == source.id)
            .where(Article.is_duplicate)
        )
        duplicate_count = duplicate_result.scalar() or 0

        # Get unique content ratio
        if total_articles > 0:
            unique_ratio = (total_articles - duplicate_count) / total_articles
        else:
            unique_ratio = 0.0

        return {
            "total_articles": total_articles,
            "duplicate_count": duplicate_count,
            "unique_ratio": round(unique_ratio, 4),
            "originality_score": source.originality_score,
        }
