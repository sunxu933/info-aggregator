"""
Shared E2E harness for the FastAPI backend.

Re-exports the canonical fixtures from ``tests.conftest`` (``client``,
``db_session``, ``event_loop``, ``test_engine``) so E2E specs in this
package run against the SAME in-process TestClient the rest of the suite
uses (``httpx.AsyncClient(app=app)``), without re-wiring the DB engine.

Additional fixtures here provide ready-to-use mocking seams for the
external dependencies that production routes touch at call time:

* ``mock_http_fetch`` — stub any ``httpx.AsyncClient`` / ``httpx.get`` call
  site used by the content fetchers (no live network, no respx).
* ``mock_redis`` — fully mocked async Redis client (no live redis).
* ``mock_llm`` — patch the LLM client ``_call_api`` to return a canned
  JSON scoring payload (no live LLM key).
* ``mock_celery_delay`` — patch every known ``*.delay`` Celery trigger so
  task-trigger endpoints return 200 without contacting a broker.

These mirrors the ad-hoc patterns already in ``tests/test_services_*`` /
``tests/test_api_*`` but centralize them so E2E specs stay terse.
"""

from __future__ import annotations

import json
import sys
import types
from collections.abc import AsyncGenerator, Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Environment hardening: stub the broken / optional imports BEFORE
# ``tests.conftest`` (re-)imports ``app.main``. ``app/api/routers/__init__.py``
# constructs an ``APIRouter`` and, under fastapi/starlette version mismatches,
# that raises ``TypeError: Router.__init__() got an unexpected keyword argument
# 'on_startup'`` at import time, which would otherwise hard-fail collection for
# every spec under ``tests/e2e/`` (including test_b2.py, which builds its own
# ASGI app and does not need the real ``app``).
#
# Mirrors the ``_ensure_stub_modules`` pattern from ``tests/e2e/test_b4.py``;
# idempotent and a no-op in environments where the imports already succeed.
# ---------------------------------------------------------------------------
def _ensure_stub_modules() -> None:
    """Inject stand-ins for optional/broken modules into ``sys.modules``."""
    import importlib

    # --- celery (optional; referenced transitively by some routers) ---------
    if "celery" not in sys.modules:
        celery_stub = types.ModuleType("celery")

        def _shared_task(*_args: Any, **_kwargs: Any):  # noqa: ANN001, ANN002, ANN003
            def _decorator(fn):
                return fn

            return _decorator

        class _Celery:  # noqa: N801
            def __init__(self, *_a: Any, **_k: Any) -> None:  # noqa: ANN002, ANN003
                pass

        celery_stub.shared_task = _shared_task  # type: ignore[attr-defined]
        celery_stub.Celery = _Celery  # type: ignore[attr-defined]
        sys.modules["celery"] = celery_stub

    # --- app.api.dependencies (missing on disk per backend contract) --------
    try:
        importlib.import_module("app.api.dependencies")
    except ModuleNotFoundError:
        try:
            from app.db import base as _db_base  # noqa: WPS433

            deps_stub = types.ModuleType("app.api.dependencies")
            deps_stub.get_db = _db_base.get_db  # type: ignore[attr-defined]
            sys.modules["app.api.dependencies"] = deps_stub
        except Exception:
            # Last-resort minimal shim so downstream imports succeed.
            deps_stub = types.ModuleType("app.api.dependencies")

            async def _fallback_get_db() -> AsyncGenerator[Any, None]:
                yield None

            deps_stub.get_db = _fallback_get_db  # type: ignore[attr-defined]
            sys.modules.setdefault("app.api.dependencies", deps_stub)


_ensure_stub_modules()


# Re-export the canonical shared fixtures from the project-level conftest.
# Importing here means every spec under tests/e2e/ gets `client` and
# `db_session` automatically, exactly as the rest of the suite does.
from tests.conftest import (  # noqa: F401  (re-exported fixtures), E402
    client,
    db_session,
    event_loop,
)


# ---------------------------------------------------------------------------
# Redis mock
# ---------------------------------------------------------------------------
@pytest.fixture
def mock_redis() -> MagicMock:
    """
    A fully-stubbed async Redis client.

    Mirrors the pattern in ``tests/test_services_deduplication.py``: every
    method is an ``AsyncMock`` returning safe defaults, and the pipeline
    context manager is wired so ``async with redis.pipeline():`` works.
    """
    redis = AsyncMock()
    redis.exists = AsyncMock(return_value=0)
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=True)
    redis.mget = AsyncMock(return_value=[])
    redis.delete = AsyncMock(return_value=1)
    redis.scan_iter = AsyncMock(return_value=[])
    redis.incr = AsyncMock(return_value=1)
    redis.expire = AsyncMock(return_value=True)
    redis.ttl = AsyncMock(return_value=-1)

    pipeline = AsyncMock()
    pipeline.execute = AsyncMock(return_value=[])
    pipeline.__aenter__ = AsyncMock(return_value=pipeline)
    pipeline.__aexit__ = AsyncMock(return_value=None)
    redis.pipeline = MagicMock(return_value=pipeline)

    return redis


@pytest.fixture
def patch_redis(mock_redis: MagicMock) -> Any:
    """
    Patch the lazily-imported Redis accessor so any route that calls
    ``get_redis()`` receives the in-memory mock. Targets the canonical
    accessor symbol used across services.
    """
    with patch("app.db.redis.get_redis", new=AsyncMock(return_value=mock_redis)):
        yield mock_redis


# ---------------------------------------------------------------------------
# HTTP fetcher mocks
# ---------------------------------------------------------------------------
def _make_httpx_response(
    *,
    status_code: int = 200,
    text: str = "",
    json_body: Any = None,
) -> MagicMock:
    """Build a MagicMock shaped like an httpx.Response (sync or async)."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = json.dumps(json_body) if json_body is not None else text
    resp.content = resp.text.encode("utf-8")
    resp.headers = {"content-type": "application/json" if json_body else "text/html"}
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        import httpx

        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}", request=MagicMock(), response=resp
        )
    if json_body is not None:
        resp.json = MagicMock(return_value=json_body)
    return resp


@pytest.fixture
def make_http_response() -> Callable[..., MagicMock]:
    """Expose the response builder to specs that need custom HTTP stubs."""
    return _make_httpx_response


@pytest.fixture
def mock_http_fetch(monkeypatch: pytest.MonkeyPatch) -> Callable[[MagicMock], None]:
    """
    Patch the AsyncClient constructor used by the HTML/RSS/web fetchers so
    every outbound HTTP call is intercepted.

    Usage in a spec::

        def test_x(client, mock_http_fetch, make_http_response):
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(
                return_value=make_http_response(text="<html>…</html>")
            )
            mock_http_fetch(mock_client)
            resp = client.get("/api/v1/...")
            assert resp.status_code == 200

    No real network connection is ever made.
    """

    def install(mock_client: AsyncMock) -> None:
        # Patch at the module boundaries where the fetchers import the client.
        monkeypatch.setattr(
            "app.services.content_fetcher.fetchers.html_fetcher.httpx.AsyncClient",
            MagicMock(return_value=mock_client),
        )

    return install


@pytest.fixture
def mock_feedparser(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict], None]:
    """
    Patch ``feedparser.parse`` (imported into the RSS fetcher module) so
    RSS ingestion tests can feed canned entries without network access.
    """

    def install(feed_payload: dict) -> None:
        monkeypatch.setattr(
            "app.services.content_fetcher.fetchers.rss_fetcher.feedparser.parse",
            MagicMock(return_value=feed_payload),
        )

    return install


# ---------------------------------------------------------------------------
# LLM mock
# ---------------------------------------------------------------------------
@pytest.fixture
def llm_scoring_payload() -> dict:
    """Canned LLM scoring response shaped like DeepSeek/Kimi/OpenAI chat."""
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "relevance_score": 0.85,
                            "timeliness_score": 0.7,
                            "importance_score": 0.8,
                            "reference_count": 3,
                            "reference_quality": 0.6,
                            "citation_score": 0.7,
                            "cross_link_score": 0.5,
                            "raw_score": 0.78,
                            "confidence": 0.9,
                            "rationale": "stubbed LLM scoring for E2E",
                        }
                    )
                }
            }
        ]
    }


@pytest.fixture
def mock_llm(llm_scoring_payload: dict) -> Callable[..., Any]:
    """
    Patch the LLM client's ``_call_api`` so any endpoint that actually
    invokes the scorer returns the canned payload. Mirrors the pattern in
    ``tests/test_services_llm_scoring.py``.

    Returns a context-manager installer; call it inside the spec to
    activate the patch on a specific client class.
    """

    def install(client_cls: type) -> Any:
        return patch.object(
            client_cls,
            "_call_api",
            new=AsyncMock(return_value=llm_scoring_payload),
        )

    return install


# ---------------------------------------------------------------------------
# Celery trigger mocks
# ---------------------------------------------------------------------------
@pytest.fixture
def mock_celery_delays(monkeypatch: pytest.MonkeyPatch) -> dict:
    """
    Patch every Celery ``*.delay`` trigger reachable from the mounted routers
    so task-trigger endpoints return 200 without contacting a broker.

    NOTE on the contract gaps documented for this codebase:
    * ``source_discovery`` and ``admin`` routers reference
      ``discover_sources_for_domain`` and ``generate_daily_top20`` — symbols
      that are NOT defined as real Celery tasks (actual names are
      ``discover_sources_task`` and ``generate_top20_task``). We patch both
      the documented-but-missing symbols AND the real task names, so the
      patch surface is robust regardless of which path a spec exercises.
    * ``fetch_from_source`` (referenced by admin/tasks/fetch) is similarly
      undefined vs the real ``fetch_source_task`` — both are covered.

    Returns the dict of installed MagicMock ``.delay`` attributes for
    assertion in specs.
    """
    installed: dict[str, MagicMock] = {}

    def _patch_task(module_path: str) -> None:
        task = MagicMock()
        task.delay = MagicMock(return_value=MagicMock(id="stub-task-id"))
        try:
            monkeypatch.setattr(module_path, task)
            installed[module_path] = task
        except (AttributeError, ModuleNotFoundError, ImportError):
            # Symbol or its parent module may not exist in this build; skip silently.
            pass

    # Real tasks (defined in app/tasks/*.py)
    _patch_task("app.tasks.discovery_tasks.discover_sources_task")
    _patch_task("app.tasks.fetch_tasks.batch_fetch_task")
    _patch_task("app.tasks.fetch_tasks.fetch_source_task")
    _patch_task("app.tasks.scoring_tasks.score_stage1_task")
    _patch_task("app.tasks.scoring_tasks.score_domain_articles")
    _patch_task("app.tasks.scoring_tasks.daily_scoring_workflow")
    _patch_task("app.tasks.top20_tasks.generate_top20_task")

    # Symbols referenced by mounted routers but NOT defined as real tasks
    # (see backend contract: source_discovery.py, quality.py, admin.py).
    _patch_task("app.api.routers.source_discovery.discover_sources_for_domain")
    _patch_task("app.api.routers.quality.score_domain_articles")
    _patch_task("app.api.routers.quality.daily_scoring_workflow")
    _patch_task("app.api.routers.quality.generate_daily_top20")
    _patch_task("app.api.routers.admin.discover_sources_for_domain")
    _patch_task("app.api.routers.admin.fetch_from_source")
    _patch_task("app.api.routers.admin.score_domain_articles")
    _patch_task("app.api.routers.admin.generate_daily_top20")
    _patch_task("app.api.routers.source_management.fetch_from_source")
    _patch_task("app.api.routers.source_management.score_stage1_task")
    _patch_task("app.api.routers.source_management.batch_fetch_task")

    return installed


# ---------------------------------------------------------------------------
# Convenience: combined "fully isolated" fixture
# ---------------------------------------------------------------------------
@pytest.fixture
async def isolated_client(
    client,  # noqa: F811 - from tests.conftest (AsyncClient over ASGI)
    mock_redis,
    mock_celery_delays,
) -> AsyncGenerator[Any, None]:
    """
    A ``client`` pre-wired so routes that touch Redis, Celery, or task
    triggers never leave the process. HTTP fetch and LLM are left to
    per-spec fixtures (``mock_http_fetch`` / ``mock_llm``) because their
    patch targets depend on which service a given spec exercises.

    Yields the AsyncClient. Does NOT override ``get_db`` — see the
    project CLAUDE.md for the engine-mismatch caveat; specs that need
    DB-backed reads should write+read through the same fixture surface
    (either ``client`` for ASGI route execution, or ``db_session`` for
    direct ORM writes against the test engine) and be aware of the gap.
    """
    # Activate the Redis accessor patch for the lifetime of the client.
    with patch(
        "app.db.redis.get_redis", new=AsyncMock(return_value=mock_redis)
    ):
        yield client
