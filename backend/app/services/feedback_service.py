"""
Human feedback submission service.

Owns the transaction that records a user's correction on an article:
upserts the per-(article, user) feedback row, applies the correction to the
article's human-review fields, and computes whether the article should be
hidden from Top20. Ownership verification happens in the router via
``require_article_access`` so the service stays thin and reusable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.scoring_feedback import ScoringFeedback
from app.models.user import User
from app.utils.timeutils import utcnow_naive

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy import Insert

# Negative feedback (relevance_score <= 2) immediately hides the article from
# Top20. Kept in sync with the router constant.
NEGATIVE_FEEDBACK_THRESHOLD = 2


def _upsert_statement(
    article_id: int,
    user_id: UUID,
    relevance_score: int,
    quality_score: int,
    notes: str | None,
    dialect: str,
    auto_scores: dict[str, float | None] | None = None,
) -> Insert:
    """Build INSERT ... ON CONFLICT (article_id, user_id) DO UPDATE."""
    base = pg_insert if dialect == "postgresql" else sqlite_insert
    # Snapshot the automatic scores the human was reacting to. Without them
    # `auto_final_score` stayed NULL, so the model-accuracy metric computed
    # `1 - NULL` and was pinned at 1.0 for every domain.
    auto = auto_scores or {}
    stmt = base(ScoringFeedback).values(
        article_id=article_id,
        user_id=user_id,
        feedback_type="correction",
        phase="final",
        corrected_relevance_score=relevance_score / 5.0,
        corrected_final_score=quality_score / 5.0,
        auto_relevance_score=auto.get("auto_relevance_score"),
        auto_timeliness_score=auto.get("auto_timeliness_score"),
        auto_importance_score=auto.get("auto_importance_score"),
        auto_citation_score=auto.get("auto_citation_score"),
        auto_final_score=auto.get("auto_final_score"),
        notes=notes,
    )
    return stmt.on_conflict_do_update(
        index_elements=[ScoringFeedback.article_id, ScoringFeedback.user_id],
        set_={
            "corrected_relevance_score": relevance_score / 5.0,
            "corrected_final_score": quality_score / 5.0,
            "auto_relevance_score": auto.get("auto_relevance_score"),
            "auto_timeliness_score": auto.get("auto_timeliness_score"),
            "auto_importance_score": auto.get("auto_importance_score"),
            "auto_citation_score": auto.get("auto_citation_score"),
            "auto_final_score": auto.get("auto_final_score"),
            "notes": notes,
            "updated_at": func.now(),
        },
    )


async def submit_feedback(
    session: AsyncSession,
    article: Article,
    user: User,
    relevance_score: int,
    quality_score: int,
    notes: str | None,
) -> tuple[ScoringFeedback, bool]:
    """Record (or update) the user's feedback and apply article corrections.

    Returns ``(feedback_row, hidden_from_top20)``.
    """
    dialect = (
        session.bind.dialect.name
        if session.bind is not None
        else "postgresql"
    )
    stmt = _upsert_statement(
        article_id=article.id,
        user_id=user.id,
        relevance_score=relevance_score,
        quality_score=quality_score,
        notes=notes,
        dialect=dialect,
        auto_scores={
            "auto_relevance_score": article.p1_relevance_score,
            "auto_timeliness_score": article.p1_timeliness_score,
            "auto_importance_score": article.p1_importance_score,
            "auto_citation_score": article.p2_raw_score,
            "auto_final_score": article.final_rank_score,
        },
    )
    await session.execute(stmt)

    # Apply corrections to the article (single source of truth for the row).
    article.human_relevance_score = relevance_score
    article.human_quality_score = quality_score
    article.human_feedback_notes = notes

    article.human_reviewed_at = utcnow_naive()

    hidden = relevance_score <= NEGATIVE_FEEDBACK_THRESHOLD
    if hidden:
        article.hidden_by_feedback = True
        article.is_top20 = False
        if article.daily_rank is not None:
            article.daily_rank = None

    await session.commit()

    # Re-fetch the row so the response carries persisted values (created_at
    # survives an update; updated_at comes from the ON CONFLICT clause).
    feedback = await session.scalar(
        select(ScoringFeedback).where(
            ScoringFeedback.article_id == article.id,
            ScoringFeedback.user_id == user.id,
        )
    )
    # 上面的 upsert 保证了行必然存在（插入或更新），scalar 只是类型上返回 Optional
    return cast(ScoringFeedback, feedback), hidden
