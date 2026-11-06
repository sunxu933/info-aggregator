"""
Persistence layer for monitoring snapshots and de-duplicated alerts.

The orchestrator calls :func:`save_snapshot` with the aggregated metrics dict.
This module writes the snapshot row and reconciles the alert table:

  - a metric that just raised an alarm  -> ensure one ACTIVE alert row
  - a metric that was alarming but now  -> mark its alert RESOLVED
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.monitoring import MonitoringAlert, MonitoringSnapshot


def _severity(status: str) -> str:
    """Map a component status to an alert severity (only used when alarm=True)."""
    return "critical" if status == "down" else "warning"


def _flatten(metrics: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Flatten the nested metrics dict into ``{metric_key: result}``.

    Infrastructure/freshness metrics are nested one level deep, e.g.
    ``{"infrastructure": {"postgres": {...}, "redis": {...}}}``.
    Business metrics sit at top level, e.g. ``{"fetch_success_rate": {...}}``.
    """
    flat: dict[str, dict[str, Any]] = {}
    nested_groups = ("infrastructure", "freshness", "external")
    for group in nested_groups:
        sub = metrics.get(group)
        if isinstance(sub, dict):
            for k, v in sub.items():
                if isinstance(v, dict):
                    flat[f"{group}.{k}"] = v
    for k, v in metrics.items():
        if k in nested_groups:
            continue
        if isinstance(v, dict):
            flat[k] = v
    return flat


async def save_snapshot(
    db: AsyncSession,
    overall_status: str,
    alarm_count: int,
    metrics: dict[str, Any],
    now: datetime | None = None,
) -> MonitoringSnapshot:
    """Persist a snapshot and reconcile alerts, return the snapshot row."""
    now = now or datetime.now(UTC)

    snapshot = MonitoringSnapshot(
        checked_at=now,
        overall_status=overall_status,
        alarm_count=alarm_count,
        metrics=metrics,
    )
    db.add(snapshot)
    await db.flush()

    await _reconcile_alerts(db, metrics, now)
    await db.commit()
    return snapshot


async def _reconcile_alerts(
    db: AsyncSession, metrics: dict[str, Any], now: datetime
) -> None:
    """Ensure one active alert per alarming metric; resolve recovered ones."""
    flat = _flatten(metrics)

    # Index existing active alerts by metric_key.
    result = await db.execute(
        select(MonitoringAlert).where(MonitoringAlert.status.in_(["active", "acknowledged"]))
    )
    existing: dict[str, MonitoringAlert] = {a.metric_key: a for a in result.scalars()}

    alarming_now: set[str] = set()

    for key, res in flat.items():
        if not isinstance(res, dict) or not res.get("alarm"):
            continue
        alarming_now.add(key)
        severity = _severity(res.get("status", "down"))
        message = res.get("message") or f"{key} 异常"
        existing_alert = existing.get(key)
        if existing_alert:
            # Update message/severity and bump last_seen.
            existing_alert.severity = severity
            existing_alert.message = message
            existing_alert.last_seen_at = now
        else:
            db.add(MonitoringAlert(
                metric_key=key,
                severity=severity,
                message=message,
                status="active",
                created_at=now,
                last_seen_at=now,
            ))

    # Resolve alerts whose metric has recovered.
    recovered = set(existing.keys()) - alarming_now
    if recovered:
        await db.execute(
            update(MonitoringAlert)
            .where(MonitoringAlert.metric_key.in_(recovered))
            .where(MonitoringAlert.status.in_(["active", "acknowledged"]))
            .values(status="resolved", resolved_at=now)
        )


async def cleanup_old_snapshots(db: AsyncSession, keep_days: int = 7) -> int:
    """Delete snapshots older than ``keep_days``; return deleted count."""
    from sqlalchemy import delete
    cutoff = datetime.now(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    cutoff = cutoff.replace(day=cutoff.day - keep_days) if cutoff.day > keep_days else cutoff
    # Simpler: compute via timedelta directly.
    from datetime import timedelta
    cutoff = datetime.now(UTC) - timedelta(days=keep_days)
    result = await db.execute(
        delete(MonitoringSnapshot).where(MonitoringSnapshot.checked_at < cutoff)
    )
    await db.commit()
    # 类型存根的 Result 上没有 rowcount；运行时是 CursorResult，该属性恒为 int
    rowcount: int = result.rowcount  # type: ignore[attr-defined]
    return rowcount or 0
