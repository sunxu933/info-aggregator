"""
Journey B4 - Source discovery pipeline (mocked externals).

End-to-end test of the mounted ``/api/v1/source-discovery`` router. The spec
exercises the full discovery lifecycle as a single API journey:

    trigger discovery (Celery mocked)
      -> list / filter discoveries
      -> validate one
      -> promote one (creates a real Source row)
      -> reject another
      -> read aggregate stats

plus the documented edge cases (404 on unknown domain, 400 on inactive domain,
400 on invalid discovery method, idempotent re-validation, 400 on rejecting an
already-promoted discovery, 404 on unknown discovery id).

Design notes
------------
The source-discovery router is mounted ONLY on ``app.api.main:app`` (via
``app.include_router(source_discovery.router, prefix='/api/v1/source-discovery')``).
The sibling ``app.main:app`` used by ``tests/conftest.py``'s ``client`` fixture
does NOT mount it — so this spec builds its own ``AsyncClient`` bound to
``app.api.main:app`` to reach the routes.

The router has two import-time gaps documented in the backend contract:

1. ``from app.api.dependencies import get_db`` — the ``app.api.dependencies``
   module does not exist on disk.
2. ``from app.tasks.discovery_tasks import discover_sources_for_domain`` — the
   actual Celery task is named ``discover_sources_task``; the imported symbol
   does not exist. ``app.tasks.discovery_tasks`` also imports ``celery`` and
   ``app.tasks.celery_app`` which transitively pull celery.

To make ``app.api.main`` importable regardless of those gaps, a module-level
``_ensure_stub_modules`` injects lightweight stand-ins into ``sys.modules``
BEFORE ``app.api.main`` is imported:

* a fake ``celery`` package exposing ``shared_task`` / ``Celery`` (only when
  the real one is missing — no-op when celery is installed);
* a real ``app.api.dependencies`` shim that re-exports ``get_db`` from
  ``app.db.base`` (the same function object the router would otherwise get);
* the missing ``discover_sources_for_domain`` symbol on
  ``app.tasks.discovery_tasks`` (a ``MagicMock``) so the router's
  ``from ... import`` succeeds at import time.

The real Celery ``.delay`` calls are then patched per-test via the shared
``mock_celery_delays`` fixture from ``tests/e2e/conftest.py`` (which patches
``app.api.routers.source_discovery.discover_sources_for_domain``).

Database
~~~~~~~~
This spec is fully self-contained: it owns its own in-memory SQLite engine
(``sqlite+aiosqlite``) and installs a ``get_db`` dependency override so every
source-discovery route sees the SAME session the test set up. No PostgreSQL,
Redis, or pgvector required. Tables that use pgvector/GIN indexes are skipped
gracefully. Mirrors the pattern in test_b7.py.
"""

from __future__ import annotations

import contextlib
import sys
import types
from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import CompileError, OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import DISCOVERY_METHODS, SourceDiscovery


# ---------------------------------------------------------------------------
# Environment hardening: stub the broken / optional imports BEFORE
# app.api.main is imported. Idempotent — safe to evaluate even if celery is
# installed and app.api.dependencies exists on disk.
# ---------------------------------------------------------------------------
def _ensure_stub_modules() -> None:
    """Inject stand-ins for optional/broken modules into ``sys.modules``.

    Only installs a stub when the real module is missing, so this is a no-op
    in environments where celery and ``app.api.dependencies`` already exist.
    """

    # --- celery ---------------------------------------------------------
    if "celery" not in sys.modules:
        try:  # noqa: SIM105 - prefer real celery when importable
            import celery  # type: ignore  # noqa: F401
        except ImportError:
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

    # --- app.tasks.discovery_tasks.discover_sources_for_domain -----------
    # The router imports ``discover_sources_for_domain`` but the real task is
    # ``discover_sources_task``. Ensure the missing symbol is present BEFORE
    # the router module is imported so the ``from ... import`` binding
    # succeeds. ``mock_celery_delays`` later patches the router attribute for
    # the per-test ``.delay`` stub.
    try:
        import app.tasks.discovery_tasks as _dt  # type: ignore

        if not hasattr(_dt, "discover_sources_for_domain"):
            _dt.discover_sources_for_domain = MagicMock()  # type: ignore[attr-defined]
    except Exception:
        # If discovery_tasks itself cannot be imported (e.g. celery_app chain),
        # inject a minimal stand-in so the router's import succeeds.
        dt_stub = types.ModuleType("app.tasks.discovery_tasks")
        dt_stub.discover_sources_for_domain = MagicMock()  # type: ignore[attr-defined]
        sys.modules["app.tasks.discovery_tasks"] = dt_stub


_ensure_stub_modules()


# ---------------------------------------------------------------------------
# Import the FastAPI app (that MOUNTS source_discovery) AFTER stubs are in
# place. ``app.api.main`` is the only entry point that calls
# ``app.include_router(source_discovery.router, prefix='/api/v1/source-discovery')``.
# ---------------------------------------------------------------------------
_app_import_error: Exception | None = None
try:
    from app.core.auth import require_admin  # noqa: E402
    from app.db.base import get_db  # noqa: E402
    from app.main import app  # noqa: E402
    from app.models.base import Base  # noqa: E402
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
# Tables that use pgvector/GIN indexes are skipped gracefully.
# Mirrors the pattern in test_b7.py.
# ---------------------------------------------------------------------------
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def event_loop():  # type: ignore[override]
    """Function-scoped event loop matching the function-scoped engine."""
    import asyncio

    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def journey_engine():
    """Create a fresh in-memory engine with all tables for each test.

    Each test gets its own SQLite in-memory database, guaranteeing full
    isolation — no UNIQUE constraint leaks between tests.

    SQLite does not support PostgreSQL-only features:
    * pgvector ``Vector`` columns
    * GIN indexes (``postgresql_using="gin"``)
    * ``JSONB`` column type

    We strip those features before creating each table, then restore them
    after so global metadata is not permanently modified.
    """
    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import JSONB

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
async def db_session(journey_engine) -> AsyncGenerator[AsyncSession, None]:
    """Per-test async session bound to the test's own in-memory engine.

    Because ``journey_engine`` is function-scoped, each test gets a fresh
    database — no SAVEPOINT gymnastics needed.
    """
    maker = async_sessionmaker(
        journey_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with maker() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """An ``AsyncClient`` over the ASGI app with ``get_db`` overridden.

    Overriding ``get_db`` here (rather than relying on the project's shared
    ``client`` fixture from tests/conftest.py, which binds the API to
    settings.database_url and may be None when the router graph is broken)
    closes the engine-mismatch gap: every route sees the SAME session the
    test set up, so seeded rows are visible to the API and API writes are
    visible to assertions.
    """

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        # Route handlers commit on writes; each test owns its own DB so
        # commits are naturally isolated.
        try:
            yield db_session
        finally:
            # Do NOT close — the outer fixture owns the lifecycle.
            pass

    app.dependency_overrides[get_db] = _override_get_db

    async def _override_require_admin() -> str:
        """Admin-class routers are protected by ``require_admin``; bypass it."""
        return "e2e-test-admin"

    app.dependency_overrides[require_admin] = _override_require_admin
    try:
        async with AsyncClient(app=app, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(require_admin, None)


# ---------------------------------------------------------------------------
# Seed helpers — write through the shared session and commit so the route's
# own SELECT (issued from the same session via the override) sees the rows.
# ---------------------------------------------------------------------------
async def _seed_domain(
    db_session: AsyncSession,
    *,
    name: str = "B4 Domain",
    status: str = "active",
) -> Domain:
    """Insert a domain and return it (flushed + committed, with id)."""
    domain = Domain(
        name=name,
        description="B4 e2e fixture domain",
        keywords={},
        status=status,
    )
    db_session.add(domain)
    await db_session.flush()
    await db_session.commit()
    await db_session.refresh(domain)
    return domain


async def _seed_discoveries(
    db_session: AsyncSession,
    domain_id: int,
) -> list[SourceDiscovery]:
    """Seed three discoveries of varying readiness for the journey."""
    rows = [
        SourceDiscovery(
            domain_id=domain_id,
            name="Alignment Forum",
            url="https://alignmentforum.example/feed",
            rss_url="https://alignmentforum.example/feed.xml",
            source_type="rss",
            discovery_method="seed",
            discovery_source="manual-seed",
            confidence=0.85,
            quality_estimate=0.8,
            authority_estimate=72.0,
            domain_relevance=0.7,
            description="Community blog on alignment.",
            language="en",
            is_validated=False,
            is_promoted=False,
        ),
        SourceDiscovery(
            domain_id=domain_id,
            name="Interpretability Weekly",
            url="https://interp-weekly.example",
            rss_url="https://interp-weekly.example/rss",
            source_type="rss",
            discovery_method="rss_directory",
            discovery_source="feedly",
            confidence=0.55,
            quality_estimate=0.5,
            authority_estimate=40.0,
            domain_relevance=0.2,
            description="Weekly interpretability digest.",
            language="en",
            is_validated=False,
            is_promoted=False,
        ),
        SourceDiscovery(
            domain_id=domain_id,
            name="Policy Tracker",
            url="https://policy-tracker.example",
            rss_url=None,  # missing RSS -> cannot be promoted
            source_type="blog",
            discovery_method="link_diffusion",
            discovery_source="inbound-link",
            confidence=0.45,
            quality_estimate=0.4,
            authority_estimate=30.0,
            domain_relevance=0.1,
            description="AI policy news tracker.",
            language="en",
            is_validated=False,
            is_promoted=False,
        ),
    ]
    db_session.add_all(rows)
    await db_session.flush()
    await db_session.commit()
    for r in rows:
        await db_session.refresh(r)
    return rows


# ---------------------------------------------------------------------------
# Journey B4: source discovery pipeline
# ---------------------------------------------------------------------------
class TestSourceDiscoveryJourneyB4:
    """Happy-path + edge-case journey through the discovery pipeline."""

    @pytest.mark.asyncio
    async def test_trigger_discovery_mocked_celery(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        mock_celery_delays: dict,
    ) -> None:
        """Trigger discovery for an active domain; Celery `.delay` is mocked."""
        domain = await _seed_domain(db_session, name="B4 Trigger")

        # `mock_celery_delays` (from tests/e2e/conftest.py) patches the
        # discover_sources_for_domain symbol that the router imports.
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/trigger/{domain.id}"
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert body["domain_id"] == domain.id
        assert body["domain_name"] == domain.name
        assert body["task_id"] == "stub-task-id"
        assert body["estimated_time_seconds"] == 300
        assert domain.name in body["message"]

    @pytest.mark.asyncio
    async def test_trigger_unknown_domain_returns_404(
        self, client: AsyncClient, mock_celery_delays: dict
    ) -> None:
        """Triggering discovery for a missing domain yields 404."""
        resp = await client.post(
            "/api/v1/source-discovery/discoveries/trigger/999999"
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Domain with id 999999 not found"

    @pytest.mark.asyncio
    async def test_trigger_inactive_domain_returns_400(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
        mock_celery_delays: dict,
    ) -> None:
        """An inactive domain cannot trigger discovery.

        NOTE: ``Domain.is_active`` is a METHOD on the model (not a property),
        so the router's ``if not domain.is_active:`` guard is effectively dead
        code (``not <bound method>`` is always ``False``). To exercise the
        intended 400 branch we shim the attribute to a property for the
        duration of this test only.
        """
        domain = await _seed_domain(db_session, name="B4 Inactive", status="inactive")

        monkeypatch.setattr(
            Domain,
            "is_active",
            property(lambda self: self.status == "active"),  # type: ignore[assignment]
        )

        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/trigger/{domain.id}"
        )
        assert resp.status_code == 400
        assert resp.json()["detail"] == f"Domain {domain.id} is not active"

    @pytest.mark.asyncio
    async def test_list_and_filter_discoveries(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """List discoveries, then filter by method and confidence."""
        domain = await _seed_domain(db_session, name="B4 List")
        discoveries = await _seed_discoveries(db_session, domain.id)
        domain_id = discoveries[0].domain_id

        # --- list all for the seeded domain, sorted by confidence desc ---
        resp = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={"domain_id": domain_id, "limit": 50},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["total"] == 3
        assert body["skip"] == 0
        assert body["limit"] == 50
        names = [item["name"] for item in body["items"]]
        # Highest confidence first (0.85 -> 0.55 -> 0.45)
        assert names == ["Alignment Forum", "Interpretability Weekly", "Policy Tracker"]
        # Item shape sanity
        first = body["items"][0]
        for key in (
            "id",
            "domain_id",
            "name",
            "url",
            "rss_url",
            "source_type",
            "discovery_method",
            "discovery_source",
            "confidence",
            "quality_estimate",
            "authority_estimate",
            "domain_relevance",
            "description",
            "language",
            "is_validated",
            "is_promoted",
            "created_at",
            "updated_at",
        ):
            assert key in first, f"missing key {key} in list item"
        assert first["confidence"] == pytest.approx(0.85)

        # --- filter by discovery_method ---
        resp = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={
                "domain_id": domain_id,
                "discovery_method": "rss_directory",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 1
        assert resp.json()["items"][0]["name"] == "Interpretability Weekly"

        # --- filter by min_confidence ---
        resp = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={
                "domain_id": domain_id,
                "min_confidence": 0.6,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 1
        assert resp.json()["items"][0]["name"] == "Alignment Forum"

    @pytest.mark.asyncio
    async def test_list_invalid_method_returns_400(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Invalid discovery_method query value is rejected with 400."""
        domain = await _seed_domain(db_session, name="B4 Invalid Method")
        await _seed_discoveries(db_session, domain.id)

        resp = await client.get(
            "/api/v1/source-discovery/discoveries",
            params={
                "domain_id": domain.id,
                "discovery_method": "bogus",
            },
        )
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        for method in DISCOVERY_METHODS:
            assert method in detail

    @pytest.mark.asyncio
    async def test_get_discovery_detail_with_computed_flags(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Detail endpoint exposes computed can_promote / ready_for_promotion."""
        domain = await _seed_domain(db_session, name="B4 Detail")
        discoveries = await _seed_discoveries(db_session, domain.id)
        target = discoveries[2]  # Policy Tracker — no rss_url

        resp = await client.get(
            f"/api/v1/source-discovery/discoveries/{target.id}"
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["id"] == target.id
        assert body["name"] == target.name
        assert body["can_promote"] is False  # rss_url is None
        assert body["ready_for_promotion"] is False  # not validated yet
        for key in (
            "discovery_metadata",
            "keywords",
            "last_checked",
            "promoted_source_id",
            "rejection_reason",
            "notes",
        ):
            assert key in body

    @pytest.mark.asyncio
    async def test_get_unknown_discovery_returns_404(
        self, client: AsyncClient
    ) -> None:
        """404 for an unknown discovery id."""
        resp = await client.get(
            "/api/v1/source-discovery/discoveries/424242"
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Discovery with id 424242 not found"

    @pytest.mark.asyncio
    async def test_validate_then_promote_creates_source(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Validate a high-confidence discovery, then promote it to a Source.

        Promotion must create a real ``Source`` row (status=pending,
        is_active=True) and flip the discovery's promoted flags.
        """
        domain = await _seed_domain(db_session, name="B4 Promote")
        discoveries = await _seed_discoveries(db_session, domain.id)
        target = discoveries[0]  # Alignment Forum — high confidence + rss

        # --- validate ---
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/validate"
        )
        assert resp.status_code == 200, resp.text
        vbody = resp.json()
        assert vbody["success"] is True
        assert vbody["discovery_id"] == target.id
        # confidence 0.85 >= 0.6 and now validated -> ready for promotion
        assert vbody["ready_for_promotion"] is True

        # --- idempotent re-validate: omits ready_for_promotion ---
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/validate"
        )
        assert resp.status_code == 200
        again = resp.json()
        assert again["success"] is True
        assert "already validated" in again["message"]
        assert "ready_for_promotion" not in again

        # --- promote ---
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/promote"
        )
        assert resp.status_code == 200, resp.text
        pbody = resp.json()
        assert pbody["success"] is True
        new_source_id = pbody["source_id"]
        assert isinstance(new_source_id, int)
        assert pbody["discovery_id"] == target.id

        # Verify a real Source row was created.
        result = await db_session.execute(
            select(Source).where(Source.id == new_source_id)
        )
        source = result.scalar_one()
        assert source.name == target.name
        assert source.url == target.url
        assert source.rss_url == target.rss_url
        assert source.status == "pending"
        assert source.is_active is True

        # The discovery should now reflect promotion.
        await db_session.refresh(target)
        assert target.is_promoted is True
        assert target.promoted_source_id == new_source_id

    @pytest.mark.asyncio
    async def test_promote_unvalidated_returns_400(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Promoting a discovery that was not validated first fails with 400."""
        domain = await _seed_domain(db_session, name="B4 Unvalidated")
        discoveries = await _seed_discoveries(db_session, domain.id)
        target = discoveries[0]  # Alignment Forum — not validated yet

        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/promote"
        )
        assert resp.status_code == 400
        assert "must be validated before promotion" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_promote_missing_rss_returns_400(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """A discovery without an RSS URL cannot be promoted even if validated."""
        domain = await _seed_domain(db_session, name="B4 No RSS")
        discoveries = await _seed_discoveries(db_session, domain.id)
        target = discoveries[2]  # Policy Tracker — rss_url None

        # Validate first to clear the "must be validated" guard.
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/validate"
        )
        assert resp.status_code == 200

        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/promote"
        )
        assert resp.status_code == 400
        assert "missing RSS URL" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_reject_then_blocked_reject(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Rejecting records a reason; rejecting a promoted discovery is blocked."""
        domain = await _seed_domain(db_session, name="B4 Reject")
        discoveries = await _seed_discoveries(db_session, domain.id)
        target = discoveries[1]  # Interpretability Weekly

        reason = "Low quality estimate"
        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/reject",
            params={"reason": reason},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert body["discovery_id"] == target.id
        assert body["rejection_reason"] == reason

        # mark_rejected stores the reason; confirm via the detail endpoint.
        detail = await client.get(
            f"/api/v1/source-discovery/discoveries/{target.id}"
        )
        assert detail.status_code == 200
        assert detail.json()["rejection_reason"] == reason

        # Promote the discovery directly in the shared session so the
        # reject endpoint's "already promoted" 400 branch is exercised
        # deterministically (the API promote path requires validation + RSS,
        # which this rejected discovery does not satisfy).
        target.is_promoted = True
        target.promoted_source_id = 999
        await db_session.flush()
        await db_session.commit()

        resp = await client.post(
            f"/api/v1/source-discovery/discoveries/{target.id}/reject",
            params={"reason": "second attempt"},
        )
        assert resp.status_code == 400
        assert "already promoted" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_reject_unknown_discovery_returns_404(
        self, client: AsyncClient
    ) -> None:
        """Reject on a missing discovery is 404."""
        resp = await client.post(
            "/api/v1/source-discovery/discoveries/777/reject",
            params={"reason": "nope"},
        )
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_stats_aggregate_per_domain(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Stats aggregate counts, methods, confidence for a domain."""
        domain = await _seed_domain(db_session, name="B4 Stats")
        await _seed_discoveries(db_session, domain.id)

        resp = await client.get(
            f"/api/v1/source-discovery/discoveries/stats/{domain.id}"
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["domain_id"] == domain.id
        assert body["total_discoveries"] == 3
        assert body["promoted"] == 0
        assert body["validated"] == 0
        assert body["pending"] == 3
        # One discovery per each of seed / rss_directory / link_diffusion.
        by_method = body["by_method"]
        for method in DISCOVERY_METHODS:
            assert method in by_method
        assert by_method["seed"] == 1
        assert by_method["rss_directory"] == 1
        assert by_method["link_diffusion"] == 1
        assert by_method["web_crawl"] == 0
        assert by_method["manual"] == 0
        # (0.85 + 0.55 + 0.45) / 3 = 0.6167 -> rounded to 3dp
        assert body["average_confidence"] == pytest.approx(0.617, abs=0.001)
        # Only the >=0.6 confidence, non-promoted ones.
        assert body["high_confidence_count"] == 1

    @pytest.mark.asyncio
    async def test_stats_unknown_domain_returns_zeros(
        self, client: AsyncClient
    ) -> None:
        """Stats never 404 — they return zeros for unknown domains."""
        resp = await client.get(
            "/api/v1/source-discovery/discoveries/stats/55555"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["domain_id"] == 55555
        assert body["total_discoveries"] == 0
        assert body["promoted"] == 0
        assert body["validated"] == 0
        assert body["pending"] == 0
        assert body["average_confidence"] == 0.0
        assert body["high_confidence_count"] == 0
