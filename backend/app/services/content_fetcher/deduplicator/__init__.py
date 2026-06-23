"""Deduplication modules for removing duplicate articles."""

from .cross_source_dedup import CrossSourceDeduplicator
from .hash_dedup import HashDeduplicator
from .title_dedup import TitleDeduplicator
from .vector_dedup import VectorDeduplicator

__all__ = [
    "HashDeduplicator",
    "TitleDeduplicator",
    "VectorDeduplicator",
    "CrossSourceDeduplicator",
]
