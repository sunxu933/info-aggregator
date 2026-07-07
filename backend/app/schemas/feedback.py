"""
Feedback-related Pydantic schemas for request/response validation.
"""

from datetime import date as date_type

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import TimestampSchema


class FeedbackBase(BaseModel):
    """Base feedback schema with common fields."""

    article_id: int = Field(..., description="Associated article ID")
    relevance_score: int = Field(
        ..., ge=1, le=5, description="Relevance rating (1-5)"
    )
    quality_score: int = Field(..., ge=1, le=5, description="Quality rating (1-5)")


class FeedbackCreate(FeedbackBase):
    """Schema for creating feedback."""

    notes: str | None = Field(None, description="Additional feedback notes")


class FeedbackResponse(FeedbackBase, TimestampSchema):
    """Schema for feedback response."""

    id: int = Field(..., description="Feedback ID")
    notes: str | None = Field(None, description="Feedback notes")
    hidden_from_top20: bool = Field(
        False,
        description="True if this feedback hid the article from Top20 (negative feedback)",
    )
    model_config = ConfigDict(from_attributes=True)


class FeedbackListResponse(BaseModel):
    """Schema for feedback list response."""

    items: list[FeedbackResponse] = Field(description="List of feedback entries")
    total: int = Field(..., description="Total number of feedback entries")


class FeedbackStatsResponse(BaseModel):
    """Schema for feedback statistics."""

    domain_id: int = Field(..., description="Domain ID")
    date: date_type = Field(..., description="Statistics date")
    total_feedback: int = Field(..., description="Total feedback count")
    avg_relevance_score: float = Field(..., description="Average relevance score")
    avg_quality_score: float = Field(..., description="Average quality score")
    distribution_relevance: dict[str, int] = Field(
        ..., description="Relevance score distribution"
    )
    distribution_quality: dict[str, int] = Field(
        ..., description="Quality score distribution"
    )
