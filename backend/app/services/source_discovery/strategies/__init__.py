"""
Source discovery strategies.

This module provides various strategies for discovering new information sources,
namely link diffusion and search engine supplementation.

(2026-11-27: the seed-list and RSS-directory strategies were removed —
 they were frozen since 2026-10-28 and never produced a single candidate
 in production while costing ~1,200 lines of implementation.)
"""
from .link_diffusion import ExtractedLink, LinkDiffusionStrategy, ValidationResult
from .search_supplement import SearchResult, SearchSupplementStrategy

__all__ = [
    "LinkDiffusionStrategy",
    "ExtractedLink",
    "ValidationResult",
    "SearchSupplementStrategy",
    "SearchResult",
]
