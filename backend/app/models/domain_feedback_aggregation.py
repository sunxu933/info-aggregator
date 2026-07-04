"""
DomainFeedbackAggregation model for domain-level feedback statistics.

Aggregates per-article feedback into daily domain-level summaries,
supporting quality tracking and model accuracy monitoring.

Relationships:
    domain: Domain this aggregation belongs to
"""
from datetime import date, datetime

from sqlalchemy import (
    Date,
    Float,
    ForeignKey,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class DomainFeedbackAggregation(Base, IntegerIDMixin, TimestampMixin):
    """
    Domain-level feedback aggregation, one row per (domain, score_date).

    Pre-computed from ScoringFeedback records to support dashboards
    and monitoring without repeated aggregation queries.

    Attributes:
        id: Serial primary key
        domain_id: Foreign key to domains table
        score_date: Date this aggregation covers
        total_feedback: Number of feedback entries aggregated
        avg_quality_score: Average human quality score (0-1)
        avg_relevance_score: Average human relevance score (0-1)
        top20_quality_avg: Average quality score of top 20 articles (0-1)
        model_accuracy: 1 - avg(|auto - corrected|), how close model is to human
        total_top20: Number of top 20 articles that had feedback
        created_at: Created timestamp
        updated_at: Updated timestamp
    """

    __tablename__ = "domain_feedback_aggregations"

    __table_args__ = (
        UniqueConstraint(
            "domain_id",
            "score_date",
            name="uq_domain_score_date",
        ),
    )

    # Foreign keys
    domain_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("domains.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Aggregation period
    score_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    # Aggregated metrics
    total_feedback: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    avg_quality_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )
    avg_relevance_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )
    top20_quality_avg: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    model_accuracy: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    total_top20: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    # Relationships
    domain = relationship(
        "Domain",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return (
            f"<DomainFeedbackAggregation("
            f"id={self.id}, domain_id={self.domain_id}, "
            f"date={self.score_date}, feedback={self.total_feedback})>"
        )
