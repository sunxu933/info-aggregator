"""Monitoring API router.

Read-only endpoints that expose platform health snapshots and alerts for the
monitoring dashboard. Snapshots/alerts are platform-global internal
operational data, so every endpoint except the public ``/status`` summary
requires an administrator.
"""
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.db.base import get_db
from app.models.monitoring import MonitoringAlert, MonitoringSnapshot
from app.models.user import User

if TYPE_CHECKING:
    from typing import Any

router = APIRouter(prefix="/monitor", tags=["monitor"])


async def require_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """要求管理员身份。

    /metrics、/history、/alerts 暴露的是平台内部运维指标与告警（队列深度、
    LLM 延迟等，平台全局而非租户私有），任何注册用户都不得读取；ack 同理。
    与 ack 原有的内联 role 检查同一方案：get_current_user + role 校验 403。
    """
    if current_user.role != "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return current_user


@router.get("/status")
async def get_monitor_status(session: AsyncSession = Depends(get_db)) -> "dict[str, Any]":
    """Return a public health summary plus the active alerts.

    This endpoint intentionally stays unauthenticated so the global alert
    banner can render without a session. It therefore returns **only** the
    summary: the raw ``metrics`` blob (queue depths, LLM provider latencies,
    freshness counters) is internal operational data and used to be served
    to anonymous callers. Use ``GET /monitor/metrics`` for the details --
    that one requires authentication.
    """
    snap = await session.scalar(
        select(MonitoringSnapshot).order_by(desc(MonitoringSnapshot.checked_at)).limit(1)
    )
    active_alerts = await session.scalars(
        select(MonitoringAlert)
        .where(MonitoringAlert.status == "active")
        .order_by(desc(MonitoringAlert.last_seen_at))
    )
    alerts = [a.to_public_dict() for a in active_alerts]
    if snap is None:
        return {
            "overall_status": "unknown",
            "checked_at": None,
            "active_alerts": alerts,
            "alert_count": len(alerts),
            "next_check_in_s": None,
        }
    return {
        "overall_status": snap.overall_status,
        "checked_at": snap.checked_at.isoformat() if snap.checked_at else None,
        "active_alerts": alerts,
        "alert_count": len(alerts),
    }


@router.get("/metrics")
async def get_monitor_metrics(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_user),
) -> "dict[str, Any]":
    """Return the latest snapshot including the full internal metrics blob.

    Requires an administrator -- the metrics blob is internal operational data.
    """
    snap = await session.scalar(
        select(MonitoringSnapshot).order_by(desc(MonitoringSnapshot.checked_at)).limit(1)
    )
    if snap is None:
        return {
            "overall_status": "unknown",
            "checked_at": None,
            "metrics": {},
        }
    return {
        "overall_status": snap.overall_status,
        "checked_at": snap.checked_at.isoformat() if snap.checked_at else None,
        "metrics": snap.metrics,
    }


@router.get("/history")
async def get_monitor_history(
    metric: str | None = Query(None, description="Filter to a single metric key"),
    hours: int = Query(24, ge=1, le=168, description="Lookback window in hours"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_user),
) -> "dict[str, Any]":
    """Return historical snapshots for trend charts (default last 24h).

    Requires an administrator (internal operational data).
    """
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    rows = await session.scalars(
        select(MonitoringSnapshot)
        .where(MonitoringSnapshot.checked_at >= cutoff)
        .order_by(MonitoringSnapshot.checked_at)
    )
    history = []
    for snap in rows:
        # 显式 dict[str, Any]：字面量推断会把 entry 钉死成 str/int/None 形状，
        # 后续 "values" 键（dict 值）会报 assignment 不兼容。
        entry: dict[str, Any] = {
            "checked_at": snap.checked_at.isoformat() if snap.checked_at else None,
            "overall_status": snap.overall_status,
            "alarm_count": snap.alarm_count,
        }
        metrics = snap.metrics or {}
        # Extract a flat value map for charting.
        entry["values"] = _extract_chart_values(metrics, metric)
        history.append(entry)
    return {"history": history, "hours": hours}


@router.get("/alerts")
async def get_alerts(
    status_filter: str | None = Query(None, alias="status", description="active|acknowledged|resolved"),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_user),
) -> "dict[str, Any]":
    """Return alert records, optionally filtered by status.

    Requires an administrator (alerts are platform-global internal data).
    """
    q = select(MonitoringAlert).order_by(desc(MonitoringAlert.last_seen_at)).limit(limit)
    if status_filter:
        q = q.where(MonitoringAlert.status == status_filter)
    rows = await session.scalars(q)
    return {"alerts": [a.to_public_dict() for a in rows]}


@router.post("/alerts/{alert_id}/ack")
async def acknowledge_alert(
    alert_id: int,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_user),
) -> "dict[str, Any]":
    """Acknowledge (silence) an active alert. Requires an administrator.

    Monitoring alerts are platform-global (they are not owned by a tenant),
    so any logged-in user must not be able to silence them.
    """
    alert = await session.get(MonitoringAlert, alert_id)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Alert not found")
    alert.status = "acknowledged"
    await session.commit()
    return {"success": True, "alert": alert.to_public_dict()}


def _extract_chart_values(metrics: dict, metric_filter: str | None) -> dict:
    """Pull a flat {metric_key: numeric_value} map from a snapshot for charts."""
    values: dict[str, float] = {}

    def walk(node: "Any", prefix: str = "") -> None:
        if isinstance(node, dict):
            if "status" in node and "alarm" in node:
                # Leaf metric. Prefer a representative numeric value.
                for cand in ("value", "latency_ms", "total", "last_consume_age_s",
                             "last_fetch_age_min", "last_score_age_min"):
                    if cand in node and isinstance(node[cand], (int, float)):
                        key = prefix.rstrip(".")
                        values[key] = node[cand]
                        break
            else:
                for k, v in node.items():
                    if k.startswith("_"):
                        continue
                    walk(v, prefix + k + ".")

    walk(metrics)
    if metric_filter:
        values = {k: v for k, v in values.items() if metric_filter in k}
    return values
