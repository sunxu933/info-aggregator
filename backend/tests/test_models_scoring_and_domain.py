"""
Tests for ScoringFeedback and Domain models.

Covers score error calculations, confidence checks, incorporation marking,
keyword management, and status checks.
"""
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.models.source import Source


@pytest.fixture
async def article_with_source(db_session: AsyncSession):
    """Create a source and article for scoring feedback tests."""
    domain = Domain(name="ScoringFeedbackDomain", status="active")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="ScoringFeedbackSource",
        url="https://scoring-test.com",
        source_type="rss",
        status="active",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article = Article(
        title="Test Article",
        url="https://scoring-test.com/article1",
        source_id=source.id,
        domain_id=domain.id,
    )
    db_session.add(article)
    await db_session.flush()

    return article


@pytest.mark.unit
class TestScoringFeedbackErrorCalculation:
    """Test ScoringFeedback error calculation methods."""

    async def test_calculate_relevance_error(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test relevance error calculation with both scores present."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            auto_relevance_score=0.8,
            corrected_relevance_score=0.6,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        error = feedback.calculate_relevance_error()
        assert error is not None
        assert abs(error - 0.2) < 0.001

    async def test_calculate_relevance_error_missing_auto(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test relevance error returns None when auto score is missing."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            auto_relevance_score=None,
            corrected_relevance_score=0.6,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.calculate_relevance_error() is None

    async def test_calculate_relevance_error_missing_corrected(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test relevance error returns None when corrected score is missing."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            auto_relevance_score=0.8,
            corrected_relevance_score=None,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.calculate_relevance_error() is None

    async def test_calculate_relevance_error_both_missing(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test relevance error returns None when both scores are missing."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.calculate_relevance_error() is None

    async def test_calculate_final_error(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test final error calculation."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="final",
            auto_final_score=0.9,
            corrected_final_score=0.7,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        error = feedback.calculate_final_error()
        assert error is not None
        assert abs(error - 0.2) < 0.001

    async def test_calculate_final_error_missing_scores(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test final error returns None when scores are missing."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="final",
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.calculate_final_error() is None

    async def test_calculate_error_zero_difference(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test error calculation when scores are identical."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            auto_relevance_score=0.75,
            corrected_relevance_score=0.75,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.calculate_relevance_error() == 0.0


@pytest.mark.unit
class TestScoringFeedbackConfidence:
    """Test ScoringFeedback confidence checks."""

    async def test_is_high_confidence_default_threshold(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test is_high_confidence with default 0.8 threshold."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            confidence=0.9,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.is_high_confidence() is True

    async def test_is_high_confidence_below_threshold(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test is_high_confidence returns False below threshold."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            confidence=0.5,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.is_high_confidence() is False

    async def test_is_high_confidence_at_threshold(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test is_high_confidence returns True at exact threshold."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            confidence=0.8,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.is_high_confidence() is True

    async def test_is_high_confidence_custom_threshold(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test is_high_confidence with custom threshold."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            confidence=0.7,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.is_high_confidence(threshold=0.6) is True
        assert feedback.is_high_confidence(threshold=0.8) is False


@pytest.mark.unit
class TestScoringFeedbackIncorporation:
    """Test ScoringFeedback incorporation marking."""

    async def test_mark_incorporated(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test mark_incorporated sets is_incorporated and updates_at."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            is_incorporated=False,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        datetime.now(UTC).replace(tzinfo=None)
        feedback.mark_incorporated()
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.is_incorporated is True
        assert feedback.updated_at is not None


@pytest.mark.unit
class TestScoringFeedbackScoreCorrections:
    """Test ScoringFeedback get_score_corrections method."""

    async def test_get_score_corrections(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test get_score_corrections returns all score pairs."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p2",
            auto_relevance_score=0.8,
            corrected_relevance_score=0.6,
            auto_timeliness_score=0.7,
            corrected_timeliness_score=0.7,
            auto_importance_score=0.9,
            corrected_importance_score=0.5,
            auto_citation_score=0.4,
            corrected_citation_score=0.3,
            auto_final_score=0.75,
            corrected_final_score=0.55,
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        corrections = feedback.get_score_corrections()

        assert "relevance" in corrections
        assert "timeliness" in corrections
        assert "importance" in corrections
        assert "citation" in corrections
        assert "final" in corrections

        assert corrections["relevance"] == (0.8, 0.6)
        assert corrections["timeliness"] == (0.7, 0.7)
        assert corrections["importance"] == (0.9, 0.5)
        assert corrections["citation"] == (0.4, 0.3)
        assert corrections["final"] == (0.75, 0.55)

    async def test_get_score_corrections_with_nones(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test get_score_corrections with None scores."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        corrections = feedback.get_score_corrections()

        assert corrections["relevance"] == (None, None)
        assert corrections["final"] == (None, None)


@pytest.mark.unit
class TestScoringFeedbackRepr:
    """Test ScoringFeedback string representation."""

    async def test_repr(self, db_session: AsyncSession, article_with_source) -> None:
        """Test __repr__ includes key fields."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
            feedback_type="correction",
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        repr_str = repr(feedback)
        assert "ScoringFeedback" in repr_str
        assert "p1" in repr_str
        assert "correction" in repr_str


@pytest.mark.unit
class TestScoringFeedbackDefaults:
    """Test ScoringFeedback default values."""

    async def test_default_values(
        self, db_session: AsyncSession, article_with_source
    ) -> None:
        """Test that default field values are set correctly."""
        feedback = ScoringFeedback(
            article_id=article_with_source.id,
            phase="p1",
        )
        db_session.add(feedback)
        await db_session.commit()
        await db_session.refresh(feedback)

        assert feedback.feedback_type == "correction"
        assert feedback.confidence == 0.8
        assert feedback.is_incorporated is False
        assert feedback.weight == 1.0
        assert feedback.notes is None
        assert feedback.tags is None


@pytest.mark.unit
class TestDomainModel:
    """Test Domain model methods."""

    async def test_is_active(self, db_session: AsyncSession) -> None:
        """Test is_active returns True for active domain."""
        domain = Domain(name="ActiveDomain", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.is_active() is True

    async def test_is_not_active(self, db_session: AsyncSession) -> None:
        """Test is_active returns False for inactive domain."""
        domain = Domain(name="InactiveDomain", status="inactive")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.is_active() is False

    async def test_add_keyword_to_empty(self, db_session: AsyncSession) -> None:
        """Test adding keyword to domain with no keywords."""
        from sqlalchemy.orm.attributes import flag_modified

        domain = Domain(name="KeywordAddDomain", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        domain.add_keyword("python", 0.9)
        flag_modified(domain, "keywords")
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.keywords is not None
        assert "python" in domain.keywords
        assert domain.keywords["python"] == 0.9

    async def test_add_keyword_with_default_weight(self, db_session: AsyncSession) -> None:
        """Test adding keyword with default weight of 1.0."""
        from sqlalchemy.orm.attributes import flag_modified

        domain = Domain(name="DefaultWeightDomain", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        domain.add_keyword("ai")
        flag_modified(domain, "keywords")
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.keywords["ai"] == 1.0

    async def test_add_keyword_to_none_keywords(self, db_session: AsyncSession) -> None:
        """Test adding keyword when keywords is None."""
        from sqlalchemy.orm.attributes import flag_modified

        domain = Domain(name="NoneKeywordsDomain", status="active")
        domain.keywords = None
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        domain.add_keyword("test", 0.5)
        flag_modified(domain, "keywords")
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.keywords is not None
        assert domain.keywords == {"test": 0.5}

    async def test_add_multiple_keywords(self, db_session: AsyncSession) -> None:
        """Test adding multiple keywords to a domain."""
        from sqlalchemy.orm.attributes import flag_modified

        domain = Domain(name="MultiKeywordDomain", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        domain.add_keyword("python", 0.9)
        domain.add_keyword("ai", 0.8)
        domain.add_keyword("ml", 0.7)
        flag_modified(domain, "keywords")
        await db_session.commit()
        await db_session.refresh(domain)

        assert len(domain.keywords) == 3
        assert domain.keywords["python"] == 0.9
        assert domain.keywords["ai"] == 0.8
        assert domain.keywords["ml"] == 0.7

    async def test_domain_repr(self, db_session: AsyncSession) -> None:
        """Test Domain __repr__ includes key fields."""
        domain = Domain(name="ReprDomain", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        repr_str = repr(domain)
        assert "Domain" in repr_str
        assert "ReprDomain" in repr_str
        assert "active" in repr_str

    async def test_domain_unique_name_constraint(self, db_session: AsyncSession) -> None:
        """Test that domain names must be unique."""
        domain1 = Domain(name="UniqueDomain", status="active")
        db_session.add(domain1)
        await db_session.commit()

        domain2 = Domain(name="UniqueDomain", status="inactive")
        db_session.add(domain2)

        with pytest.raises(IntegrityError):
            await db_session.commit()
