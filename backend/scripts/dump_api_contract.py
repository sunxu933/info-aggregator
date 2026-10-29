"""Dump the current API surface into the capability contract baseline.

Run this ONLY when the endpoint set is intentionally changed, and mention it
in the same commit:

    python backend/scripts/dump_api_contract.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

TARGET = BACKEND / "tests" / "fixtures" / "api_contract.json"


def main() -> int:
    from app.main import app

    schema = app.openapi()
    surface: list[str] = []
    for path, methods in schema.get("paths", {}).items():
        for method in methods:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                surface.append(f"{method.upper()} {path}")
    surface.sort()

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        json.dumps(surface, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(surface)} endpoints to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
