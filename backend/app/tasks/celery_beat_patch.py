"""
In-memory persistence shim for Celery beat on Windows Python 3.13+.

Background
----------
Python 3.13 dropped the bundled GNU DBM module (`_gdbm.pyd`) on Windows
because GDBM is GPL-licensed and CPython 3.13 removed GPL components from
the Windows installer.  The standard `dbm` module is now empty on Windows
3.13 — no `dbm.gnu`, no `dbm.ndbm`, no `dbm.dumb`.

Celery's `PersistentScheduler` (used by `celery beat`) persists its
schedule state via `shelve`, which delegates to whichever dbm backend is
available.  Without any dbm backend, `celery beat` crashes immediately
on startup with:

    dbm.error: db type is dbm.gnu, but the module is not available

This module replaces the `shelve` backend used by
`celery.beat.PersistentScheduler` with a pure-dict implementation that
mimics the subset of the `shelve.Shelf` interface that PersistentScheduler
actually uses.

Trade-offs
----------
* No persistence across beat restarts — every restart re-evaluates cron
  expressions from "now". Celery does not replay missed cron ticks by itself;
  the application provides explicit catch-up markers for daily/maintenance jobs.
* No multi-beat coordination — only one beat process should run, and the
  in-memory store is per-process.  Standard Celery advice anyway.

Activation
----------
`celery_app.py` calls `apply_beat_patch()` at import time.  The patch is
applied unconditionally because:
  1. The cost is essentially zero (a class-attribute swap).
  2. It removes a Windows-specific footgun.
  3. On Linux/macOS, `shelve` still works, but using an in-memory backend
     has the same observable behaviour for beat.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any


class _InMemoryShelf:
    """Drop-in replacement for `shelve.Shelf` backed by a dict.

    Implements the methods that `celery.beat.PersistentScheduler` actually
    uses (verified by reading celery 5.6.3 `beat.py`):

        __setitem__, __getitem__, __delitem__, __contains__, __iter__
        keys, values, items, get, setdefault, update, clear, sync, close
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # `args[0]` would normally be the dbm file object — we ignore it.
        self._data: dict = {}
        self._lock = threading.RLock()

    # --- Mapping protocol -------------------------------------------------
    def __setitem__(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def __getitem__(self, key: str) -> Any:
        with self._lock:
            return self._data[key]

    def __delitem__(self, key: str) -> None:
        with self._lock:
            del self._data[key]

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._data

    def __iter__(self) -> Iterator[str]:
        with self._lock:
            return iter(list(self._data.keys()))

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    # --- shelve.Shelf-compatible ------------------------------------------
    def keys(self) -> list[str]:
        with self._lock:
            return list(self._data.keys())

    def values(self) -> list[Any]:
        with self._lock:
            return list(self._data.values())

    def items(self) -> list[tuple[str, Any]]:
        with self._lock:
            return list(self._data.items())

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def setdefault(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.setdefault(key, default)

    def update(self, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            if args:
                if len(args) > 1:
                    raise TypeError(f"update expected at most 1 argument, got {len(args)}")
                other = args[0]
                if hasattr(other, "keys"):
                    self._data.update(dict(other))
                else:
                    self._data.update(dict(other))
            self._data.update(kwargs)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def pop(self, key: str, *args: Any) -> Any:
        with self._lock:
            return self._data.pop(key, *args)

    def sync(self) -> None:
        # No-op: in-memory store is always "synced".
        pass

    def close(self) -> None:
        # No-op: nothing to flush.
        pass


class _InMemoryPersistence:
    """Module-level shim that mimics `shelve`'s `open()` factory."""

    @staticmethod
    def open(filename: str = "", flag: str = "c", protocol: Any = None, writeback: bool = False) -> _InMemoryShelf:  # noqa: ARG004
        # We accept (and ignore) filename/flag/protocol/writeback — they are
        # only meaningful for a real dbm-backed shelf.  Returning a fresh
        # dict-backed shelf per process is exactly what we want.
        return _InMemoryShelf()


def apply_beat_patch() -> None:
    """Replace `PersistentScheduler.persistence` with the in-memory shim.

    Idempotent: safe to call multiple times.
    """
    from celery.beat import PersistentScheduler  # local import: avoid cycle

    if getattr(PersistentScheduler, "persistence", None) is _InMemoryPersistence:
        return  # already patched

    PersistentScheduler.persistence = _InMemoryPersistence
    PersistentScheduler.known_suffixes = ()  # nothing to delete on corruption
    # Also clear the corruption-recovery loop's mental model: there is no
    # file to remove.
    # celery.* 在 mypy 里按 ignore_missing_imports 处理（无 stubs），这些
    # 属性读写都是对 Any 的操作，无需 type: ignore。
    PersistentScheduler._open_schedule_orig = PersistentScheduler._open_schedule
    PersistentScheduler._open_schedule = lambda self: self.persistence.open(
        self.schedule_filename or ":memory:"
    )


def is_dbm_available() -> bool:
    """Return True if any dbm backend is available on this Python."""
    try:
        import dbm  # noqa: F401  (import-probe: testing availability)
    except ImportError:
        return False
    # `dbm.whichdb` is always present, but the actual modules may not be.
    candidates = ("dbm.gnu", "dbm.ndbm", "dbm.dumb")
    for name in candidates:
        try:
            __import__(name)
            return True
        except ImportError:
            continue
    return False
