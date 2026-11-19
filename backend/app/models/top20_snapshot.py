from datetime import UTC, date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IntegerIDMixin


class Top20Snapshot(Base, IntegerIDMixin):
    __tablename__ = "top20_snapshots"

    domain_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("domains.id", ondelete="CASCADE"), nullable=False
    )
    article_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("articles.id", ondelete="CASCADE"), nullable=False
    )
    score_date: Mapped[date] = mapped_column(Date, nullable=False)
    daily_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    final_score: Mapped[float] = mapped_column(Float, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )

    article = relationship("Article", lazy="selectin")

    __table_args__ = (
        UniqueConstraint(
            "domain_id", "score_date", "article_id",
            name="uq_top20_snapshot_domain_date_article",
        ),
        UniqueConstraint(
            "domain_id", "score_date", "daily_rank",
            name="uq_top20_snapshot_domain_date_rank",
        ),
    )
