"""Lazy proxies for heavy third-party dependencies.

scikit-learn (~95 MB resident -- it drags scipy in with it), trafilatura
(~32 MB) and networkx (~21 MB) are only needed on specific code paths, but
every celery worker and the API server imported the modules that use them
and paid that cost at import time.

A proxy defers the import to the first attribute access while keeping the
name an ordinary module attribute -- so ``patch("module.heavy_dep")`` keeps
working and existing tests that stub these dependencies are unaffected.

Usage::

    from app.utils.lazy_import import LazyAttr, LazyModule

    trafilatura = LazyModule("trafilatura")
    TfidfVectorizer = LazyAttr("sklearn.feature_extraction.text", "TfidfVectorizer")
"""

from __future__ import annotations

from importlib import import_module
from typing import Any


class LazyModule:
    """Import a module on first attribute access and forward everything to it."""

    def __init__(self, module_path: str) -> None:
        self._module_path = module_path
        self._module: Any = None

    def _load(self) -> Any:
        if self._module is None:
            self._module = import_module(self._module_path)
        return self._module

    def __getattr__(self, name: str) -> Any:
        return getattr(self._load(), name)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._load()(*args, **kwargs)

    def __repr__(self) -> str:
        state = "loaded" if self._module is not None else "not loaded"
        return f"<LazyModule {self._module_path!r} ({state})>"


class LazyAttr:
    """Resolve ``module_path:attribute`` on first use and forward calls to it."""

    def __init__(self, module_path: str, attribute: str) -> None:
        self._module_path = module_path
        self._attribute = attribute
        self._value: Any = None

    def _load(self) -> Any:
        if self._value is None:
            self._value = getattr(import_module(self._module_path), self._attribute)
        return self._value

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._load()(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._load(), name)

    def __repr__(self) -> str:
        state = "loaded" if self._value is not None else "not loaded"
        return f"<LazyAttr {self._module_path}:{self._attribute} ({state})>"


__all__ = ["LazyAttr", "LazyModule"]
