"""
Analytics-related Pydantic schemas for request/response validation.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field


class SourceAnalytics(BaseModel):
    """Schema for source analytics."""

    total_sources: int = Field(..., description="Total number of sources")
    active_sources: int = Field(..., description="Number of active sources")
    new_sources_this_period: int = Field(
        ..., description="New sources added in period"
    )
    avg_quality_score: float | None = Field(
        None, description="Average quality score"
    )
    sources_by_type: dict[str, int] = Field(
        ..., description="Sources grouped by type"
    )


class ArticleAnalytics(BaseModel):
    """Schema for article analytics."""

    total_articles: int = Field(..., description="Total number of articles")
    articles_this_period: int = Field(
        ..., description="Articles fetched in period"
    )
    avg_relevance_score: float | None = Field(
        None, description="Average relevance score"
    )
    top20_articles: int = Field(..., description="Number of Top20 articles")
    articles_by_language: dict[str, int] = Field(
        ..., description="Articles grouped by language"
    )


class TaskAnalytics(BaseModel):
    """Schema for task analytics."""

    total_tasks: int = Field(..., description="Total number of tasks")
    completed_tasks: int = Field(..., description="Completed tasks")
    failed_tasks: int = Field(..., description="Failed tasks")
    avg_completion_time_seconds: float | None = Field(
        None, description="Average task completion time"
    )
    tasks_by_type: dict[str, int] = Field(..., description="Tasks grouped by type")


class FeedbackAnalytics(BaseModel):
    """Schema for feedback analytics."""

    total_feedback: int = Field(..., description="Total feedback count")
    avg_relevance_score: float = Field(..., description="Average relevance score")
    avg_quality_score: float = Field(..., description="Average quality score")
    feedback_trend: str = Field(..., description="Feedback trend direction")


class AnalyticsResponse(BaseModel):
    """Schema for domain analytics response."""

    domain_id: int = Field(..., description="Domain ID")
    domain_name: str = Field(..., description="Domain name")
    period_start: date = Field(..., description="Analysis period start")
    period_end: date = Field(..., description="Analysis period end")
    sources: SourceAnalytics = Field(..., description="Source analytics")
    articles: ArticleAnalytics = Field(..., description="Article analytics")
    tasks: TaskAnalytics = Field(..., description="Task analytics")
    feedback: FeedbackAnalytics = Field(..., description="Feedback analytics")


class OverviewStats(BaseModel):
    """Schema for overview statistics."""

    total_domains: int = Field(..., description="Total number of domains")
    total_sources: int = Field(..., description="Total number of sources")
    total_articles: int = Field(..., description="Total number of articles")
    active_tasks: int = Field(..., description="Number of active tasks")
    articles_last_24h: int = Field(..., description="Articles fetched in last 24h")


class DomainSummary(BaseModel):
    """Schema for domain summary in overview."""

    domain_id: int = Field(..., description="Domain ID")
    domain_name: str = Field(..., description="Domain name")
    source_count: int = Field(..., description="Number of sources")
    article_count: int = Field(..., description="Number of articles")
    last_activity: datetime | None = Field(
        None, description="Last activity timestamp"
    )


class OverviewResponse(BaseModel):
    """Schema for system overview response."""

    stats: OverviewStats = Field(..., description="System statistics")
    domains: list[DomainSummary] = Field(..., description="Domain summaries")
