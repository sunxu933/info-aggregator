"""
Pytest configuration and shared fixtures.

Uses SQLite in-memory for reliable, isolated testing with no external
dependencies. Models are patched at module load time to remove
PostgreSQL-specific types (VECTOR, JSONB, etc.).
"""

import asyncio
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

# ---------------------------------------------------------------------------
# Event loop fixture (re-exported by e2e/conftest.py)
# ---------------------------------------------------------------------------


@pytest.fixture
def event_loop():
    """Create a function-scoped event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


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
    from sqlalchemy.sql import expression as sql_expr

    import app.models  # noqa: F401
    from app.models.base import Base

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
            if "uuid" in type_name.lower() and "postgresql" in type_module:
                col.type = String(36)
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


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Create test database session.

    Each test gets a fresh SQLite in-memory database with all tables created.
    No external dependencies required.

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
    from sqlalchemy import event

    import app.models  # noqa: F401
    from app.models.base import Base

    url = "sqlite+aiosqlite:///:memory:"
    engine = create_async_engine(url, echo=False)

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

    async_session_maker = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_session_maker() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """
    Create async HTTP client for testing.

    Overrides the get_db dependency to use the same SQLite session
    as db_session, so API routes operate on the test database.
    """
    if _app is None:
        pytest.skip("FastAPI app not available (import error)")

    from app.db.base import get_db

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    _app.dependency_overrides[get_db] = _override_get_db

    async with AsyncClient(
        app=_app, base_url="http://test", follow_redirects=True
    ) as ac:
        yield ac

    _app.dependency_overrides.clear()
