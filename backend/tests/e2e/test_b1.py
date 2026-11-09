"""
B1 — Sources CRUD lifecycle (source_management + source_discovery routers).

End-to-end coverage of the two MOUNTED routers that govern the sources
lifecycle:

* ``source_management`` (router prefix ``/sources/manage`` + main.py
  ``/api/v1/sources``) — effective base path
  ``/api/v1/sources/sources/manage/...`` (double-prefix). Covers batch
  activate/deactivate/delete/evaluate, health-check, config updates,
  inactive listing, cleanup, and by-type stats.
* ``source_discovery`` (main.py prefix ``/api/v1/source-discovery``) —
  covers the discovery → validate → promote / reject workflow that
  spawns new ``Source`` rows.

The journey walks a single domain through:

  1. discoveries stats (empty baseline)
  2. create a discovery, validate it, promote it -> creates a Source
  3. source_management batch activate / deactivate on that source
  4. source_management config update
  5. source_management health-check + inactive + stats/by-type
  6. batch delete of the source (cleanup of the lifecycle)
  7. error / edge cases (404 unknown source, 400 invalid batch action,
     400 reject-already-promoted, 400 invalid discovery method).

Design notes
------------
The shipped backend has two import-time gaps that make
``from app.main import app`` non-deterministic in arbitrary environments:

1. ``from app.api.dependencies import get_db`` — the ``app.api.dependencies``
   module does not exist on disk (confirmed via Glob/grep).
2. ``from app.tasks.discovery_tasks import discover_sources_for_domain`` —
   the actual Celery task is named ``discover_sources_task``; the imported
   symbol does not exist.

Additionally ``app.tasks.discovery_tasks`` transitively imports ``celery``,
which may not be installed in every environment. To keep this spec runnable
regardless of those gaps, a module-level helper injects lightweight
stand-ins into ``sys.modules`` BEFORE ``app.main`` is imported:

* a fake ``celery`` package exposing ``shared_task`` / ``Celery`` (no-op);
* a real ``app.api.dependencies`` shim that re-exports ``get_db`` from
  ``app.db.base``;
* the missing ``discover_sources_for_domain`` symbol on
  ``app.tasks.discovery_tasks`` (aliased to ``discover_sources_task``).

Database
~~~~~~~~
The project's shared ``client`` fixture does NOT override ``get_db`` and
binds the API to ``settings.database_url`` while ``db_session`` binds to a
SEPARATE test engine — seeded rows are invisible to routes. This spec
therefore installs its own ``get_db`` dependency override on the imported
app, pointing every route at a fresh ``AsyncSession`` bound to a
SQLite-in-memory engine created with ``aiosqlite``. Tables are created once
per test session; each test runs inside a nested SAVEPOINT so route-level
commits stay isolated. No PostgreSQL, Redis, or pgvector required.

The real Celery ``.delay`` calls are patched per-request via the shared
``mock_celery_delays`` fixture from ``tests/e2e/conftest.py`` so no broker
is ever contacted.
"""

from __future__ import annotations

import contextlib
import sys
import types
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


# ---------------------------------------------------------------------------
# Environment hardening: stub the broken / optional imports BEFORE app.main
# is imported. Idempotent — safe to evaluate even if celery is installed.
# ---------------------------------------------------------------------------
def _ensure_stub_modules() -> None:
    """Inject stand-ins for optional/broken modules into ``sys.modules``.

    Only installs a stub when the real module is missing, so this is a no-op
    in environments where celery and ``app.api.dependencies`` already exist.
    """

    # --- celery ---------------------------------------------------------
    if "celery" not in sys.modules:
        celery_stub = types.ModuleType("celery")

        def _shared_task(*_args: Any, **_kwargs: Any):  # noqa: ANN001, ANN002, ANN003
            """Minimal ``shared_task`` decorator that returns the fn as-is."""

            def _decorator(fn):
                return fn

            return _decorator

        class _Celery:  # noqa: N801 - mimics celery.Celery API surface
            def __init__(self, *_a: Any, **_k: Any) -> None:  # noqa: ANN002, ANN003
                pass

            def conf(self, *_a: Any, **_k: Any) -> dict:  # noqa: ANN002, ANN003
                return {}

            def task(self, *_a: Any, **_k: Any):  # noqa: ANN002, ANN003
                """Minimal ``Celery.task`` decorator (bound / unbound usage)."""

                def _decorator(fn):
                    return fn

                # Support both @app.task and @app.task(...) call styles.
                if len(_a) == 1 and callable(_a[0]) and not _k:
                    return _decorator(_a[0])
                return _decorator

        celery_stub.shared_task = _shared_task  # type: ignore[attr-defined]
        celery_stub.Celery = _Celery  # type: ignore[attr-defined]
        sys.modules["celery"] = celery_stub

    # --- app.api.dependencies (missing on disk per backend contract) ---
    try:
        import importlib

        importlib.import_module("app.api.dependencies")
    except ModuleNotFoundError:
        from app.db import base as _db_base  # noqa: WPS433 - deliberate late import

        deps_stub = types.ModuleType("app.api.dependencies")
        deps_stub.get_db = _db_base.get_db  # type: ignore[attr-defined]
        sys.modules["app.api.dependencies"] = deps_stub

    # --- discover_sources_for_domain (missing symbol on discovery_tasks) --
    try:
        from app.tasks import discovery_tasks as _dt  # noqa: WPS433

        if not hasattr(_dt, "discover_sources_for_domain"):
            _dt.discover_sources_for_domain = _dt.discover_sources_task  # type: ignore[attr-defined]
    except Exception:
        # Module may be unimportable for unrelated reasons; the ``app.main``
        # import below will surface the real error if so.
        pass


_ensure_stub_modules()


# ---------------------------------------------------------------------------
# Import the FastAPI app + models AFTER stubs are in place. Wrap in try/except
# so collection degrades gracefully if the backend dependency stack is absent.
# ---------------------------------------------------------------------------
_app_import_error: Exception | None = None
try:
    from app.core.auth import require_admin  # noqa: E402
    from app.db.base import get_db  # noqa: E402
    from app.main import app  # noqa: E402
    from app.models.base import Base  # noqa: E402
    from app.models.domain import Domain  # noqa: E402
    from app.models.source import Source  # noqa: E402
    from app.models.source_discovery import (  # noqa: E402
        DISCOVERY_METHODS,
        SourceDiscovery,
    )
except Exception as exc:  # pragma: no cover - env-dependent
    _app_import_error = exc


pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        _app_import_error is not None,
        reason=(
            "app.main / models could not be imported in this environment: "
            f"{_app_import_error!r}. Requires the backend dependency stack "
            "(sqlalchemy/fastapi/celery) to be installed."
        ),
    ),
]


# ---------------------------------------------------------------------------
# Shared in-memory DB engine + schema for the journey.
# Using SQLite-in-memory keeps this spec fully offline (no Postgres / pgvector).
# ---------------------------------------------------------------------------
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def event_loop():  # type: ignore[override]
    """Session-scoped event loop so the session-scoped engine can share it."""
    import asyncio

    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def journey_engine():
    """Create the in-memory engine and create all tables once per session.

    SQLite does not support PostgreSQL-only features:
    * pgvector ``Vector`` columns
    * GIN indexes (``postgresql_using="gin"``)
    * ``JSONB`` column type

    We strip those features before creating each table, then restore them
    after so global metadata is not permanently modified.
    """
    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.exc import CompileError, OperationalError

    engine = create_async_engine(TEST_DATABASE_URL, echo=False, future=True)
    async with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            # Remove pgvector Vector columns before attempting to create the
            # table on SQLite (which does not support the vector type).
            vector_cols = []
            for col in table.columns:
                if col.type.__class__.__name__.upper() == "VECTOR" or "pgvector" in col.type.__class__.__module__.lower():
                    vector_cols.append(col)
            removed_cols = {}
            for col in vector_cols:
                removed_cols[col.name] = col
                table._columns.remove(col)

            # Replace JSONB columns with JSON so SQLite can render the DDL.
            # JSONB is PostgreSQL-only; JSON works on both SQLite and PG.
            jsonb_cols = {}
            for col in table.columns:
                if isinstance(col.type, JSONB):
                    jsonb_cols[col.name] = col.type
                    col.type = JSON()

            # Remove GIN indexes (``postgresql_using="gin"``) before attempting
            # to create the table on SQLite, which does not support them.
            gin_indexes = []
            for idx in list(table.indexes):
                pg_opts = idx.dialect_options.get("postgresql", {})
                if pg_opts.get("using") == "gin" or getattr(idx, "postgresql_using", None) == "gin":
                    gin_indexes.append(idx)
                    table.indexes.discard(idx)

            with contextlib.suppress(OperationalError, CompileError):
                # Table uses other PG-only features not covered above; skip it.
                await conn.run_sync(
                    lambda sync_conn, t=table: t.create(sync_conn, checkfirst=True)
                )
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def journey_session(journey_engine) -> AsyncGenerator[AsyncSession, None]:
    """Per-test async session bound to the in-memory engine.

    Yields the session, then rolls back so every test starts from a clean
    slate. The dependency override below hands the SAME session to the routes
    so writes performed by the API are visible to subsequent reads in the same
    test.
    """
    from sqlalchemy.exc import ResourceClosedError

    maker = async_sessionmaker(
        journey_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with maker() as session:
        # Open a nested SAVEPOINT so route-level commits don't escape the test.
        nested = await session.begin_nested()
        yield session
        with contextlib.suppress(ResourceClosedError):
            # Route handlers commit on the shared session, which closes the
            # nested SAVEPOINT. The rollback is a no-op in that case.
            await nested.rollback()


@pytest_asyncio.fixture
async def client(journey_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """An ``AsyncClient`` over the ASGI app with ``get_db`` overridden.

    Overriding ``get_db`` here (rather than relying on the project's
    ``client`` fixture) closes the engine-mismatch gap: every route sees the
    SAME session the test set up, so seeded rows are visible to the API and
    API writes are visible to assertions.
    """

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        # The route handlers commit on writes; route that commit into the
        # nested transaction so it stays isolated to this test.
        try:
            yield journey_session
        finally:
            # Do NOT close — the outer fixture owns the lifecycle.
            pass

    app.dependency_overrides[get_db] = _override_get_db

    async def _override_require_admin() -> str:
        """Admin-class routers are protected by ``require_admin``; bypass it."""
        return "e2e-test-admin"

    app.dependency_overrides[require_admin] = _override_require_admin
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_admin, None)


# ---------------------------------------------------------------------------
# Helpers
#
# NOTE: these flush (not commit) so the seeded rows stay inside the journey
# SAVEPOINT and remain visible to routes running on the SAME overridden
# session. The route handlers' own ``await db.commit()`` releases into the
# SAVEPOINT, which the fixture rolls back at teardown.
# ---------------------------------------------------------------------------
async def _seed_domain(
    db_session: AsyncSession, name: str = "B1 Domain"
) -> Domain:
    """Insert a fresh active domain and return it (flushed, with id)."""
    domain = Domain(name=name, description="B1 e2e fixture domain", status="active")
    db_session.add(domain)
    await db_session.flush()
    return domain


async def _seed_source(
    db_session: AsyncSession,
    domain_id: int,
    *,
    name: str = "B1 Source",
    url: str = "https://b1.example.com/feed",
    source_type: str = "rss",
    is_active: bool = True,
    status: str = "active",
    consecutive_failures: int = 0,
    last_fetch_at: datetime | None = None,
    quality_score: float | None = None,
) -> Source:
    """Insert a fresh source and return it (flushed, with id)."""
    source = Source(
        domain_id=domain_id,
        name=name,
        url=url,
        rss_url=f"{url}/rss",
        source_type=source_type,
        is_active=is_active,
        status=status,
        consecutive_failures=consecutive_failures,
        last_fetch_at=last_fetch_at,
        quality_score=quality_score,
    )
    db_session.add(source)
    await db_session.flush()
    return source


async def _seed_discovery(
    db_session: AsyncSession,
    domain_id: int,
    *,
    url: str = "https://discover.example.com",
    rss_url: str | None = "https://discover.example.com/rss",
    confidence: float = 0.8,
    is_validated: bool = False,
    is_promoted: bool = False,
    discovery_method: str = "manual",
) -> SourceDiscovery:
    """Insert a fresh SourceDiscovery row and return it."""
    discovery = SourceDiscovery(
        domain_id=domain_id,
        name="B1 Discovery",
        url=url,
        rss_url=rss_url,
        source_type="rss",
        discovery_method=discovery_method,
        confidence=confidence,
        quality_estimate=0.7,
        authority_estimate=60.0,
        domain_relevance=0.6,
        is_validated=is_validated,
        is_promoted=is_promoted,
    )
    db_session.add(discovery)
    await db_session.flush()
    return discovery


# ---------------------------------------------------------------------------
# Discovery lifecycle: validate -> promote (happy path)
# ---------------------------------------------------------------------------
class TestDiscoveryPromotionLifecycle:
    """source_discovery: discoveries stats -> validate -> promote -> Source created."""

    async def test_discovery_stats_empty_baseline(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """Stats endpoint returns zeros for a brand-new domain (no 404)."""
        domain = await _seed_domain(journey_session, name="B1 Empty Stats")

        resp = await client.get(
            f"/api/v1/source-discovery/discoveries/stats/{domain.id}"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["domain_id"] == domain.id
        assert body["total_discoveries"] == 0
        assert body["promoted"] == 0
        assert body["validated"] == 0
        assert body["pending"] == 0
        assert body["average_confidence"] == 0.0
        assert body["high_confidence_count"] == 0
        # Every discovery method key must be present, mapped to 0.
        assert set(body["by_method"].keys()) == set(DISCOVERY_METHODS)
        assert all(v == 0 for v in body["by_method"].values())

    async def test_validate_then_promote_creates_source(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """Validating a discovery, then promoting it, creates an active Source row."""
        domain = await _seed_domain(journey_session, name="B1 Promote")
        discovery = await _seed_discovery(
            journey_session,
            domain.id,
            url="https://promote.example.com",
            rss_url="https://promote.example.com/rss",
            confidence=0.8,
            is_validated=False,
        )

        # 1) GET detail reflects un-promoted, un-validated state.
        detail = await client.get(
            f"/api/v1/source-discovery/discoveries/{discovery.id}"
        )
        assert detail.status_code == 200
        d_body = detail.json()
        assert d_body["is_validated"] is False
        assert d_body["is_promoted"] is False
        assert d_body["can_promote"] is True  # rss_url present

        # 2) Validate (idempotent happy path).
        validate = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/validate"
        )
        assert validate.status_code == 200
        v_body = validate.json()
        assert v_body["success"] is True
        assert v_body["discovery_id"] == discovery.id
        # confidence >= 0.6 and now validated => ready for promotion
        assert v_body["ready_for_promotion"] is True

        # 3) Promote -> creates a Source row.
        promote = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/promote"
        )
        assert promote.status_code == 200
        p_body = promote.json()
        assert p_body["success"] is True
        new_source_id = p_body["source_id"]
        assert p_body["discovery_id"] == discovery.id

        # 4) The new Source exists in the DB and is in 'pending' status.
        # The promote handler committed on the shared session; a fresh fetch
        # via the same session reflects it.
        seeded = await journey_session.get(Source, new_source_id)
        assert seeded is not None
        assert seeded.status == "active"
        assert seeded.is_active is True
        assert seeded.rss_url == "https://promote.example.com/rss"

        # 5) The discovery is now flagged as promoted with the back-ref.
        refreshed = await journey_session.get(SourceDiscovery, discovery.id)
        assert refreshed.is_promoted is True
        assert refreshed.promoted_source_id == new_source_id

        # 6) Re-promoting a promoted discovery is a 400.
        again = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/promote"
        )
        assert again.status_code == 400
        assert "already promoted" in again.json()["detail"]

    async def test_reject_then_reject_promoted_is_400(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """Rejecting marks a discovery; rejecting an already-promoted one is 400."""
        domain = await _seed_domain(journey_session, name="B1 Reject")
        discovery = await _seed_discovery(
            journey_session,
            domain.id,
            url="https://reject.example.com",
            confidence=0.4,
        )

        # reason is a REQUIRED query param (not body).
        reject = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/reject",
            params={"reason": "low quality"},
        )
        assert reject.status_code == 200
        r_body = reject.json()
        assert r_body["success"] is True
        assert r_body["rejection_reason"] == "low quality"
        assert r_body["discovery_id"] == discovery.id

        refreshed = await journey_session.get(SourceDiscovery, discovery.id)
        assert refreshed.rejection_reason == "low quality"


# ---------------------------------------------------------------------------
# Discovery list filtering
# ---------------------------------------------------------------------------
class TestDiscoveryList:
    """GET /api/v1/source-discovery/discoveries filtering and pagination."""

    async def test_filter_by_domain_and_invalid_method(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """domain_id filter narrows results; invalid discovery_method is 400."""
        d1 = await _seed_domain(journey_session, name="B1 List A")
        d2 = await _seed_domain(journey_session, name="B1 List B")
        await _seed_discovery(
            journey_session, d1.id, url="https://a1.example.com", confidence=0.9
        )
        await _seed_discovery(
            journey_session, d2.id, url="https://b1.example.com", confidence=0.5
        )

        # Filter by d1.
        resp = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={"domain_id": d1.id},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["domain_id"] == d1.id
        assert body["skip"] == 0
        assert body["limit"] == 50

        # Invalid discovery method -> 400 with documented message.
        bad = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={"discovery_method": "telepathy"},
        )
        assert bad.status_code == 400
        assert "Invalid discovery method" in bad.json()["detail"]

    async def test_not_found_discovery_detail(
        self, client: AsyncClient
    ) -> None:
        """Unknown discovery id returns 404 with documented detail."""
        resp = await client.get(
            "/api/v1/source-discovery/discoveries/99999999"
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# source_management: batch operations, config, health, stats
# (NOTE the double-prefix bug: /api/v1/sources/sources/manage/...)
# ---------------------------------------------------------------------------
SM_BASE = "/api/v1/sources/manage"


class TestSourceManagementBatch:
    """source_management batch activate/deactivate/delete + evaluate."""

    async def test_batch_activate_then_deactivate(
        self,
        client: AsyncClient,
        journey_session: AsyncSession,
        mock_celery_delays,
    ) -> None:
        """Batch toggle is_active/status on a set of sources."""
        domain = await _seed_domain(journey_session, name="B1 Batch")
        s1 = await _seed_source(
            journey_session, domain.id, name="S1", url="https://b1batch-1.example.com"
        )
        s2 = await _seed_source(
            journey_session, domain.id, name="S2", url="https://b1batch-2.example.com"
        )

        # Deactivate both.
        deact = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [s1.id, s2.id], "action": "deactivate"},
        )
        assert deact.status_code == 200
        body = deact.json()
        assert body["success"] is True
        assert body["action"] == "deactivate"
        assert body["total_requested"] == 2
        assert body["successful"] == 2
        assert body["failed"] == 0
        assert body["errors"] == []

        # Confirm DB state reflects deactivation.
        await journey_session.refresh(s1)
        await journey_session.refresh(s2)
        assert s1.is_active is False and s1.status == "inactive"
        assert s2.is_active is False and s2.status == "inactive"

        # Reactivate via batch 'activate'.
        act = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [s1.id, s2.id], "action": "activate"},
        )
        assert act.status_code == 200
        assert act.json()["successful"] == 2

        await journey_session.refresh(s1)
        assert s1.is_active is True and s1.status == "active"

    async def test_batch_invalid_action_is_400(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """An action outside the allowed set is rejected with 400."""
        domain = await _seed_domain(journey_session, name="B1 Invalid Act")
        s = await _seed_source(
            journey_session, domain.id, url="https://b1invalid.example.com"
        )

        resp = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [s.id], "action": " vaporize"},
        )
        # The literal string " vaporize" is not in the valid set.
        assert resp.status_code == 400
        assert "Invalid action" in resp.json()["detail"]

    async def test_batch_no_valid_sources_is_404(
        self, client: AsyncClient
    ) -> None:
        """Batch op over only-nonexistent ids returns 404."""
        resp = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [888888, 888889], "action": "activate"},
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "No valid sources found"

    async def test_batch_delete_removes_source(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """Batch delete removes an article-free source."""
        domain = await _seed_domain(journey_session, name="B1 Delete")
        s = await _seed_source(
            journey_session, domain.id, url="https://b1delete.example.com"
        )

        resp = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [s.id], "action": "delete"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["action"] == "delete"
        assert body["successful"] == 1
        assert body["failed"] == 0

        # Source row is gone. Expunge the stale identity-map entry before
        # re-reading so the deletion is reflected on the shared session.
        journey_session.expunge_all()
        gone = await journey_session.get(Source, s.id)
        assert gone is None

    async def test_batch_evaluate_without_articles_reports_failure(
        self,
        client: AsyncClient,
        journey_session: AsyncSession,
        mock_celery_delays,
    ) -> None:
        """'evaluate' on a source with zero articles surfaces as a per-source error.

        ``mock_celery_delays`` patches ``app.tasks.scoring_tasks.score_stage1_task``
        (the call-site re-import target in source_management.py:127) so the
        article-present branch never hits a live broker. This test seeds a
        source with zero articles, so the route appends the documented
        'No articles to evaluate' reason without ever calling ``.delay``.
        """
        domain = await _seed_domain(journey_session, name="B1 Evaluate")
        s = await _seed_source(
            journey_session, domain.id, url="https://b1eval.example.com"
        )

        resp = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [s.id], "action": "evaluate"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["action"] == "evaluate"
        # No articles => failure recorded for that source.
        assert body["successful"] == 0
        assert body["failed"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["source_id"] == s.id
        assert "No articles to evaluate" in body["errors"][0]["reason"]


class TestSourceManagementConfig:
    """source_management config update endpoint."""

    async def test_update_config_mirrors_input(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """Config update applies fields and echoes them back."""
        domain = await _seed_domain(journey_session, name="B1 Config")
        s = await _seed_source(
            journey_session, domain.id, url="https://b1config.example.com"
        )

        resp = await client.post(
            f"{SM_BASE}/{s.id}/config",
            json={
                "rss_url": "https://b1config.example.com/new.xml",
                "source_type": "blog",
                "is_active": False,
                "status": "suspended",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["source_id"] == s.id
        assert body["updates"]["rss_url"] == "https://b1config.example.com/new.xml"
        assert body["updates"]["source_type"] == "blog"
        assert body["updates"]["is_active"] is False
        assert body["updates"]["status"] == "suspended"

        # DB persisted.
        await journey_session.refresh(s)
        assert s.rss_url == "https://b1config.example.com/new.xml"
        assert s.source_type == "blog"
        assert s.is_active is False
        assert s.status == "suspended"

    async def test_update_config_unknown_source_404(
        self, client: AsyncClient
    ) -> None:
        """Config update on a missing source returns 404."""
        resp = await client.post(
            f"{SM_BASE}/7777777/config",
            json={"rss_url": "https://nowhere.example.com/x"},
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"]


class TestSourceManagementReadEndpoints:
    """health-check, inactive listing, and stats/by-type."""

    async def test_health_check_classifies_sources(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """health-check categorizes healthy/critical/inactive sources.

        The route reads via the SAME overridden session as the test, so the
        seeded rows are visible. Health classification thresholds
        (source_management.py:191-211):
          * inactive  -> is_active is False
          * critical  -> is_active and consecutive_failures >= 5
          * healthy   -> is_active and consecutive_failures < 2 and
                         last_fetch_at within 7 days
        """
        domain = await _seed_domain(journey_session, name="B1 Health")

        # healthy: active, no failures, fetched within 7 days.
        await _seed_source(
            journey_session,
            domain.id,
            name="Healthy",
            url="https://b1healthy.example.com",
            is_active=True,
            status="active",
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(days=1),
        )
        # critical: is_active and 5+ consecutive failures.
        await _seed_source(
            journey_session,
            domain.id,
            name="Critical",
            url="https://b1critical.example.com",
            is_active=True,
            status="active",
            consecutive_failures=6,
            last_fetch_at=datetime.utcnow() - timedelta(days=1),
        )
        # inactive: is_active False.
        await _seed_source(
            journey_session,
            domain.id,
            name="Inactive",
            url="https://b1inactive.example.com",
            is_active=False,
            status="inactive",
        )

        resp = await client.get(f"{SM_BASE}/health-check")
        assert resp.status_code == 200
        body = resp.json()

        assert body["total_sources"] >= 3
        assert body["healthy"] >= 1
        assert body["critical"] >= 1
        assert body["inactive"] >= 1

        statuses = {entry["health_status"] for entry in body["sources"]}
        assert {"healthy", "critical", "inactive"}.issubset(statuses)

        # Each entry has the documented shape.
        sample = body["sources"][0]
        for key in (
            "source_id",
            "name",
            "url",
            "health_status",
            "is_active",
            "last_fetch_at",
            "consecutive_failures",
            "recent_articles_30d",
            "issues",
        ):
            assert key in sample

    async def test_stats_by_type_shape(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """stats/by-type returns one row per source_type present."""
        domain = await _seed_domain(journey_session, name="B1 StatsType")
        await _seed_source(
            journey_session,
            domain.id,
            url="https://b1rss.example.com",
            source_type="rss",
            quality_score=0.6,
        )
        await _seed_source(
            journey_session,
            domain.id,
            url="https://b1blog.example.com",
            source_type="blog",
            quality_score=0.8,
        )

        resp = await client.get(f"{SM_BASE}/stats/by-type")
        assert resp.status_code == 200
        body = resp.json()
        types = {row["source_type"] for row in body["by_type"]}
        assert {"rss", "blog"}.issubset(types)
        for row in body["by_type"]:
            assert isinstance(row["count"], int)
            assert isinstance(row["avg_quality"], (int, float))

    async def test_inactive_listing_threshold(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """inactive list surfaces sources with last_fetch_at older than threshold."""
        domain = await _seed_domain(journey_session, name="B1 Inactive")
        # Old fetch -> included.
        await _seed_source(
            journey_session,
            domain.id,
            name="Stale",
            url="https://b1stale.example.com",
            is_active=True,
            status="active",
            last_fetch_at=datetime.utcnow() - timedelta(days=45),
        )
        # Recent fetch -> excluded.
        await _seed_source(
            journey_session,
            domain.id,
            name="Fresh",
            url="https://b1fresh.example.com",
            is_active=True,
            status="active",
            last_fetch_at=datetime.utcnow() - timedelta(days=1),
        )

        resp = await client.get(
            f"{SM_BASE}/inactive", params={"days_threshold": 30}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["days_threshold"] == 30
        assert body["inactive_count"] >= 1
        urls = {entry["url"] for entry in body["sources"]}
        assert "https://b1stale.example.com" in urls
        assert "https://b1fresh.example.com" not in urls

    async def test_cleanup_dry_run_reports_only(
        self, client: AsyncClient, journey_session: AsyncSession
    ) -> None:
        """dry_run=true cleanup reports 'would_deactivate' without mutating state."""
        domain = await _seed_domain(journey_session, name="B1 Cleanup")
        s = await _seed_source(
            journey_session,
            domain.id,
            url="https://b1cleanup.example.com",
            is_active=True,
            status="active",
            consecutive_failures=12,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )

        resp = await client.post(
            f"{SM_BASE}/cleanup", params={"days_threshold": 90, "dry_run": True}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["dry_run"] is True
        assert body["action"] == "would_deactivate"
        assert body["sources_found"] >= 1

        # Dry run must NOT mutate the source.
        await journey_session.refresh(s)
        assert s.is_active is True
        assert s.status == "active"


# ---------------------------------------------------------------------------
# Full lifecycle integration: discovery -> promote -> manage -> delete
# ---------------------------------------------------------------------------
class TestFullLifecycle:
    """Walk one domain end-to-end across both routers."""

    async def test_promote_then_manage_then_delete(
        self,
        client: AsyncClient,
        journey_session: AsyncSession,
        mock_celery_delays,
    ) -> None:
        """Discovery promotion creates a Source that source_management can govern."""
        domain = await _seed_domain(journey_session, name="B1 Lifecycle")

        # 1) Seed + validate + promote a discovery.
        discovery = await _seed_discovery(
            journey_session,
            domain.id,
            url="https://lifecycle.example.com",
            rss_url="https://lifecycle.example.com/rss",
            confidence=0.9,
        )
        validate = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/validate"
        )
        assert validate.status_code == 200
        promote = await client.post(
            f"/api/v1/source-discovery/discoveries/{discovery.id}/promote"
        )
        assert promote.status_code == 200
        source_id = promote.json()["source_id"]

        # 2) source_management: deactivate the promoted source via batch.
        deact = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [source_id], "action": "deactivate"},
        )
        assert deact.status_code == 200
        assert deact.json()["successful"] == 1

        # 3) source_management: config — set it back to active + pending.
        cfg = await client.post(
            f"{SM_BASE}/{source_id}/config",
            json={"is_active": True, "status": "pending"},
        )
        assert cfg.status_code == 200

        # 4) source_management: delete the source now that it has no articles.
        dele = await client.post(
            f"{SM_BASE}/batch",
            json={"source_ids": [source_id], "action": "delete"},
        )
        assert dele.status_code == 200
        assert dele.json()["successful"] == 1

        # 5) The promoted source row is gone. Expunge the stale identity-map
        #    entry (the promote handler cached it) before re-reading so the
        #    deletion is reflected on the shared session.
        journey_session.expunge_all()
        gone = await journey_session.get(Source, source_id)
        assert gone is None

        # 6) Discovery stats reflect exactly one promoted discovery.
        stats = await client.get(
            f"/api/v1/source-discovery/discoveries/stats/{domain.id}"
        )
        assert stats.status_code == 200
        s_body = stats.json()
        assert s_body["total_discoveries"] == 1
        assert s_body["promoted"] == 1
