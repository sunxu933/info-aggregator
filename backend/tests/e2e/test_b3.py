"""
E2E journey B3 — Domains + content endpoints.

Verifies the documented contract for the canonical Pydantic-backed
routers that are aggregated under ``api_router`` and mounted by the
application factory at ``/api/v1``:

* ``/api/v1/domains``  — CRUD, discovery trigger, domain stats.
* ``/api/v1/articles`` — listing, single-article retrieval, Top20,
  daily partitioning.

The spec drives the FastAPI app in-process through the shared
``client`` fixture (``httpx.AsyncClient(app=app)``) and stages all
domain/article rows through the function-scoped ``db_session`` fixture,
mirroring the pattern in ``tests/test_api_articles.py``.

External surfaces that would otherwise leave the process are mocked:

* Redis — never contacted (no route in this journey touches it, but the
  ``isolated_client`` fixture wires the accessor just in case).
* Celery — ``trigger_discovery.delay`` is patched at the router module
  boundary so ``POST /domains/{id}/discover`` returns 200 without
  contacting a broker.
* HTTP fetchers / LLM — not exercised by this journey, but stubbed
  fixtures are available from ``tests/e2e/conftest.py`` if extended.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


# ---------------------------------------------------------------------------
# Helpers (immutable, pure — no in-place mutation of caller dicts)
# ---------------------------------------------------------------------------
def _domain_payload(name: str, **overrides: Any) -> dict[str, Any]:
    """Build an immutable POST /domains body with optional overrides."""
    base: dict[str, Any] = {
        "name": name,
        "description": f"{name} domain — B3 e2e",
        "keywords": {"ai": 1.0, "ml": 0.8},
        "status": "active",
    }
    return {**base, **overrides}


async def _stage_domain(
    db_session: AsyncSession,
    *,
    name: str,
    status: str = "active",
) -> Domain:
    """Persist a Domain and flush so its id is populated."""
    domain = Domain(name=name, description=f"{name} domain", status=status)
    db_session.add(domain)
    await db_session.flush()
    return domain


async def _stage_source(
    db_session: AsyncSession,
    *,
    domain_id: int,
    name: str = "B3 Source",
) -> Source:
    source = Source(
        name=name,
        url=f"https://{name.lower().replace(' ', '-')}.example.com",
        source_type="rss",
        domain_id=domain_id,
        is_active=True,
        status="active",
    )
    db_session.add(source)
    await db_session.flush()
    return source


async def _stage_article(
    db_session: AsyncSession,
    *,
    source_id: int,
    domain_id: int,
    title: str,
    url: str,
    final_rank_score: float | None = None,
    final_rank_percentile: float | None = None,
    fetched_at: datetime | None = None,
    is_duplicate: bool = False,
    language: str = "en",
    is_top20: bool = False,
    daily_rank: int | None = None,
    score_date: date | None = None,
) -> Article:
    fetched = fetched_at or datetime.utcnow()
    article = Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=url,
        excerpt=f"{title} — excerpt",
        published_at=datetime.utcnow() - timedelta(hours=1),
        fetched_at=fetched,
        processing_status="completed",
        final_rank_score=final_rank_score,
        final_rank_percentile=final_rank_percentile,
        language=language,
        word_count=300,
        is_duplicate=is_duplicate,
        # The Top20 endpoints read the flag the scoring task writes and
        # filter by the scoring day.
        is_top20=is_top20,
        daily_rank=daily_rank,
        score_date=score_date if score_date is not None else fetched.date(),
    )
    db_session.add(article)
    await db_session.flush()
    return article


# ---------------------------------------------------------------------------
# Domains journey
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_domains_full_lifecycle(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """POST -> GET list -> GET by id -> PUT -> GET reflects update."""
    # --- Create ---
    create_resp = await client.post("/api/v1/domains", json=_domain_payload("B3 Lifecycle"))
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["name"] == "B3 Lifecycle"
    assert created["status"] == "active"
    assert created["keywords"] == {"ai": 1.0, "ml": 0.8}
    assert "id" in created and isinstance(created["id"], int)
    assert "created_at" in created and "updated_at" in created
    domain_id = created["id"]

    # --- List contains the new domain ---
    list_resp = await client.get("/api/v1/domains", params={"limit": 100})
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert listed["total"] >= 1
    assert any(item["id"] == domain_id for item in listed["items"])
    assert listed["page"] == 1
    assert listed["page_size"] == 100

    # --- Single retrieval ---
    get_resp = await client.get(f"/api/v1/domains/{domain_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == domain_id

    # --- Update (immutable patch body — no mutation of `created`) ---
    update_body = {
        "description": "Updated B3 description",
        "status": "inactive",
    }
    update_resp = await client.put(f"/api/v1/domains/{domain_id}", json=update_body)
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["description"] == "Updated B3 description"
    assert updated["status"] == "inactive"
    assert updated["id"] == domain_id

    # --- Confirm persistence ---
    refetch = await client.get(f"/api/v1/domains/{domain_id}")
    assert refetch.json()["status"] == "inactive"


@pytest.mark.asyncio
async def test_domains_create_duplicate_returns_409(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """Re-creating a domain name yields 409 with the documented detail."""
    await _stage_domain(db_session, name="B3 Dup")
    # The route handler reads through a SEPARATE AsyncSession (see app/db/base.get_db),
    # so the staged row must be committed — not merely flushed — to be visible.
    await db_session.commit()

    resp = await client.post("/api/v1/domains", json=_domain_payload("B3 Dup"))
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Domain with name 'B3 Dup' already exists"


@pytest.mark.asyncio
async def test_domains_get_unknown_returns_404(client: AsyncClient):
    """A missing domain id yields the documented 404 envelope."""
    resp = await client.get("/api/v1/domains/999999")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Domain with id 999999 not found"


@pytest.mark.asyncio
async def test_domains_discover_triggers_celery_and_returns_200(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """POST /domains/{id}/discover dispatches the Celery task and returns
    DiscoveryTriggerResponse without contacting a broker."""
    domain = await _stage_domain(db_session, name="B3 Discover", status="active")
    # Commit so the route's separate session can resolve the domain.
    await db_session.commit()

    fake_task = MagicMock()
    fake_task.id = "b3-discover-task-id"
    with patch(
        "app.api.routers.domains.trigger_discovery_task",
        new=MagicMock(delay=MagicMock(return_value=fake_task)),
    ):
        resp = await client.post(f"/api/v1/domains/{domain.id}/discover")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["domain_id"] == domain.id
    assert body["task_id"] == "b3-discover-task-id"
    assert body["status"] == "triggered"
    assert "triggered" in body["message"]


@pytest.mark.asyncio
async def test_domains_discover_inactive_returns_400(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """An inactive domain cannot trigger discovery."""
    domain = await _stage_domain(db_session, name="B3 Inactive Disc", status="inactive")
    # Commit so the route's separate session can resolve the domain.
    await db_session.commit()
    resp = await client.post(f"/api/v1/domains/{domain.id}/discover")
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Cannot trigger discovery for inactive domain"


@pytest.mark.asyncio
async def test_domains_stats_returns_zero_counts_for_empty_domain(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """GET /domains/{id}/stats returns zeros for a freshly-created domain."""
    domain = await _stage_domain(db_session, name="B3 Stats")
    # Commit so the route's separate session can resolve the domain.
    await db_session.commit()
    resp = await client.get(f"/api/v1/domains/{domain.id}/stats")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["domain_id"] == domain.id
    assert body["domain_name"] == "B3 Stats"
    assert body["total_sources"] == 0
    assert body["active_sources"] == 0
    assert body["total_articles"] == 0
    assert body["articles_last_24h"] == 0


@pytest.mark.asyncio
async def test_domains_delete_blocked_when_sources_exist(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """DELETE /domains/{id} returns 400 when associated sources block removal."""
    domain = await _stage_domain(db_session, name="B3 Delete Blocked")
    await _stage_source(db_session, domain_id=domain.id, name="Blocker Source")
    # Commit so the route's separate session sees both rows.
    await db_session.commit()

    resp = await client.delete(f"/api/v1/domains/{domain.id}")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "associated sources" in detail


# ---------------------------------------------------------------------------
# Articles / content journey
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_articles_list_empty_for_fresh_domain(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """GET /articles filtered by domain returns empty pagination shape."""
    domain = await _stage_domain(db_session, name="B3 Articles Empty")
    # Commit so the route's separate session can resolve the domain filter.
    await db_session.commit()
    resp = await client.get(
        "/api/v1/articles", params={"domain_id": domain.id, "limit": 10}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["page"] == 1
    assert body["pages"] == 0


@pytest.mark.asyncio
async def test_articles_list_and_detail_roundtrip(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """Stage two articles, list them, then fetch one by id."""
    domain = await _stage_domain(db_session, name="B3 Articles Populated")
    source = await _stage_source(db_session, domain_id=domain.id, name="B3 Art Src")

    now = datetime.utcnow()
    high = await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="High-Rank B3 Article",
        url="https://b3.example.com/high",
        final_rank_score=0.92,
        final_rank_percentile=97.0,
        fetched_at=now,
    )
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="Mid-Rank B3 Article",
        url="https://b3.example.com/mid",
        final_rank_score=0.55,
        final_rank_percentile=60.0,
        fetched_at=now - timedelta(hours=2),
    )
    await db_session.commit()

    # --- List filtered to this domain ---
    list_resp = await client.get(
        "/api/v1/articles", params={"domain_id": domain.id, "limit": 50}
    )
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert listed["total"] == 2
    titles = {item["title"] for item in listed["items"]}
    assert titles == {"High-Rank B3 Article", "Mid-Rank B3 Article"}

    # --- Detail round-trips key fields ---
    detail_resp = await client.get(f"/api/v1/articles/{high.id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["id"] == high.id
    assert detail["title"] == "High-Rank B3 Article"
    assert detail["url"] == "https://b3.example.com/high"
    assert detail["source_id"] == source.id
    assert detail["domain_id"] == domain.id
    # ArticleResponse serialises via FastAPI using by_alias=True, so the
    # FinalRank fields appear under their *alias* names (which match the
    # ORM column names): ``final_rank_score`` / ``final_rank_percentile``.
    assert "final_rank_score" in detail
    assert "final_rank_percentile" in detail


@pytest.mark.asyncio
async def test_articles_get_unknown_returns_404(client: AsyncClient):
    """GET /articles/{id} on a missing id returns the documented 404."""
    resp = await client.get("/api/v1/articles/888888")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Article with id 888888 not found"


@pytest.mark.asyncio
async def test_articles_top20_returns_scored_items_desc(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """GET /articles/top20/{domain_id} returns scored items ordered by score."""
    domain = await _stage_domain(db_session, name="B3 Top20")
    source = await _stage_source(db_session, domain_id=domain.id, name="B3 Top Src")

    today = datetime.utcnow()
    # Stage 3 non-duplicate articles with final scores, fetched today.
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="B3 Rank 1",
        url="https://b3.example.com/top20-r1",
        final_rank_score=0.95,
        final_rank_percentile=99.0,
        fetched_at=today,
        is_top20=True,
        daily_rank=1,
    )
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="B3 Rank 2",
        url="https://b3.example.com/top20-r2",
        final_rank_score=0.80,
        final_rank_percentile=90.0,
        fetched_at=today,
        is_top20=True,
        daily_rank=2,
    )
    # A duplicate must be excluded from the Top20 set.
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="B3 Dup (excluded)",
        url="https://b3.example.com/top20-dup",
        final_rank_score=0.99,
        final_rank_percentile=99.9,
        fetched_at=today,
        is_duplicate=True,
    )
    await db_session.commit()

    # Pass score_date explicitly to avoid timezone mismatch with date.today()
    today_str = today.strftime("%Y-%m-%d")
    resp = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["domain_id"] == domain.id
    assert body["domain_name"] == "B3 Top20"
    assert len(body["items"]) == 2
    assert body["items"][0]["rank"] == 1
    assert body["items"][0]["title"] == "B3 Rank 1"
    assert body["items"][1]["rank"] == 2
    assert body["items"][1]["title"] == "B3 Rank 2"
    assert body["total_articles"] >= 2


@pytest.mark.asyncio
async def test_articles_top20_unknown_domain_returns_404(client: AsyncClient):
    """Top20 for a missing domain yields the documented 404."""
    resp = await client.get("/api/v1/articles/top20/777777")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Domain with id 777777 not found"


@pytest.mark.asyncio
async def test_articles_daily_invalid_date_returns_400(client: AsyncClient):
    """GET /articles/daily/{date_str} rejects malformed dates with 400."""
    resp = await client.get("/api/v1/articles/daily/not-a-date")
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Invalid date format. Use YYYY-MM-DD"


@pytest.mark.asyncio
async def test_articles_daily_filters_by_fetched_at(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """GET /articles/daily/{YYYY-MM-DD} partitions by fetched_at date."""
    domain = await _stage_domain(db_session, name="B3 Daily")
    source = await _stage_source(db_session, domain_id=domain.id, name="B3 Daily Src")

    target_day = datetime.utcnow().replace(hour=12, minute=0, second=0, microsecond=0)
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="B3 Today Article",
        url="https://b3.example.com/daily-today",
        fetched_at=target_day,
    )
    # An article fetched a week ago must NOT appear in today's slice.
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain.id,
        title="B3 Week-Ago Article",
        url="https://b3.example.com/daily-weekago",
        fetched_at=target_day - timedelta(days=7),
    )
    await db_session.commit()

    date_str = target_day.strftime("%Y-%m-%d")
    resp = await client.get(f"/api/v1/articles/daily/{date_str}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    titles = {item["title"] for item in body["items"]}
    assert "B3 Today Article" in titles
    assert "B3 Week-Ago Article" not in titles


# ---------------------------------------------------------------------------
# Combined journey: domain + content
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_domain_to_articles_flow(
    db_session: AsyncSession,
    client: AsyncClient,
):
    """End-to-end: create domain -> stage content -> read via article APIs.

    Demonstrates the full B3 journey across the domains and articles
    routers within a single transaction.
    """
    # 1. Create domain through the API (immutable payload).
    create = await client.post(
        "/api/v1/domains",
        json=_domain_payload(
            "B3 Flow Domain",
            description="Cross-router journey domain",
        ),
    )
    assert create.status_code == 201
    domain_id = create.json()["id"]

    # 2. Stage a source + article directly (simulating a successful fetch
    #    cycle) so the content endpoints have data to return.
    source = await _stage_source(
        db_session, domain_id=domain_id, name="B3 Flow Source"
    )
    await _stage_article(
        db_session,
        source_id=source.id,
        domain_id=domain_id,
        title="B3 Flow Article",
        url="https://b3.example.com/flow-article",
        final_rank_score=0.88,
        final_rank_percentile=95.5,
    )
    await db_session.commit()

    # 3. Domain stats reflect the new source.
    stats = await client.get(f"/api/v1/domains/{domain_id}/stats")
    assert stats.status_code == 200
    stats_body = stats.json()
    assert stats_body["total_sources"] >= 1
    assert stats_body["total_articles"] >= 1

    # 4. Article list scoped to the domain includes the staged article.
    articles = await client.get(
        "/api/v1/articles", params={"domain_id": domain_id}
    )
    assert articles.status_code == 200
    art_body = articles.json()
    assert any(
        item["title"] == "B3 Flow Article" for item in art_body["items"]
    ), art_body
