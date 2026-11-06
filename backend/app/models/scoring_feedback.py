"""
ScoringFeedback model for human feedback on article quality scoring.

Tracks human evaluations of automated scoring to improve algorithm accuracy.
"""
from typing import Any, cast

from sqlalchemy import (
    JSON,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class ScoringFeedback(Base, IntegerIDMixin, TimestampMixin):
    """
    ScoringFeedback model for human feedback on article quality.

    Collects human evaluations of automatically generated scores to
    train and improve the scoring algorithms.

    Attributes:
        id: Serial primary key
        article_id: Foreign key to articles table
        user_id: Foreign key to users table (who provided feedback)
        feedback_type: Type of feedback (correction, validation, ranking)
        phase: Which scoring phase the feedback applies to (p1, p2, final)

        # Score corrections
        corrected_relevance_score: Human-provided relevance score (0-1)
        corrected_timeliness_score: Human-provided timeliness score (0-1)
        corrected_importance_score: Human-provided importance score (0-1)
        corrected_citation_score: Human-provided citation score (0-1)
        corrected_final_score: Human-provided final score (0-1)

        # Agreement metrics
        auto_relevance_score: Original automated relevance score
        auto_timeliness_score: Original automated timeliness score
        auto_importance_score: Original automated importance score
        auto_citation_score: Original automated citation score
        auto_final_score: Original automated final score

        # Feedback details
        confidence: How confident the human is in their correction (0-1)
        notes: Detailed feedback notes
        tags: Tags for categorizing feedback
        is_incorporated: Whether feedback has been incorporated into model
        weight: Weight of this feedback for training (default 1.0)

        created_at: Timestamp when feedback was provided
        updated_at: Timestamp when feedback was last updated
    """

    __tablename__ = "scoring_feedback"

    # Foreign keys
    article_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Feedback metadata
    feedback_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="correction",
    )
    phase: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    # Corrected scores (human-provided)
    corrected_relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # ``corrected_timeliness_score`` / ``corrected_importance_score`` /
    # ``corrected_citation_score`` were removed on 2026-10-28: the feedback
    # API only collects relevance and a final score, so those three columns
    # were never written (0 non-NULL rows) and read by nobody.
    corrected_final_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Original automated scores (for comparison)
    auto_relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_timeliness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_importance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_citation_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_final_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Feedback quality
    confidence: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.8,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    # ``is_incorporated`` was removed on 2026-10-28 together with
    # ``mark_incorporated()``: nothing ever called that method, so the flag
    # was never set and never read.
    weight: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=1.0,
    )

    # Relationships
    article = relationship(
        "Article",
        lazy="selectin",
    )
    user = relationship(
        "User",
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
        Index("ix_scoring_feedback_article_id", "article_id"),
        Index("ix_scoring_feedback_user_id", "user_id"),
        Index("ix_scoring_feedback_phase", "phase"),
        # quality/analytics 的 7 天窗口过滤
        Index("ix_scoring_feedback_created_at", "created_at"),
        # One feedback row per user per article; repeated submissions update
        # the existing row instead of stacking duplicates.
        UniqueConstraint(
            "article_id",
            "user_id",
            name="uq_scoring_feedback_article_user",
        ),
    )

    def __repr__(self) -> str:
        return f"<ScoringFeedback(id={self.id}, article_id={self.article_id}, phase='{self.phase}', type='{self.feedback_type}')>"

    def calculate_relevance_error(self) -> float | None:
        """
        Calculate error in relevance score.

        Returns:
            Absolute difference between auto and corrected score
        """
        if None in (self.auto_relevance_score, self.corrected_relevance_score):
            return None
        # ``None in (...)`` 守卫已排除空值，cast 仅为类型收窄。
        return abs(
            cast(float, self.auto_relevance_score)
            - cast(float, self.corrected_relevance_score)
        )

    def calculate_final_error(self) -> float | None:
        """
        Calculate error in final score.

        Returns:
            Absolute difference between auto and corrected final score
        """
        if None in (self.auto_final_score, self.corrected_final_score):
            return None
        # ``None in (...)`` 守卫已排除空值，cast 仅为类型收窄。
        return abs(
            cast(float, self.auto_final_score)
            - cast(float, self.corrected_final_score)
        )

    def is_high_confidence(self, threshold: float = 0.8) -> bool:
        """
        Check if feedback has high confidence.

        Args:
            threshold: Confidence threshold

        Returns:
            True if confidence exceeds threshold
        """
        return self.confidence >= threshold

    def get_score_corrections(self) -> dict[str, tuple[float | None, float | None]]:
        """
        Get all score corrections as a dictionary.

        Only the dimensions that can actually be corrected by a human are
        listed: the feedback API collects a relevance score and a final
        score. The timeliness / importance / citation corrections were
        removed on 2026-10-28 together with their columns.

        Returns:
            Dictionary mapping score names to (auto, corrected) tuples
        """
        return {
            "relevance": (self.auto_relevance_score, self.corrected_relevance_score),
            "final": (self.auto_final_score, self.corrected_final_score),
        }
