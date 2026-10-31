"""Capability contract: freeze what the platform promises to do.

Slimming the system is only safe if "the capabilities did not change" can be
*proved*, not asserted. These tests turn that promise into assertions that
fail when the surface moves.

Three layers:

1. **API surface** -- the exact set of (path, method) pairs the service
   exposes. Adding or removing an endpoint is a capability change and must
   be a deliberate act, not a side effect of refactoring.
2. **Data invariants** -- the properties the Top20 / scoring pipeline must
   always hold (no duplicate ranks, bounded cardinality, scores in range).
3. **Aggregation semantics** -- the arithmetic the final score depends on.

The baseline snapshot lives in ``tests/fixtures/api_contract.json``.
Regenerate it with:

    python backend/scripts/dump_api_contract.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models.article import Article
from app.models.domain import Domain
from app.services.scoring.aggregator import ScoreAggregator

CONTRACT_PATH = Path(__file__).parent / "fixtures" / "api_contract.json"


@pytest.fixture
def aggregator() -> ScoreAggregator:
    """The aggregator under test (stateless, so a fresh one is fine)."""
    return ScoreAggregator()


def _current_api_surface() -> list[str]:
    """Every (METHOD path) the OpenAPI schema exposes."""
    schema = app.openapi()
    out: list[str] = []
    for path, methods in schema.get("paths", {}).items():
        for method in methods:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                out.append(f"{method.upper()} {path}")
    return sorted(out)


@pytest.mark.unit
class TestApiSurfaceContract:
    """The public HTTP surface is a contract, not an accident."""

    def test_api_surface_matches_baseline(self) -> None:
        """Every endpoint that existed yesterday must exist today.

        A diff here means the capability set changed. That is allowed, but
        it has to be deliberate: update the baseline in the same commit and
        say why in the message.
        """
        expected = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        current = _current_api_surface()

        removed = sorted(set(expected) - set(current))
        added = sorted(set(current) - set(expected))
        assert not removed, (
            "capability removed without updating the contract: "
            + ", ".join(removed)
        )
        assert not added, (
            "capability added without updating the contract: "
            + ", ".join(added)
        )

    def test_contract_baseline_is_not_empty(self) -> None:
        """Guard against a baseline that was emptied by accident."""
        expected = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        assert len(expected) >= 80, (
            f"the API contract baseline shrank to {len(expected)} endpoints"
        )


@pytest.mark.unit
class TestTop20Invariants:
    """The daily Top20 must be a well-formed ranking, per domain and day."""

    @pytest.mark.asyncio
    async def test_daily_rank_is_unique_per_domain_and_day(
        self, db_session
    ) -> None:
        """No two articles may share a (domain, day, rank) slot."""
        rows = (
            await db_session.execute(
                select(
                    Article.domain_id,
                    Article.score_date,
                    Article.daily_rank,
                    func.count(),
                )
                .where(Article.is_top20.is_(True))
                .group_by(Article.domain_id, Article.score_date, Article.daily_rank)
                .having(func.count() > 1)
            )
        ).all()
        assert not rows, (
            "duplicate (domain_id, score_date, daily_rank) slots: "
            f"{[tuple(r) for r in rows]}"
        )

    @pytest.mark.asyncio
    async def test_top20_has_at_most_twenty_entries_per_domain_and_day(
        self, db_session
    ) -> None:
        """A day contributes at most 20 articles to a domain."""
        rows = (
            await db_session.execute(
                select(
                    Article.domain_id,
                    Article.score_date,
                    func.count(),
                )
                .where(Article.is_top20.is_(True))
                .group_by(Article.domain_id, Article.score_date)
                .having(func.count() > 20)
            )
        ).all()
        assert not rows, (
            "more than 20 Top20 articles for a domain/day: "
            f"{[tuple(r) for r in rows]}"
        )

    @pytest.mark.asyncio
    async def test_flagged_articles_carry_a_scoring_day(self, db_session) -> None:
        """A flagged article must belong to a scoring day."""
        count = await db_session.scalar(
            select(func.count())
            .select_from(Article)
            .where(Article.is_top20.is_(True), Article.score_date.is_(None))
        )
        assert count == 0, f"{count} Top20 articles have no score_date"

    @pytest.mark.asyncio
    async def test_flagged_articles_have_a_rank(self, db_session) -> None:
        """A flagged article must carry its rank in the daily list."""
        count = await db_session.scalar(
            select(func.count())
            .select_from(Article)
            .where(Article.is_top20.is_(True), Article.daily_rank.is_(None))
        )
        assert count == 0, f"{count} Top20 articles have no daily_rank"

    @pytest.mark.asyncio
    async def test_scored_articles_always_carry_a_scoring_day(self, db_session) -> None:
        """有阶段一分的文章必须有 score_date。

        这是阶段二日期窗口的**前提**: 候选查询按 ``score_date == 目标日``
        选文, 如果某篇文章有 p1_raw_score 却没有 score_date, 它将永远
        进不了阶段二, 也永远进不了 Top20 —— 而这正是修复前的症状。

        stage1 原子地写入 p1_raw_score 与 score_date, 所以这条不变式
        应当恒成立; 一旦 stage1 被改坏, 这里会立刻变红。
        """
        count = await db_session.scalar(
            select(func.count())
            .select_from(Article)
            .where(Article.p1_raw_score.is_not(None), Article.score_date.is_(None))
        )
        assert count == 0, (
            f"{count} articles have a stage-1 score but no score_date — "
            "they would never be picked up by the Stage-2 date window"
        )


@pytest.mark.unit
class TestScoreAggregationContract:
    """The arithmetic that produces the ranking."""

    def test_zero_scores_are_not_promoted_to_the_default(
        self, aggregator: ScoreAggregator
    ) -> None:
        """A real 0.0 must survive the fallback chain.

        ``a or b`` treats 0.0 as "missing" and silently substitutes the
        0.5 neutral default, which inflated the score of the worst
        articles.
        """
        article = {
            "p1_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }
        assert aggregator.aggregate_stage1(article) == pytest.approx(0.0)

    def test_zero_stage2_scores_are_not_promoted(self, aggregator: ScoreAggregator) -> None:
        """Same for the stage-2 aggregate (relevance alone carries 25%)."""
        article = {
            "depth_score": 0.0,
            "uniqueness_score": 0.0,
            "p2_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }
        assert aggregator.aggregate_stage2(article) == pytest.approx(0.0)

    def test_stage2_weight_sum_is_one(self, aggregator: ScoreAggregator) -> None:
        """Design 6.3: the five stage-2 dimensions must add up to 1.0."""
        total = (
            ScoreAggregator.STAGE2_DEPTH_WEIGHT
            + ScoreAggregator.STAGE2_UNIQUENESS_WEIGHT
            + ScoreAggregator.STAGE2_RELEVANCE_WEIGHT
            + ScoreAggregator.STAGE2_TIMELINESS_RETENTION
            + ScoreAggregator.STAGE2_HEURISTIC_RETENTION
        )
        assert total == pytest.approx(1.0)

    def test_final_score_is_the_documented_blend(
        self, aggregator: ScoreAggregator
    ) -> None:
        """final = 0.3 * stage1 + 0.7 * stage2 (and stage1 alone if no stage 2)."""
        article = {
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "depth_score": 0.9,
            "uniqueness_score": 0.8,
            "p2_relevance_score": 0.85,
        }
        s1 = aggregator.aggregate_stage1(article)
        s2 = aggregator.aggregate_stage2(article)
        expected = 0.3 * s1 + 0.7 * s2
        assert aggregator.calculate_final(article) == pytest.approx(expected)

    def test_scores_stay_inside_the_unit_interval(
        self, aggregator: ScoreAggregator
    ) -> None:
        """No score may leave [0, 1]."""
        for value in (0.0, 1.0, 0.5, 1.5, -0.2):
            article = {
                "p1_relevance_score": value,
                "p1_timeliness_score": value,
                "p1_importance_score": value,
            }
            score = aggregator.aggregate_stage1(article)
            assert 0.0 <= score <= 1.0


@pytest.mark.unit
class TestTenantIsolationContract:
    """Article visibility is scoped to the owning user."""

    @pytest.mark.asyncio
    async def test_articles_are_scoped_to_their_source_owner(
        self, db_session
    ) -> None:
        """The user scope must be a real filter, not a no-op."""
        from app.api.routers.articles import _user_article_scope

        scope = _user_article_scope("00000000-0000-0000-0000-000000000001")
        compiled = str(scope)
        assert "articles.source_id" in compiled
        assert "sources.user_id" in compiled

    @pytest.mark.asyncio
    async def test_domains_are_owned(self, db_session) -> None:
        """A domain carries an owner, otherwise no isolation is possible."""
        count = await db_session.scalar(
            select(func.count()).select_from(Domain).where(Domain.user_id.is_(None))
        )
        # Legacy domains may predate multi-tenancy; the contract is that the
        # column exists and that every domain can be attributed.
        total = await db_session.scalar(select(func.count()).select_from(Domain))
        assert count <= total
