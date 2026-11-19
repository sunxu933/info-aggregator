from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routers.articles import _article_to_response_dict
from app.models.article import Article, ProcessingStatus
from app.models.domain import Domain
from app.models.source import Source
from app.models.top20_snapshot import Top20Snapshot
from app.models.user import User
from app.schemas.article import ArticleResponse
from app.schemas.source import SourceUpdate
from app.services.content_fetcher.deduplicator.hash_dedup import HashDeduplicator
from app.services.llm_scoring.batch_scorer import BatchScorer
from app.tasks.scoring_tasks import _aggregate_scores_async, _generate_top20_async


def _domain(name: str) -> Domain:
    return Domain(name=name, status="active", keywords={"AI": 1.0})


def _source(domain_id: int, name: str = "Source") -> Source:
    return Source(
        name=name,
        url=f"https://{name.lower()}.example.com",
        domain_id=domain_id,
        source_type="rss",
        fetch_strategy="rss",
    )


def _article(
    source_id: int,
    domain_id: int,
    title: str,
    *,
    score: float = 0.8,
    p1: float = 0.8,
    p2: float = 0.8,
    score_date: date | None = None,
) -> Article:
    now = datetime.now(UTC).replace(tzinfo=None)
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://articles.example.com/{title}",
        content="A sufficiently long article body used by scoring tests.",
        published_at=now,
        fetched_at=now,
        processing_status=ProcessingStatus.COMPLETED,
        p1_raw_score=p1,
        p2_raw_score=p2,
        final_rank_score=score,
        score_date=score_date or now.date(),
        is_deleted=False,
        is_duplicate=False,
        hidden_by_feedback=False,
    )


def _db_patch(db_session: AsyncSession):
    @asynccontextmanager
    async def context():
        yield db_session

    return context


@pytest.mark.asyncio
async def test_article_response_keeps_stage2_relevance_and_score_date(
    db_session: AsyncSession,
) -> None:
    domain = _domain("Response domain")
    db_session.add(domain)
    await db_session.flush()
    source = _source(domain.id)
    db_session.add(source)
    await db_session.flush()
    article = _article(source.id, domain.id, "response")
    article.p2_relevance_score = 0.87
    db_session.add(article)
    await db_session.flush()

    response = ArticleResponse.model_validate(_article_to_response_dict(article))
    payload = response.model_dump(mode="json", by_alias=True)
    assert payload["p1_relevance_score"] is None
    assert payload["p2_relevance_score"] == 0.87
    assert payload["score_date"] == article.score_date.isoformat()
    assert payload["published_at"].endswith("Z")


@pytest.mark.asyncio
async def test_aggregation_preserves_zero_and_percentile_uses_final_score(
    db_session: AsyncSession,
) -> None:
    domain = _domain("Aggregation domain")
    db_session.add(domain)
    await db_session.flush()
    source = _source(domain.id)
    db_session.add(source)
    await db_session.flush()
    zero = _article(source.id, domain.id, "zero", score=0, p1=0, p2=0)
    high = _article(
        source.id, domain.id, "high-final", score=0.3, p1=1.0, p2=0.0
    )
    low = _article(
        source.id, domain.id, "low-final", score=0.277, p1=0.9, p2=0.01
    )
    for article in (zero, high, low):
        article.processing_status = ProcessingStatus.STAGE2_COMPLETED
        db_session.add(article)
    await db_session.flush()

    from unittest.mock import patch

    with patch("app.tasks.scoring_tasks.get_db_context", _db_patch(db_session)):
        await _aggregate_scores_async(domain.id, None)

    assert zero.final_rank_score == 0
    assert high.final_rank_score == pytest.approx(0.3)
    assert low.final_rank_score == pytest.approx(0.277)
    assert high.final_rank_percentile == pytest.approx(100)
    assert low.final_rank_percentile == pytest.approx(200 / 3)


@pytest.mark.asyncio
async def test_top20_snapshots_survive_later_generations(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    domain = _domain("Snapshot domain")
    db_session.add(domain)
    await db_session.flush()
    source = _source(domain.id)
    db_session.add(source)
    await db_session.flush()
    first = _article(source.id, domain.id, "first", score=0.9)
    second = _article(source.id, domain.id, "second", score=0.8)
    db_session.add_all([first, second])
    await db_session.flush()
    first_day = first.score_date

    from unittest.mock import patch

    with patch("app.tasks.scoring_tasks.get_db_context", _db_patch(db_session)):
        await _generate_top20_async(domain.id, first_day.isoformat())

    second_day = first_day + timedelta(days=1)
    first.score_date = second_day
    second.score_date = second_day
    first.final_rank_score = 0.7
    second.final_rank_score = 0.95
    await db_session.flush()
    with patch("app.tasks.scoring_tasks.get_db_context", _db_patch(db_session)):
        await _generate_top20_async(domain.id, second_day.isoformat())

    old = (
        await db_session.execute(
            select(Top20Snapshot).where(Top20Snapshot.score_date == first_day)
        )
    ).scalars().all()
    assert len(old) == 2
    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}", params={"score_date": first_day}
    )
    assert response.status_code == 200
    assert [item["article_id"] for item in response.json()["items"]] == [
        first.id,
        second.id,
    ]


@pytest.mark.asyncio
async def test_global_top20_orders_by_score_not_local_rank(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    articles = []
    for index, score in enumerate((0.8, 0.95, 0.9)):
        domain = _domain(f"Global {index}")
        db_session.add(domain)
        await db_session.flush()
        source = _source(domain.id, f"global-{index}")
        db_session.add(source)
        await db_session.flush()
        article = _article(source.id, domain.id, f"global-{index}", score=score)
        article.is_top20 = True
        article.daily_rank = index + 1
        articles.append(article)
        db_session.add(article)
    await db_session.flush()

    response = await client.get("/api/v1/articles/top20")
    assert response.status_code == 200
    assert [item["final_score"] for item in response.json()["items"]] == [
        0.95,
        0.9,
        0.8,
    ]


@pytest.mark.asyncio
async def test_same_url_is_allowed_for_different_sources(
    db_session: AsyncSession,
) -> None:
    first_domain = _domain("Tenant A domain")
    second_domain = _domain("Tenant B domain")
    first_user = User(username="tenant-a", email="a@example.com", password_hash="x")
    second_user = User(username="tenant-b", email="b@example.com", password_hash="x")
    db_session.add_all([first_user, second_user])
    await db_session.flush()
    first_domain.user_id = first_user.id
    second_domain.user_id = second_user.id
    second_domain.name = first_domain.name
    db_session.add_all([first_domain, second_domain])
    await db_session.flush()

    first_source = _source(first_domain.id, "tenant-a-source")
    second_source = _source(second_domain.id, "tenant-b-source")
    db_session.add_all([first_source, second_source])
    await db_session.flush()
    first = _article(first_source.id, first_domain.id, "same")
    second = _article(second_source.id, second_domain.id, "same")
    second.url = first.url
    db_session.add_all([first, second])
    await db_session.flush()
    assert first.id != second.id


def test_source_update_and_llm_cache_include_mutable_business_fields() -> None:
    update = SourceUpdate.model_validate(
        {"domain_id": 2, "fetch_strategy": "api", "name": "new"}
    )
    assert update.domain_id == 2
    assert update.fetch_strategy == "api"

    llm = type("LLM", (), {"provider_name": "deepseek", "model": "deepseek-chat"})()
    scorer = BatchScorer(llm)  # type: ignore[arg-type]
    article = {"title": "same", "full_content": "same body"}
    first = scorer._get_content_hash(article, {"id": 1, "keywords": {"AI": 1}})
    second = scorer._get_content_hash(article, {"id": 2, "keywords": {"AI": 1}})
    changed = scorer._get_content_hash(
        article, {"id": 1, "keywords": {"Robotics": 1}}
    )
    assert first != second
    assert first != changed


def test_dedup_keys_are_scoped_by_domain() -> None:
    dedup = HashDeduplicator(None)
    first = dedup.for_domain(1)._key("dedup:url:", "abc")
    second = dedup.for_domain(2)._key("dedup:url:", "abc")
    legacy = dedup._key("dedup:url:", "abc")
    assert first != second
    assert legacy == "dedup:url:abc"


@pytest.mark.asyncio
async def test_fetch_dispatch_identity_separates_stale_and_fresh_messages(
    db_session: AsyncSession,
) -> None:
    from app.models.fetch_task import FetchTask
    from app.tasks.fetch_tasks import _claim_fetch_task_row, _create_pending_fetch_task

    domain = _domain("Dispatch domain")
    db_session.add(domain)
    await db_session.flush()
    source = _source(domain.id, "dispatch-source")
    db_session.add(source)
    await db_session.flush()
    old_row_id, old_dispatch = await _create_pending_fetch_task(db_session, source)
    old_row = await db_session.get(FetchTask, old_row_id)
    assert old_row is not None
    old_row.status = "failed"
    await db_session.flush()

    claimed_old = await _claim_fetch_task_row(
        db_session, source.id, dispatch_id=old_dispatch
    )
    assert claimed_old is None

    new_row_id, new_dispatch = await _create_pending_fetch_task(db_session, source)
    assert new_dispatch != old_dispatch
    claimed_new = await _claim_fetch_task_row(
        db_session, source.id, dispatch_id=new_dispatch
    )
    assert claimed_new == new_row_id
    new_row = await db_session.get(FetchTask, new_row_id)
    assert new_row is not None
    assert new_row.status == "running"


@pytest.mark.asyncio
async def test_translation_failure_records_retry_and_closes_client(
    db_session: AsyncSession,
) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from app.services.translation import service as translation_service

    domain = _domain("Translation domain")
    db_session.add(domain)
    await db_session.flush()
    source = _source(domain.id, "translation-source")
    db_session.add(source)
    await db_session.flush()
    article = _article(source.id, domain.id, "English article")
    article.title = "English article"
    article.translation_checked = False
    db_session.add(article)
    await db_session.flush()

    llm = MagicMock()
    llm.chat = AsyncMock(side_effect=RuntimeError("upstream unavailable"))
    llm.close = AsyncMock()
    with patch.object(translation_service, "create_llm_client", return_value=llm), patch.object(
        translation_service, "get_db_context", _db_patch(db_session)
    ):
        result = await translation_service.translate_pending_articles(limit=10)

    assert result["failed"] == 1
    await db_session.refresh(article)
    assert article.translation_retry_count == 1
    assert article.translation_attempted_at is not None
    llm.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_domain_edit_invalidates_embedding(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    from unittest.mock import MagicMock, patch

    domain = _domain("Embedding domain")
    domain.embedding = "legacy-vector"  # SQLite compatibility patch stores text
    db_session.add(domain)
    await db_session.flush()

    task = MagicMock()
    task.id = "rebuild-task"
    with patch("app.api.routers.domains.broker_delay", return_value=task):
        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"keywords": {"Robotics": 1.0}},
        )
    assert response.status_code == 200, response.text
    await db_session.refresh(domain)
    assert domain.embedding is None


@pytest.mark.asyncio
async def test_source_edit_updates_domain_and_fetch_strategy(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    first_domain = _domain("Source old domain")
    second_domain = _domain("Source new domain")
    db_session.add_all([first_domain, second_domain])
    await db_session.flush()
    source = _source(first_domain.id, "editable-source")
    db_session.add(source)
    await db_session.flush()

    response = await client.put(
        f"/api/v1/sources/{source.id}",
        json={"domain_id": second_domain.id, "fetch_strategy": "api"},
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(source)
    assert source.domain_id == second_domain.id
    assert source.fetch_strategy == "api"


@pytest.mark.asyncio
async def test_vector_dedup_reuses_embeddings_within_instance() -> None:
    from unittest.mock import AsyncMock, MagicMock

    import numpy as np

    from app.services.content_fetcher.deduplicator.vector_dedup import VectorDeduplicator

    service = MagicMock()
    service.batch_encode = AsyncMock(return_value=np.asarray([[1.0, 0.0]]))
    dedup = VectorDeduplicator(service)

    first = await dedup.batch_encode(["same content"])
    second = await dedup.batch_encode(["same content"])

    assert first[0] is not None
    assert second[0] is not None
    service.batch_encode.assert_awaited_once()
