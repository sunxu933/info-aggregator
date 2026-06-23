"""
Source management service - manages information sources.

This module provides comprehensive source management including:
- CRUD operations for sources
- Quality evaluation (authority, frequency, originality, influence)
- Citation graph analysis
- RSS feed parsing
"""

from app.services.source_management.evaluators import (
    AuthorityEvaluator,
    FrequencyEvaluator,
    InfluenceEvaluator,
    OriginalityEvaluator,
)
from app.services.source_management.link_analyzer import LinkAnalyzer
from app.services.source_management.manager import SourceManager
from app.services.source_management.services import (
    RSSParserService,
    SourceService,
)

__all__ = [
    # Core manager
    "SourceManager",
    # High-level services
    "SourceService",
    "RSSParserService",
    # Evaluators
    "AuthorityEvaluator",
    "FrequencyEvaluator",
    "OriginalityEvaluator",
    "InfluenceEvaluator",
    # Analysis
    "LinkAnalyzer",
]
