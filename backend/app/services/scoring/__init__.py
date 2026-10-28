"""
Scoring service module.

Only the pieces that production actually calls are exported here:

- :class:`ScoreAggregator` -- Stage-2 weighted aggregation, used by
  ``app/tasks/scoring_tasks.py``.
- :class:`TimelinessScorer` -- exponential-decay freshness score, used by
  ``app/tasks/scoring_tasks.py``.

The package used to also export a full ``ScoringPipeline`` / ``Ranker`` /
``ScoreCache`` / ``HeuristicScorer`` / ``RelevanceScorer`` / ``Stage2Scorer``
stack. None of it was reachable from the production entry points
(``app/main.py`` and ``app/tasks/celery_app.py``), yet the barrel imported all
of it, so every API and worker process loaded ~1,700 lines of dead code at
boot. It has been removed.

The scoring logic that production uses lives in
``app/tasks/scoring_tasks.py``.
"""

from .aggregator import ScoreAggregator
from .stage1.timeliness_scorer import TimelinessScorer

__all__ = [
    "ScoreAggregator",
    "TimelinessScorer",
]
