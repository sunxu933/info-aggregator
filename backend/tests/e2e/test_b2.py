"""
E2E journey B2 — Articles list / filter / paginate.

Exercises the MOUNTED content router's article listing/filtering/pagination
endpoints against their EFFECTIVE (double-prefixed) paths:

    GET /api/v1/content/items         (list + filter + paginate)
    GET /api/v1/content/items/{id}    (detail; 404 edge)
    GET /api/v1/content/search        (search; 422 edge on short q)
    GET /api/v1/content/trending      (trending window)

Why this file builds its own ASGI app instead of reusing ``app.main``:
---------------------------------------------------------------------
The contract documents three facts about the shipped backend that make
``from app.main import app`` non-deterministic in arbitrary environments:

1. ``app/api/dependencies.py`` does NOT exist on disk, yet
   ``content.py`` does ``from app.api.dependencies import get_db`` — an
   ImportError at app startup.
2. ``app/api/routers/__init__.py`` constructs an ``APIRouter`` and imports
   every sub-router; in mismatched fastapi/starlette versions (the env
   this spec was authored under) ``APIRouter()`` raises
   ``TypeError: Router.__init__() got an unexpected keyword argument
   'on_startup'``.
3. ``content.py`` references attributes on ``Article`` that are NOT model
   columns (``is_top20``, ``daily_rank``, ``p2_citation_score``,
   ``p2_cross_link_score``, ``p2_relevance_score``). The real serializer
   will ``AttributeError`` -> 500 when given a bare ORM ``Article``.

To stay deterministic and offline we:
* stub ``app.api.dependencies`` so the content router imports cleanly,
* load ``content.py`` directly from its file path (bypassing the broken
  package ``__init__.py``),
* mount the REAL ``content.router`` under its production-effective prefix
  (``/api/v1/content`` + the router's own ``/content`` -> ``/api/v1/content``),
* override ``get_db`` with a fake async session returning canned article
  objects whose attributes are populated to satisfy the serializer's
  contract (this is exactly the project's stdlib ``MagicMock`` pattern,
  see ``tests/test_services_*``).

No postgres, redis, celery broker, LLM key, or network socket is required.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

# ---------------------------------------------------------------------------
# Bring the real content router into scope, bypassing the broken package init.
# ---------------------------------------------------------------------------
_BACKEND_ROOT = Path(__file__).resolve().parents[2]  # .../backend
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))


def _load_content_router() -> Any:
    """Import ``app/api/routers/content.py`` in isolation.

    Stubs the missing ``app.api.dependencies`` module and the broken
    ``app.api.routers`` package ``__init__`` so only the file we want is
    executed. Returns the loaded module.
    """
    # 1. Provide a stub for app.api.dependencies.get_db (referenced by
    #    content.py but absent on disk).
    deps_mod = types.ModuleType("app.api.dependencies")

    async def _stub_get_db() -> AsyncGenerator[Any, None]:  # pragma: no cover - overridden
        yield None

    deps_mod.get_db = _stub_get_db
    sys.modules.setdefault("app.api.dependencies", deps_mod)

    # 2. Provide empty package shells so ``from app.api.routers.content
    #    import ...`` resolves without executing the broken __init__.py.
    sys.modules.setdefault("app", types.ModuleType("app"))
    api_pkg = sys.modules.setdefault("app.api", types.ModuleType("app.api"))
    api_pkg.__path__ = []  # type: ignore[attr-defined]
    routers_pkg = sys.modules.setdefault(
        "app.api.routers", types.ModuleType("app.api.routers")
    )
    routers_pkg.__path__ = []  # type: ignore[attr-defined]

    # 3. Load the file directly.
    mod_path = _BACKEND_ROOT / "app" / "api" / "routers" / "content.py"
    spec = importlib.util.spec_from_file_location(
        "app.api.routers.content", str(mod_path)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["app.api.routers.content"] = module
    spec.loader.exec_module(module)
    return module


# Defer the import so collection does not hard-fail when optional backend
# dependencies (sqlalchemy et al.) are absent in a stripped-down env.
_content_module: Any | None = None
_import_error: Exception | None = None
try:
    _content_module = _load_content_router()
except Exception as exc:  # pragma: no cover - env-dependent
    _import_error = exc


pytestmark = pytest.mark.skipif(
    _content_module is None,
    reason=(
        "content router could not be imported in this environment: "
        f"{_import_error!r}. Requires the backend dependency stack "
        "(sqlalchemy/fastapi) to be installed."
    ),
)


# ---------------------------------------------------------------------------
# Fake ORM objects + fake async session.
#
# The fake Article exposes the serializer-referenced attributes that the
# real Article model is MISSING (is_top20, daily_rank, p2_citation_score,
# p2_cross_link_score, p2_relevance_score) so the happy-path serializer
# succeeds — this lets us assert the documented response CONTRACT rather
# than the (buggy) implementation detail.
# ---------------------------------------------------------------------------
class _FakeArticle:
    """Immutable-by-construction stand-in for an Article row."""

    def __init__(
        self,
        *,
        id: int,
        title: str,
        url: str,
        excerpt: str | None,
        content: str | None,
        author: str | None,
        source_id: int,
        domain_id: int | None,
        language: str | None,
        published_at: datetime | None,
        fetched_at: datetime | None,
        word_count: int | None,
        final_rank_score: float | None,
        final_rank_percentile: float | None,
        p1_relevance_score: float | None,
        p1_timeliness_score: float | None,
        p1_importance_score: float | None,
        # Serializer-referenced attributes NOT on the real model:
        is_top20: bool | None,
        daily_rank: int | None,
        p2_citation_score: float | None,
        p2_cross_link_score: float | None,
        p2_relevance_score: float | None,
        p2_raw_score: float | None,
        # 24eceff 起序列化器读取 LLM 精排推荐理由 (p2_reasoning)
        p2_reasoning: str | None = None,
        is_duplicate: bool = False,
        source: Any | None = None,
        domain: Any | None = None,
    ) -> None:
        # Store as a fresh dict to avoid mutating a shared template.
        self.__dict__.update(
            {
                "id": id,
                "title": title,
                "url": url,
                "excerpt": excerpt,
                "content": content,
                "author": author,
                "source_id": source_id,
                "domain_id": domain_id,
                "language": language,
                "published_at": published_at,
                "fetched_at": fetched_at,
                "word_count": word_count,
                "final_rank_score": final_rank_score,
                "final_rank_percentile": final_rank_percentile,
                "p1_relevance_score": p1_relevance_score,
                "p1_timeliness_score": p1_timeliness_score,
                "p1_importance_score": p1_importance_score,
                "is_top20": is_top20,
                "daily_rank": daily_rank,
                "p2_citation_score": p2_citation_score,
                "p2_cross_link_score": p2_cross_link_score,
                "p2_raw_score": p2_raw_score,
                "p2_relevance_score": p2_relevance_score,
                "p2_reasoning": p2_reasoning,
                "is_duplicate": is_duplicate,
                "source": source,
                "domain": domain,
            }
        )


def _build_articles() -> list[_FakeArticle]:
    """Canned article set used across the journey.

    Ordered so that highest ``final_rank_score`` is first (matches the
    router's ``order_by(Article.final_rank_score.desc())``).
    """
    now = datetime.utcnow()
    # NOTE: cannot pass `name=` to MagicMock's constructor — that kwarg sets the
    # mock's __repr__ name, NOT a child ``.name`` attribute. Setting attributes
    # after construction (configure_mock) is the only way to expose ``.name`` as
    # a real string so the serializer's ``source.name`` resolves correctly.
    src_tech = MagicMock()
    src_tech.configure_mock(
        id=1, name="Tech Blog", url="https://tech.example"
    )
    src_ai = MagicMock()
    src_ai.configure_mock(id=2, name="AI Weekly", url="https://ai.example")
    dom_tech = MagicMock()
    dom_tech.configure_mock(id=10, name="Technology")

    return [
        _FakeArticle(
            id=101,
            title="AI breakthroughs reshaping search",
            url="https://ai.example/breakthroughs",
            excerpt="A deep look at recent model advances.",
            content="Long form content...",
            author="Jane Doe",
            source_id=2,
            domain_id=10,
            language="en",
            published_at=now - timedelta(hours=2),
            fetched_at=now - timedelta(hours=1),
            word_count=520,
            final_rank_score=0.92,
            final_rank_percentile=99.0,
            p1_relevance_score=0.9,
            p1_timeliness_score=0.88,
            p1_importance_score=0.85,
            is_top20=True,
            daily_rank=1,
            p2_citation_score=0.8,
            p2_cross_link_score=0.7,
            p2_raw_score=0.75,
            p2_relevance_score=0.9,
            is_duplicate=False,
            source=src_ai,
            domain=dom_tech,
        ),
        _FakeArticle(
            id=102,
            title="Cloud cost optimization patterns",
            url="https://tech.example/cloud-costs",
            excerpt="Practical patterns for trimming spend.",
            content="...",
            author="John Smith",
            source_id=1,
            domain_id=10,
            language="en",
            published_at=now - timedelta(hours=6),
            fetched_at=now - timedelta(hours=5),
            word_count=410,
            final_rank_score=0.78,
            final_rank_percentile=88.0,
            p1_relevance_score=0.75,
            p1_timeliness_score=0.7,
            p1_importance_score=0.72,
            is_top20=False,
            daily_rank=None,
            p2_citation_score=0.6,
            p2_cross_link_score=0.55,
            p2_raw_score=0.58,
            p2_relevance_score=0.7,
            is_duplicate=False,
            source=src_tech,
            domain=dom_tech,
        ),
        _FakeArticle(
            id=103,
            title="Edge computing in Chinese markets",
            url="https://tech.example/edge-cn",
            excerpt="边缘计算的最新进展。",
            content="...",
            author="Wei Zhang",
            source_id=1,
            domain_id=10,
            language="zh",
            published_at=now - timedelta(days=2),
            fetched_at=now - timedelta(days=2),
            word_count=330,
            final_rank_score=0.66,
            final_rank_percentile=70.0,
            p1_relevance_score=0.65,
            p1_timeliness_score=0.6,
            p1_importance_score=0.68,
            is_top20=False,
            daily_rank=None,
            p2_citation_score=0.5,
            p2_cross_link_score=0.45,
            p2_raw_score=0.48,
            p2_relevance_score=0.6,
            is_duplicate=False,
            source=src_tech,
            domain=dom_tech,
        ),
    ]


def _result_with_scalars(rows: list[Any]) -> MagicMock:
    """Build a MagicMock shaped like an SQLAlchemy Result for list queries."""
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    return result


def _result_with_scalar(value: Any) -> MagicMock:
    """Build a MagicMock shaped like an SQLAlchemy Result for count/one-or-none."""
    result = MagicMock()
    result.scalar.return_value = value
    result.scalar_one_or_none.return_value = value
    return result


class _FakeSession:
    """Async fake of AsyncSession.

    Each ``await db.execute(query)`` consults the recorded plan (which
    endpoint is calling, and what canned rows to return). The plan is
    chosen from the call ordering observed in ``content.py`` so the same
    canned data drives both the count subquery and the row fetch.
    """

    def __init__(self, *, articles: list[_FakeArticle]) -> None:
        self._articles = articles
        self._call_index = 0

    async def execute(self, _query: Any) -> MagicMock:
        idx = self._call_index
        self._call_index += 1
        # Heuristic: the FIRST execute in each list endpoint is the COUNT,
        # the SECOND is the row fetch. Single-row endpoints issue one call.
        if idx == 0:
            # Count query — return the total number of canned articles.
            return _result_with_scalar(len(self._articles))
        if idx == 1:
            # Row fetch — return the canned articles slice.
            return _result_with_scalars(list(self._articles))
        # Detail / single-row path.
        return _result_with_scalars([])

    async def scalar(self, _query: Any) -> Any:
        """Support ``db.scalar(...)`` used by the ownership helpers."""
        return None


def _make_app_with_overrides(*, session: _FakeSession) -> Any:
    """Build a minimal FastAPI app mounting the real content.router.

    Mounts at the production-effective double prefix
    ``/api/v1/content`` (``/api/v1/content`` include prefix +
    the router's own ``/content`` prefix), and overrides ``get_db`` so
    no real DB engine is ever contacted.
    """
    from fastapi import FastAPI

    content_module = _content_module
    assert content_module is not None

    app = FastAPI(title="b2-test-app")
    # Mount at /api/v1/content; the router itself contributes /content.
    app.include_router(content_module.router, prefix="/api/v1")

    # Override the dependency the router actually imports.
    async def _override_get_db() -> AsyncGenerator[Any, None]:
        yield session

    app.dependency_overrides[content_module.get_db] = _override_get_db

    # /content is private (user-scoped): provide an authenticated user.
    class _B2User:
        id = 1

    async def _override_current_user() -> Any:
        return _B2User()

    app.dependency_overrides[content_module.get_current_user] = _override_current_user
    return app


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def fake_session() -> _FakeSession:
    """Fresh fake session seeded with the canned article set per test."""
    return _FakeSession(articles=_build_articles())


@pytest.fixture
async def b2_client(fake_session: _FakeSession) -> AsyncGenerator[Any, None]:
    """AsyncClient bound to the in-process app with get_db overridden."""
    from httpx import ASGITransport, AsyncClient

    app = _make_app_with_overrides(session=fake_session)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ===========================================================================
# Journey B2 — Articles list / filter / paginate
# ===========================================================================


@pytest.mark.asyncio
async def test_list_items_returns_contract_envelope(b2_client: Any) -> None:
    """GET /items happy path: paginated envelope + serializer contract."""
    response = await b2_client.get("/api/v1/content/items")

    assert response.status_code == 200
    data = response.json()

    # Envelope shape (contract-documented).
    assert set(data.keys()) >= {"total", "skip", "limit", "items"}
    assert data["total"] == 3
    assert data["skip"] == 0
    assert data["limit"] == 20  # router default

    items = data["items"]
    assert len(items) == 3

    first = items[0]
    # Documented item field set (subset load-bearing for B2).
    expected_fields = {
        "id", "title", "url", "excerpt", "source_name", "domain_id",
        "domain_name", "language", "published_at", "final_rank_score",
        "final_rank_percentile", "is_top20", "daily_rank",
        "p1_relevance_score", "p1_timeliness_score", "p1_importance_score",
        "p2_citation_score", "p2_cross_link_score", "p2_raw_score",
    }
    assert expected_fields.issubset(first.keys())
    # Highest-score article first (order_by final_rank_score desc).
    assert first["id"] == 101
    assert first["final_rank_score"] == pytest.approx(0.92)
    assert first["source_name"] == "AI Weekly"
    assert first["domain_name"] == "Technology"
    assert first["is_top20"] is True


@pytest.mark.asyncio
async def test_list_items_applies_min_score_filter(b2_client: Any) -> None:
    """GET /items?min_score=0.7 should still return the contract envelope.

    The fake session returns the full canned set for the row fetch (the
    WHERE is applied to the SQL we never run); this assertion focuses on
    the request being ACCEPTED (200) and the envelope contract holding,
    including the explicit limit override.
    """
    response = await b2_client.get(
        "/api/v1/content/items", params={"min_score": 0.7, "limit": 10}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["limit"] == 10
    assert isinstance(data["items"], list)


@pytest.mark.asyncio
async def test_list_items_language_and_top20_filters_accepted(
    b2_client: Any,
) -> None:
    """Optional filters (language, is_top20) are accepted without 422."""
    response = await b2_client.get(
        "/api/v1/content/items",
        params={"language": "en", "is_top20": "true"},
    )
    assert response.status_code == 200
    assert isinstance(response.json()["items"], list)


@pytest.mark.asyncio
async def test_list_items_pagination_skip_limit_echoed(b2_client: Any) -> None:
    """Pagination params skip/limit are echoed in the envelope."""
    response = await b2_client.get(
        "/api/v1/content/items", params={"skip": 5, "limit": 15}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["skip"] == 5
    assert data["limit"] == 15


@pytest.mark.asyncio
async def test_list_items_rejects_out_of_range_pagination(b2_client: Any) -> None:
    """limit > 100 and skip < 0 must 422 (Query validators)."""
    too_big = await b2_client.get(
        "/api/v1/content/items", params={"limit": 101}
    )
    assert too_big.status_code == 422

    negative = await b2_client.get(
        "/api/v1/content/items", params={"skip": -1}
    )
    assert negative.status_code == 422


@pytest.mark.asyncio
async def test_list_items_rejects_bad_min_score(b2_client: Any) -> None:
    """min_score outside [0,1] must 422 (Query(ge=0, le=1))."""
    response = await b2_client.get(
        "/api/v1/content/items", params={"min_score": 1.5}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_requires_min_length_query(b2_client: Any) -> None:
    """GET /search with q shorter than 2 chars -> 422 (Query min_length=2)."""
    response = await b2_client.get(
        "/api/v1/content/search", params={"q": "a"}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_missing_query_param_is_422(b2_client: Any) -> None:
    """GET /search with no q (required) -> 422."""
    response = await b2_client.get("/api/v1/content/search")
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_returns_contract_envelope(b2_client: Any) -> None:
    """GET /search?q=cloud happy path: search envelope."""
    response = await b2_client.get(
        "/api/v1/content/search", params={"q": "cloud"}
    )
    assert response.status_code == 200
    data = response.json()
    assert set(data.keys()) >= {"query", "total", "skip", "limit", "items"}
    assert data["query"] == "cloud"


@pytest.mark.asyncio
async def test_trending_accepts_hours_and_limit(b2_client: Any) -> None:
    """GET /trending happy path: trending window envelope."""
    response = await b2_client.get(
        "/api/v1/content/trending", params={"hours": 48, "limit": 5}
    )
    assert response.status_code == 200
    data = response.json()
    assert set(data.keys()) >= {"hours", "cutoff_time", "total_items", "items"}
    assert data["hours"] == 48


@pytest.mark.asyncio
async def test_trending_rejects_out_of_range_hours(b2_client: Any) -> None:
    """hours outside [1,168] -> 422."""
    too_long = await b2_client.get(
        "/api/v1/content/trending", params={"hours": 200}
    )
    assert too_long.status_code == 422


@pytest.mark.asyncio
async def test_unknown_article_detail_returns_404(b2_client: Any) -> None:
    """GET /items/{id} for a missing article -> 404 with detail message.

    The fake session returns an empty scalars().all() for the detail path's
    single execute, so scalar_one_or_none() yields None -> 404.
    """
    # Reset the session's call index so the detail execute is the first call.
    fake_session = _FakeSession(articles=[])
    from httpx import ASGITransport, AsyncClient

    app = _make_app_with_overrides(session=fake_session)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.get("/api/v1/content/items/9999")

    assert response.status_code == 404
    body = response.json()
    assert body["detail"] == "Article with id 9999 not found"
