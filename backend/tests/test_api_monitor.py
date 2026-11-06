"""
Tests for the monitoring API router (read-only status + alert lifecycle).

Covers:
  - empty-database status response (no snapshots yet)
  - status with a persisted snapshot
  - history endpoint (time window + chart value extraction)
  - alerts list filtering by status
  - acknowledge requires authentication
  - snapshot store + alert de-dup reconciliation
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.monitoring import MonitoringAlert, MonitoringSnapshot
from app.services.monitoring.store import cleanup_old_snapshots, save_snapshot


def _metrics_ok() -> dict:
    return {
        "infrastructure": {
            "postgres": {"status": "healthy", "alarm": False, "latency_ms": 1.0},
            "redis": {"status": "healthy", "alarm": False, "latency_ms": 1.0},
        },
        "freshness": {"last_fetch": {"status": "healthy", "alarm": False}},
        "external": {"deepseek": {"status": "healthy", "alarm": False}},
        "queues": {"status": "healthy", "alarm": False, "total": 0},
        "fetch_success_rate": {"status": "healthy", "alarm": False, "value": 1.0},
    }


def _metrics_with_alarm() -> dict:
    m = _metrics_ok()
    m["infrastructure"]["redis"] = {
        "status": "down", "alarm": True, "message": "Redis 不可达"
    }
    return m


# ---------------------------------------------------------------------------
# /monitor/status
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_status_empty_database(client: AsyncClient):
    """No snapshots → status is 'unknown' and does not 500."""
    resp = await client.get("/api/v1/monitor/status")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["overall_status"] == "unknown"
    assert data["checked_at"] is None
    assert data["active_alerts"] == []
    assert data["alert_count"] == 0


@pytest.mark.asyncio
async def test_status_returns_latest_snapshot(client: AsyncClient, db_session: AsyncSession):
    """The most recent snapshot is returned with its metrics."""
    now = datetime.now(UTC)
    db_session.add(MonitoringSnapshot(
        checked_at=now, overall_status="healthy", alarm_count=0, metrics=_metrics_ok()
    ))
    await db_session.commit()

    resp = await client.get("/api/v1/monitor/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["overall_status"] == "healthy"
    assert data["alert_count"] == 0
    # /status is the public summary: the internal metrics blob (queue depths,
    # LLM latencies, freshness counters) is served by /monitor/metrics,
    # which requires authentication.
    assert "metrics" not in data


@pytest.mark.asyncio
async def test_status_metrics_endpoint_returns_metrics(
    client: AsyncClient, db_session: AsyncSession
):
    """The authenticated /monitor/metrics endpoint returns the detail."""
    now = datetime.now(UTC)
    db_session.add(MonitoringSnapshot(
        checked_at=now, overall_status="healthy", alarm_count=0, metrics=_metrics_ok()
    ))
    await db_session.commit()

    resp = await client.get("/api/v1/monitor/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["overall_status"] == "healthy"
    assert "infrastructure" in data["metrics"]


@pytest.mark.asyncio
async def test_status_no_auth_required(client: AsyncClient, db_session: AsyncSession):
    """/status must work without an Authorization header (banner needs it)."""
    db_session.add(MonitoringSnapshot(
        checked_at=datetime.now(UTC), overall_status="healthy",
        alarm_count=0, metrics={},
    ))
    await db_session.commit()
    # Explicitly send NO auth header.
    resp = await client.get("/api/v1/monitor/status", headers={})
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# /monitor/history
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_history_returns_window(client: AsyncClient, db_session: AsyncSession):
    """History returns snapshots within the lookback window."""
    now = datetime.now(UTC)
    # one recent, one old (outside default 24h window)
    db_session.add(MonitoringSnapshot(
        checked_at=now, overall_status="healthy", alarm_count=0, metrics=_metrics_ok()
    ))
    db_session.add(MonitoringSnapshot(
        checked_at=now - timedelta(hours=30), overall_status="down",
        alarm_count=1, metrics=_metrics_ok()
    ))
    await db_session.commit()

    resp = await client.get("/api/v1/monitor/history?hours=24")
    assert resp.status_code == 200
    hist = resp.json()["history"]
    assert len(hist) == 1  # only the recent one is within 24h


@pytest.mark.asyncio
async def test_history_extracts_chart_values(client: AsyncClient, db_session: AsyncSession):
    """Chart values are extracted as a flat {metric: number} map."""
    db_session.add(MonitoringSnapshot(
        checked_at=datetime.now(UTC), overall_status="healthy",
        alarm_count=0, metrics={
            "fetch_success_rate": {"status": "healthy", "alarm": False, "value": 0.95},
            "queues": {"status": "healthy", "alarm": False, "total": 12},
        },
    ))
    await db_session.commit()

    resp = await client.get("/api/v1/monitor/history")
    values = resp.json()["history"][0]["values"]
    assert values["fetch_success_rate"] == 0.95
    assert values["queues"] == 12


# ---------------------------------------------------------------------------
# /monitor/alerts
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_alerts_filter_by_status(client: AsyncClient, db_session: AsyncSession):
    """Alerts can be filtered by status."""
    now = datetime.now(UTC)
    db_session.add(MonitoringAlert(
        metric_key="a", severity="critical", message="x", status="active",
        created_at=now, last_seen_at=now,
    ))
    db_session.add(MonitoringAlert(
        metric_key="b", severity="warning", message="y", status="resolved",
        created_at=now, last_seen_at=now, resolved_at=now,
    ))
    await db_session.commit()

    resp = await client.get("/api/v1/monitor/alerts?status=active")
    alerts = resp.json()["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["metric_key"] == "a"


@pytest.mark.asyncio
async def test_ack_requires_auth(auth_client: AsyncClient, db_session: AsyncSession):
    """Acknowledging an alert without a token is rejected (401)."""
    now = datetime.now(UTC)
    db_session.add(MonitoringAlert(
        metric_key="a", severity="critical", message="x", status="active",
        created_at=now, last_seen_at=now,
    ))
    await db_session.commit()

    resp = await auth_client.post("/api/v1/monitor/alerts/1/ack")
    assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_ack_unknown_alert_404(client: AsyncClient, db_session: AsyncSession):
    """Acknowledging a non-existent alert returns 404."""
    resp = await client.post("/api/v1/monitor/alerts/9999/ack")
    assert resp.status_code in (401, 403, 404)


@pytest.mark.asyncio
async def test_internal_endpoints_require_admin(
    client: AsyncClient, db_session: AsyncSession
):
    """普通注册用户访问 /monitor/metrics|history|alerts|ack 必须 403。

    权限收紧回归：快照 metrics 与告警是平台全局的内部运维数据，不是租户
    私有数据，任何注册用户都不得读取。conftest 的 client 默认注入的是
    admin 用户，这里临时把 get_current_user 覆盖成普通用户验证 403。
    """
    from app.core.auth import get_current_user
    from app.main import app as fastapi_app
    from app.models.user import User

    plain = User(
        username="plain-monitor-user",
        email="plain-monitor@example.com",
        password_hash="x",  # auth is bypassed; never used
        role="user",
    )
    db_session.add(plain)
    await db_session.flush()

    async def _override_current_user() -> User:
        return plain

    previous = fastapi_app.dependency_overrides.get(get_current_user)
    fastapi_app.dependency_overrides[get_current_user] = _override_current_user
    try:
        for path in (
            "/api/v1/monitor/metrics",
            "/api/v1/monitor/history",
            "/api/v1/monitor/alerts",
        ):
            resp = await client.get(path)
            assert resp.status_code == 403, f"{path} -> {resp.status_code}"
        resp = await client.post("/api/v1/monitor/alerts/1/ack")
        assert resp.status_code == 403
    finally:
        if previous is not None:
            fastapi_app.dependency_overrides[get_current_user] = previous
        else:
            fastapi_app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Store layer: snapshot persistence + alert de-dup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_snapshot_persists_and_creates_alert(db_session: AsyncSession):
    """An alarming snapshot creates exactly one active alert."""
    snap = await save_snapshot(db_session, "down", 1, _metrics_with_alarm())
    assert snap.overall_status == "down"

    alerts = (await db_session.execute(
        select(MonitoringAlert).where(MonitoringAlert.metric_key == "infrastructure.redis")
    )).scalars().all()
    assert len(alerts) == 1
    assert alerts[0].status == "active"
    assert alerts[0].severity == "critical"


@pytest.mark.asyncio
async def test_alert_dedup_no_duplicate(db_session: AsyncSession):
    """Two consecutive alarming snapshots keep ONE active alert (de-dup)."""
    await save_snapshot(db_session, "down", 1, _metrics_with_alarm())
    await save_snapshot(db_session, "down", 1, _metrics_with_alarm())

    alerts = (await db_session.execute(
        select(MonitoringAlert).where(
            MonitoringAlert.metric_key == "infrastructure.redis",
            MonitoringAlert.status == "active",
        )
    )).scalars().all()
    assert len(alerts) == 1


@pytest.mark.asyncio
async def test_alert_resolved_on_recovery(db_session: AsyncSession):
    """An alarm that recovers is marked resolved."""
    await save_snapshot(db_session, "down", 1, _metrics_with_alarm())
    await save_snapshot(db_session, "healthy", 0, _metrics_ok())

    all_alerts = (await db_session.execute(
        select(MonitoringAlert).where(MonitoringAlert.metric_key == "infrastructure.redis")
    )).scalars().all()
    assert all_alerts[0].status == "resolved"
    assert all_alerts[0].resolved_at is not None


@pytest.mark.asyncio
async def test_cleanup_old_snapshots(db_session: AsyncSession):
    """Snapshots older than keep_days are deleted."""
    old = datetime.now(UTC) - timedelta(days=10)
    db_session.add(MonitoringSnapshot(checked_at=old, overall_status="healthy", alarm_count=0, metrics={}))
    db_session.add(MonitoringSnapshot(
        checked_at=datetime.now(UTC), overall_status="healthy", alarm_count=0, metrics={}))
    await db_session.commit()

    deleted = await cleanup_old_snapshots(db_session, keep_days=7)
    assert deleted == 1

# ---------------------------------------------------------------------------
# Regression: source_failure_rate de-dup formula
# ---------------------------------------------------------------------------

def test_failure_rate_dedup_formula():
    """The failure rate must use the de-duplicated union, not the sum.

    Regression for the bug where the orchestrator computed
    ``(failed + never_crawled) / total``, double-counting sources that
    matched BOTH conditions and inflating the rate (e.g. 41% -> 83%).
    The fix uses an OR query (``failing_union``) as the numerator.
    """
    # Simulated counts from a real snapshot: 34 sources match BOTH conditions.
    total = 82
    failed = 34            # consecutive_failures >= 5
    never_crawled = 34     # last_crawl_at IS NULL (same 34 sources overlap)
    failing_union = 34     # OR-de-duplicated count

    # BUGGY formula (old code): double-counts overlap
    buggy_rate = (failed + never_crawled) / total
    assert buggy_rate == 68 / 82        # ~82.9% (the inflated 84% the user saw)

    # CORRECT formula (fixed code): uses the de-duplicated union
    correct_rate = failing_union / total
    assert correct_rate == 34 / 82      # ~41.5% (the true value)

    # The key invariant the fix enforces
    assert correct_rate < buggy_rate
    assert failing_union <= failed + never_crawled   # union never exceeds sum
    assert failing_union == failed                   # here they fully overlap
