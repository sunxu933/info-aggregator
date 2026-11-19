"""SQLAlchemy ORM models."""

from app.models.article import Article
from app.models.base import (
    Base,
    BigIntegerIDMixin,
    IntegerIDMixin,
    TimestampMixin,
    UUIDMixin,
    VectorMixin,
)
from app.models.domain import Domain
from app.models.domain_feedback_aggregation import DomainFeedbackAggregation
from app.models.fetch_task import FetchTask
from app.models.monitoring import MonitoringAlert, MonitoringSnapshot
from app.models.scoring_feedback import ScoringFeedback
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.models.source_link import SourceLink
from app.models.top20_snapshot import Top20Snapshot
from app.models.user import User
from app.models.user_interest_signal import UserInterestSignal

__all__ = [
    # Base classes
    "Base",
    "TimestampMixin",
    "UUIDMixin",
    "IntegerIDMixin",
    "BigIntegerIDMixin",
    "VectorMixin",
    # Models
    "User",
    "Domain",
    "Source",
    "Article",
    "FetchTask",
    "SourceLink",
    "SourceDiscovery",
    "ScoringFeedback",
    "DomainFeedbackAggregation",
    "MonitoringSnapshot",
    "MonitoringAlert",
    "Top20Snapshot",
    "UserInterestSignal",
]
