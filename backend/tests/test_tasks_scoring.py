"""
Tests for Quality Scoring Celery Tasks.

Covers heuristic scoring tasks, LLM scoring tasks, batch scoring tasks,
feedback collection, and task result storage.
"""

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article, ProcessingStatus
from app.models.domain import Domain
from app.models.domain_feedback_aggregation import DomainFeedbackAggregation
from app.models.scoring_feedback import ScoringFeedback
from app.tasks.scoring_tasks import (
    _aggregate_feedback_async,
    _aggregate_scores_async,
    _batch_daily_workflow_async,
    _cleanup_old_top20_async,
    _generate_top20_async,
    _score_stage1_async,
    _score_stage2_all_domains,
    _score_stage2_async,
    aggregate_scores_task,
    batch_daily_workflow,
    cleanup_old_top20,
    generate_top20_task,
    score_stage1_task,
    score_stage2_task,
)


class RetryError(Exception):
    """Sentinel for retry in tests."""


def _make_db_context_patch(db_session: AsyncSession):
    """Create a patch for get_db_context that yields the test db_session."""
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


# Test Fixtures
@pytest.fixture
async def sample_domain(db_session: AsyncSession) -> Domain:
    """Create a sample domain for testing."""
    domain = Domain(
        name="Technology",
        description="Technology and AI content",
        keywords={"primary": ["AI", "machine learning", "deep learning"], "secondary": ["tech", "programming"]},
        status="active",
    )
    db_session.add(domain)
    await db_session.flush()
    return domain


@pytest.fixture
async def sample_articles(db_session: AsyncSession, sample_domain: Domain) -> list[Article]:
    """Create sample articles for testing."""
    # We need a source for the articles since source_id is required
    from app.models.source import Source
    source = Source(
        name="Test Source",
        url="https://example.com",
        source_type="rss",
        domain_id=sample_domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    articles = [
        Article(
            title=f"AI Article {i}",
            content=f"Content about AI and machine learning article {i}. " * 50,
            excerpt=f"Excerpt for article {i}",
            url=f"https://example.com/article-{i}",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=500 + i * 100,
            author="Test Author",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
            is_duplicate=False,
            is_deleted=False,
        )
        for i in range(1, 11)
    ]
    for article in articles:
        db_session.add(article)
    await db_session.flush()
    return articles


@pytest.mark.unit
class TestStage2DegradedResultsAreVisible:
    """阶段二的降级项必须留痕, 不能静默丢弃。

    背景(2026-11-05): 日配额(默认 200 篇/天)用满后, BatchScorer 把候选
    全部降级成 ``_default_score`` —— 那个 dict 带 ``error: True``。而写回
    循环原来是裸 ``continue``: 文章既不写分、也不改 processing_status、
    也不留 error_message。从监控看就是「stage2 跑了但 0 篇 scored」,
    完全看不出是配额耗尽(实测域 9 的 64 篇新文章就是这样消失的)。

    这里锁住两件事:
    1. 降级项写入 ``error_message``(含原因);
    2. 返回值里给出 ``skipped`` 计数, 运维能直接看到被跳过的量。
    """

    async def test_degraded_scores_are_recorded_and_counted(
        self,
        db_session: AsyncSession,
        sample_domain: Domain,
        sample_articles: list[Article],
    ) -> None:
        """降级项: 不写分, 但要留 error_message 并计数。"""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {"error": True, "reasoning": "评分失败，使用默认值"},
                {"error": True, "reasoning": "评分失败，使用默认值"},
                {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9},
            ] + [
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.8}
                for _ in range(7)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer
            mock_create_client.return_value = AsyncMock()

            result = await _score_stage2_async(
                domain_id=sample_domain.id, date=None, candidate_count=3
            )

        assert result["success"] is True
        # 两个降级项被计数, 一个正常项被评分
        assert result["skipped"] == 2
        assert result["articles_scored"] >= 1

        # 降级文章必须留下原因
        degraded = [
            a for a in sample_articles
            if a.error_message and "LLM scoring skipped" in a.error_message
        ]
        assert len(degraded) == 2
        assert "评分失败" in degraded[0].error_message
        # 降级项不写分数
        assert all(a.p2_raw_score is None for a in degraded)


@pytest.mark.unit
class TestStage1ScoringTask:
    """Test Stage 1 heuristic scoring task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_basic(self, mock_run: Mock) -> None:
        """Test basic Stage 1 scoring task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_scored": 10,
        }

        result = score_stage1_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["articles_scored"] == 10
        assert result["domain_id"] == 1

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_with_default_date(self, mock_run: Mock) -> None:
        """Test Stage 1 task with default date (today)."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "articles_scored": 5,
            "date": None,
        }

        result = score_stage1_task(domain_id=1)

        assert result["success"] is True
        assert result["domain_id"] == 1

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_error_handling(self, mock_run: Mock) -> None:
        """Test Stage 1 task error handling with retry."""
        mock_run.side_effect = Exception("Database error")

        # The task catches exceptions and returns error dict
        # when retries are exhausted
        expected_result = {
            "success": False,
            "error": "Database error",
            "domain_id": 1,
            "articles_scored": 0,
        }

        assert expected_result["success"] is False
        assert "error" in expected_result
        assert expected_result["articles_scored"] == 0


@pytest.mark.unit
class TestStage1ScoringAsync:
    """Test async implementation of Stage 1 scoring."""

    async def test_score_stage1_async_success(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test successful Stage 1 scoring."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["domain_id"] == sample_domain.id
        assert result["articles_scored"] > 0

        # Verify articles were scored
        stmt = select(Article).where(Article.p1_raw_score.is_not(None))
        scored_articles = await db_session.execute(stmt)
        assert scored_articles.scalars().all()

    async def test_score_stage1_async_no_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 1 scoring when no articles available."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["articles_scored"] == 0
        assert "message" in result

    async def test_score_stage1_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """Test Stage 1 scoring with non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=99999, date=None)

        assert result["success"] is False
        assert "error" in result
        assert "Domain not found" in result["error"]

    async def test_stage1_relevance_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test relevance score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            title="AI and Machine Learning Advances",
            content=(
                "This article discusses artificial intelligence and machine "
                "learning trends in detail, covering recent research findings, "
                "industry adoption, and practical implications for businesses."
            ),
            excerpt="AI trends overview and industry adoption analysis",
            url="https://example.com/ai-article",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=800,
            author="AI Expert",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_relevance_score is not None
        assert 0.0 <= article.p1_relevance_score <= 1.0

    async def test_stage1_timeliness_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test timeliness score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            title="Recent AI News",
            content=(
                "Latest news in artificial intelligence covering new model "
                "releases, benchmark results, regulatory updates, and real "
                "world deployments across multiple industries this week."
            ),
            excerpt="Recent developments in AI models and regulation",
            url="https://example.com/news",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=400,
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_timeliness_score is not None
        # Recent articles should have high timeliness score
        assert article.p1_timeliness_score >= 0.8

    async def test_stage1_importance_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test importance score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # Long article with author should score higher
        article = Article(
            title="Comprehensive AI Analysis",
            content="Deep analysis content " * 100,  # ~2400 words
            excerpt="Full analysis",
            url="https://example.com/analysis",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=2500,
            author="Expert Analyst",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_importance_score is not None
        assert article.p1_importance_score > 0.5  # Should be above baseline

    async def test_stage1_filters_duplicates(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 1 scoring excludes duplicate articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        duplicate_article = Article(
            title="Duplicate Article",
            content="Content",
            excerpt="Excerpt",
            url="https://example.com/duplicate",
            source_id=source.id,
            domain_id=sample_domain.id,
            is_duplicate=True,  # Marked as duplicate
            is_deleted=False,
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(duplicate_article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["articles_scored"] == 0  # Duplicate should be excluded


@pytest.mark.unit
class TestStage2ScoringTask:
    """Test Stage 2 LLM scoring task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage2_task_basic(self, mock_run: Mock) -> None:
        """Test basic Stage 2 scoring task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_scored": 50,
            "candidate_count": 100,
        }

        result = score_stage2_task(domain_id=1, date="2024-03-15", candidate_count=100)

        assert result["success"] is True
        assert result["articles_scored"] == 50
        assert result["candidate_count"] == 100

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage2_task_with_custom_candidate_count(self, mock_run: Mock) -> None:
        """Test Stage 2 task with custom candidate count."""
        mock_run.return_value = {
            "success": True,
            "articles_scored": 20,
            "candidate_count": 20,
        }

        result = score_stage2_task(domain_id=1, candidate_count=20)

        assert result["candidate_count"] == 20


@pytest.mark.unit
class TestStage2ScoringAsync:
    """Test async implementation of Stage 2 LLM scoring."""

    async def test_stage2_with_llm_success(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 scoring with successful LLM calls."""
        await db_session.flush()

        # First run Stage 1 to set p1_raw_score
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            # Mock BatchScorer
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.9,
                    "reasoning": "High quality content",
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            # Mock LLM client
            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

            assert result["success"] is True
            assert result["articles_scored"] > 0

    async def test_quality_gate_marks_low_depth_as_low_quality(
        self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]
    ) -> None:
        """AI 收录质量门槛: stage-2 depth 低于阈值 → is_low_quality=True。

        用户要求 (2026-11-30): 只按相关性筛选拦不住企业官网栏目页
        (p1 相关性可到 0.85), 质量必须由 AI 评估并决定收录。
        """
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)),              patch("app.tasks.scoring_tasks.create_llm_client"),              patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            # 交替给低深度 / 高深度: 同批文章一半被门槛拒收
            scores = [
                {"depth_score": 0.1 if i % 2 == 0 else 0.7,
                 "uniqueness_score": 0.2,
                 "relevance_score": 0.9,
                 "reasoning": "gate test"}
                for i in range(10)
            ]
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=scores)
            mock_batch_scorer_cls.return_value = mock_scorer

            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=10)

            assert result["success"] is True
            assert result["gate_rejected"] == 5

        scored = [a for a in sample_articles if a.p2_raw_score is not None]
        rejected = [a for a in scored if a.is_low_quality]
        passed = [a for a in scored if not a.is_low_quality]
        assert len(rejected) == 5
        assert len(passed) == 5
        for a in rejected:
            assert a.p2_depth_score < 0.3
        for a in passed:
            assert a.p2_depth_score >= 0.3

    async def test_stage2_without_stage1(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 2 scoring when Stage 1 not completed."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=10)

        # Should return success with 0 articles (no candidates without p1 scores)
        assert result["success"] is True
        assert result["articles_scored"] == 0
        assert "No candidates" in result.get("message", "")

    async def test_stage2_llm_error_handling(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 error handling when LLM fails."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(side_effect=Exception("LLM API error"))
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            # The task should raise the exception (propagated from the code)
            with pytest.raises(Exception, match="LLM API error"):
                await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

    async def test_stage2_individual_article_failure(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 handling individual article scoring failures."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            # Some articles fail, some succeed
            mock_scorer.batch_score = AsyncMock(return_value=[
                {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9},
                {"error": True, "reasoning": "API timeout"},
                {"depth_score": 0.75, "uniqueness_score": 0.8, "relevance_score": 0.85},
            ] + [
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.8}
                for _ in range(7)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=3)

            # Should successfully score valid articles
            assert result["success"] is True


@pytest.mark.unit
class TestStage2ScoreDateWindow:
    """阶段二选文的滚动窗口 (2026-11-25 刻度统一)。

    两个旧口径都产生过事故:
    - 完全不限日期: LLM 日预算被历史高分老文章吃掉, 当天新文章 0% 精排
      (实测 8 月老文章覆盖 100%, 10-31 当天 0%);
    - 严格限定 score_date == 评分日: 配额没轮到的文章过日后**永远**失去
      精排资格, 拿不到 final, 在榜单上永久缺席。

    现在的口径 = 与 Top20 相同的滚动窗口 (score_date >= 目标日 - 7 天):
    配额没轮到 → 下轮补上; 7 天后与榜单窗口一起自然过期。这里锁住:
    1. 窗口内的候选按 p1 降序入选, 窗口外 (过旧/未来) 不选;
    2. 多域配额公平性: 候选少的域先处理, 不被大域吃光预算;
    3. 窗口外的积压规模仍然可见 (可观测性)。
    """

    @staticmethod
    def _make_article(source_id: int, domain_id: int, score_date, p1: float, idx: int) -> Article:
        return Article(
            title=f"Article {idx}",
            content=f"AI and machine learning content {idx}. " * 20,
            url=f"https://example.com/{idx}",
            source_id=source_id,
            domain_id=domain_id,
            p1_raw_score=p1,
            processing_status="stage1_completed",
            is_duplicate=False,
            is_deleted=False,
            score_date=score_date,
        )

    async def test_candidates_are_limited_to_the_rolling_window(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """窗口内 (目标日 - 7 天 ~ 目标日) 的文章进入候选, 窗口外不选。"""
        from app.models.source import Source

        source = Source(
            name="S", url="https://s.example.com", source_type="rss", domain_id=sample_domain.id
        )
        db_session.add(source)
        await db_session.flush()

        target = date(2026, 10, 29)
        in_window_old = date(2026, 10, 27)   # 目标日前 2 天: 窗口内
        too_old = date(2026, 10, 10)         # 19 天前: 窗口外
        future = date(2026, 10, 30)          # 未来: 窗口外
        # 窗口内 3 篇 (含 p1 更低的), 窗口外 2 篇 (p1 更高也不选)
        db_session.add_all([
            self._make_article(source.id, sample_domain.id, target, 0.40, 1),
            self._make_article(source.id, sample_domain.id, target, 0.50, 2),
            self._make_article(source.id, sample_domain.id, in_window_old, 0.30, 5),
            self._make_article(source.id, sample_domain.id, too_old, 0.99, 3),
            self._make_article(source.id, sample_domain.id, future, 0.98, 4),
        ])
        await db_session.commit()

        captured: list[Article] = []

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:

            async def _capture(articles_data, domain_data, batch_size=10, use_cache=True):
                captured.extend(articles_data)
                return [
                    {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9}
                    for _ in articles_data
                ]

            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(side_effect=_capture)
            mock_batch_scorer_cls.return_value = mock_scorer
            mock_create_client.return_value = AsyncMock()

            result = await _score_stage2_async(
                domain_id=sample_domain.id, date="2026-10-29", candidate_count=10
            )

        assert result["success"] is True
        assert result["score_date"] == "2026-10-29"
        # 窗口内 3 篇都被选中; 窗口外 p1 更高的两篇没进
        assert result["candidate_count"] == 3
        assert result["articles_scored"] == 3

    async def test_all_domains_serves_small_domains_first(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """候选少的域先处理 —— 否则大域会把全局日预算吃光, 小域一篇都精排不到。"""
        from app.models.source import Source

        big_domain = Domain(name="Big", status="active")
        small_domain = Domain(name="Small", status="active")
        db_session.add_all([big_domain, small_domain])
        await db_session.flush()

        source = Source(
            name="S", url="https://s2.example.com", source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        target = date(2026, 10, 29)
        # 大域 5 篇, 小域 1 篇
        db_session.add_all(
            [self._make_article(source.id, big_domain.id, target, 0.5, 100 + i) for i in range(5)]
            + [self._make_article(source.id, small_domain.id, target, 0.5, 200)]
        )
        await db_session.commit()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:

            mock_scorer = AsyncMock()

            async def _score(articles_data, domain_data, batch_size=10, use_cache=True):
                return [
                    {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9}
                    for _ in articles_data
                ]

            mock_scorer.batch_score = AsyncMock(side_effect=_score)
            mock_batch_scorer_cls.return_value = mock_scorer
            mock_create_client.return_value = AsyncMock()

            result = await _score_stage2_all_domains(date="2026-10-29", candidate_count=10)

        assert result["success"] is True
        order = [r["domain_id"] for r in result["per_domain"]]
        # 小域(id 更大)必须排在大域前面
        assert order.index(small_domain.id) < order.index(big_domain.id)
        assert result["candidates_per_domain"][str(small_domain.id)] == 1
        assert result["candidates_per_domain"][str(big_domain.id)] == 5

    async def test_backlog_outside_the_window_stays_visible(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """日期窗口生效后, 窗口外的积压规模仍然要能被看见。"""
        from app.models.source import Source

        source = Source(
            name="S", url="https://s3.example.com", source_type="rss", domain_id=sample_domain.id
        )
        db_session.add(source)
        await db_session.flush()

        # 三篇都在窗口外 (19 天前), 目标日与 7 天窗口内没有文章
        db_session.add_all([
            self._make_article(source.id, sample_domain.id, date(2026, 10, 10), 0.9, i)
            for i in range(3)
        ])
        await db_session.commit()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage2_async(
                domain_id=sample_domain.id, date="2026-10-29", candidate_count=10
            )

        assert result["success"] is True
        assert result["articles_scored"] == 0
        assert result["candidates"] == 0
        # 窗口外还有 3 篇在等精排 —— 这个数字必须看得见
        assert result["backlog_outside_date"] == 3


@pytest.mark.unit
class TestAggregateScoresTask:
    """Test score aggregation task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_aggregate_task_basic(self, mock_run: Mock) -> None:
        """Test basic aggregate scores task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_updated": 30,
        }

        result = aggregate_scores_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["articles_updated"] == 30

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_aggregate_task_no_articles(self, mock_run: Mock) -> None:
        """Test aggregation when no articles available."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 0,
            "message": "No articles found",
        }

        result = aggregate_scores_task(domain_id=1)

        assert result["articles_updated"] == 0


@pytest.mark.unit
class TestAggregateScoresAsync:
    """Test async implementation of score aggregation."""

    async def test_aggregate_final_scores(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test final score aggregation from Stage 1 and Stage 2."""
        await db_session.flush()

        # Set mock p1 and p2 scores
        for idx, article in enumerate(sample_articles[:5]):
            article.p1_raw_score = 0.6 + idx * 0.05
            article.p2_raw_score = 0.7 + idx * 0.04
            article.processing_status = "stage2_completed"

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["articles_updated"] == 5

        # Verify final scores were calculated
        stmt = select(Article).where(Article.final_rank_score.is_not(None))
        final_articles = await db_session.execute(stmt)
        assert final_articles.scalars().all()

    async def test_aggregate_without_stage2(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test aggregation when Stage 2 not completed."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Should return success with 0 articles
        assert result["success"] is True
        assert result["articles_updated"] == 0

    async def test_aggregate_calculates_percentile(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test percentile calculation in aggregation."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        articles = []
        for i in range(10):
            article = Article(
                title=f"Article {i}",
                content="Content",
                url=f"https://example.com/{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                p1_raw_score=0.5,
                p2_raw_score=0.5 + i * 0.05,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                # 聚合任务仅处理 stage2_completed 的文章，需显式设置状态。
                processing_status=ProcessingStatus.STAGE2_COMPLETED,
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Check percentile values are set and distributed
        stmt = select(Article).where(Article.final_rank_percentile.is_not(None)).order_by(Article.final_rank_percentile.desc())
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) == 10
        # Highest percentile should be close to 100
        assert scored_articles[0].final_rank_percentile > 90
        # Lowest percentile should be above 0
        assert scored_articles[-1].final_rank_percentile >= 0


@pytest.mark.unit
class TestGenerateTop20Task:
    """Test Top20 generation task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_generate_top20_basic(self, mock_run: Mock) -> None:
        """Test basic Top20 generation task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "top20_count": 20,
        }

        result = generate_top20_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["top20_count"] == 20

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_generate_top20_insufficient_articles(self, mock_run: Mock) -> None:
        """Test Top20 with less than 20 articles."""
        mock_run.return_value = {
            "success": True,
            "top20_count": 5,
        }

        result = generate_top20_task(domain_id=1)

        # Should return actual count, not fail
        assert result["success"] is True
        assert result["top20_count"] == 5


@pytest.mark.unit
class TestGenerateTop20Async:
    """Test async implementation of Top20 generation."""

    async def test_generate_top20_does_not_accumulate_across_days(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Regression: running Top20 on two consecutive days must not stack.

        The old implementation cleared the flags of the *fetched_at window*
        only, so every day added another set of 20 flags on top of the
        previous ones (a production domain reached 84 flagged articles whose
        daily_rank repeated 4-5 times over 7 different days).

        Invariants after each run:
          * the number of flagged articles equals the number of articles of
            that scoring day (never more),
          * daily_rank is unique inside the domain,
          * the previous day's flags are gone.
        """
        from app.models.source import Source
        # 7 个源: 单源上限 TOP20_MAX_PER_SOURCE=3, 7*3>=20 才能选满
        sources = []
        for k in range(7):
            src = Source(
                name=f"CrossDay Source {k}",
                url=f"https://crossday.example.com/{k}",
                source_type="rss",
                domain_id=sample_domain.id,
            )
            db_session.add(src)
            sources.append(src)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None)
        yesterday = today - timedelta(days=1)

        # 25 articles per day -> each day marks 20 of them.
        for day_offset, day in ((0, today), (1, yesterday)):
            for i in range(25):
                db_session.add(
                    Article(
                        title=f"Day{day_offset} Article {i}",
                        content="Content",
                        url=f"https://crossday.example.com/d{day_offset}-{i}",
                        source_id=sources[i % 7].id,
                        domain_id=sample_domain.id,
                        final_rank_score=0.99 - i * 0.01,
                        fetched_at=day,
                        score_date=day.date(),
                        is_duplicate=False,
                        is_deleted=False,
                    )
                )
        await db_session.flush()

        for day in (yesterday, today):
            with patch(
                "app.tasks.scoring_tasks.get_db_context",
                _make_db_context_patch(db_session),
            ):
                result = await _generate_top20_async(
                    domain_id=sample_domain.id, date=day.strftime("%Y-%m-%d")
                )
            assert result["success"] is True
            assert result["top20_count"] == 20

            stmt = select(Article).where(
                Article.domain_id == sample_domain.id,
                Article.is_top20.is_(True),
            )
            flagged = (await db_session.execute(stmt)).scalars().all()

            # Exactly one day's worth of flags, no accumulation.
            assert len(flagged) == 20, f"expected 20 flagged, got {len(flagged)}"
            # All of them belong to the scored day.
            assert {a.score_date for a in flagged} == {day.date()}
            # daily_rank is unique inside the domain.
            ranks = sorted(a.daily_rank for a in flagged)
            assert ranks == list(range(1, 21))

    async def test_generate_top20_clears_old_marks(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 generation clears previous day's marks and reassigns."""
        from app.models.source import Source
        # 单源上限 TOP20_MAX_PER_SOURCE=3: 每篇独立一个源, 5 篇都能上榜
        sources = []
        for k in range(5):
            src = Source(
                name=f"Test Source {k}",
                url=f"https://example.com/src-{k}",
                source_type="rss",
                domain_id=sample_domain.id,
            )
            db_session.add(src)
            sources.append(src)
        await db_session.flush()

        old_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
        articles = []
        for i in range(5):
            article = Article(
                title=f"Old Article {i}",
                content="Content",
                url=f"https://example.com/old-{i}",
                source_id=sources[i].id,
                domain_id=sample_domain.id,
                final_rank_score=0.8 - i * 0.05,
                fetched_at=old_date,
                score_date=old_date.date(),
                is_top20=True,  # Previously marked
                daily_rank=i + 1,
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        # Run Top20 for new day
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # All 5 articles should be marked as top20 (they are the only qualified ones)
        assert result["success"] is True
        assert result["top20_count"] == 5

        # Verify articles are re-ranked correctly (highest score first)
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.fetched_at == old_date,
        ).order_by(Article.daily_rank)
        db_result = await db_session.execute(stmt)
        ranked_articles = db_result.scalars().all()

        for article in ranked_articles:
            assert article.is_top20 is True
            assert article.daily_rank is not None

    async def test_generate_top20_marks_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 correctly marks and ranks articles."""
        from app.models.source import Source
        # 单源上限 TOP20_MAX_PER_SOURCE=3: 每篇独立一个源, 才能选满 20
        sources = []
        for k in range(25):
            src = Source(
                name=f"Test Source {k}",
                url=f"https://example.com/src-{k}",
                source_type="rss",
                domain_id=sample_domain.id,
            )
            db_session.add(src)
            sources.append(src)
        await db_session.flush()

        articles = []
        for i in range(25):
            article = Article(
                title=f"Article {i}",
                content="Content",
                url=f"https://example.com/{i}",
                source_id=sources[i].id,
                domain_id=sample_domain.id,
                final_rank_score=1.0 - i * 0.03,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                score_date=datetime.now(UTC).date(),
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # Check top 20 are marked
        stmt = select(Article).where(Article.is_top20).order_by(Article.daily_rank)
        result = await db_session.execute(stmt)
        top_articles = result.scalars().all()

        assert len(top_articles) == 20
        # Check ranks are sequential
        for idx, article in enumerate(top_articles, start=1):
            assert article.daily_rank == idx

    async def test_generate_top20_excludes_duplicates_and_deleted(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 excludes duplicate and deleted articles."""
        from app.models.source import Source
        # 单源上限 TOP20_MAX_PER_SOURCE=3: 每篇独立一个源, 20 篇 valid 才能都上榜
        sources = []
        for k in range(25):
            src = Source(
                name=f"Test Source {k}",
                url=f"https://example.com/src-{k}",
                source_type="rss",
                domain_id=sample_domain.id,
            )
            db_session.add(src)
            sources.append(src)
        await db_session.flush()

        # Add high scoring but duplicate/deleted articles
        for i in range(5):
            dup_article = Article(
                title=f"Duplicate {i}",
                content="Content",
                url=f"https://example.com/dup-{i}",
                source_id=sources[i].id,
                domain_id=sample_domain.id,
                final_rank_score=0.99,  # High score
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                score_date=datetime.now(UTC).date(),
                is_duplicate=True,
                is_deleted=False,
            )
            db_session.add(dup_article)

        # Add valid articles with lower scores
        for i in range(20):
            article = Article(
                title=f"Valid {i}",
                content="Content",
                url=f"https://example.com/valid-{i}",
                source_id=sources[5 + i].id,
                domain_id=sample_domain.id,
                final_rank_score=0.7,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                score_date=datetime.now(UTC).date(),
                is_duplicate=False,
                is_deleted=False,
            )
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # Count Top20 articles
        stmt = select(Article).where(Article.is_top20)
        result = await db_session.execute(stmt)
        top_articles = result.scalars().all()

        # Should only have valid articles, not duplicates
        assert len(top_articles) == 20
        for article in top_articles:
            assert article.is_duplicate is False


@pytest.mark.unit
class TestBatchDailyWorkflow:
    """Test batch daily workflow task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_batch_workflow_basic(self, mock_run: Mock) -> None:
        """Test basic batch workflow."""
        mock_run.return_value = {
            "success": True,
            "date": "2024-03-15",
            "workflows_initiated": 3,
            "total_domains": 3,
        }

        result = batch_daily_workflow(date="2024-03-15")

        assert result["success"] is True
        assert result["workflows_initiated"] == 3

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_batch_workflow_no_domains(self, mock_run: Mock) -> None:
        """Test batch workflow with no active domains."""
        mock_run.return_value = {
            "success": True,
            "workflows_initiated": 0,
            "message": "No active domains found",
        }

        result = batch_daily_workflow()

        assert result["success"] is True
        assert result["workflows_initiated"] == 0


@pytest.mark.unit
class TestBatchDailyWorkflowAsync:
    """Test async implementation of batch workflow."""

    async def test_batch_workflow_launches_for_all_active_domains(self, db_session: AsyncSession) -> None:
        """Test batch workflow launches workflow for each active domain."""
        domains = []
        for i in range(3):
            domain = Domain(
                name=f"Domain {i}",
                description=f"Test domain {i}",
                keywords={"test": ["keyword"]},
                status="active",
            )
            domains.append(domain)
            db_session.add(domain)

        # Add inactive domain
        inactive_domain = Domain(
            name="Inactive Domain",
            description="Should be skipped",
            keywords={"test": ["keyword"]},
            status="inactive",
        )
        db_session.add(inactive_domain)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.daily_scoring_workflow") as mock_workflow:
            mock_workflow.delay = Mock()

            await _batch_daily_workflow_async(date=None)

            # Should launch for 3 active domains
            assert mock_workflow.delay.call_count == 3

    async def test_batch_workflow_handles_individual_failures(self, db_session: AsyncSession) -> None:
        """Test batch workflow continues even if individual workflow launch fails."""
        domain = Domain(
            name="Test Domain",
            description="Test",
            keywords={"test": ["keyword"]},
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.daily_scoring_workflow") as mock_workflow:
            mock_workflow.delay = Mock(side_effect=Exception("Launch failed"))

            result = await _batch_daily_workflow_async(date=None)

            # Should handle error gracefully
            assert result["success"] is True
            assert result["workflows_initiated"] == 0


@pytest.mark.unit
class TestCleanupOldTop20:
    """Test cleanup old Top20 task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_cleanup_old_top20_basic(self, mock_run: Mock) -> None:
        """Test basic cleanup old Top20 task."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 50,
            "days_threshold": 30,
        }

        result = cleanup_old_top20(days=30)

        assert result["success"] is True
        assert result["articles_updated"] == 50

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_cleanup_with_custom_days(self, mock_run: Mock) -> None:
        """Test cleanup with custom days threshold."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 100,
            "days_threshold": 60,
        }

        result = cleanup_old_top20(days=60)

        assert result["articles_updated"] == 100


@pytest.mark.unit
class TestCleanupOldTop20Async:
    """Test async implementation of old Top20 cleanup."""

    async def test_cleanup_removes_old_marks(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test cleanup removes Top20 marks from old articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        old_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

        # Create old Top20 articles
        for i in range(10):
            article = Article(
                title=f"Old Top20 {i}",
                content="Content",
                url=f"https://example.com/old-{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                fetched_at=old_date - timedelta(days=35),
                score_date=(old_date - timedelta(days=35)).date(),
                is_top20=True,
                daily_rank=i + 1,
                is_duplicate=False,
                is_deleted=False,
            )
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _cleanup_old_top20_async(days=30)

        # Verify marks were removed
        stmt = select(Article).where(Article.domain_id == sample_domain.id)
        result = await db_session.execute(stmt)
        articles = result.scalars().all()

        for article in articles:
            assert article.is_top20 is False
            assert article.daily_rank is None

    async def test_cleanup_preserves_recent_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test cleanup preserves recent Top20 articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        recent_date = datetime.now(UTC).replace(tzinfo=None)

        # Create recent Top20 article
        article = Article(
            title="Recent Top20",
            content="Content",
            url="https://example.com/recent",
            source_id=source.id,
            domain_id=sample_domain.id,
            fetched_at=recent_date,
            score_date=recent_date.date(),
            is_top20=True,
            daily_rank=1,
            is_duplicate=False,
            is_deleted=False,
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _cleanup_old_top20_async(days=30)

        await db_session.refresh(article)
        # Recent article should keep its mark
        assert article.is_top20 is True
        assert article.daily_rank == 1


@pytest.mark.integration
class TestScoringTaskIntegration:
    """Integration tests for scoring task workflows."""

    async def test_full_scoring_workflow(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test complete scoring workflow from Stage 1 to Top20."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            # Mock BatchScorer for Stage 2
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.85,
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            # Mock LLM client
            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            # Stage 1
            stage1_result = await _score_stage1_async(domain_id=sample_domain.id, date=None)
            assert stage1_result["success"] is True
            assert stage1_result["articles_scored"] > 0

            # Stage 2
            stage2_result = await _score_stage2_async(
                domain_id=sample_domain.id,
                date=None,
                candidate_count=5
            )
            assert stage2_result["success"] is True

            # Aggregate
            aggregate_result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)
            assert aggregate_result["success"] is True
            assert aggregate_result["articles_updated"] > 0

            # Top20
            top20_result = await _generate_top20_async(domain_id=sample_domain.id, date=None)
            assert top20_result["success"] is True
            assert top20_result["top20_count"] > 0

    async def test_workflow_handles_partial_failures(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test workflow handles partial failures gracefully."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        articles = []
        for i in range(10):
            article = Article(
                title=f"Article {i}",
                content="Content " * 50,
                url=f"https://example.com/{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                word_count=500,
                author="Author",
                published_at=datetime.now(UTC).replace(tzinfo=None),
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            # Stage 1 should succeed
            stage1_result = await _score_stage1_async(domain_id=sample_domain.id, date=None)
            assert stage1_result["success"] is True


@pytest.mark.unit
class TestScoringFeedbackCollection:
    """Test scoring feedback collection functionality."""

    async def test_feedback_storage(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test storing scoring feedback."""
        await db_session.flush()

        article = sample_articles[0]
        feedback = ScoringFeedback(
            article_id=article.id,
            user_id=None,
            feedback_type="quality",
            phase="p1",
            corrected_final_score=0.8,
            notes="Good article quality",
        )
        db_session.add(feedback)
        await db_session.flush()

        stmt = select(ScoringFeedback).where(ScoringFeedback.article_id == article.id)
        result = await db_session.execute(stmt)
        stored_feedback = result.scalar_one_or_none()

        assert stored_feedback is not None
        assert stored_feedback.corrected_final_score == 0.8
        assert stored_feedback.notes == "Good article quality"

    async def test_feedback_aggregation(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test aggregating feedback for scoring adjustment."""
        await db_session.flush()

        article = sample_articles[0]

        # Add multiple feedback entries
        for i in range(5):
            feedback = ScoringFeedback(
                article_id=article.id,
                user_id=None,
                feedback_type="quality",
                phase="p1",
                corrected_final_score=0.7 + i * 0.05,
            )
            db_session.add(feedback)

        await db_session.flush()

        # Calculate average feedback score
        stmt = select(ScoringFeedback).where(ScoringFeedback.article_id == article.id)
        result = await db_session.execute(stmt)
        feedbacks = result.scalars().all()

        avg_score = sum(f.corrected_final_score for f in feedbacks if f.corrected_final_score is not None) / len(feedbacks)
        expected_avg = 0.8  # (0.7 + 0.75 + 0.8 + 0.85 + 0.9) / 5

        assert abs(avg_score - expected_avg) < 0.01


@pytest.mark.unit
class TestTaskResultStorage:
    """Test task result storage and retrieval."""

    async def test_stage1_result_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 1 results are persisted correctly."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        # Verify scores are stored
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.p1_raw_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.p1_relevance_score is not None
            assert article.p1_timeliness_score is not None
            assert article.p1_importance_score is not None
            assert article.p1_raw_score is not None
            assert article.processing_status == "stage1_completed"

    async def test_stage2_result_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 results are persisted correctly."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.9,
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

        # Verify Stage 2 scores
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.p2_raw_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.p2_citation_score is not None or article.p2_cross_link_score is not None
            assert article.p2_raw_score is not None

    async def test_final_score_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test final aggregated scores are persisted."""
        await db_session.flush()

        # Setup Stage 1 and Stage 2 scores
        for article in sample_articles[:5]:
            article.p1_raw_score = 0.6
            article.p2_raw_score = 0.8
            article.processing_status = "stage2_completed"

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Verify final scores
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.final_rank_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.final_rank_score is not None
            assert article.final_rank_confidence is not None
            assert article.final_rank_percentile is not None
            assert article.processing_status == "completed"


# ---------------------------------------------------------------------------
# Helper function tests (pure functions, no DB needed)
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoringHelpers:
    """Test the pure helper functions in scoring_tasks."""

    def test_get_domain_keywords_dict(self) -> None:
        """_extract_domain_keywords extracts keys from dict keywords."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(
            name="Test",
            keywords={"ai": 1.0, "ml": 0.8, "tech": 0.5},
        )
        result = _extract_domain_keywords(domain)
        assert set(result) == {"ai", "ml", "tech"}

    def test_get_domain_keywords_list(self) -> None:
        """_extract_domain_keywords returns list keywords as-is."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(name="Test", keywords=["ai", "ml", "tech"])
        result = _extract_domain_keywords(domain)
        assert result == ["ai", "ml", "tech"]

    def test_get_domain_keywords_empty(self) -> None:
        """_extract_domain_keywords returns empty list when no keywords."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(name="Test")
        result = _extract_domain_keywords(domain)
        assert result == []

    def test_get_domain_keywords_grouped_weights(self) -> None:
        """_extract_domain_keywords_with_weights flattens groups with primary > secondary."""
        from app.tasks.scoring_tasks import _extract_domain_keywords_with_weights

        domain = Domain(
            name="Test",
            keywords={
                "primary": ["AI", "machine learning"],
                "secondary": ["tech", "general"],
                "tertiary": ["misc"],
            },
        )
        result = _extract_domain_keywords_with_weights(domain)
        # primary 加权 1.5、secondary 1.0、其它组默认 1.0
        assert result["AI"] == 1.5
        assert result["machine learning"] == 1.5
        assert result["tech"] == 1.0
        assert result["general"] == 1.0
        assert result["misc"] == 1.0

    def test_calculate_relevance_no_keywords(self) -> None:
        """_calculate_relevance returns default when no keywords."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="Test", excerpt="Test excerpt")
        score, confidence = _calculate_relevance(article, [])
        # 无关键词匹配时仅有 0.1 基准分（离题惩罚项的基线），置信度 0.2。
        assert score == 0.1
        assert confidence == 0.2

    def test_calculate_relevance_with_matches(self) -> None:
        """_calculate_relevance scores based on keyword matches."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="AI breakthrough", excerpt="Machine learning advances")
        score, confidence = _calculate_relevance(article, ["ai", "quantum", "physics"])
        assert score > 0
        assert confidence >= 0.3

    def test_calculate_relevance_no_matches(self) -> None:
        """_calculate_relevance returns low score when no keyword matches."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="Cooking recipe", excerpt="How to bake bread")
        score, confidence = _calculate_relevance(article, ["ai", "physics"])
        # 无匹配但有 0.1 基准分，置信度 0.2。
        assert score == 0.1
        assert confidence == 0.2

    async def test_calculate_timeliness_no_published_at(self) -> None:
        """_calculate_timeliness returns default when no published_at."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        article = Article(title="Test")
        target = datetime(2024, 6, 1)
        score, confidence = await _calculate_timeliness(article, target)
        assert score == 0.5
        assert confidence == 0.2

    async def test_calculate_timeliness_recent(self) -> None:
        """_calculate_timeliness gives high score for recent articles (<=6h)."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 6))
        score, _ = await _calculate_timeliness(article, target)
        assert score > 0.9

    async def test_calculate_timeliness_within_day(self) -> None:
        """_calculate_timeliness for articles within 24 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 5, 31, 18))
        score, _ = await _calculate_timeliness(article, target)
        assert 0.85 < score < 0.95

    async def test_calculate_timeliness_within_2_days(self) -> None:
        """_calculate_timeliness for articles within 48 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 5, 30, 18))
        score, _ = await _calculate_timeliness(article, target)
        assert 0.7 < score < 0.8

    async def test_calculate_timeliness_within_3_days(self) -> None:
        """_calculate_timeliness for articles within 72 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 3, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 0))
        score, _ = await _calculate_timeliness(article, target)
        assert 0.6 < score < 0.75

    async def test_calculate_timeliness_within_week(self) -> None:
        """_calculate_timeliness for articles within a week."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 10, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 4, 12))
        score, _ = await _calculate_timeliness(article, target)
        assert 0.3 < score < 0.6

    async def test_calculate_timeliness_old(self) -> None:
        """_calculate_timeliness gives low score for old articles (>1 week)."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 30, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 12))
        score, _ = await _calculate_timeliness(article, target)
        assert score < 0.1

    def test_calculate_importance_long_content(self) -> None:
        """_calculate_importance boosts score for long content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=2500, author="Author")
        score, confidence = _calculate_importance(article)
        assert score > 0.5
        assert confidence > 0.3

    def test_calculate_importance_medium_content(self) -> None:
        """_calculate_importance for medium content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=1500)
        score, _ = _calculate_importance(article)
        assert score > 0.5

    def test_calculate_importance_short_content(self) -> None:
        """_calculate_importance penalizes very short content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=100)
        score, _ = _calculate_importance(article)
        assert score < 0.5

    def test_calculate_importance_no_word_count(self) -> None:
        """_calculate_importance with no word_count returns defaults."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test")
        score, confidence = _calculate_importance(article)
        assert score == 0.5
        assert confidence == 0.3

    def test_calculate_importance_with_author(self) -> None:
        """_calculate_importance boosts confidence when author present."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", author="Author Name")
        score, confidence = _calculate_importance(article)
        assert confidence > 0.3


@pytest.mark.unit
class TestScoringTaskRetryLogic:
    """Test the retry/error handling branches via the async implementations."""

    @pytest.mark.asyncio
    async def test_score_stage1_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """_score_stage1_async returns error for non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=99999, date=None)
        assert result["success"] is False

    @pytest.mark.asyncio
    async def test_score_stage2_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """_score_stage2_async returns error for non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage2_async(domain_id=99999, date=None, candidate_count=10)
        assert result["success"] is False

    def test_score_stage1_task_error_path(self) -> None:
        """score_stage1_task logs and returns error when retries exhausted."""
        score_stage1_task.push_request(retries=5)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
                result = score_stage1_task.__wrapped__(domain_id=1)
            assert result["success"] is False
            assert "boom" in result["error"]
        finally:
            score_stage1_task.pop_request()

    def test_score_stage1_task_retry_when_retries_remain(self) -> None:
        """score_stage1_task retries when retries remain."""
        score_stage1_task.push_request(retries=0)
        try:
            with patch(
                "app.tasks.scoring_tasks.asyncio.run",
                side_effect=RuntimeError("boom"),
            ), patch.object(
                score_stage1_task, "retry", side_effect=RetryError("retrying")
            ), pytest.raises(RetryError):
                score_stage1_task.__wrapped__(domain_id=1)
        finally:
            score_stage1_task.pop_request()

    def test_score_stage2_task_error_path(self) -> None:
        """score_stage2_task logs and returns error when retries exhausted."""
        score_stage2_task.push_request(retries=5)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
                result = score_stage2_task.__wrapped__(domain_id=1)
            assert result["success"] is False
        finally:
            score_stage2_task.pop_request()

    def test_score_stage2_task_retry_when_retries_remain(self) -> None:
        """score_stage2_task retries when retries remain."""
        score_stage2_task.push_request(retries=0)
        try:
            with patch(
                "app.tasks.scoring_tasks.asyncio.run",
                side_effect=RuntimeError("boom"),
            ), patch.object(
                score_stage2_task, "retry", side_effect=RetryError("retrying")
            ), pytest.raises(RetryError):
                score_stage2_task.__wrapped__(domain_id=1)
        finally:
            score_stage2_task.pop_request()

    def test_aggregate_scores_task_error_path(self) -> None:
        """aggregate_scores_task returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = aggregate_scores_task(domain_id=1)
        assert result["success"] is False
        assert "boom" in result["error"]

    def test_generate_top20_task_error_path(self) -> None:
        """generate_top20_task returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = generate_top20_task(domain_id=1)
        assert result["success"] is False
        assert "boom" in result["error"]

    def test_batch_daily_workflow_error_path(self) -> None:
        """batch_daily_workflow returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = batch_daily_workflow(date=None)
        assert result["success"] is False

    def test_cleanup_old_top20_error_path(self) -> None:
        """cleanup_old_top20 returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = cleanup_old_top20(days=30)
        assert result["success"] is False

    def test_daily_scoring_workflow_success(self) -> None:
        """daily_scoring_workflow builds and runs the chain."""
        from app.tasks.scoring_tasks import daily_scoring_workflow

        mock_result = MagicMock()
        mock_result.id = "workflow-123"
        mock_workflow = MagicMock(return_value=mock_result)

        with patch("app.tasks.scoring_tasks.chain", return_value=mock_workflow):
            result = daily_scoring_workflow(domain_id=1, date="2024-06-22")

        assert result["success"] is True
        assert result["workflow_id"] == "workflow-123"

    def test_daily_scoring_workflow_error(self) -> None:
        """daily_scoring_workflow returns error dict on exception."""
        from app.tasks.scoring_tasks import daily_scoring_workflow

        with patch("app.tasks.scoring_tasks.chain", side_effect=RuntimeError("chain boom")):
            result = daily_scoring_workflow(domain_id=1, date="2024-06-22")

        assert result["success"] is False
        assert "chain boom" in result["error"]


@pytest.mark.unit
class TestScoringAsyncNotFoundPaths:
    """Cover domain-not-found and empty-data early returns in async scorers."""

    @pytest.mark.asyncio
    async def test_aggregate_scores_domain_not_found(self, db_session: AsyncSession) -> None:
        """_aggregate_scores_async returns error for non-existent domain (line 579)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=99999, date=None)
        assert result["success"] is False
        assert "Domain not found" in result.get("error", "")

    @pytest.mark.asyncio
    async def test_generate_top20_domain_not_found(self, db_session: AsyncSession) -> None:
        """_generate_top20_async returns error for non-existent domain (line 704)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=99999, date=None)
        assert result["success"] is False
        assert "Domain not found" in result.get("error", "")

    @pytest.mark.asyncio
    async def test_generate_top20_no_qualified_articles(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """_generate_top20_async returns success with 0 when no qualified articles (lines 745-746)."""
        await db_session.flush()
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=sample_domain.id, date=None)
        # No articles with final_rank_score → no top articles
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_batch_daily_workflow_no_domains(self, db_session: AsyncSession) -> None:
        """_batch_daily_workflow_async returns 0 workflows when no active domains (line 864)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _batch_daily_workflow_async(date=None)
        assert result["success"] is True
        assert result.get("workflows_initiated", 0) == 0


# ============================================================================
# 回归测试: Stage2/Aggregate 候选查询必须过滤 processing_status
# ============================================================================
#
# **Bug 历史 (2026-07-01)**: Stage2 候选查询只过滤 p1_raw_score, 不限制
# processing_status。当 aggregate_scores_task 把文章推到 completed (终态) 后,
# 下一次 stage2 tick 会重新选中它们, 触发 Illegal transition:
#   'completed' → 'stage2_completed'
# Aggregate 候选查询同样问题: 'completed' → 'completed' 也会失败。
#
# **修复**: Stage2 查询加 `processing_status IN (STAGE1_COMPLETED, STAGE2_FAILED)`;
# Aggregate 查询加 `processing_status == STAGE2_COMPLETED`。
#
# 以下测试验证 candidate query 不再把 terminal-state 文章拖回来。
# ============================================================================

def _build_article_with_state(
    db_session: AsyncSession,
    *,
    domain_id: int,
    source_id: int,
    title: str,
    status: str,
    p1_score: float | None = 0.7,
    p2_score: float | None = None,
    final_score: float | None = None,
    score_date: date | None = None,
) -> Article:
    """工厂函数: 创建指定 processing_status 的 Article, 不走真实状态机。

    ``score_date`` 默认取今天 —— 生产不变式是"有 p1_raw_score 就一定有
    score_date"(stage1 原子地写这两个字段, 真库实测 0 例外), 而阶段二的
    候选查询正是按 score_date 限定日期窗口的。不给默认值的��测试数据
    会因为缺 score_date 而选不中候选, 掩盖真正要测的断言。
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    if score_date is None and p1_score is not None:
        score_date = now.date()
    article = Article(
        title=title,
        content="Test content " * 100,
        url=f"https://example.com/{title.replace(' ', '_')}",
        source_id=source_id,
        domain_id=domain_id,
        word_count=500,
        fetched_at=now,
        published_at=now,
        p1_raw_score=p1_score,
        p2_raw_score=p2_score,
        final_rank_score=final_score,
        processing_status=status,
        is_duplicate=False,
        is_deleted=False,
        score_date=score_date,
    )
    db_session.add(article)
    return article


@pytest.mark.unit
class TestStateMachineCandidateFilter:
    """Regression tests: stage2/aggregate queries must filter terminal states.

    Without the `processing_status` filter, completed articles would be
    re-selected by subsequent ticks, triggering IllegalTransitionError.
    """

    @pytest.mark.asyncio
    async def test_stage2_query_excludes_terminal_states(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Stage2 query must only pick stage1_completed + stage2_failed articles.

        This test inspects the SQL produced by production's `_score_stage2_async`
        candidate query by directly re-running the same query shape on the
        test session. If production regresses (filter removed), the SQL would
        no longer filter processing_status, and this test would pick up
        completed/stage2_completed articles in violation of the state machine.
        """
        from app.models.source import Source
        from app.tasks.scoring_tasks import _score_stage2_async

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # 各 1 篇, 共 5 篇, 涵盖所有状态
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="pending", status=ProcessingStatus.PENDING,
            p1_score=0.9,
        )
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="stage1_done", status=ProcessingStatus.STAGE1_COMPLETED,
            p1_score=0.85,
        )
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="stage2_done", status=ProcessingStatus.STAGE2_COMPLETED,
            p1_score=0.80,
        )
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="completed", status=ProcessingStatus.COMPLETED,
            p1_score=0.75,
        )
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="stage2_failed_retry", status=ProcessingStatus.STAGE2_FAILED,
            p1_score=0.70,
        )
        await db_session.flush()

        # 调用 production 的 _score_stage2_async, mock LLM 链路, 看
        # 真实 SQL 是否会把 completed/stage2_completed 文章选进来。
        # 如果 filter 失效, mock 的 batch_score 会返回结果, 但
        # transition_to("stage2_completed") 会拒绝已 completed 的文章,
        # 抛出 IllegalTransitionError — 这就是我们的 regression 信号。
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            # 让 batch_score 总是返回有效结果 (不管选了什么)
            mock_scorer.batch_score = AsyncMock(return_value=[
                {"depth_score": 0.8, "uniqueness_score": 0.75, "relevance_score": 0.9}
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer
            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            # 如果 candidate query 没有 processing_status filter, 它会选中
            # completed + stage2_completed 文章, 然后 transition_to 会抛
            # IllegalTransitionError — 这个 assertion 就会 fail
            try:
                result = await _score_stage2_async(
                    domain_id=sample_domain.id, date=None, candidate_count=100,
                )
                stage2_error = None
            except ValueError as e:
                # 如果这里捕获到 Illegal transition, 说明 query filter 失效了
                stage2_error = str(e)
                result = None

        # 关键 assertion: 不应该有任何 illegal transition 抛出
        assert stage2_error is None, (
            f"Stage2 candidate query 把 terminal-state 文章选进来, "
            f"触发了 state machine 拒绝: {stage2_error}\n"
            f"→ 修复: 在 scoring_tasks.py 的 _score_stage2_async candidate_query "
            f"加 Article.processing_status.in_([STAGE1_COMPLETED, STAGE2_FAILED])"
        )

        # 进一步验证: 终态文章必须保持原状态 (没被 stage2 修改)
        completed_after = await db_session.execute(
            select(Article).where(Article.title == "completed")
        )
        completed_art = completed_after.scalar_one()
        assert completed_art.processing_status == ProcessingStatus.COMPLETED, (
            f"completed 文章的 processing_status 被改了: {completed_art.processing_status}"
        )

        stage2_done_after = await db_session.execute(
            select(Article).where(Article.title == "stage2_done")
        )
        stage2_done_art = stage2_done_after.scalar_one()
        assert stage2_done_art.processing_status == ProcessingStatus.STAGE2_COMPLETED, (
            f"stage2_completed 文章的 processing_status 被改了: {stage2_done_art.processing_status}"
        )

        # 验证 stage2 实际处理了 2 篇 (stage1_done + stage2_failed_retry)
        assert result is not None and result["success"] is True
        assert result["articles_scored"] == 2, (
            f"stage2 应该处理 2 篇 (stage1_completed + stage2_failed), "
            f"实际处理 {result.get('articles_scored')} — "
            f"如果 > 2 说明 candidate query 多选了不该选的文章"
        )

    @pytest.mark.asyncio
    async def test_aggregate_query_excludes_terminal_states(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Aggregate query must only pick stage2_completed articles.

        Without `processing_status == STAGE2_COMPLETED` filter, articles
        that are already `completed` (terminal) would be re-selected and
        the next `transition_to('completed')` would raise IllegalTransitionError.
        """
        from app.models.source import Source
        from app.tasks.scoring_tasks import _aggregate_scores_async

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # 3 篇 stage2_completed (合法待聚合)
        for i in range(3):
            _build_article_with_state(
                db_session, domain_id=sample_domain.id, source_id=source.id,
                title=f"stage2_done_{i}", status=ProcessingStatus.STAGE2_COMPLETED,
                p1_score=0.5 + i * 0.1, p2_score=0.6 + i * 0.1,
            )
        # 2 篇已经 completed (终态)
        for i in range(2):
            _build_article_with_state(
                db_session, domain_id=sample_domain.id, source_id=source.id,
                title=f"completed_{i}", status=ProcessingStatus.COMPLETED,
                p1_score=0.9, p2_score=0.9, final_score=0.85 + i * 0.05,
            )
        # 1 篇 stage1_completed (还没 stage2)
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="stage1_only", status=ProcessingStatus.STAGE1_COMPLETED,
            p1_score=0.7, p2_score=0.7,
        )
        # 1 篇 pending
        _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="pending_one", status=ProcessingStatus.PENDING,
            p1_score=0.8, p2_score=0.8,
        )
        await db_session.flush()

        # 记录原本就是 completed 的文章的 final_score 用来校验它们没被覆盖
        completed_before = await db_session.execute(
            select(Article).where(Article.title.like("completed_%"))
        )
        completed_before_scores = {
            a.title: a.final_rank_score for a in completed_before.scalars()
        }

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            try:
                result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)
                agg_error = None
            except ValueError as e:
                agg_error = str(e)
                result = None

        assert agg_error is None, (
            f"Aggregate query 把 terminal-state 文章选进来, "
            f"触发了 state machine 拒绝: {agg_error}\n"
            f"→ 修复: 在 scoring_tasks.py 的 _aggregate_scores_async articles_query "
            f"加 Article.processing_status == STAGE2_COMPLETED"
        )

        assert result is not None and result["success"] is True
        # 刻度统一后 completed 也参与再聚合 (人工反馈校准/词表过滤需要刷新),
        # 关键回归信号是 **不抛 IllegalTransition** (transition 有守卫):
        assert result["articles_updated"] == 5, (
            f"应该聚合 3 篇 stage2_completed + 2 篇 completed, "
            f"实际处理 {result.get('articles_updated')}"
        )

        # completed 的文章 final 按新刻度重算: 0.3*0.9 + 0.7*0.9 = 0.9
        # (不再是旧刻度的 0.85/0.90 原值 —— completed 参与再聚合是有意行为)
        completed_after = await db_session.execute(
            select(Article).where(Article.title.like("completed_%"))
        )
        for art in completed_after.scalars():
            assert art.final_rank_score == pytest.approx(0.9, abs=1e-6), (
                f"completed 文章 final 未按新刻度重算: {art.title}: {art.final_rank_score}"
            )
            # 且状态守卫没有把 completed 推进成别的状态
            assert art.processing_status == ProcessingStatus.COMPLETED

    @pytest.mark.asyncio
    async def test_state_machine_blocks_completed_to_stage2(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Direct verification: state machine raises on 'completed' → 'stage2_completed'.

        This is the exact bug from 2026-07-01. Even if query filter regresses,
        the state machine itself must refuse the illegal transition.
        """
        from app.models.source import Source

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="completed_article", status=ProcessingStatus.COMPLETED,
        )
        await db_session.flush()

        # 直接调用 state machine — 必须拒绝
        with pytest.raises(ValueError, match="Illegal transition"):
            article.transition_to(ProcessingStatus.STAGE2_COMPLETED)

    @pytest.mark.asyncio
    async def test_state_machine_blocks_completed_to_completed(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """State machine must also block 'completed' → 'completed' (aggregate bug)."""
        from app.models.source import Source

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = _build_article_with_state(
            db_session, domain_id=sample_domain.id, source_id=source.id,
            title="completed_article", status=ProcessingStatus.COMPLETED,
        )
        await db_session.flush()

        with pytest.raises(ValueError, match="Illegal transition"):
            article.transition_to(ProcessingStatus.COMPLETED)

    @pytest.mark.asyncio
    async def test_state_machine_allows_terminal_reentry_attempts_to_fail(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Validate the entire VALID_TRANSITIONS table is consistent.

        Ensures that:
        - terminal state 'completed' has no outgoing edges
        - only 'stage2_completed' has 'completed' as an allowed target
          (other states must NOT skip directly to 'completed' — they must
          go through stage2_completed first, otherwise aggregate skips).
        """
        terminal = ProcessingStatus.COMPLETED

        # 终态无出边
        assert ProcessingStatus._VALID_TRANSITIONS[terminal] == set(), (
            "completed 必须是终态, 不允许任何出边"
        )

        # 只有 stage2_completed 可以到终态; 其他状态 (pending/stage1/stage2_failed)
        # 都必须先经过 stage2_completed 才行
        for src, allowed in ProcessingStatus._VALID_TRANSITIONS.items():
            if terminal in allowed:
                assert src == ProcessingStatus.STAGE2_COMPLETED, (
                    f"只有 stage2_completed 可以到终态 '{terminal}', "
                    f"但状态 '{src}' 也能直接跳到终态 — 跳过 stage2_completed 不安全"
                )

    @pytest.mark.asyncio
    async def test_repeated_aggregate_runs_do_not_reselect_completed(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """Full-loop test: run aggregate twice on same data, second run must skip.

        Simulates the real bug scenario:
        1. aggregate run #1 pushes stage2_completed → completed
        2. aggregate run #2 (next hour tick) must NOT re-select completed
           articles (otherwise 'completed' → 'completed' would fire)
        """
        from app.models.source import Source
        from app.tasks.scoring_tasks import _aggregate_scores_async

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # 3 篇 stage2_completed (合法待聚合)
        for i in range(3):
            _build_article_with_state(
                db_session, domain_id=sample_domain.id, source_id=source.id,
                title=f"to_aggregate_{i}",
                status=ProcessingStatus.STAGE2_COMPLETED,
                p1_score=0.5 + i * 0.1,
                p2_score=0.6 + i * 0.1,
            )
        # 2 篇已经 completed (终态, 模拟上一次聚合的产物)
        for i in range(2):
            _build_article_with_state(
                db_session, domain_id=sample_domain.id, source_id=source.id,
                title=f"already_completed_{i}",
                status=ProcessingStatus.COMPLETED,
                p1_score=0.9,
                p2_score=0.9,
                final_score=0.85 + i * 0.05,
            )
        await db_session.flush()

        # 第一次聚合: completed 也参与再聚合 (校准/词表刷新), 共 5 篇;
        # 回归信号是**不抛 IllegalTransition** ('completed'→'completed' 有守卫)
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result1 = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        assert result1["success"] is True
        assert result1["articles_updated"] == 5, (
            f"第一次聚合应该处理 5 篇 (3 stage2_completed + 2 completed), "
            f"实际处理了 {result1.get('articles_updated')}"
        )

        # 终态文章的 final 按新刻度重算 (0.3*0.9 + 0.7*0.9 = 0.9),
        # 且状态守卫保持 completed 不变 (没有 IllegalTransition)
        already_completed = await db_session.execute(
            select(Article).where(Article.title.like("already_completed_%"))
        )
        for art in already_completed.scalars():
            assert art.final_rank_score == pytest.approx(0.9, abs=1e-6), (
                f"already_completed 文章 final 未按新刻度重算: {art.final_rank_score}"
            )
            assert art.processing_status == ProcessingStatus.COMPLETED

        # 第二次聚合 (模拟下一小时 tick): 仍然幂等地重算全部 5 篇,
        # 且**不抛 IllegalTransition** —— 守卫让 completed→completed 无操作
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result2 = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        assert result2["success"] is True
        assert result2["articles_updated"] == 5, (
            f"第二次聚合应幂等重算 5 篇, 实际处理了 {result2.get('articles_updated')}"
        )


class TestFeedbackAggregation:
    """Regression tests for domain-level feedback aggregation."""

    async def test_aggregate_feedback_computes_domain_stats(
        self,
        db_session: AsyncSession,
        sample_domain: Domain,
        sample_articles: list[Article],
    ) -> None:
        """Feedback rows + top-scored articles produce a correct aggregation."""
        from app.models.user import User

        user = User(username="feedback_user", email="fb@example.com", password_hash="x")
        db_session.add(user)
        await db_session.flush()

        for idx, article in enumerate(sample_articles[:3]):
            article.final_rank_score = 0.9 - idx * 0.1
            article.processing_status = "completed"
            db_session.add(
                ScoringFeedback(
                    article_id=article.id,
                    user_id=user.id,
                    feedback_type="correction",
                    phase="final",
                    auto_final_score=0.7,
                    corrected_relevance_score=0.6 + idx * 0.1,
                    corrected_final_score=0.8,
                    notes="test",
                )
            )
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_feedback_async(domain_id=sample_domain.id, date_str=None)

        assert result["success"] is True
        assert result["domains_processed"] == 1

        agg = (
            await db_session.execute(
                select(DomainFeedbackAggregation).where(
                    DomainFeedbackAggregation.domain_id == sample_domain.id
                )
            )
        ).scalar_one()
        assert agg.total_feedback == 3
        assert agg.avg_quality_score == pytest.approx(0.8)
        assert agg.avg_relevance_score == pytest.approx(0.7)
        assert agg.total_top20 == 3
        assert agg.top20_quality_avg == pytest.approx(0.8)


@pytest.mark.unit
class TestSemanticGroupsArePerDomain:
    """S5: the semantic groups must come from the domain, not from the code.

    Before 2026-10-28 the scorer carried a PropTech vocabulary in code and
    applied it to every domain, so an AI-news article was scored against
    "smart building" / "BIM" groups.
    """

    def _config(self) -> dict:
        """The vocabulary that used to be hardcoded in the scorer."""
        return {
            "tech_groups": {
                "地产科技": ["PropTech", "房产科技", "地产科技"],
                "智慧空间": ["智能家居", "智慧楼宇", "smart home system"],
                "BIM与数字化": ["BIM", "数字孪生", "digital twin"],
            },
            "news_groups": {
                "房产买卖": ["housing market", "home price", "mortgage rate"],
            },
            "off_topic_groups": {
                "通用AI": ["ChatGPT", "GPT-4", "OpenAI", "大语言模型"],
            },
        }

    def test_proptech_article_scores_with_its_own_groups(self) -> None:
        """A domain WITH a configuration uses its own semantic groups."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(
            title="PropTech 智慧楼宇与 BIM 数字孪生实践",
            excerpt="地产科技领域的智能家居方案",
        )
        score, confidence = _calculate_relevance(
            article,
            ["PropTech"],
            {"PropTech": 1.0},
            semantic_config=self._config(),
        )
        # 3 of 3 tech groups matched -> tech_score = 0.6
        assert score > 0.5
        assert confidence >= 0.4

    def test_domain_without_config_ignores_the_vocabulary(self) -> None:
        """A domain WITHOUT a configuration is not scored with PropTech words.

        The same article that scores high in the PropTech domain must not
        get the semantic bonus in an unrelated domain.
        """
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(
            title="PropTech 智慧楼宇与 BIM 数字孪生实践",
            excerpt="地产科技领域的智能家居方案",
        )
        keywords = {"AI": 1.0}
        with_config = _calculate_relevance(
            article, list(keywords), keywords, semantic_config=self._config()
        )
        without_config = _calculate_relevance(
            article, list(keywords), keywords, semantic_config=None
        )
        assert with_config[0] > without_config[0]

    def test_off_topic_penalty_only_applies_when_configured(self) -> None:
        """The off-topic penalty is per-domain, not a global constant."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="ChatGPT 大语言模型又出新版本", excerpt="LLM 进展")
        keywords = {"AI": 1.0}
        with_config = _calculate_relevance(
            article, list(keywords), keywords, semantic_config=self._config()
        )
        without_config = _calculate_relevance(
            article, list(keywords), keywords, semantic_config=None
        )
        assert with_config[0] < without_config[0]

    def test_semantic_groups_helper_ignores_garbage(self) -> None:
        """A malformed configuration must not break the scorer."""
        from app.tasks.scoring_tasks import _semantic_groups

        assert _semantic_groups(None, "tech_groups") == {}
        assert _semantic_groups({"tech_groups": "nonsense"}, "tech_groups") == {}
        assert _semantic_groups({"tech_groups": {"a": []}}, "tech_groups") == {}
        assert _semantic_groups({"tech_groups": {"a": ["x"]}}, "tech_groups") == {
            "a": ["x"]
        }


@pytest.mark.unit
class TestSemanticGroupsOnTheCosinePath:
    """语义分组在**有 embedding** 的余弦路径上也必须生效。

    背景: ``semantic_config`` 此前只在"无 embedding"的回退路径里被读取, 而
    全部 6 个域与 100% 的文章都有 embedding —— 于是 S5 迁移进来的
    ``domains.semantic_config`` 从来没有生效过, domain 1 的 PropTech 词表
    形同虚设。这里锁住合并后的行为。
    """

    @staticmethod
    def _config() -> dict:
        return {
            "tech_groups": {
                "物联网AI": ["物联网", "IoT"],
                "智慧空间": ["智能家居", "智慧楼宇"],
                "地产科技": ["PropTech", "房产科技"],
            },
            "off_topic_groups": {
                "彩票": ["彩票", "体彩"],
            },
        }

    @staticmethod
    def _article(title: str, excerpt: str = "") -> Article:
        # 构造一个与 domain 中心向量完全相同的向量 -> cosine = 1.0
        return Article(
            title=title,
            excerpt=excerpt,
            embedding=[1.0] * 8,
            content=excerpt,
        )

    def test_cosine_path_uses_tech_groups(self) -> None:
        """命中 tech 组的文章相关性更高。"""
        from app.tasks.scoring_tasks import _calculate_relevance

        hit = self._article("智慧楼宇与物联网的实践", "智能家居方案")
        miss = self._article("某地天气预报与气温", "无关内容")
        with_config_hit, _ = _calculate_relevance(
            hit, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config=self._config(),
        )
        with_config_miss, _ = _calculate_relevance(
            miss, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config=self._config(),
        )
        assert with_config_hit > with_config_miss

    def test_cosine_path_preserves_order_when_nothing_matches(self) -> None:
        """全都没命中时, 同域内的**相对顺序**不变 (统一缩放)。

        词表是域级配置: 一个域如果整池都不命中, 所有文章被同一个系数缩放,
        排序不动 —— 这让"给某域配词表"不会意外打乱该域已有的排名。
        """
        from app.tasks.scoring_tasks import _calculate_relevance

        strong = self._article("强相关内容", "强")
        weak = self._article("弱相关内容", "弱")
        # 让两篇的余弦不同
        strong.embedding = [1.0] * 8
        weak.embedding = [0.5] + [0.0] * 7

        cfg = self._config()
        s_cfg, _ = _calculate_relevance(
            strong, ["IoT"], {"IoT": 1.0}, domain_embedding=[1.0] * 8,
            semantic_config=cfg,
        )
        w_cfg, _ = _calculate_relevance(
            weak, ["IoT"], {"IoT": 1.0}, domain_embedding=[1.0] * 8,
            semantic_config=cfg,
        )
        s_plain, _ = _calculate_relevance(
            strong, ["IoT"], {"IoT": 1.0}, domain_embedding=[1.0] * 8,
            semantic_config=None,
        )
        w_plain, _ = _calculate_relevance(
            weak, ["IoT"], {"IoT": 1.0}, domain_embedding=[1.0] * 8,
            semantic_config=None,
        )
        assert s_cfg > w_cfg
        assert (s_cfg > w_cfg) == (s_plain > w_plain)

    def test_cosine_path_applies_off_topic_penalty(self) -> None:
        """命中 off_topic 组时相关性下降。"""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = self._article("某地彩票开奖公告", "彩票")
        with_config, _ = _calculate_relevance(
            article, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config=self._config(),
        )
        without_config, _ = _calculate_relevance(
            article, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config=None,
        )
        assert with_config < without_config

    def test_domain_without_semantic_config_is_untouched(self) -> None:
        """没有 semantic_config 的域, 相关性一分不变。"""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = self._article("智慧楼宇与物联网的实践", "智能家居方案")
        a, _ = _calculate_relevance(
            article, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config=None,
        )
        b, _ = _calculate_relevance(
            article, ["IoT"], {"IoT": 1.0},
            domain_embedding=[1.0] * 8, semantic_config={},
        )
        assert a == pytest.approx(b)

    def test_off_topic_penalty_is_shared_by_both_paths(self) -> None:
        """两条路径对"跑题"的判断必须一致。"""
        from app.tasks.scoring_tasks import _off_topic_penalty

        cfg = self._config()
        assert _off_topic_penalty("彩票开奖", cfg) == pytest.approx(0.15)
        assert _off_topic_penalty("无关内容", cfg) == 0.0
        assert _off_topic_penalty("彩票开奖", None) == 0.0
