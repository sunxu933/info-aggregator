"""User interest signal — 无感偏好采集的信号行。

用户在平台上的各类行为（点击阅读原文、搜索、反馈、推荐域接受/忽略）都
落成一行信号；兴趣画像与"推荐新领域"由这些行聚合推导，不需要用户主动
填写任何偏好问卷。
"""

from typing import Any

from sqlalchemy import Float, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IntegerIDMixin, TimestampMixin


class UserInterestSignal(Base, IntegerIDMixin, TimestampMixin):
    """一条用户行为信号。

    signal_type 取值:
    - ``article_click``: 用户点击"阅读原文"  (article_id 指向该文章)
    - ``search``: 用户搜索关键词          (detail.query = 关键词)
    - ``rec_accepted``: 用户接受了推荐领域 (detail.name = 领域名)
    - ``rec_dismissed``: 用户忽略了推荐领域 (detail.name = 领域名)

    weight: 信号强度。点击 1.0 / 搜索 1.5 / 反馈由 scoring_feedback 表单独
    参与画像（不需要在这里重复落行）。
    """

    __tablename__ = "user_interest_signals"

    user_id: Mapped[str] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    signal_type: Mapped[str] = mapped_column(String(32), nullable=False)
    article_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("articles.id", ondelete="SET NULL"),
        nullable=True,
    )
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    __table_args__ = (
        # 画像聚合永远按 user + 时间窗取
        Index("ix_uis_user_created", "user_id", "created_at"),
        Index("ix_uis_type", "signal_type"),
    )

    def __repr__(self) -> str:
        return (
            f"<UserInterestSignal(id={self.id}, user={self.user_id}, "
            f"type='{self.signal_type}', article={self.article_id})>"
        )
