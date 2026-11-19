"""
FetchTask model for tracking content fetch operations.

Represents scheduled and executed tasks for fetching content from sources.
"""
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class FetchTask(Base, IntegerIDMixin, TimestampMixin):
    """
    FetchTask model for tracking content fetch operations.

    Attributes:
        id: Serial primary key
        source_id: Foreign key to sources table
        task_type: Type of fetch task (full, incremental, discovery)
        status: Task status (pending, running, completed, failed, cancelled)
        priority: Task priority for queue ordering (0-10, higher is more urgent)
        scheduled_at: When the task was scheduled to run
        started_at: When the task actually started
        completed_at: When the task completed
        articles_fetched: Number of articles successfully fetched
        articles_failed: Number of articles that failed to fetch
        error_message: Error message if task failed
        retry_count: Number of retry attempts
        max_retries: Maximum allowed retries
        metadata: Additional task metadata as JSON
        result_summary: Summary of task results as JSON

        created_at: Timestamp when task was created
        updated_at: Timestamp when task was last updated
    """

    __tablename__ = "fetch_tasks"

    # Foreign keys
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    # 遗漏修复 (2026-06-30): GET /api/v1/tasks?domain_id=N 需要 domain_id 列
    domain_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("domains.id", ondelete="SET NULL"),
        nullable=True,
    )

    dispatch_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, unique=True
    )

    # Task configuration
    task_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="incremental",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=5,
    )

    # Timing
    scheduled_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    # Results
    articles_fetched: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    articles_failed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Retry configuration
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    max_retries: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
    )
    # ``backoff_seconds`` was removed on 2026-10-28: the retry delay is
    # fixed in the worker, the column was never written (0 non-NULL rows)
    # and nothing outside the ORM mapping ever read it.

    # Metadata (attribute renamed from `metadata` to avoid SQLAlchemy reserved name)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata",
        JSON,
        nullable=True,
    )
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Relationship
    source = relationship(
        "Source",
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
        Index("ix_fetch_tasks_status_priority", "status", "priority"),
        Index("ix_fetch_tasks_scheduled_at", "scheduled_at"),
        Index("ix_fetch_tasks_source_status", "source_id", "status"),
        # admin 仪表盘/监控的 1h/24h 窗口与卡死任务扫描全部按 created_at 过滤
        Index("ix_fetch_tasks_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<FetchTask(id={self.id}, source_id={self.source_id}, status='{self.status}', task_type='{self.task_type}')>"

    def is_pending(self) -> bool:
        """Check if task is pending."""
        return self.status == "pending"

    def is_running(self) -> bool:
        """Check if task is currently running."""
        return self.status == "running"

    def is_completed(self) -> bool:
        """Check if task completed successfully."""
        return self.status == "completed"

    def is_failed(self) -> bool:
        """Check if task failed."""
        return self.status == "failed"

    def can_retry(self) -> bool:
        """Check if task can be retried."""
        return self.retry_count < self.max_retries

    def should_run_now(self) -> bool:
        """Check if task should run now (pending and scheduled time passed)."""
        if not self.is_pending():
            return False
        if self.scheduled_at is None:
            return True
        return datetime.now(UTC).replace(tzinfo=None) >= self.scheduled_at

    def calculate_duration(self) -> float | None:
        """
        Calculate task duration in seconds.

        Returns:
            Duration in seconds, or None if task hasn't completed
        """
        if self.started_at is None or self.completed_at is None:
            return None
        delta = self.completed_at - self.started_at
        return delta.total_seconds()

    def record_start(self) -> None:
        """Record task start time and update status."""
        self.started_at = datetime.now(UTC).replace(tzinfo=None)
        self.status = "running"

    def record_completion(
        self,
        success: bool,
        articles_fetched: int = 0,
        articles_failed: int = 0,
        error_message: str | None = None,
    ) -> None:
        """
        Record task completion.

        Args:
            success: Whether task completed successfully
            articles_fetched: Number of articles successfully fetched
            articles_failed: Number of articles that failed
            error_message: Optional error message
        """
        self.completed_at = datetime.now(UTC).replace(tzinfo=None)
        self.articles_fetched = articles_fetched
        self.articles_failed = articles_failed
        self.error_message = error_message
        self.status = "completed" if success else "failed"

    def record_retry(self) -> None:
        """
        Record a retry attempt.

        The ``backoff_seconds`` argument was removed on 2026-10-28 together
        with the column of the same name: the retry delay is fixed in the
        worker, so the value was stored but never read.
        """
        self.retry_count += 1
        self.status = "pending"
