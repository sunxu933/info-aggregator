"""
Source-related Pydantic schemas for request/response validation.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.schemas.common import TimestampSchema


class SourceBase(BaseModel):
    """Base source schema with common fields."""

    domain_id: int = Field(..., description="Associated domain ID")
    name: str = Field(..., max_length=200, description="Source name")
    url: str = Field(..., max_length=500, description="Source URL")
    rss_url: str | None = Field(None, max_length=500, description="RSS feed URL")
    fetch_strategy: str = Field(
        default="rss",
        description="Fetch strategy (rss, web_scrape, search, api)",
    )
    source_type: str = Field(
        default="rss",
        description="Source type (rss, blog, news, social, academic)",
    )


class SourceCreate(SourceBase):
    """Schema for creating a new source."""

    discovery_method: str | None = Field(
        None, description="How the source was discovered"
    )
    discovery_metadata: dict[str, Any] | None = Field(
        None, description="Additional discovery information"
    )


class SourceUpdate(BaseModel):
    """Schema for updating an existing source."""

    name: str | None = Field(None, max_length=200)
    url: str | None = Field(None, max_length=500)
    rss_url: str | None = Field(None, max_length=500)
    source_type: str | None = None
    domain_id: int | None = None
    fetch_strategy: Literal["rss", "web_scrape", "search", "api"] | None = None
    is_active: bool | None = None
    status: str | None = None
    fetch_interval_minutes: int | None = Field(
        None,
        ge=5,
        description="Fetch cadence override in minutes (policy/time-sensitive sources)",
    )


class SourceQualityScores(BaseModel):
    """Schema for source quality scores."""

    authority_score: float | None = Field(
        None, ge=0, le=100, description="Authority score (0-100)"
    )
    authority_confidence: float | None = Field(
        None, ge=0, le=1, description="Authority score confidence"
    )
    originality_score: float | None = Field(
        None, ge=0, le=1, description="Originality score"
    )
    originality_confidence: float | None = Field(
        None, ge=0, le=1, description="Originality score confidence"
    )
    impact_score: float | None = Field(None, ge=0, le=1, description="Impact score")
    impact_confidence: float | None = Field(
        None, ge=0, le=1, description="Impact score confidence"
    )
    quality_score: float | None = Field(
        None, ge=0, le=1, description="Overall quality score"
    )


class SourceMetrics(BaseModel):
    """Schema for source operational metrics."""

    update_frequency: float | None = Field(
        None, description="Expected update frequency in hours"
    )
    update_frequency_confidence: float | None = Field(
        None, ge=0, le=1, description="Frequency confidence"
    )
    crawl_success_rate: float = Field(
        default=0.0, ge=0, le=1, description="Crawl success rate"
    )
    consecutive_failures: int = Field(default=0, ge=0, description="Consecutive failures")
    last_crawl_at: datetime | None = Field(None, description="Last successful crawl")
    last_fetch_at: datetime | None = Field(None, description="Last fetch attempt")

    @field_serializer("last_crawl_at", "last_fetch_at", when_used="json")
    def serialize_source_time(self, value: datetime | None) -> str | None:
        from app.utils.timeutils import isoformat_utc

        return isoformat_utc(value)


class SourceResponse(SourceBase, SourceQualityScores, SourceMetrics, TimestampSchema):
    """Schema for source response."""

    id: int = Field(..., description="Source ID")
    is_active: bool = Field(default=True, description="Whether source is active")
    status: str = Field(default="active", description="Source status")
    fetch_interval_minutes: int | None = Field(
        None,
        ge=5,
        description="Fetch cadence override in minutes; null = strategy default",
    )
    discovery_method: str | None = Field(None, description="Discovery method")
    discovery_confidence: float | None = Field(
        None, ge=0, le=1, description="Discovery confidence"
    )
    model_config = ConfigDict(from_attributes=True)


class SourceListResponse(BaseModel):
    """Schema for source list response."""

    items: list[SourceResponse] = Field(description="List of sources")
    total: int = Field(..., description="Total number of sources")
    page: int = Field(..., description="Current page number")
    page_size: int = Field(
        ..., ge=1, le=100, description="Number of items per page"
    )
    pages: int = Field(..., description="Total number of pages")


class SourceStatsResponse(BaseModel):
    """Schema for source statistics."""

    source_id: int = Field(..., description="Source ID")
    source_name: str = Field(..., description="Source name")
    total_articles: int = Field(..., description="Total articles")
    articles_last_7d: int = Field(..., description="Articles in last 7 days")
    avg_relevance_score: float | None = Field(
        None, description="Average relevance score"
    )
    top20_count: int = Field(default=0, description="Number of Top20 articles")


class FetchTriggerResponse(BaseModel):
    """Schema for fetch task trigger response."""

    task_id: str = Field(..., description="Background task ID")
    source_id: int = Field(..., description="Source ID")
    status: str = Field(default="triggered", description="Task status")
    message: str = Field(..., description="Status message")


class EvaluationTriggerResponse(BaseModel):
    """Schema for evaluation task trigger response."""

    task_id: str = Field(..., description="Background task ID")
    source_id: int = Field(..., description="Source ID")
    status: str = Field(default="triggered", description="Task status")
    message: str = Field(..., description="Status message")
    estimated_time_seconds: int | None = Field(
        None, description="Estimated completion time"
    )
