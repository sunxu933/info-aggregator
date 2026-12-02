"""
Article-related Pydantic schemas for request/response validation.
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.schemas.common import TimestampSchema
from app.utils.timeutils import isoformat_utc


class ArticleBase(BaseModel):
    """Base article schema with common fields."""

    source_id: int = Field(..., description="Associated source ID")
    domain_id: int | None = Field(None, description="Associated domain ID")
    title: str = Field(..., max_length=500, description="Article title")
    url: str = Field(..., max_length=1000, description="Article URL")
    excerpt: str | None = Field(None, max_length=1000, description="Article excerpt")
    author: str | None = Field(None, max_length=200, description="Article author")


class ArticleMetadata(BaseModel):
    """Schema for article metadata."""

    word_count: int | None = Field(None, ge=0, description="Estimated word count")
    language: str | None = Field(None, max_length=10, description="Detected language")
    reading_time_minutes: int | None = Field(
        None, ge=0, description="Estimated reading time"
    )
    is_paywalled: bool = Field(default=False, description="Whether content is paywalled")
    is_deleted: bool = Field(default=False, description="Whether source was deleted")
    is_duplicate: bool = Field(default=False, description="Whether this is a duplicate")


class Phase1Scores(BaseModel):
    """Schema for Phase 1 content analysis scores."""

    relevance_score: float | None = Field(
        None, ge=0, le=1, description="Relevance to domain", alias="p1_relevance_score"
    )
    relevance_confidence: float | None = Field(
        None, ge=0, le=1, description="Relevance confidence", alias="p1_relevance_confidence"
    )
    timeliness_score: float | None = Field(
        None, ge=0, le=1, description="Timeliness freshness score", alias="p1_timeliness_score"
    )
    timeliness_confidence: float | None = Field(
        None, ge=0, le=1, description="Timeliness confidence", alias="p1_timeliness_confidence"
    )
    importance_score: float | None = Field(
        None, ge=0, le=1, description="Importance/significance score", alias="p1_importance_score"
    )
    importance_confidence: float | None = Field(
        None, ge=0, le=1, description="Importance confidence", alias="p1_importance_confidence"
    )
    raw_score: float | None = Field(
        None, ge=0, le=1, description="Raw Phase 1 score", alias="p1_raw_score"
    )
    raw_confidence: float | None = Field(
        None, ge=0, le=1, description="Phase 1 confidence", alias="p1_raw_confidence"
    )


class Phase2Scores(BaseModel):
    """
    Schema for Phase 2 (LLM) content analysis scores.

    Field names are prefixed with ``p2_`` on purpose: ``Phase1Scores`` and
    ``Phase2Scores`` used to both declare ``raw_score``/``raw_confidence``,
    and Pydantic keeps only the first definition it sees. The Phase 2 values
    therefore never reached the API response at all. Naming the fields
    ``p2_raw_score``/``p2_raw_confidence`` keeps both sets intact while the
    aliases (and thus the wire format) stay unchanged.
    """

    reference_count: int | None = Field(
        None, ge=0, description="Number of references", alias="p2_reference_count"
    )
    reference_quality: float | None = Field(
        None, ge=0, le=1, description="Average reference quality", alias="p2_reference_quality"
    )
    citation_score: float | None = Field(
        None, ge=0, le=1, description="Citation-based authority score", alias="p2_citation_score"
    )
    cross_link_score: float | None = Field(
        None, ge=0, le=1, description="Cross-linking diversity score", alias="p2_cross_link_score"
    )
    depth_score: float | None = Field(
        None, ge=0, le=1, description="LLM content-depth score", alias="p2_depth_score"
    )
    uniqueness_score: float | None = Field(
        None, ge=0, le=1, description="LLM content-uniqueness score", alias="p2_uniqueness_score"
    )
    p2_relevance_score: float | None = Field(
        None,
        ge=0,
        le=1,
        description="LLM relevance score (25% of the stage-2 aggregate)",
        alias="p2_relevance_score",
    )
    p2_raw_score: float | None = Field(
        None, ge=0, le=1, description="Raw Phase 2 score", alias="p2_raw_score"
    )
    p2_raw_confidence: float | None = Field(
        None, ge=0, le=1, description="Phase 2 confidence", alias="p2_raw_confidence"
    )


class FinalRank(BaseModel):
    """Schema for final ranking scores."""

    final_score: float | None = Field(
        None, ge=0, le=1, description="Final combined score", alias="final_rank_score"
    )
    final_confidence: float | None = Field(
        None, ge=0, le=1, description="Final score confidence", alias="final_rank_confidence"
    )
    percentile: float | None = Field(
        None, ge=0, le=100, description="Percentile rank within domain", alias="final_rank_percentile"
    )


class HumanFeedback(BaseModel):
    """
    Schema for human feedback on an article.

    The field names match the ORM columns (``human_*``). They previously
    collided with :class:`Phase1Scores` (``relevance_score``) and with the
    router's payload keys (``human_quality_score`` vs ``quality_score``), so
    every human-feedback value was silently dropped from the response.
    """

    human_relevance_score: int | None = Field(
        None, ge=1, le=5, description="Human-rated relevance (1-5)", alias="human_relevance_score"
    )
    human_quality_score: int | None = Field(
        None, ge=1, le=5, description="Human-rated quality (1-5)", alias="human_quality_score"
    )
    human_feedback_notes: str | None = Field(
        None, description="Feedback notes", alias="human_feedback_notes"
    )
    human_reviewed_at: datetime | None = Field(
        None, description="Review timestamp", alias="human_reviewed_at"
    )


class PolicyFields(BaseModel):
    """政策文件的结构化字段（只有政策类文章会有值）。

    政策文章标题又长又乱，用户真正要的是"谁发的、哪发的、哪份文件、
    什么类型、什么时候生效"——这五项由规则抽取器给出
    （``app/services/policy/fields.py``）。
    """

    doc_issuing_authority: str | None = Field(
        None, description="Issuing authority of the policy document"
    )
    doc_region: str | None = Field(
        None, description="Region/city the policy applies to"
    )
    doc_number: str | None = Field(
        None, description="Official document number, e.g. 建督撤字〔2026〕279号"
    )
    doc_type: str | None = Field(
        None, description="Document type by 文种: 通知/办法/意见/条例/公告…"
    )
    doc_effective_date: date | None = Field(
        None, description="Date the document takes effect"
    )
    has_policy_fields: bool = Field(
        default=False,
        description="True when at least one policy field was extracted",
    )


class ArticleResponse(
    ArticleBase, ArticleMetadata, Phase1Scores, Phase2Scores, FinalRank, HumanFeedback, TimestampSchema, PolicyFields
):
    """Schema for article response."""

    id: int = Field(..., description="Article ID")
    title_original: str | None = Field(
        None,
        description="Original title (kept when a Chinese translation is displayed)",
    )
    translated: bool = Field(
        default=False,
        description="True when title/excerpt show the Chinese translation",
    )
    published_at: datetime | None = Field(
        None,
        description=(
            "Publication date; falls back to the fetch time when the source "
            "publishes no date (see published_at_estimated)"
        ),
    )
    published_at_estimated: bool = Field(
        default=False,
        description=(
            "True when published_at is actually the fetch time (source "
            "published no date) — clients should label it as 'collected on'"
        ),
    )
    fetched_at: datetime = Field(..., description="When article was fetched")
    processing_status: str = Field(..., description="Processing status")
    error_message: str | None = Field(None, description="Error message if any")
    duplicate_of: int | None = Field(None, description="Original article ID if duplicate")
    is_top20: bool = Field(default=False, description="Whether article is in domain Top20")
    daily_rank: int | None = Field(
        None, ge=1, description="Rank within the domain Top20 (1-20)"
    )
    score_date: date | None = Field(
        None, description="The scoring day the article was ranked for"
    )
    hidden_by_feedback: bool = Field(
        default=False, description="Whether the article was hidden by negative feedback"
    )
    # 注：pydantic 2.13 的 ConfigDict 没有 ``by_alias`` 键（等价配置叫
    # ``serialize_by_alias``，默认即 False），原先传入的 ``by_alias=False``
    # 一直被静默忽略 —— 删除只是去掉死键，线上序列化行为不变（别名仍由
    # FastAPI 序列化时的 by_alias=True 生效）。
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    # source_name is added at serialization time via model_serializer
    source_name: str | None = Field(None, description="Source name")

    @field_serializer(
        "published_at", "fetched_at", "human_reviewed_at", when_used="json"
    )
    def serialize_article_time(self, value: datetime | None) -> str | None:
        return isoformat_utc(value)


class ArticleListResponse(BaseModel):
    """Schema for article list response."""

    items: list[ArticleResponse] = Field(description="List of articles")
    total: int = Field(..., description="Total number of articles")
    page: int = Field(..., description="Current page number")
    page_size: int = Field(
        ..., ge=1, le=100, description="Number of items per page"
    )
    pages: int = Field(..., description="Total number of pages")


class Top20Item(PolicyFields):
    """Schema for Top20 article item."""

    rank: int = Field(..., ge=1, le=20, description="Rank position")
    article_id: int = Field(..., description="Article ID")
    title: str = Field(..., description="Article title (Chinese translation when available)")
    title_original: str | None = Field(
        None, description="Original title when a translation is displayed"
    )
    translated: bool = Field(
        default=False, description="True when the title is a Chinese translation"
    )
    url: str = Field(..., description="Article URL")
    source_name: str = Field(..., description="Source name")
    published_at: datetime | None = Field(None, description="Publication date")
    published_at_estimated: bool = Field(
        default=False,
        description=(
            "True when published_at is actually the fetch time — clients "
            "should label it as 'collected on'"
        ),
    )
    final_score: float = Field(..., description="Final score")
    percentile: float | None = Field(
        None,
        description="Domain percentile. Null when the article has not been ranked inside its domain.",
    )
    excerpt: str | None = Field(None, description="Article excerpt")
    reasoning: str | None = Field(
        None, description="LLM 精排推荐理由 (可解释文本, 卡片展示用)"
    )

    @field_serializer("published_at", when_used="json")
    def serialize_top20_time(self, value: datetime | None) -> str | None:
        return isoformat_utc(value)


class Top20Response(BaseModel):
    """Schema for Top20 articles response."""

    domain_id: int | None = Field(None, description="Domain ID (null for global Top20)")
    domain_name: str = Field("All Domains", description="Domain name")
    score_date: date = Field(..., description="Score calculation date")
    items: list[Top20Item] = Field(..., description="Top 20 articles")
    total_articles: int = Field(..., description="Total articles scored")
    generated_at: datetime = Field(..., description="When list was generated")
    window_days: int | None = Field(
        None,
        description=(
            "When a date is requested and no snapshot exists, the list covers "
            "this many days ending on that date. 0 means an exact-day snapshot. "
            "Null means the caller did not ask for a date."
        ),
    )


class ArticleFilterParams(BaseModel):
    """Schema for article filter parameters."""

    domain_id: int | None = Field(None, description="Filter by domain")
    source_id: int | None = Field(None, description="Filter by source")
    is_top20: bool | None = Field(None, description="Filter Top20 articles only")
    score_date: date | None = Field(None, description="Filter by score date")
    processing_status: str | None = Field(None, description="Filter by status")
    language: str | None = Field(None, description="Filter by language")
