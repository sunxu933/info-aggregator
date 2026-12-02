"""Scoring failure lifecycle, provenance and readiness regressions."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from app.models.article import Article, ProcessingStatus
from app.models.domain import Domain
from app.models.source import Source
from app.services.llm_scoring.base import build_section_content_preview
from app.services.llm_scoring.batch_scorer import BatchScorer
from app.tasks.scoring_tasks import _score_stage1_async, _score_stage2_async
from tests.test_tasks_scoring import _make_db_context_patch


async def _seed(db_session):
    domain = Domain(name="Lifecycle", status="active", keywords={"AI": 1.0}, semantic_config={"required_groups": {"ai": ["AI"]}})
    db_session.add(domain)
    await db_session.flush()
    source = Source(name="LifecycleSource", url="https://example.com", domain_id=domain.id)
    db_session.add(source)
    await db_session.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Lifecycle article",
        url="https://example.com/lifecycle",
        content="AI " * 2000,
        excerpt="AI lifecycle",
        published_at=datetime.now(UTC),
        fetched_at=datetime.now(UTC),
    )
    db_session.add(article)
    await db_session.commit()
    with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
        await _score_stage1_async(domain.id)
    return domain, article


def _batch(results):
    scorer = AsyncMock()
    scorer.batch_score = AsyncMock(return_value=results)
    return scorer


@pytest.mark.asyncio
async def test_parse_failure_never_produces_score_and_retries_are_bounded(db_session):
    domain, article = await _seed(db_session)
    with (
        patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)),
        patch("app.tasks.scoring_tasks.create_llm_client"),
        patch("app.tasks.scoring_tasks.BatchScorer") as scorer_type,
    ):
        scorer = _batch([{
            "parse_failed": True,
            "depth_score": 0.5,
            "uniqueness_score": 0.5,
            "relevance_score": 0.5,
        }])
        scorer_type.return_value = scorer
        first = await _score_stage2_async(domain.id, None, 10)
        assert first["success"] is False
        assert article.processing_status == ProcessingStatus.STAGE2_FAILED
        assert article.stage2_parse_retry_count == 1
        assert article.p2_raw_score is None
        assert article.final_rank_score is None

        await _score_stage2_async(domain.id, None, 10)
        assert article.stage2_parse_retry_count == 2
        third = await _score_stage2_async(domain.id, None, 10)
        assert third["articles_scored"] == 0
        assert scorer_type.return_value.batch_score.await_count == 2


@pytest.mark.asyncio
async def test_valid_rescore_restores_quality_flag_and_records_provenance(db_session):
    domain, article = await _seed(db_session)
    article.is_low_quality = True
    with (
        patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)),
        patch("app.tasks.scoring_tasks.create_llm_client"),
        patch("app.tasks.scoring_tasks.BatchScorer") as scorer_type,
    ):
        scorer_type.return_value = _batch([{
            "depth_score": 0.82,
            "uniqueness_score": 0.73,
            "relevance_score": 0.91,
            "reasoning": "Valid score",
            "provider": "glm",
            "model": "test-model",
            "content_char_count": 8000,
            "content_preview_char_count": 6000,
        }])
        result = await _score_stage2_async(domain.id, None, 10)
    assert result["success"] is True
    assert article.is_low_quality is False
    assert article.stage2_parse_retry_count == 0
    assert article.extra_metadata["stage2_scoring"]["model"] == "test-model"
    assert article.extra_metadata["stage2_scoring"]["content_preview_char_count"] == 6000


def test_content_preview_covers_beginning_middle_and_end():
    content = "A" * 3000 + "B" * 3000 + "C" * 3000
    preview = build_section_content_preview(content)
    assert preview.startswith("[开头]")
    assert "[中部]" in preview
    assert "[结尾]" in preview
    assert preview.endswith("C" * 1000)
    assert "B" * 1000 in preview
    assert len(preview) < len(content)


def test_cache_hash_includes_semantics_and_prompt_version():
    llm = AsyncMock()
    llm.provider_name = "glm"
    llm.model = "model"
    scorer = BatchScorer(llm)
    article = {"title": "A", "full_content": "body"}
    base = {"id": 1, "name": "domain", "semantic_config": {"required_groups": {"a": ["AI"]}}}
    changed = {"id": 1, "name": "domain", "semantic_config": {"required_groups": {"a": ["ML"]}}}
    original_hash = scorer._get_content_hash(article, base)
    assert original_hash != scorer._get_content_hash(article, changed)
    with patch("app.services.llm_scoring.batch_scorer.QUALITY_SCORING_PROMPT_VERSION", "other"):
        assert scorer._get_content_hash(article, base) != original_hash


@pytest.mark.asyncio
async def test_readiness_uses_real_dependency_probes(auth_client, monkeypatch):
    from app import main as main_module

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, _query):
            return None

    class Engine:
        def connect(self):
            return Connection()

    import app.db.base as db_base
    import app.db.redis as redis_module

    redis = AsyncMock()
    redis.ping = AsyncMock(return_value=True)
    monkeypatch.setattr(db_base, "engine", Engine())
    monkeypatch.setattr(redis_module, "get_redis", AsyncMock(return_value=redis))
    monkeypatch.setattr(main_module.settings, "app_env", "testing")
    response = await auth_client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"

    class BrokenEngine(Engine):
        def connect(self):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(db_base, "engine", BrokenEngine())
    response = await auth_client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"
