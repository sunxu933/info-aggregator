"""
Data models for source discovery.

This module provides data classes and models for the source discovery service.
"""
from .discovery_result import DiscoveryResult
from .source_profile import SourceProfile

__all__ = [
    "DiscoveryResult",
    "SourceProfile",
]
