"""
Source discovery service - finds new information sources.

This module orchestrates multiple discovery strategies to find new information
sources from various channels including:
- Predefined seed lists
- Link extraction from existing sources
- RSS feed directories
- Search engine queries
"""
from .discoverer import DiscoveryResult, DiscoveryStats, SourceDiscoverer
from .strategies import (
    ExtractedLink,
    LinkDiffusionStrategy,
    RSSDirectoryResult,
    RSSDirectoryStrategy,
    RSSMetadata,
    SearchResult,
    SearchSupplementStrategy,
    SeedSource,
    SeedStrategy,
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
    "SeedStrategy",
    "SeedSource",
    "LinkDiffusionStrategy",
    "ExtractedLink",
    "ValidationResult",
    "RSSDirectoryStrategy",
    "RSSDirectoryResult",
    "RSSMetadata",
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
