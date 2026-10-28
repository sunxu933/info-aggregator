"""
Register the Windows scheduled tasks that keep the info-aggregator stack
alive (idempotent: /F overwrites existing definitions).

  InfoAggregatorWatchdog        every 5 minutes   -> scripts/watchdog.py --once
  InfoAggregatorWatchdogLogon   at user logon     -> scripts/watchdog.py --once

Both run in the interactive user token (no /RU), so they only fire while the
user is logged on -- the supported topology of this box. The watchdog brings
up Redis (WSL) + backend + celery + frontend, so one task per trigger point
is enough.

Uninstall:
    schtasks /Delete /TN InfoAggregatorWatchdog /F
    schtasks /Delete /TN InfoAggregatorWatchdogLogon /F

Usage:
    backend\\venv\\Scripts\\python.exe scripts\\register_watchdog_tasks.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
PYTHON = PROJECT_DIR / "backend" / "venv" / "Scripts" / "python.exe"
WATCHDOG = SCRIPT_DIR / "watchdog.py"

# Make stdout safe on a Chinese Windows console (schtasks prints localized text).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block on a console tweak
    pass

TRIGGER = f'"{PYTHON}" "{WATCHDOG}" --once'
TASKS: list[tuple[str, list[str]]] = [
    ("InfoAggregatorWatchdog", ["/SC", "MINUTE", "/MO", "5"]),
    ("InfoAggregatorWatchdogLogon", ["/SC", "ONLOGON"]),
]


def main() -> int:
    failed = False
    for name, schedule in TASKS:
        cmd = ["schtasks", "/Create", "/F", "/TN", name, "/TR", TRIGGER, *schedule]
        result = subprocess.run(cmd, capture_output=True, text=True)
        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        print(f"[{name}] rc={result.returncode}: {out or err}")
        if result.returncode != 0:
            failed = True

    if failed:
        print(
            "\nAt least one task failed to register. If this is an access-denied\n"
            "error, run this script from an elevated shell, or fall back to the\n"
            "HKCU Run key for the logon trigger (the MINUTE task needs no admin)."
        )
        return 1

    print("\nRegistered tasks:")
    for name, _ in TASKS:
        subprocess.run(["schtasks", "/Query", "/TN", name])
    return 0


if __name__ == "__main__":
    sys.exit(main())
