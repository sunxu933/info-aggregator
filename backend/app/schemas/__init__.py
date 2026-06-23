"""Pydantic schemas for request/response validation."""

from app.schemas.analytics import (
    AnalyticsResponse,
    ArticleAnalytics,
    DomainSummary,
    FeedbackAnalytics,
    OverviewResponse,
    OverviewStats,
    SourceAnalytics,
    TaskAnalytics,
)
from app.schemas.article import (
    ArticleBase,
    ArticleFilterParams,
    ArticleListResponse,
    ArticleMetadata,
    ArticleResponse,
    FinalRank,
    HumanFeedback,
    Phase1Scores,
    Phase2Scores,
    Top20Item,
    Top20Response,
)
from app.schemas.common import (
    ErrorResponse,
    MessageResponse,
    PaginatedResponse,
    PaginationParams,
    TimestampSchema,
    UUIDSchema,
)
from app.schemas.domain import (
    DiscoveryTriggerResponse,
    DomainCreate,
    DomainListResponse,
    DomainResponse,
    DomainStatsResponse,
    DomainUpdate,
)
from app.schemas.feedback import (
    FeedbackCreate,
    FeedbackListResponse,
    FeedbackResponse,
    FeedbackStatsResponse,
)
from app.schemas.source import (
    EvaluationTriggerResponse,
    FetchTriggerResponse,
    SourceCreate,
    SourceListResponse,
    SourceMetrics,
    SourceQualityScores,
    SourceResponse,
    SourceStatsResponse,
    SourceUpdate,
)
from app.schemas.task import (
    TaskListResponse,
    TaskResponse,
    TaskStatsResponse,
    TaskTriggerResponse,
)

__all__ = [
    # Common
    "TimestampSchema",
    "UUIDSchema",
    "PaginationParams",
    "PaginatedResponse",
    "MessageResponse",
    "ErrorResponse",
    # Domain
    "DomainCreate",
    "DomainUpdate",
    "DomainResponse",
    "DomainListResponse",
    "DomainStatsResponse",
    "DiscoveryTriggerResponse",
    # Source
    "SourceCreate",
    "SourceUpdate",
    "SourceResponse",
    "SourceListResponse",
    "SourceStatsResponse",
    "SourceQualityScores",
    "SourceMetrics",
    "FetchTriggerResponse",
    "EvaluationTriggerResponse",
    # Article
    "ArticleBase",
    "ArticleResponse",
    "ArticleListResponse",
    "ArticleMetadata",
    "ArticleFilterParams",
    "Phase1Scores",
    "Phase2Scores",
    "FinalRank",
    "HumanFeedback",
    "Top20Response",
    "Top20Item",
    # Task
    "TaskResponse",
    "TaskListResponse",
    "TaskStatsResponse",
    "TaskTriggerResponse",
    # Feedback
    "FeedbackCreate",
    "FeedbackResponse",
    "FeedbackListResponse",
    "FeedbackStatsResponse",
    # Analytics
    "AnalyticsResponse",
    "OverviewResponse",
    "OverviewStats",
    "DomainSummary",
    "SourceAnalytics",
    "ArticleAnalytics",
    "TaskAnalytics",
    "FeedbackAnalytics",
]
