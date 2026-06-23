"""
Tests for FetchTask model.

Covers status checks, retry logic, scheduling, duration calculation,
and state transition methods.
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.source import Source


@pytest.fixture
async def source_with_domain(db_session: AsyncSession):
    """Create a domain and source for fetch task tests."""
    domain = Domain(name="FetchTaskDomain", status="active")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="FetchTaskSource",
        url="https://fetch-test.com",
        source_type="rss",
        status="active",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    return source


@pytest.mark.unit
class TestFetchTaskStatusChecks:
    """Test FetchTask status check methods."""

    async def test_is_pending(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test is_pending returns True for pending status."""
        task = FetchTask(source_id=source_with_domain.id, status="pending")
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.is_pending() is True
        assert task.is_running() is False
        assert task.is_completed() is False
        assert task.is_failed() is False

    async def test_is_running(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test is_running returns True for running status."""
        task = FetchTask(source_id=source_with_domain.id, status="running")
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.is_running() is True
        assert task.is_pending() is False

    async def test_is_completed(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test is_completed returns True for completed status."""
        task = FetchTask(source_id=source_with_domain.id, status="completed")
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.is_completed() is True

    async def test_is_failed(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test is_failed returns True for failed status."""
        task = FetchTask(source_id=source_with_domain.id, status="failed")
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.is_failed() is True


@pytest.mark.unit
class TestFetchTaskRetry:
    """Test FetchTask retry logic."""

    async def test_can_retry_below_max(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test can_retry returns True when retry_count < max_retries."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="failed",
            retry_count=1,
            max_retries=3,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.can_retry() is True

    async def test_can_retry_at_max(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test can_retry returns False when retry_count >= max_retries."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="failed",
            retry_count=3,
            max_retries=3,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.can_retry() is False

    async def test_can_retry_zero_retries(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test can_retry returns True when no retries attempted."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            retry_count=0,
            max_retries=3,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.can_retry() is True

    async def test_record_retry(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test record_retry increments count and resets status."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="failed",
            retry_count=1,
            max_retries=3,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        task.record_retry(backoff_seconds=30)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.retry_count == 2
        assert task.status == "pending"
        assert task.backoff_seconds == 30

    async def test_record_retry_without_backoff(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test record_retry without backoff_seconds."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="failed",
            retry_count=0,
            max_retries=3,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        task.record_retry()
        await db_session.commit()
        await db_session.refresh(task)

        assert task.retry_count == 1
        assert task.backoff_seconds is None
        assert task.status == "pending"


@pytest.mark.unit
class TestFetchTaskScheduling:
    """Test FetchTask scheduling logic."""

    async def test_should_run_now_pending_no_schedule(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test should_run_now returns True for pending task with no schedule."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            scheduled_at=None,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.should_run_now() is True

    async def test_should_run_now_past_schedule(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test should_run_now returns True when scheduled time has passed."""
        past_time = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            scheduled_at=past_time,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.should_run_now() is True

    async def test_should_run_now_future_schedule(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test should_run_now returns False when scheduled time is in future."""
        future_time = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            scheduled_at=future_time,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.should_run_now() is False

    async def test_should_run_now_not_pending(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test should_run_now returns False for non-pending task."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="running",
            scheduled_at=None,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.should_run_now() is False


@pytest.mark.unit
class TestFetchTaskDuration:
    """Test FetchTask duration calculation."""

    async def test_calculate_duration_completed(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test calculate_duration returns seconds for completed task."""
        now = datetime.now(UTC).replace(tzinfo=None)
        task = FetchTask(
            source_id=source_with_domain.id,
            status="completed",
            started_at=now - timedelta(seconds=45),
            completed_at=now,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        duration = task.calculate_duration()
        assert duration is not None
        assert 44.0 <= duration <= 46.0

    async def test_calculate_duration_not_completed(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test calculate_duration returns None for incomplete task."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="running",
            started_at=datetime.now(UTC).replace(tzinfo=None),
            completed_at=None,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.calculate_duration() is None

    async def test_calculate_duration_no_start_time(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test calculate_duration returns None when no start time."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            started_at=None,
            completed_at=None,
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.calculate_duration() is None


@pytest.mark.unit
class TestFetchTaskStateTransitions:
    """Test FetchTask state transition methods."""

    async def test_record_start(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test record_start sets started_at and status to running."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        before = datetime.now(UTC).replace(tzinfo=None)
        task.record_start()
        await db_session.commit()
        await db_session.refresh(task)

        assert task.status == "running"
        assert task.started_at is not None

    async def test_record_completion_success(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test record_completion with success."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="running",
            started_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        task.record_completion(
            success=True,
            articles_fetched=10,
            articles_failed=1,
        )
        await db_session.commit()
        await db_session.refresh(task)

        assert task.status == "completed"
        assert task.completed_at is not None
        assert task.articles_fetched == 10
        assert task.articles_failed == 1
        assert task.error_message is None

    async def test_record_completion_failure(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test record_completion with failure."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="running",
            started_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        task.record_completion(
            success=False,
            articles_fetched=0,
            articles_failed=5,
            error_message="Connection timeout",
        )
        await db_session.commit()
        await db_session.refresh(task)

        assert task.status == "failed"
        assert task.completed_at is not None
        assert task.articles_fetched == 0
        assert task.articles_failed == 5
        assert task.error_message == "Connection timeout"

    async def test_record_completion_default_values(
        self, db_session: AsyncSession, source_with_domain
    ) -> None:
        """Test record_completion with default values."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="running",
            started_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        task.record_completion(success=True)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.status == "completed"
        assert task.articles_fetched == 0
        assert task.articles_failed == 0
        assert task.error_message is None


@pytest.mark.unit
class TestFetchTaskRepr:
    """Test FetchTask string representation."""

    async def test_repr(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test __repr__ includes key fields."""
        task = FetchTask(
            source_id=source_with_domain.id,
            status="pending",
            task_type="incremental",
        )
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        repr_str = repr(task)
        assert "FetchTask" in repr_str
        assert "pending" in repr_str
        assert "incremental" in repr_str


@pytest.mark.unit
class TestFetchTaskDefaults:
    """Test FetchTask default values."""

    async def test_default_values(self, db_session: AsyncSession, source_with_domain) -> None:
        """Test that default field values are set correctly."""
        task = FetchTask(source_id=source_with_domain.id)
        db_session.add(task)
        await db_session.commit()
        await db_session.refresh(task)

        assert task.task_type == "incremental"
        assert task.status == "pending"
        assert task.priority == 5
        assert task.articles_fetched == 0
        assert task.articles_failed == 0
        assert task.retry_count == 0
        assert task.max_retries == 3
        assert task.error_message is None
        assert task.backoff_seconds is None
        assert task.extra_metadata is None
        assert task.result_summary is None
