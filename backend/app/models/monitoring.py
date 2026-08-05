"""
Monitoring models for platform health snapshots and alerts.

Stores periodic health-check snapshots (one row per inspection cycle) and
alert records raised when any metric crosses its threshold. Used by the
monitoring dashboard and the global alert banner.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IntegerIDMixin


class MonitoringSnapshot(Base, IntegerIDMixin):
    """A single health-check snapshot taken by the monitoring task.

    One row is written every inspection cycle (default every 5 minutes).
    The ``metrics`` JSONB column stores the full result dict so the
    schema can evolve without frequent migrations.
    """

    __tablename__ = "monitoring_snapshots"

    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    overall_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="healthy",
        comment="healthy | degraded | down",
    )
    alarm_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )


class MonitoringAlert(Base, IntegerIDMixin):
    """An alert raised by the monitoring task.

    One active row per metric_key. De-duplicated so that repeated failures
    of the same metric only keep one active alert; it is resolved when the
    metric recovers.
    """

    __tablename__ = "monitoring_alerts"

    metric_key: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        index=True,
    )
    severity: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        comment="warning | critical",
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="active",
        index=True,
        comment="active | acknowledged | resolved",
    )
    message: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    def to_public_dict(self) -> dict:
        """Serialize to a JSON-safe dict for API responses."""
        return {
            "id": self.id,
            "metric_key": self.metric_key,
            "severity": self.severity,
            "message": self.message,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
        }
