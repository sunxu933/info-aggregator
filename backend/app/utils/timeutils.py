"""Time helpers shared across the backend.

The database uses two column conventions (see P1-1 diagnosis 2026-11-05):

- ``TimestampMixin`` columns (``created_at`` / ``updated_at``) and the
  monitoring tables are ``timestamptz``. asyncpg round-trips those as
  tz-aware datetimes, and a *naive* bind parameter is interpreted in the
  session timezone (Asia/Shanghai on this deployment) -- so every compare
  against them must use an aware ``datetime.now(UTC)``.
- Operational columns such as ``articles.fetched_at``, ``articles.published_at``,
  ``sources.last_fetch_at``, ``fetch_tasks.scheduled_at`` and
  ``source_discoveries.last_checked`` are ``timestamp without time zone``
  holding naive UTC. Writes and python-side arithmetic against them must
  use :func:`utcnow_naive`.
"""

from datetime import UTC, datetime


def utcnow_naive() -> datetime:
    """Current UTC time as a naive datetime (for timestamp-without-tz columns)."""
    return datetime.now(UTC).replace(tzinfo=None)
