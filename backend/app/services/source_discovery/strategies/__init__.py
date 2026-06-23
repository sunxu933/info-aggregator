"""
Source discovery strategies.

This module provides various strategies for discovering new information sources,
including seed lists, link diffusion, RSS autodiscovery, RSS directory search,
and search engine supplementation.
"""
from .link_diffusion import ExtractedLink, LinkDiffusionStrategy, ValidationResult
from .rss_directory import RSSDirectoryResult, RSSDirectoryStrategy, RSSMetadata
from .search_supplement import SearchResult, SearchSupplementStrategy
from .seed_strategy import SeedSource, SeedStrategy

__all__ = [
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
]
