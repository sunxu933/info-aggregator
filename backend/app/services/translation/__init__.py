"""Translation service: non-Chinese articles translated into Chinese."""

from .service import translate_pending_articles, translation_coverage
from .translator import (
    detect_source_lang,
    needs_translation,
    translate_article,
)

__all__ = [
    "detect_source_lang",
    "needs_translation",
    "translate_article",
    "translate_pending_articles",
    "translation_coverage",
]
