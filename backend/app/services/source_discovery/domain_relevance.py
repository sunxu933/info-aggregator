"""
Domain relevance scoring for discovered source candidates.

A source can be perfectly healthy and high quality (reachable, has an
author, publishes a feed) while having nothing to do with the domain it was
discovered for. The PropTech pool was polluted for exactly that reason:
generic news sites scored fine but produced zero on-topic articles.

This module answers one question deterministically and cheaply:

    "How well does this candidate use the domain's vocabulary?"

The score blends two terms, both in [0, 1]:

    coverage = matched weight / total weight   (how much vocabulary is used)
    peak     = best matched weight / top weight (how strong the best hit is)
    score    = 0.5 * coverage + 0.5 * peak

Plain coverage alone is too strict: a site squarely about the domain
typically uses two or three of its keywords, so coverage lands around 0.15
and a 0.3 threshold would reject every good source (measured on the AI
domain: a university AI research page scored 0.15). Plain peak alone is too
lax: one generic keyword ("AI") would qualify a site for a domain whose
subject matter is something else entirely. The blend asks "does this
candidate use the domain's vocabulary, including its most important term".

Matching rules
--------------
- ASCII-only keywords ("AI", "PropTech", "RE Tech") are matched with word
  boundaries, so "AI" does not match "AIDS" or "RAIL".
- Multi-word ASCII keywords tolerate any separator: "Machine Learning"
  matches "machine-learning", "machine_learning" and "machine learning".
- Keywords containing non-ASCII characters ("智慧建筑", "AI落地") are matched
  as plain case-insensitive substrings -- Chinese has no word boundaries and
  tokenising it here would add a dependency for no benefit.

No keyword list means "unknown", not "zero": the function returns None so
callers can tell "not on topic" apart from "we had nothing to compare with".
"""
from __future__ import annotations

import re
from typing import Any

from app.models.source_discovery import (
    PROMOTE_MIN_QUALITY,
    PROMOTE_MIN_RELEVANCE,
)

__all__ = [
    "score_domain_relevance",
    "build_matcher",
    "DOMAIN_RELEVANCE_PROMOTE_THRESHOLD",
    "QUALITY_PROMOTE_THRESHOLD",
]

# Minimum topical relevance for a candidate to be promoted to an active
# source. Deliberately low: a candidate only needs to *look* like it belongs
# to the domain. The bar for "is this a good source" is the quality score;
# the bar for "is this a good source *for this domain*" is this.
#
# The values live in the models layer (see the comment next to them) so the
# model helper and the promotion service cannot drift apart.
DOMAIN_RELEVANCE_PROMOTE_THRESHOLD = PROMOTE_MIN_RELEVANCE

# Minimum composite quality score (authority/originality/impact blend) for a
# candidate to be promoted. Below this the site is reachable but thin --
# no author, no categories, no description -- and is not worth fetching.
QUALITY_PROMOTE_THRESHOLD = PROMOTE_MIN_QUALITY

# Blend of "vocabulary coverage" and "strength of the best single match".
_COVERAGE_WEIGHT = 0.5
_PEAK_WEIGHT = 0.5

# Separators that are interchangeable inside a multi-word keyword.
_SEPARATOR_RE = re.compile(r"[\s\-_]+")


def _is_ascii_only(text: str) -> bool:
    """True when the keyword contains only ASCII characters."""
    return all(ord(ch) < 128 for ch in text)


def build_matcher(keyword: str) -> re.Pattern[str] | None:
    """
    Build a compiled matcher for one keyword.

    Args:
        keyword: Raw keyword (may contain whitespace/case differences)

    Returns:
        Compiled pattern, or None when the keyword is unusable
    """
    cleaned = (keyword or "").strip()
    if not cleaned:
        return None

    if _is_ascii_only(cleaned):
        words = [w for w in _SEPARATOR_RE.split(cleaned.lower()) if w]
        if not words:
            return None
        # Any run of separators stands in for the space in "machine learning".
        body = r"[\s\-_]+".join(re.escape(w) for w in words)
        # Word boundaries for ASCII keywords; \b does not work next to CJK
        # characters, which is why CJK keywords take the substring branch.
        return re.compile(
            r"(?<![0-9a-z])" + body + r"(?![0-9a-z])",
            re.IGNORECASE,
        )
    return re.compile(re.escape(cleaned.lower()), re.IGNORECASE)


def score_domain_relevance(
    text: str | None,
    keywords: dict[str, Any] | list[str] | None,
) -> float | None:
    """
    Score how well a candidate matches a domain's keyword vocabulary.

    Args:
        text: Candidate text (title + description + url), may be None
        keywords: Domain keywords. Either a mapping of keyword -> weight
                  (``Domain.keywords`` shape) or a plain list of keywords.

    Returns:
        Relevance score in [0, 1], or None when there are no usable
        keywords (i.e. relevance is unknown rather than zero).
    """
    if not keywords:
        return None

    if isinstance(keywords, dict):
        weighted = [
            (str(k), float(v) if isinstance(v, (int, float)) else 1.0)
            for k, v in keywords.items()
        ]
    else:
        weighted = [(str(k), 1.0) for k in keywords]

    # Drop empty keywords and non-positive weights (a 0-weight keyword can
    # never contribute, so keeping it would deflate the denominator).
    weighted = [(k, w) for k, w in weighted if k.strip() and w > 0]
    if not weighted:
        return None

    haystack = (text or "").lower()
    if not haystack.strip():
        return 0.0

    total_weight = sum(w for _, w in weighted)
    top_weight = max(w for _, w in weighted)
    matched_weight = 0.0
    best_matched = 0.0

    for keyword, weight in weighted:
        matcher = build_matcher(keyword)
        if matcher is None:
            continue
        if matcher.search(haystack):
            matched_weight += weight
            best_matched = max(best_matched, weight)

    if total_weight <= 0:
        return None

    coverage = matched_weight / total_weight
    peak = (best_matched / top_weight) if best_matched else 0.0
    score = _COVERAGE_WEIGHT * coverage + _PEAK_WEIGHT * peak
    return max(0.0, min(1.0, score))
