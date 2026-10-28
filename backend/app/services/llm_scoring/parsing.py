"""
Shared helpers for parsing LLM scoring responses.

The scoring clients all ask the model for a single JSON object. In practice
models wrap that object in a markdown fence, prepend "好的，以下是评分：", or
append a short explanation — and a bare ``json.loads()`` then raises
``JSONDecodeError``. Because the caller treats a parse failure as a hard
error, every such response silently removed the article from the ranking
(``scoring_tasks.py`` skips results carrying ``error``) and was re-billed on
the next scoring tick.

These helpers make the parsers tolerant and the score values safe to write
straight into numeric database columns.
"""

import json
import re
from typing import Any

# ```json ... ``` or ``` ... ```
_CODE_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def strip_code_fence(text: str) -> str:
    """Return the content of the first markdown code fence, or ``text`` unchanged."""
    if not text:
        return ""
    match = _CODE_FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    return text.strip()


def extract_json_object(text: str) -> dict[str, Any]:
    """
    Parse a JSON object out of an LLM response.

    Tries, in order: the fenced block, the whole text, then the outermost
    ``{ ... }`` span. Raises ``ValueError`` when no JSON object can be found.
    """
    if not text or not text.strip():
        raise ValueError("empty LLM response")

    stripped = text.strip()
    candidates: list[str] = []

    fenced = strip_code_fence(stripped)
    if fenced:
        candidates.append(fenced)
    candidates.append(stripped)

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidates.append(stripped[start : end + 1])

    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return data

    raise ValueError(f"no JSON object found in LLM response: {stripped[:200]!r}")


def coerce_score(value: Any, default: float = 0.5) -> float:
    """
    Coerce a model-supplied score into a float in ``[0, 1]``.

    Models sometimes return the score as a string (``"0.8"``) or as an
    integer percentage (``80``). Writing those straight into a ``double
    precision`` column raises a DataError and rolls back the whole batch, so
    everything is normalised here.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return default
    try:
        score = float(value)
    except (TypeError, ValueError):
        return default
    if score != score:  # NaN
        return default
    if score > 1.0 and score <= 100.0:
        # Percentage-style output.
        score = score / 100.0
    return max(0.0, min(1.0, score))


def coerce_reasoning(value: Any, max_length: int = 2000) -> str:
    """Coerce the model's free-text explanation into a bounded string."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return text[:max_length]
