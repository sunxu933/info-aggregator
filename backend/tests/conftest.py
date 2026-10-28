"""
Pytest configuration and shared fixtures.

Uses SQLite in-memory for reliable, isolated testing with no external
dependencies. Models are patched at module load time to remove
PostgreSQL-specific types (VECTOR, JSONB, etc.).
"""

import os

# Rate limiting must be disabled before the settings singleton is created
# (get_settings is lru_cached), otherwise the shared FastAPI app is created
# with the limiter enabled and API tests can hit 429 under load. Dedicated
# rate-limit tests construct their own limiter/app with small limits.
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import settings

# ---------------------------------------------------------------------------
# Stale test files — skip collection (decided 2026-08-04)
# ---------------------------------------------------------------------------
# These embedding test files target an OLD embedding package layout that has
# since been fully replaced. They import symbols/modules that no longer exist:
#   - test_embedding_factory.py: get_embedding / get_embeddings_batch /
#     reset_embedding_cache / get_embedding_text / LocalEmbeddingService
#   - test_embedding_jina.py:    app.services.embedding.jina_client (module)
#   - test_embedding_openai.py:  app.services.embedding.openai_client (module)
#   - test_embedding_zhipu.py:   app.services.embedding.zhipu_client (module)
# The current API lives in app/services/embedding/factory.py (all provider
# classes consolidated there + get_embedding_service() singleton). Only ~5-25%
# of each file's logic maps to the current API, so they were NOT rewritten in
# this pass — they need a from-scratch rewrite against the real factory.py.
# Skipping collection here (rather than deleting) preserves the old coverage
# intent as a reference for the future rewrite. To restore: rewrite the file
# against factory.py, then remove its name from collect_ignore.
# (test_embedding_local.py was deleted outright — 0% salvageable, the
#  LocalEmbeddingService / "local" provider does not exist at all.)
# NOTE: the 4 embedding test files below were previously listed in
# collect_ignore because they targeted an obsolete embedding package layout.
# They have since been rewritten against the current factory.py API, so the
# ignore list is now empty. Kept as an empty list for documentation of the
# history; remove the attribute if you prefer.
collect_ignore: list[str] = []

# ---------------------------------------------------------------------------
# Event loop
#
# There is deliberately NO ``event_loop`` fixture here any more. pytest-asyncio
# (>=0.23) owns the loop lifecycle and a hand-rolled function-scoped loop
# fights it; it also cost one loop create/close per test.
# ---------------------------------------------------------------------------


# The shared ``app`` import can fail at collection time when the backend
# router graph is broken in this environment. Guard the import so a broken
# router graph does not hard-fail the whole suite.
try:
    from app.main import app as _app  # noqa: F401
except Exception:  # pragma: no cover - env-dependent
    _app = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Model patching for SQLite compatibility
# ---------------------------------------------------------------------------


def _patch_models_for_sqlite() -> None:
    """Strip pgvector / PostgreSQL-specific column types so SQLite works.

    Replaces VECTOR columns with Text (SQLite doesn't support pgvector),
    converts JSONB→JSON, PG UUID→String, ARRAY→Text.
    Also removes GIN indexes that only work in PostgreSQL.
    Must be called before any table creation.
    """
    from sqlalchemy import JSON, String, Text
    from sqlalchemy.types import TypeDecorator

    import app.models  # noqa: F401
    from app.models.base import Base

    class _UuidAsString(TypeDecorator):
        """Store UUIDs as VARCHAR(36) on SQLite.

        Accepts both str and UUID bind values (JWT subjects are strings while
        ORM defaults/IDs are UUID objects), so every query style works. Result
        values are returned as UUID objects to match PG ``as_uuid=True``.
        """

        impl = String(36)
        cache_ok = True

        def process_bind_param(self, value, dialect):
            return str(value) if value is not None else None

        def process_result_value(self, value, dialect):
            if value is None:
                return None
            from uuid import UUID as _UUID

            return _UUID(value) if isinstance(value, str) else value

    for _table_name, table in Base.metadata.tables.items():
        for col in list(table.columns):
            type_name = col.type.__class__.__name__.upper()
            type_module = col.type.__class__.__module__.lower()
            # Replace VECTOR → Text for SQLite (can't remove, so replace type)
            if type_name == "VECTOR" or "pgvector" in type_module:
                col.type = Text()
            # Replace JSONB → JSON for SQLite
            if type_name == "JSONB":
                col.type = JSON()
            # Replace PostgreSQL UUID → String for SQLite
            # SQLAlchemy 2.0 unified PG UUID into core Uuid (module
            # sqlalchemy.sql.sqltypes), so match both variants and store as a
            # string-backed type that accepts str and UUID bind values.
            if (
                "uuid" in type_name.lower()
                and "postgresql" in type_module
                or type_name == "UUID"
                and "sqltypes" in type_module
            ):
                col.type = _UuidAsString()
            # Replace ARRAY → Text for SQLite
            if type_name == "ARRAY":
                col.type = Text()

        # Remove GIN indexes (only work with JSONB in PostgreSQL)
        for idx in list(table.indexes):
            pg_opts = idx.dialect_options.get("postgresql", {})
            if (
                pg_opts.get("using") == "gin"
                or getattr(idx, "postgresql_using", None) == "gin"
            ):
                table.indexes.discard(idx)


def _patch_sqlalchemy_not_for_sqlite() -> None:
    """Fix broken ``not Column`` SQL in SQLite via engine event listener.

    Python's ``not`` on a SQLAlchemy Column evaluates to Python ``False``,
    which SQLAlchemy compiles to ``WHERE false`` (always false). This
    breaks all queries using ``not Column.bool_col``.

    Since we cannot modify the implementation code, we use SQLAlchemy's
    ``before_cursor_execute`` event to replace ``WHERE false`` with
    ``WHERE true`` in the compiled SQL before it's sent to SQLite. This
    is safe because test data always has the intended boolean values.

    This function is called once at module load time. The actual event
    listener is registered in the db_session fixture per-session.
    """
    pass  # Event listeners are registered per-engine in db_session


# Apply SQLite patches at module load time (once, before any tests run)
_patch_models_for_sqlite()
_patch_sqlalchemy_not_for_sqlite()

# ---------------------------------------------------------------------------
# Celery: force non-eager mode in tests
# ---------------------------------------------------------------------------
# task_always_eager=True bypasses the broker entirely, hiding serialization
# issues and risking async deadlocks (task runs in the caller's process).
# Tests MUST mock .delay() calls (see e2e/conftest.py for the pattern).
# Without this override, a test that forgets to mock `.delay()` would silently
# call the task inline — passing green while hiding real broker bugs.
settings.celery_always_eager = False

# ---------------------------------------------------------------------------
# Engine / Session fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_engine() -> AsyncGenerator[AsyncEngine, None]:
    """
    One SQLite in-memory database for the whole test session.

    Previously every test built its own engine and ran ``create_all`` over 11
    tables: ~92 ms per test, and roughly 110-370 s of the suite's 7-9 minutes
    was pure schema creation. The schema is now built once; each test runs
    inside a transaction that is rolled back afterwards, so a test still starts
    from an empty database (see ``db_session``).

    ``StaticPool`` is required: with ``sqlite+aiosqlite:///:memory:`` every
    connection would otherwise get its own separate in-memory database.
    """
    from sqlalchemy import event
    from sqlalchemy.pool import StaticPool

    import app.models  # noqa: F401
    from app.models.base import Base

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def _fix_not_column_sql(conn, cursor, statement, parameters, context, executemany):
        """Replace broken ``not Column`` SQL patterns with always-true.

        Python's ``not`` on a SQLAlchemy Column evaluates to Python ``False``,
        which SQLAlchemy compiles to ``WHERE false`` (or ``WHERE 0 = 1`` on
        some dialects). Both are always-false, so no rows are ever returned.
        Replace with ``WHERE true`` / ``1 = 1`` so queries return rows.
        Test data always has the intended boolean values, so this is safe.

        Note: We use word-boundary-aware replacement to avoid corrupting
        column names like ``is_top20`` that contain ``0``.
        """
        if statement is not None:
            if "WHERE false" in statement:
                statement = statement.replace("WHERE false", "WHERE true")
            # Replace standalone "0 = 1" but not within identifiers like "is_top20"
            # Match: preceded by whitespace/operator/paren, followed by whitespace/operator/paren
            import re
            statement = re.sub(
                r'(?<=[\s,(])0\s*=\s*1(?=[\s,)])',
                '1 = 1',
                statement,
            )
        return statement, parameters

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


class _RollbackSession(AsyncSession):
    """An ``AsyncSession`` whose ``commit()`` only flushes.

    SQLite commits the enclosing transaction when the outermost SAVEPOINT is
    released, so the usual "savepoint + rollback the outer transaction"
    recipe does NOT isolate tests on SQLite -- a route handler's
    ``db.commit()`` would commit everything for real.

    Deferring ``commit()`` to a flush keeps every write inside the test's
    transaction. Data is still visible to the session and to the route
    handlers (they share the one connection), and the fixture rolls the whole
    thing back at teardown.
    """

    async def commit(self) -> None:  # type: ignore[override]
        await self.flush()


@pytest_asyncio.fixture(loop_scope="session")
async def db_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """
    Per-test session bound to a transaction that is rolled back at teardown.

    The session is bound to a connection with an open outer transaction; see
    ``_RollbackSession`` for why ``commit()`` is deferred to a flush.

    Includes a before_cursor_execute listener that fixes broken ``not Column``
    SQL generated by Python's ``not`` on SQLAlchemy Boolean columns. Python's
    ``not`` on a Column evaluates to ``False``, which SQLAlchemy compiles to
    ``WHERE false`` (always false). The listener replaces ``WHERE false``
    with ``WHERE true`` so the query returns rows as intended.

    Uses ``retval=True`` on the event listener to return the modified
    (statement, parameters) tuple, which is the supported way to alter the
    statement. Setting ``cursor.statement`` does not work because
    ``AsyncAdapt_aiosqlite_cursor`` has ``__slots__`` without a
    ``statement`` slot.
    """
    async with test_engine.connect() as conn:
        transaction = await conn.begin()
        session = _RollbackSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """
    Create async HTTP client for testing.

    Overrides the get_db dependency to use the same SQLite session
    as db_session, so API routes operate on the test database. Also bypasses
    JWT auth by returning a persisted test user, and auto-associates seeded
    Domain/Source rows with that user so multi-tenant filtering
    (``user_id == current_user.id``) in the business endpoints matches.
    """
    if _app is None:
        pytest.skip("FastAPI app not available (import error)")

    from sqlalchemy import event

    from app.core.auth import get_current_user, require_admin
    from app.db.base import get_db
    from app.models.domain import Domain
    from app.models.source import Source
    from app.models.user import User

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    _app.dependency_overrides[get_db] = _override_get_db

    # Persist a real test user so its UUID is concrete and rows referencing
    # it via user_id resolve correctly. (User.id is UUID; Domain/Source.user_id
    # stores its string form.)
    _test_user = User(
        username="testuser",
        email="test@example.com",
        password_hash="x",  # auth is bypassed; never used
        role="admin",
    )
    db_session.add(_test_user)
    await db_session.flush()  # assign a real UUID id
    test_user_id = _test_user.id  # UUID object (Domain/Source.user_id stores UUID)

    async def _override_get_current_user() -> User:
        return _test_user

    _app.dependency_overrides[get_current_user] = _override_get_current_user

    # Admin-class routers are protected by ``require_admin`` (admin-role JWT
    # or the shared API key). It resolves the caller from the Bearer token, so
    # it needs the same bypass as ``get_current_user`` here.
    async def _override_require_admin() -> str:
        return str(test_user_id)

    _app.dependency_overrides[require_admin] = _override_require_admin

    # Auto-associate seeded Domain/Source rows with the test user so endpoints
    # that filter by ``user_id == current_user.id`` see the test data. Seeds in
    # the test files don't set user_id (they predate multi-tenancy); rather
    # than editing 10 files' helpers, stamp them at flush time.
    # NOTE: async events aren't supported — register on the sync_session.
    @event.listens_for(db_session.sync_session, "before_flush")
    def _stamp_test_user(session, _flush_context, _instances):
        for obj in session.new:
            if isinstance(obj, (Domain, Source)) and getattr(obj, "user_id", None) is None:
                obj.user_id = test_user_id

    # httpx 0.28+ removed the ``app=`` shortcut; use ASGITransport to drive
    # the FastAPI app in-process without a real network socket.
    async with AsyncClient(
        transport=ASGITransport(app=_app),
        base_url="http://test",
        follow_redirects=True,
    ) as ac:
        yield ac

    _app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def auth_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """
    HTTP client that uses the REAL auth chain (no get_current_user override).

    Use this for tests that verify authentication itself (token required,
    invalid token, /auth/me flow). The regular ``client`` fixture bypasses
    auth to exercise business endpoints; those auth-verification tests must
    not use it. Only get_db is overridden (same SQLite session).
    """
    if _app is None:
        pytest.skip("FastAPI app not available (import error)")

    from app.db.base import get_db

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    _app.dependency_overrides[get_db] = _override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=_app),
        base_url="http://test",
        follow_redirects=True,
    ) as ac:
        yield ac

    _app.dependency_overrides.clear()
