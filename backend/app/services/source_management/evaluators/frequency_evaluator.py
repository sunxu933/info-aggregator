"""
Frequency evaluator for information sources.

Evaluates the update frequency of a source based on:
- Article count in recent period (quantity)
- Publishing regularity (consistency of updates)
"""

from datetime import timedelta
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.source import Source
from app.utils.logger import get_logger
from app.utils.timeutils import utcnow_naive

logger = get_logger(__name__)


class FrequencyEvaluator:
    """
    Evaluates source update frequency.

    Frequency score is calculated as:
    - Quantity score (0-0.7 points): min(articles_30d / 100, 0.7)
    - Regularity score (0-0.3 points): based on publishing consistency

    Regularity is measured by analyzing the variance in publishing intervals.
    """

    # Reference values for score calculation
    MAX_ARTICLES_30D = 100  # Articles per 30 days for full quantity score
    MIN_ARTICLES_FOR_REGULARITY = 10  # Minimum articles to calculate regularity

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the frequency evaluator.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    async def calculate_frequency_score(self, source: Source) -> float:
        """
        Calculate frequency score for a source.

        Args:
            source: Source instance

        Returns:
            Frequency score between 0 and 1
        """
        # Get article count in last 30 days
        articles_30d = await self.get_article_count(source, days=30)

        # Calculate quantity score
        quantity_score = min(articles_30d / self.MAX_ARTICLES_30D, 0.7)

        # Calculate regularity score (if enough articles)
        if articles_30d >= self.MIN_ARTICLES_FOR_REGULARITY:
            regularity_score = await self.calculate_regularity(source)
        else:
            regularity_score = 0.0

        total_score = quantity_score + regularity_score

        self._logger.debug(
            f"Frequency scores for {source.name}: "
            f"quantity={quantity_score:.4f}, regularity={regularity_score:.4f}"
        )

        return round(total_score, 4)

    async def get_article_count(self, source: Source, days: int = 30) -> int:
        """
        Get number of articles published in the last N days.

        Args:
            source: Source instance
            days: Number of days to look back

        Returns:
            Article count
        """
        cutoff_date = utcnow_naive() - timedelta(days=days)

        result = await self.session.execute(
            select(func.count(Article.id))
            .where(Article.source_id == source.id)
            .where(Article.published_at >= cutoff_date)
            .where(Article.published_at <= utcnow_naive())
        )

        return result.scalar() or 0

    async def calculate_regularity(self, source: Source) -> float:
        """
        Calculate publishing regularity score.

        Regularity is based on:
        1. The variance in time between articles (lower variance = more regular)
        2. Whether articles are spread evenly or in bursts

        Args:
            source: Source instance

        Returns:
            Regularity score between 0 and 0.3
        """
        # Get recent articles with publish dates
        cutoff_date = utcnow_naive() - timedelta(days=30)

        result = await self.session.execute(
            select(Article.published_at)
            .where(Article.source_id == source.id)
            .where(Article.published_at >= cutoff_date)
            .where(Article.published_at <= utcnow_naive())
            .order_by(Article.published_at.asc())
        )

        publish_dates = [row[0] for row in result.all()]

        if len(publish_dates) < 2:
            return 0.0

        # Calculate intervals between articles
        intervals: list[float] = []
        for i in range(1, len(publish_dates)):
            if publish_dates[i] and publish_dates[i - 1]:
                interval_hours = (
                    publish_dates[i] - publish_dates[i - 1]
                ).total_seconds() / 3600
                intervals.append(interval_hours)

        if not intervals:
            return 0.0

        # Calculate variance (normalized)
        avg_interval = sum(intervals) / len(intervals)
        variance = sum((x - avg_interval) ** 2 for x in intervals) / len(intervals)

        # Lower variance = higher regularity
        # Normalize: variance of 0 = full score, high variance = low score
        # Using a decay function
        regularity = 0.3 * (1.0 / (1.0 + variance / 100.0))

        return round(regularity, 4)

    async def get_publishing_pattern(
        self, source: Source, days: int = 30
    ) -> dict[str, Any]:
        """
        Analyze publishing pattern for a source.

        Args:
            source: Source instance
            days: Number of days to analyze

        Returns:
            Dictionary with pattern statistics:
                - total_articles: Total articles in period
                - avg_articles_per_day: Average daily articles
                - avg_interval_hours: Average hours between articles
                - peak_hour: Hour with most articles (0-23)
                - peak_day: Day of week with most articles
                - is_daily: Whether source publishes daily
                - is_weekly: Whether source has weekly pattern
        """
        cutoff_date = utcnow_naive() - timedelta(days=days)

        result = await self.session.execute(
            select(
                func.count(Article.id).label("count"),
                func.avg(
                    func.extract("epoch", Article.published_at)
                    - func.lag(
                        func.extract("epoch", Article.published_at)
                    ).over(order_by=Article.published_at)
                ).label("avg_interval"),
            )
            .where(Article.source_id == source.id)
            .where(Article.published_at >= cutoff_date)
        )

        row = result.one()

        # Get hourly distribution
        hourly_result = await self.session.execute(
            select(
                func.extract("hour", Article.published_at).label("hour"),
                func.count(Article.id).label("count"),
            )
            .where(Article.source_id == source.id)
            .where(Article.published_at >= cutoff_date)
            .group_by("hour")
            .order_by(func.count(Article.id).desc())
            .limit(1)
        )

        peak_row = hourly_result.first()
        peak_hour = int(peak_row[0]) if peak_row else None

        # Row 是 tuple 子类，mypy 把标签属性 row.count 推断成 tuple.count 方法；
        # 运行时它是 COUNT(*) 的 int 值，cast 仅收窄类型
        count = cast(int, row.count)

        return {
            "total_articles": count or 0,
            "avg_articles_per_day": (count or 0) / days,
            "avg_interval_hours": (row.avg_interval or 0) / 3600,
            "peak_hour": peak_hour,
            "is_daily": (count or 0) >= days * 0.8,  # ~80% of days have articles
        }

    async def estimate_update_frequency(
        self, source: Source
    ) -> dict[str, Any]:
        """
        Estimate the update frequency for a source.

        Uses historical data to estimate how often the source updates.

        Args:
            source: Source instance

        Returns:
            Dictionary with frequency estimates:
                - hours_between_updates: Estimated hours between updates
                - confidence: Confidence in estimate (0-1)
                - articles_per_day: Estimated articles per day
                - category: Frequency category (hourly, daily, weekly, monthly)
        """
        # Get data from last 90 days for better estimate
        articles_90d = await self.get_article_count(source, days=90)

        if articles_90d == 0:
            return {
                "hours_between_updates": None,
                "confidence": 0.0,
                "articles_per_day": 0.0,
                "category": "inactive",
            }

        articles_per_day = articles_90d / 90.0
        hours_between_updates = 24.0 / articles_per_day if articles_per_day > 0 else None

        # Determine category
        if articles_per_day >= 20:
            category = "hourly"
        elif articles_per_day >= 1:
            category = "daily"
        elif articles_per_day >= 0.14:  # ~1 per week
            category = "weekly"
        else:
            category = "monthly"

        # Confidence based on sample size
        confidence = min(articles_90d / 50.0, 1.0)

        return {
            "hours_between_updates": round(hours_between_updates, 2) if hours_between_updates else None,
            "confidence": round(confidence, 4),
            "articles_per_day": round(articles_per_day, 2),
            "category": category,
        }

    async def update_source_frequency(
        self, source: Source, force: bool = False
    ) -> Source:
        """
        Update frequency metrics for a source.

        When the source has no measurable cadence yet (no dated articles in
        the last 90 days), a configurable prior is written instead of None
        (with the estimate's 0.0 confidence so measured vs assumed stays
        distinguishable in data). Without this fallback update_frequency
        stays NULL forever for history-less sources, which keeps
        calculate_quality_score() at NULL and turns the fetch scheduler's
        quality gate into a no-op (observed 2026-11-05: whole field dead,
        0/1729 non-NULL after months of operation).

        Args:
            source: Source instance
            force: Force recalculation

        Returns:
            Updated Source instance
        """
        from app.core.config import settings

        estimate = await self.estimate_update_frequency(source)

        hours = estimate["hours_between_updates"]
        if hours is None and settings.source_frequency_fallback_hours > 0:
            hours = settings.source_frequency_fallback_hours

        source.update_frequency = hours
        source.update_frequency_confidence = estimate["confidence"]

        return source

    async def get_staleness(self, source: Source) -> dict[str, Any]:
        """
        Check if a source has gone stale (stopped updating).

        Args:
            source: Source instance

        Returns:
            Dictionary with staleness info:
                - is_stale: Whether source appears stale
                - days_since_last_article: Days since last article
                - expected_interval: Expected interval based on history
                - staleness_ratio: Ratio of actual to expected interval
        """
        # Get most recent article
        result = await self.session.execute(
            select(Article.published_at)
            .where(Article.source_id == source.id)
            .order_by(Article.published_at.desc())
            .limit(1)
        )

        last_article = result.scalar_one_or_none()

        if not last_article:
            return {
                "is_stale": True,
                "days_since_last_article": None,
                "expected_interval": None,
                "staleness_ratio": None,
            }

        days_since = (utcnow_naive() - last_article).days

        # Get expected interval
        if source.update_frequency:
            expected_hours = source.update_frequency
            expected_days = expected_hours / 24.0
        else:
            # Default to 7 days if unknown
            expected_days = 7.0

        staleness_ratio = days_since / expected_days if expected_days > 0 else 0

        # Consider stale if 3x expected interval has passed
        is_stale = staleness_ratio >= 3.0

        return {
            "is_stale": is_stale,
            "days_since_last_article": days_since,
            "expected_interval": expected_days,
            "staleness_ratio": round(staleness_ratio, 2),
        }
