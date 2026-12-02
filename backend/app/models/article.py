"""
Article model for content tracking and scoring.

Represents articles collected from information sources with quality metrics.
"""
from datetime import UTC, date, datetime
from math import ceil
from typing import Any

from pgvector.sqlalchemy import Vector


def _naive_utc_now() -> datetime:
    """Return current UTC time as a naive datetime (for columns without timezone)."""
    return datetime.now(UTC).replace(tzinfo=None)

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    text as sa_text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BigIntegerIDMixin, TimestampMixin


class ProcessingStatus:
    """
    Article processing states with explicit transition rules.

    Valid transitions:
        pending       → stage1_completed
        stage1_completed → stage2_completed, stage2_failed
        stage2_completed → completed
        stage2_failed → stage2_completed  (retry)
        completed     → (terminal, no outgoing)

    Any other transition → ValueError at runtime.
    """

    PENDING = "pending"
    STAGE1_COMPLETED = "stage1_completed"
    STAGE2_COMPLETED = "stage2_completed"
    STAGE2_FAILED = "stage2_failed"
    COMPLETED = "completed"

    _VALID_TRANSITIONS: dict[str, set[str]] = {
        PENDING: {STAGE1_COMPLETED},
        STAGE1_COMPLETED: {STAGE2_COMPLETED, STAGE2_FAILED},
        STAGE2_COMPLETED: {COMPLETED},
        STAGE2_FAILED: {STAGE2_COMPLETED},
        COMPLETED: set(),  # Terminal state
    }

    VALID_STATES: set[str] = {
        PENDING, STAGE1_COMPLETED, STAGE2_COMPLETED,
        STAGE2_FAILED, COMPLETED,
    }

    @classmethod
    def validate_transition(cls, current: str, next_state: str) -> None:
        """Raise ValueError if the transition is not allowed."""
        allowed = cls._VALID_TRANSITIONS.get(current)
        if allowed is None:
            raise ValueError(
                f"Invalid current processing_status: '{current}'. "
                f"Valid states: {sorted(cls.VALID_STATES)}"
            )
        if next_state not in allowed:
            raise ValueError(
                f"Illegal transition: '{current}' → '{next_state}'. "
                f"Allowed from '{current}': {sorted(allowed)}"
            )


class Article(Base, BigIntegerIDMixin, TimestampMixin):
    """
    Article model for content tracking with multi-stage quality scoring.

    Attributes:
        id: BigSerial primary key for high-volume articles
        source_id: Foreign key to sources table
        domain_id: Foreign key to domains table
        title: Article title
        url: Article URL
        content: Full article content (can be large)
        excerpt: Short excerpt/summary
        author: Article author
        published_at: Original publication date
        fetched_at: When the article was fetched

        # Phase 1 Scoring (Content Analysis)
        p1_relevance_score: Relevance to domain (0-1)
        p1_relevance_confidence: Confidence in relevance score (0-1)
        p1_timeliness_score: Timeliness freshness score (0-1)
        p1_timeliness_confidence: Confidence in timeliness score (0-1)
        p1_importance_score: Importance/significance score (0-1)
        p1_importance_confidence: Confidence in importance score (0-1)
        p1_raw_score: Raw aggregated phase 1 score (0-1)
        p1_raw_confidence: Overall phase 1 confidence (0-1)

        # Phase 2 Scoring (Reference Analysis)
        p2_reference_count: Number of references/sources cited
        p2_reference_quality: Average quality of references (0-1)
        p2_citation_score: Citation-based authority score (0-1)
        p2_cross_link_score: Cross-linking diversity score (0-1)
        p2_raw_score: Raw aggregated phase 2 score (0-1)
        p2_raw_confidence: Overall phase 2 confidence (0-1)

        # Final Ranking
        final_rank_score: Final combined score (0-1)
        final_rank_confidence: Overall confidence in final score (0-1)
        final_rank_percentile: Percentile rank within domain (0-100)

        # Metadata
        metadata: Additional metadata as JSON
        word_count: Estimated word count
        language: Detected language code
        reading_time_minutes: Estimated reading time

        # Processing status
        processing_status: Processing stage status
        error_message: Any error message from processing

        # Content flags
        is_paywalled: Whether content is behind paywall
        is_deleted: Whether source article was deleted
        is_duplicate: Whether this is a duplicate article
        duplicate_of: Reference to original article if duplicate

        # Human feedback
        human_relevance_score: Human-rated relevance score
        human_quality_score: Human-rated quality score
        human_feedback_notes: Notes from human review
        human_reviewed_at: Timestamp of human review

        created_at: Timestamp when article record was created
        updated_at: Timestamp when article record was last updated
    """

    __tablename__ = "articles"

    # Foreign keys
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    domain_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("domains.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Content fields
    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(
        String(1000),
        nullable=False,
    )
    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    # 按需正文翻译缓存: 详情页「翻译正文」按钮写入, 重复打开直接命中
    content_zh: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    excerpt: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True,
    )
    author: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )
    # 上次尝试抽取发布日期的时间戳（成功或失败都写）。
    #
    # 为什么需要：回填任务的候选是「published_at IS NULL 按 id 排序」，没有
    # 这列的话，取不到日期的文章会永远排在队头被每小时重抓一次 —— 实测连续
    # 9 小时 0/100，后面几千篇永远轮不到。有这列就能跳过近期试过的，
    # 并留出 ``published_date_backfill_retry_days`` 天后重试的窗口。
    published_at_checked_at: Mapped[datetime | None] = mapped_column(
        nullable=True,
    )
    fetched_at: Mapped[datetime] = mapped_column(
        nullable=False,
        default=_naive_utc_now,
    )

    # Embedding - Jina AI v2 (768 dimensions), populated via embedding service
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(768),
        nullable=True,
    )

    # Phase 1 Scoring - Content Analysis
    p1_relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_relevance_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_timeliness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_timeliness_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_importance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_importance_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_raw_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p1_raw_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Phase 2 Scoring - Reference Analysis
    p2_reference_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    p2_reference_quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_citation_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_cross_link_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_depth_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_uniqueness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # LLM relevance for stage 2 (25% of the p2_raw aggregate). It was
    # computed but never persisted, so a quarter of the stage-2 signal could
    # not be audited after the fact.
    p2_relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_raw_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    p2_raw_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # LLM 精排返回的"推荐理由" (≤100 字, 2026-11-25 前被解析后丢弃)。
    # 随接口下发, 卡片上展示 —— 用户终于能知道为什么这篇在榜上。
    p2_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Final Ranking
    final_rank_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_rank_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_rank_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Metadata (attribute renamed from `metadata` to avoid SQLAlchemy reserved name)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata",
        JSON,
        nullable=True,
    )
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reading_time_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Processing status
    processing_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="pending",
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage2_parse_retry_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        server_default=sa_text("0"),
        comment="Unparseable stage-2 responses; capped to prevent repeat billing",
    )

    # Content flags
    is_paywalled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    is_top20: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The scoring day the article belongs to. "Daily Top20" needs a real
    # date dimension: previously the only date on an article was fetched_at,
    # so the Top20 marker accumulated across days (one domain ended up with
    # 84 flagged articles whose daily_rank repeated 4-5 times).
    score_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Negative user feedback hides this article from Top20 (score <= 2)
    hidden_by_feedback: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="True if a negative feedback (score<=2) hid this from Top20",
    )
    # AI 收录质量门槛 (2026-11-30): stage-2 LLM 判定深度低于阈值的文章
    # (栏目导航页/词典页/纯转载类) 从读者侧全部隐藏 —— 相关性再高也不收录。
    # 分数保留, 详情页仍可按 id 打开 (审计)。
    is_low_quality: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default=sa_text("false"),
        comment="True if the LLM quality gate rejected this article at scoring",
    )
    duplicate_of: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("articles.id", ondelete="SET NULL"),
        nullable=True,
    )

    # 中文译文
    #
    # 平台里有大量英文源（实测 1514 篇 language=en、1574 篇标题非中文，
    # 占全库 18.7%），中文用户看到的是英文标题与摘要。
    # 译文**另存**而不是覆盖原文 —— 原文要保留以便追溯与重新翻译。
    title_zh: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Chinese translation of the title",
    )
    excerpt_zh: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Chinese translation of the excerpt/summary",
    )
    translated_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        comment="When the translation was produced",
    )
    translation_source_lang: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        comment="Detected source language of the original text",
    )
    # 翻译 worker 是否已经"决定"过这一篇。
    #
    # 光靠 title_zh IS NULL 是不够的：中文文章永远不会被翻译，于是永远
    # 保持 NULL，扫描时一直挡在前面 —— 早期几千篇中文文章把后面的英文
    # 文章全堵死了（实测一次运行直接报 "Nothing to translate"，而当时
    # 还有 1500+ 篇英文文章没翻）。有了这个标记，扫描才是真正的工作队列：
    # 每篇只被判断一次。
    translation_checked: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="True once the translation worker has decided about this article",
    )
    translation_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    translation_retry_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    # Human feedback
    human_relevance_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    human_quality_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    human_feedback_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_reviewed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    # 政策文件的结构化字段（只有政策类文章会有值）
    #
    # 为什么需要：政策文章的标题又长又乱（"建督撤字〔2026〕279号"、
    # "市住房城乡建设委关于印发《…》的通知"），用户真正关心的是四件事：
    # 谁发的、哪发的、哪份文件、什么类型、什么时候生效。
    #
    # 抽取走纯规则（app/services/policy/fields.py）：公文有稳定的外部形式
    # ——文号是"机关代字〔年份〕序号号"、文种是固定词、生效日期是
    # "自X年X月X日起施行"。规则免费、瞬时、可复现，也不跟评分抢 LLM 配额。
    doc_issuing_authority: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        comment="Issuing authority of the policy document",
    )
    doc_region: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="Region/city the policy applies to",
    )
    doc_number: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="Official document number, e.g. 建督撤字〔2026〕279号",
    )
    doc_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="Document type by 文种: 通知/办法/意见/条例/公告…",
    )
    doc_effective_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        comment="Date the document takes effect",
    )
    doc_fields_extracted_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        comment="When the policy fields were extracted (null = not yet)",
    )

    # Relationships
    source = relationship(
        "Source",
        back_populates="articles",
        lazy="selectin",
    )
    domain = relationship(
        "Domain",
        back_populates="articles",
        lazy="selectin",
    )

    # Indexes
    __table_args__ = (
        UniqueConstraint("source_id", "url", name="uq_articles_source_url"),
        Index("ix_articles_published_at", "published_at"),
        Index("ix_articles_processing_status", "processing_status"),
        Index("ix_articles_fetched_at", "fetched_at"),
        Index("ix_articles_is_duplicate", "is_duplicate"),
        Index("ix_articles_source_published", "source_id", "published_at"),
        Index("ix_articles_score_date", "score_date"),
        Index("ix_articles_domain_score_date", "domain_id", "score_date"),
        # 列表端点普遍过滤 is_top20; 部分索引只覆盖极小的 TRUE 子集
        # (postgresql_where 在其他方言如 SQLite 的 create_all 中被安全忽略)
        Index(
            "ix_articles_top20",
            "is_top20",
            postgresql_where=sa_text("is_top20 IS TRUE"),
        ),
    )

    def __repr__(self) -> str:
        return f"<Article(id={self.id}, title='{self.title[:50]}...', url='{self.url[:50]}...', status='{self.processing_status}')>"

    def has_phase1_scores(self) -> bool:
        """Check if phase 1 scoring is complete."""
        return all([
            self.p1_relevance_score is not None,
            self.p1_timeliness_score is not None,
            self.p1_importance_score is not None,
            self.p1_raw_score is not None,
        ])

    def has_phase2_scores(self) -> bool:
        """Check if phase 2 scoring is complete."""
        return all([
            self.p2_citation_score is not None,
            self.p2_cross_link_score is not None,
            self.p2_raw_score is not None,
        ])

    def has_final_rank(self) -> bool:
        """Check if final ranking is complete."""
        return self.final_rank_score is not None

    def is_processed(self) -> bool:
        """Check if article has been fully processed."""
        return self.processing_status == "completed" and self.has_final_rank()

    def transition_to(self, next_state: str) -> None:
        """
        Transition to a new processing status with validation.

        Args:
            next_state: Target processing status

        Raises:
            ValueError: If the transition is not in the valid transition table
        """
        ProcessingStatus.validate_transition(self.processing_status, next_state)
        self.processing_status = next_state

    def calculate_reading_time(self, words_per_minute: int = 250) -> int:
        """
        Calculate estimated reading time in minutes.

        Args:
            words_per_minute: Average reading speed

        Returns:
            Estimated reading time in minutes
        """
        if self.word_count is None:
            return 0
        return max(1, ceil(self.word_count / words_per_minute))

    def record_human_feedback(
        self,
        relevance: int,
        quality: int,
        notes: str | None = None,
    ) -> None:
        """
        Record human feedback on article quality.

        Args:
            relevance: Relevance score (1-5)
            quality: Quality score (1-5)
            notes: Optional feedback notes
        """
        self.human_relevance_score = relevance
        self.human_quality_score = quality
        self.human_feedback_notes = notes
        self.human_reviewed_at = datetime.now(UTC).replace(tzinfo=None)
