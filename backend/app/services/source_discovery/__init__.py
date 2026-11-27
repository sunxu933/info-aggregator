"""
Source discovery service - finds new information sources.

This module orchestrates multiple discovery strategies to find new information
sources from various channels including:
- Link extraction from existing sources
- Search engine queries
"""
from .discoverer import DiscoveryResult, DiscoveryStats, SourceDiscoverer
from .strategies import (
    ExtractedLink,
    LinkDiffusionStrategy,
    SearchResult,
    SearchSupplementStrategy,
    ValidationResult,
)
from .validators import (
    ContentValidationResult,
    ContentValidator,
    QualityScore,
    QualityValidator,
    URLValidator,
)
from .validators import (
    ValidationResult as URLValidationResult,
)

__all__ = [
    # Main discoverer
    "SourceDiscoverer",
    "DiscoveryResult",
    "DiscoveryStats",
    # Strategies
    "LinkDiffusionStrategy",
    "ExtractedLink",
    "ValidationResult",
    "SearchSupplementStrategy",
    "SearchResult",
    # Validators
    "URLValidator",
    "URLValidationResult",
    "ContentValidator",
    "ContentValidationResult",
    "QualityValidator",
    "QualityScore",
]
