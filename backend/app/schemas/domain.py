"""
Domain-related Pydantic schemas for request/response validation.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import TimestampSchema


class DomainBase(BaseModel):
    """Base domain schema with common fields."""

    name: str = Field(..., max_length=100, description="Domain name")
    description: str | None = Field(None, description="Domain description")
    # 只支持**扁平** {关键词: 权重}。评分器内部虽然也接受 {分组: [词,...]}
    # (app/tasks/scoring_tasks.py::_extract_domain_keywords_with_weights)，
    # 但那种形状过不了这里的校验 —— /api/v1/domains 会直接 500(实测)。
    keywords: dict[str, float] | None = Field(
        default_factory=dict, description="Domain keywords with weights"
    )
    status: str = Field(default="active", description="Domain status")


class DomainCreate(DomainBase):
    """Schema for creating a new domain."""

    pass


class DomainUpdate(BaseModel):
    """Schema for updating an existing domain."""

    name: str | None = Field(None, max_length=100)
    description: str | None = None
    keywords: dict[str, float] | None = None
    status: str | None = None


class DomainResponse(DomainBase, TimestampSchema):
    """Schema for domain response."""

    id: int = Field(..., description="Domain ID")
    model_config = ConfigDict(from_attributes=True)


class DomainListResponse(BaseModel):
    """Schema for domain list response."""

    items: list[DomainResponse] = Field(description="List of domains")
    total: int = Field(..., description="Total number of domains")
    page: int = Field(..., description="Current page number")
    page_size: int = Field(..., ge=1, le=100, description="Number of items per page")
    pages: int = Field(..., description="Total number of pages")


class DomainStatsResponse(BaseModel):
    """Schema for domain statistics."""

    domain_id: int = Field(..., description="Domain ID")
    domain_name: str = Field(..., description="Domain name")
    total_sources: int = Field(..., description="Total number of sources")
    active_sources: int = Field(..., description="Number of active sources")
    total_articles: int = Field(..., description="Total number of articles")
    articles_last_24h: int = Field(..., description="Articles fetched in last 24 hours")
    avg_quality_score: float | None = Field(
        None, description="Average quality score of sources"
    )
    last_discovery_at: datetime | None = Field(
        None, description="Last discovery timestamp"
    )
    last_fetch_at: datetime | None = Field(
        None, description="Last fetch timestamp"
    )


class DiscoveryTriggerResponse(BaseModel):
    """Schema for discovery task trigger response."""

    task_id: str = Field(..., description="Background task ID")
    domain_id: int = Field(..., description="Domain ID")
    status: str = Field(default="triggered", description="Task status")
    message: str = Field(..., description="Status message")


class DomainFetchTriggerResponse(BaseModel):
    """Schema for domain-level fetch trigger (batch fetch + scoring workflow)."""

    fetch_task_id: str = Field(..., description="batch_fetch_task Celery task ID")
    score_task_id: str = Field(..., description="daily_scoring_workflow Celery task ID")
    domain_id: int = Field(..., description="Domain ID")
    status: str = Field(default="triggered", description="Trigger status")
    message: str = Field(..., description="Human-readable status message")


class KeywordSuggestionRequest(BaseModel):
    """Schema for requesting AI keyword suggestions."""

    name: str = Field(..., min_length=1, max_length=100, description="Domain name")
    description: str | None = Field(
        None, max_length=1000, description="Domain description (optional)"
    )
    count: int = Field(
        default=8,
        ge=1,
        le=20,
        description="Number of keywords to suggest (1-20, default 8)",
    )


class KeywordSuggestionResponse(BaseModel):
    """Schema for keyword suggestion response."""

    keywords: dict[str, float] = Field(
        ..., description="Suggested keywords with weights (already sorted desc)"
    )
    count: int = Field(..., description="Number of keywords returned")
    provider: str = Field(default="deepseek", description="LLM provider used")
    model: str = Field(default="deepseek-chat", description="LLM model used")
