"""
Stage 1 scoring module - fast heuristic-based scoring.

Only :class:`TimelinessScorer` is used by production (via
``app/tasks/scoring_tasks.py``). The former ``HeuristicScorer`` and
``RelevanceScorer`` were never reachable from the production entry points and
have been removed.
"""

from .timeliness_scorer import TimelinessScorer

__all__ = [
    "TimelinessScorer",
]
