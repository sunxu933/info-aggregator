"""
Console helper for Windows consoles with a non-UTF-8 code page.

A Chinese Windows console defaults to code page 936 (GBK). Printing a line
that contains non-ASCII characters then raises ``UnicodeEncodeError`` inside
``print()``. That is not a cosmetic problem: on 2026-07-04 the docker
supervisor died on a single ``⚠`` in a log line, nothing restarted it, and
the whole stack stayed down for ten days.

``setup_safe_console()`` reconfigures stdout/stderr to UTF-8 with
replacement, so a log line can never take a process down.
"""

import contextlib
import sys
from typing import Any


def setup_safe_console() -> None:
    """Make stdout/stderr tolerant of non-ASCII output."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        with contextlib.suppress(ValueError, OSError):
            # A closed or redirected stream has nothing to reconfigure.
            reconfigure(encoding="utf-8", errors="replace")


def safe_print(*args: Any, **kwargs: Any) -> None:
    """``print`` that never raises on a non-UTF-8 console."""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        text = " ".join(str(a) for a in args)
        print(text.encode("ascii", "replace").decode("ascii"))
