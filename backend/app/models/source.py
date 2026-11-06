"""
Source model for information source tracking.

Represents RSS feeds, blogs, news sites, and other information sources.
"""
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class Source(Base, IntegerIDMixin, TimestampMixin):
    """
    Source model for tracking information sources.

    Attributes:
        id: Serial primary key
        domain_id: Foreign key to domains table
        name: Source name
        url: Main URL of the source
        rss_url: RSS feed URL (if applicable)
        source_type: Type of source (rss, blog, news, social, academic)
        authority_score: Authority/reliability score (0-100)
        authority_samples: Number of samples used for authority calculation
        authority_confidence: Confidence in authority score (0-1)
        update_frequency: Expected update frequency in hours
        update_frequency_confidence: Confidence in frequency estimate (0-1)
        originality_score: Originality score (0-1)
        originality_confidence: Confidence in originality score (0-1)
        impact_score: Impact/influence score (0-1)
        impact_confidence: Confidence in impact score (0-1)
        quality_score: Overall quality score (aggregated, 0-1)
        last_crawl_at: Last successful crawl timestamp
        last_fetch_at: Last fetch attempt timestamp
        crawl_success_rate: Success rate of crawls (0-1)
        consecutive_failures: Number of consecutive failed crawls
        is_active: Whether the source is actively crawled
        discovery_method: How the source was discovered
        discovery_metadata: Additional discovery information
        discovery_confidence: Confidence in discovery quality (0-1)
        status: Source status (active, inactive, suspended, deleted)
        created_at: Timestamp when source was created
        updated_at: Timestamp when source was last updated
    """

    # 熔断隔离策略
    SUSPEND_FAILURE_THRESHOLD = 5     # 连续失败 N 次后熔断隔离
    SUSPEND_COOLDOWN_HOURS = 24 * 7   # 隔离冷却期：7 天后自动重试恢复

    __tablename__ = "sources"

    user_id: Mapped[str | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        comment="Owner user ID; null for legacy/shared rows",
    )

    # Foreign keys
    domain_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("domains.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Basic information
    name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    rss_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )
    fetch_strategy: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="rss",
    )
    source_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="rss",
    )

    # 采集节奏覆盖（分钟）。NULL = 按策略默认（rss 每小时 / 其他每天一次）。
    # 时效敏感源（如政府政策栏目页）设较小值（政策源 60），
    # 调度器在 fetch_tasks._schedule_fetch_async / _source_fetch_due 消费。
    fetch_interval_minutes: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # Authority scoring
    authority_score: Mapped[float] = mapped_column(
        Float,
        nullable=True,
    )
    authority_samples: Mapped[int] = mapped_column(
        Integer,
        default=0,
    )
    authority_confidence: Mapped[float] = mapped_column(
        Float,
        nullable=True,
    )

    # Update frequency
    update_frequency: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    update_frequency_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # Originality scoring
    originality_score: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    originality_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # Impact scoring
    impact_score: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    impact_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # Overall quality
    quality_score: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # Operational metrics
    last_crawl_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )
    last_fetch_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )
    crawl_success_rate: Mapped[float] = mapped_column(
        Float,
        default=0.0,
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer,
        default=0,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
    )

    # Discovery information
    discovery_method: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    discovery_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    discovery_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # Status
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
    )

    # Relationships
    domain = relationship(
        "Domain",
        back_populates="sources",
        lazy="selectin",
    )
    articles = relationship(
        "Article",
        back_populates="source",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    links = relationship(
        "SourceLink",
        back_populates="source",
        foreign_keys="SourceLink.source_id",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    # Indexes
    __table_args__ = (
        Index("ix_sources_name", "name"),
        Index("ix_sources_source_type", "source_type"),
        Index("ix_sources_quality_score", "quality_score"),
        Index("ix_sources_is_active_status", "is_active", "status"),
        Index("ix_sources_url", "url"),
        # 调度器冷却过滤与陈旧源扫描按 last_fetch_at 过滤/排序
        Index("ix_sources_last_fetch_at", "last_fetch_at"),
    )

    def __repr__(self) -> str:
        return f"<Source(id={self.id}, name='{self.name}', url='{self.url}', status='{self.status}')>"

    def is_healthy(self) -> bool:
        """Check if source is healthy for crawling.

        suspended (熔断隔离) 的源在冷却期到期后视为可重试，返回 True。
        """
        if not self.is_active:
            return False
        if self.status == "active":
            return self.consecutive_failures < self.SUSPEND_FAILURE_THRESHOLD
        if self.status == "suspended":
            return self._suspend_cooldown_expired()
        return False

    def _suspend_cooldown_expired(self) -> bool:
        """熔断隔离是否已过冷却期 (可重新尝试)。"""
        if self.last_fetch_at is None:
            return True
        from datetime import timedelta
        # DB 列存 naive UTC，统一用 naive 比较，避免 aware/naive TypeError。
        now_naive = datetime.now(UTC).replace(tzinfo=None)
        return now_naive >= (
            self.last_fetch_at + timedelta(hours=self.SUSPEND_COOLDOWN_HOURS)
        )

    def calculate_quality_score(self) -> float | None:
        """
        Calculate overall quality score from sub-scores.

        Weights (4 dimensions, sum=1.00):
            authority   0.30   - domain reputation, author credibility
            originality 0.25   - unique content vs other sources
            impact      0.25   - social/engagement signals
            frequency   0.20   - update cadence reliability

        Returns:
            Aggregated quality score (0-1), or ``None`` when any dimension is
            still missing (= not fully evaluated yet).

            Returning ``None`` -- not ``0.0`` -- for incomplete evaluations is
            load-bearing: the fetch scheduler's quality gate lets NULL
            sources through (``quality_score IS NULL OR >= threshold``, give
            new sources a chance) but blocks scored ones. A missing dimension
            used to collapse to 0.0, which silently turned "not fully
            evaluated" into "evaluated and terrible" -- and since
            ``update_frequency`` depends on 90 days of published articles,
            one evaluate pass was enough to zero the whole live crawl pool
            and stall all fetching (observed 2026-11-05: 93 live sources,
            all dimensions set except frequency, all quality_score=0,
            sources_queued=0 for 3 hours).
        """
        if None in (
            self.authority_score,
            self.originality_score,
            self.impact_score,
            self.update_frequency,
        ):
            return None

        # Normalize authority score from 0-100 to 0-1
        normalized_authority = self.authority_score / 100.0

        # Normalize update_frequency: target = 24h ideal, decay = exp(-hours/72)
        # (every 24h -> 0.72, every 72h -> 0.37, every 168h -> 0.10)
        try:
            # 上方 ``None in (...)`` 守卫已保证 update_frequency 非空，
            # cast 仅为类型收窄，不改变运行时行为。
            freq_hours = float(cast(float, self.update_frequency))
            import math
            frequency_score = max(0.0, min(1.0, math.exp(-freq_hours / 72.0)))
        except (TypeError, ValueError):
            frequency_score = 0.0

        # Weighted average across 4 dimensions (sum = 1.00)
        # originality_score / impact_score 的非空性同样由上方守卫保证。
        quality = (
            normalized_authority * 0.30
            + cast(float, self.originality_score) * 0.25
            + cast(float, self.impact_score) * 0.25
            + frequency_score * 0.20
        )

        return round(quality, 4)

    def record_crawl_result(self, success: bool) -> None:
        """
        Record a crawl attempt result.

        Args:
            success: Whether the crawl was successful
        """
        self.last_fetch_at = datetime.now(UTC).replace(tzinfo=None)

        if success:
            self.last_crawl_at = datetime.now(UTC).replace(tzinfo=None)
            self.consecutive_failures = 0
            # 任意一次成功即恢复为 active (从 suspended 恢复)
            if self.status == "suspended":
                self.status = "active"
        else:
            self.consecutive_failures += 1
            # 达到阈值则熔断隔离，移出采集池，等冷却期自动重试
            if (
                self.consecutive_failures >= self.SUSPEND_FAILURE_THRESHOLD
                and self.status != "suspended"
            ):
                self.status = "suspended"

        # Update success rate (exponential moving average)
        alpha = 0.1
        new_value = 1.0 if success else 0.0
        if self.crawl_success_rate == 0.0:
            self.crawl_success_rate = new_value
        else:
            self.crawl_success_rate = (
                alpha * new_value
                + (1 - alpha) * self.crawl_success_rate
            )
