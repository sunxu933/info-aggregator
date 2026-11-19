"""
Source manager for CRUD operations on information sources.

Provides high-level operations for managing sources throughout their lifecycle.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)


class SourceManager:
    """
    Manager for source CRUD operations.

    Handles source lifecycle including creation, updates, deactivation,
    and bulk operations.
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the source manager.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    async def add_source(self, source_data: dict[str, Any]) -> Source:
        """
        Add a new information source.

        Args:
            source_data: Dictionary containing source fields:
                - name: Source name (required)
                - url: Main URL (required)
                - rss_url: RSS feed URL (optional)
                - source_type: Type of source (rss, blog, news, social, academic)
                - domain_id: Associated domain ID (optional)
                - discovery_method: How the source was discovered (optional)

        Returns:
            Created Source instance

        Raises:
            ValueError: If required fields are missing
        """
        required_fields = ["name", "url"]
        missing = [field for field in required_fields if field not in source_data]
        if missing:
            raise ValueError(f"Missing required fields: {missing}")

        # Validate URL format
        url = source_data["url"]
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"Invalid URL format: {url}")

        # Check for duplicate URL
        existing = await self.session.execute(
            select(Source).where(
                Source.url == url,
                Source.domain_id == source_data.get("domain_id"),
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError(f"Source with URL {url} already exists")

        source = Source(
            name=source_data["name"],
            url=url,
            rss_url=source_data.get("rss_url"),
            source_type=source_data.get("source_type", "rss"),
            domain_id=source_data.get("domain_id"),
            user_id=source_data.get("user_id"),
            fetch_strategy=source_data.get("fetch_strategy", "rss"),
            discovery_method=source_data.get("discovery_method"),
            discovery_metadata=source_data.get("discovery_metadata"),
            discovery_confidence=source_data.get("discovery_confidence"),
            status=source_data.get("status", "active"),
            is_active=source_data.get("is_active", True),
        )

        self.session.add(source)
        await self.session.flush()

        self._logger.info(f"Added new source: {source.name} (ID: {source.id})")
        return source

    async def update_source(self, source_id: int, updates: dict[str, Any]) -> Source:
        """
        Update an existing source.

        Args:
            source_id: Source ID to update
            updates: Dictionary of fields to update

        Returns:
            Updated Source instance

        Raises:
            ValueError: If source not found
        """
        source = await self.get_by_id(source_id)
        if not source:
            raise ValueError(f"Source {source_id} not found")

        # Track changes for logging
        changes: dict[str, Any] = {}

        for field, value in updates.items():
            if hasattr(source, field):
                old_value = getattr(source, field)
                if old_value != value:
                    setattr(source, field, value)
                    changes[field] = {"old": old_value, "new": value}
            else:
                self._logger.warning(f"Invalid field for Source: {field}")

        source.updated_at = datetime.now(UTC)

        if changes:
            self._logger.info(f"Updated source {source_id}: {changes}")

        await self.session.flush()
        return source

    async def deactivate_source(self, source_id: int) -> bool:
        """
        Deactivate a source (stop crawling).

        Args:
            source_id: Source ID to deactivate

        Returns:
            True if deactivated successfully
        """
        result = await self.session.execute(
            update(Source)
            .where(Source.id == source_id)
            .values(is_active=False, status="inactive", updated_at=datetime.now(UTC))
        )

        # 类型存根的 Result 上没有 rowcount；运行时是 CursorResult，该属性恒为 int
        rowcount: int = result.rowcount  # type: ignore[attr-defined]
        success = rowcount > 0
        if success:
            self._logger.info(f"Deactivated source {source_id}")
        else:
            self._logger.warning(f"Failed to deactivate source {source_id}")

        return success

    async def get_by_id(self, source_id: int) -> Source | None:
        """
        Get a source by ID.

        Args:
            source_id: Source ID

        Returns:
            Source instance or None
        """
        result = await self.session.execute(
            select(Source).where(Source.id == source_id)
        )
        return result.scalar_one_or_none()

    async def get_sources_by_domain(
        self,
        domain_id: int,
        status: str | None = "active",
        is_active: bool | None = None,
        limit: int | None = None,
    ) -> list[Source]:
        """
        Get all sources for a specific domain.

        Args:
            domain_id: Domain ID
            status: Filter by status (default: "active"; None = 不过滤)
            is_active: Filter by active status (optional)
            limit: Maximum number of results (optional)

        Returns:
            List of Source instances
        """
        query = select(Source).where(Source.domain_id == domain_id)

        if status:
            query = query.where(Source.status == status)

        if is_active is not None:
            query = query.where(Source.is_active == is_active)

        query = query.order_by(Source.quality_score.desc())

        if limit:
            query = query.limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def bulk_update_status(
        self, source_ids: list[int], status: str
    ) -> int:
        """
        Bulk update status for multiple sources.

        Args:
            source_ids: List of source IDs to update
            status: New status value

        Returns:
            Number of sources updated
        """
        if not source_ids:
            return 0

        result = await self.session.execute(
            update(Source)
            .where(Source.id.in_(source_ids))
            .values(status=status, updated_at=datetime.now(UTC))
        )

        # 类型存根的 Result 上没有 rowcount；运行时是 CursorResult，该属性恒为 int
        count: int = result.rowcount  # type: ignore[attr-defined]
        self._logger.info(f"Bulk updated {count} sources to status '{status}'")
        return count

    async def calculate_all_quality_scores(self, domain_id: int) -> dict[str, Any]:
        """
        Recalculate quality scores for all sources in a domain.

        This updates the quality_score field for each source based on
        its 4 sub-scores (authority, originality, impact, frequency).

        Args:
            domain_id: Domain ID

        Returns:
            Dictionary with statistics:
                - total: Total number of sources
                - updated: Number of sources updated
                - failed: Number of sources that couldn't be calculated
                - average_quality: Average quality score
        """
        from app.services.source_management.evaluators import (
            AuthorityEvaluator,
            FrequencyEvaluator,
            InfluenceEvaluator,
            OriginalityEvaluator,
        )

        sources = await self.get_sources_by_domain(domain_id, status=None)

        stats = {
            "total": len(sources),
            "updated": 0,
            "failed": 0,
            "average_quality": 0.0,
        }

        quality_scores: list[float] = []

        authority_eval = AuthorityEvaluator(self.session)
        originality_eval = OriginalityEvaluator(self.session)
        influence_eval = InfluenceEvaluator(self.session)
        frequency_eval = FrequencyEvaluator(self.session)

        for source in sources:
            try:
                # Calculate each sub-score
                authority = await authority_eval.calculate_authority_score(source)
                originality = await originality_eval.calculate_originality_score(
                    source
                )
                influence = await influence_eval.calculate_influence_score(source)

                # Update source with new scores
                source.authority_score = authority * 100  # Convert 0-1 to 0-100
                source.originality_score = originality
                source.impact_score = influence

                # Frequency metrics — updates source.update_frequency (hours)
                await frequency_eval.update_source_frequency(source)

                # Calculate overall quality (4-dim weighted: authority 0.30,
                # originality 0.25, impact 0.25, frequency 0.20). None means
                # "not fully evaluated yet" (e.g. update_frequency needs
                # publishing history) -- stored as NULL, not 0.0.
                quality = source.calculate_quality_score()
                source.quality_score = quality

                if quality is not None:
                    quality_scores.append(quality)
                stats["updated"] += 1

            except Exception as e:
                self._logger.error(
                    f"Failed to calculate quality score for source {source.id}: {e}"
                )
                stats["failed"] += 1

        # Calculate average
        if quality_scores:
            stats["average_quality"] = sum(quality_scores) / len(quality_scores)

        await self.session.flush()

        self._logger.info(
            f"Quality score calculation complete for domain {domain_id}: {stats}"
        )

        return stats

    async def get_healthy_sources(
        self, domain_id: int | None = None, limit: int = 100
    ) -> list[Source]:
        """
        Get sources that are healthy for crawling.

        A9: 健康过滤在 SQL 层完成，limit 作用于**过滤后**的结果集。
        旧实现先 limit N 再在 Python 侧 is_healthy() 过滤 —— 头部堆着
        大量 suspended 源时返回数远小于 limit。

        SQL 条件与 ``Source.is_healthy()``（models/source.py）语义严格
        对齐：
        - is_active 必须为真；
        - status == "active"：consecutive_failures < SUSPEND_FAILURE_THRESHOLD；
        - status == "suspended"：熔断冷却期已过（last_fetch_at 为空，或
          now >= last_fetch_at + SUSPEND_COOLDOWN_HOURS）视为可重试；
        - 其他 status 一律不健康。

        Args:
            domain_id: Optional domain filter
            limit: Maximum number of results

        Returns:
            List of healthy Source instances
        """
        # sources.last_fetch_at 存 naive UTC（见 app/utils/timeutils.py 的列约定），
        # 比较基准也用 naive UTC，避免 aware/naive 混比 TypeError。
        cooldown_cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            hours=Source.SUSPEND_COOLDOWN_HOURS
        )

        query = select(Source).where(
            Source.is_active.is_(True),
            or_(
                # active：连续失败未达熔断阈值
                and_(
                    Source.status == "active",
                    Source.consecutive_failures < Source.SUSPEND_FAILURE_THRESHOLD,
                ),
                # suspended：冷却期已过 → 可重试（与 is_healthy 一致）
                and_(
                    Source.status == "suspended",
                    or_(
                        Source.last_fetch_at.is_(None),
                        Source.last_fetch_at <= cooldown_cutoff,
                    ),
                ),
            ),
        )

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        # limit 在健康过滤之后生效
        query = query.order_by(Source.quality_score.desc()).limit(limit)

        result = await self.session.execute(query)
        sources = list(result.scalars().all())

        # 防御性兜底：SQL 条件应与 is_healthy() 完全等价，这里保留一层
        # Python 侧校验，防止两处语义将来漂移时放行不健康源。
        # （正常路径下 SQL 已过滤，此过滤为空操作，不会让返回数低于 limit。）
        return [s for s in sources if s.is_healthy()]

    async def record_fetch_attempt(
        self, source_id: int, success: bool, error_message: str | None = None
    ) -> None:
        """
        Record a fetch attempt for a source.

        Args:
            source_id: Source ID
            success: Whether the fetch was successful
            error_message: Optional error message
        """
        source = await self.get_by_id(source_id)
        if not source:
            self._logger.warning(f"Source {source_id} not found for fetch record")
            return

        source.record_crawl_result(success)

        if error_message:
            # Could store error in metadata or separate error table
            self._logger.debug(f"Source {source_id} fetch error: {error_message}")

        await self.session.flush()

    async def get_sources_by_quality_range(
        self,
        min_quality: float = 0.0,
        max_quality: float = 1.0,
        domain_id: int | None = None,
        limit: int | None = None,
    ) -> list[Source]:
        """
        Get sources within a quality score range.

        Args:
            min_quality: Minimum quality score
            max_quality: Maximum quality score
            domain_id: Optional domain filter
            limit: Maximum number of results

        Returns:
            List of Source instances
        """
        query = select(Source).where(
            Source.quality_score >= min_quality,
            Source.quality_score <= max_quality,
            Source.is_active,
        )

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        query = query.order_by(Source.quality_score.desc())

        if limit:
            query = query.limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def count_by_status(self, domain_id: int | None = None) -> dict[str, int]:
        """
        Count sources by status.

        Args:
            domain_id: Optional domain filter

        Returns:
            Dictionary mapping status to count
        """
        from sqlalchemy import func

        query = select(Source.status, func.count(Source.id))

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        query = query.group_by(Source.status)

        result = await self.session.execute(query)
        # Row[tuple[str, int]] 运行时按 tuple 解包给 dict()；类型上是 Row，cast 收窄
        return dict(cast("list[tuple[str, int]]", result.all()))
