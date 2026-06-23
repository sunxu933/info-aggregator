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
