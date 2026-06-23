"""
Two-stage scoring module for article quality assessment.

This module implements a comprehensive scoring system with:
- Stage 1: Fast heuristic scoring (relevance, timeliness, structure)
- Stage 2: Deep LLM-based analysis (depth, uniqueness, refined relevance)
- Score aggregation and ranking utilities
- Caching for performance optimization
"""

from .aggregator import ScoreAggregator
from .cache import ScoreCache
from .pipeline import ScoringPipeline
from .ranker import Ranker
from .stage1.heuristic_scorer import HeuristicScorer
from .stage1.relevance_scorer import RelevanceScorer
from .stage1.timeliness_scorer import TimelinessScorer
from .stage2.stage2_scorer import Stage2Scorer

__all__ = [
    # Stage 1 scorers
    "RelevanceScorer",
    "TimelinessScorer",
    "HeuristicScorer",
    # Stage 2 scorer
    "Stage2Scorer",
    # Aggregation and ranking
    "ScoreAggregator",
    "Ranker",
    # Caching
    "ScoreCache",
    # Complete pipeline
    "ScoringPipeline",
]
