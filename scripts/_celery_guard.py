"""
Duplicate-process guard for celery worker/beat launchers.

Uses a PID file to track whether a celery process is already running.
When a launcher starts, it checks the PID file; if the recorded PID is
still alive AND still belongs to the expected celery role, the launch is
skipped. A PID that was reused by an unrelated program (e.g. svchost) is
detected via its command line and treated as stale.
"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PID_DIR = SCRIPT_DIR.parent / "logs"

# Absolute path to Windows PowerShell (wmic is deprecated/absent on modern
# Windows, and "powershell" is often not on PATH for detached child processes).
_POWERSHELL_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


def _pid_file(role: str) -> Path:
    return PID_DIR / f"celery-{role}.pid"


def _role_signature(role: str) -> tuple[str, ...]:
    """ASCII substrings that must appear in the command line of a genuine
    process for this role. Only ASCII markers are used so command lines that
    contain non-ASCII paths (e.g. Chinese folders) still match reliably
    regardless of the OS text encoding reported by PowerShell."""
    if role == "beat":
        return ("celery", "beat")
    return ("celery", f"hostname={role}")


def _pid_cmdline(pid: int) -> str | None:
    """Return the command line of a running PID (Windows), or None when no
    process with that PID exists or it exposes no command line."""
    try:
        result = subprocess.run(
            [_POWERSHELL_EXE, "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % pid],
            capture_output=True, text=True, timeout=8,
        )
    except Exception:
        return None
    out = (result.stdout or "").strip()
    return out or None


def _is_pid_alive(pid: int) -> bool:
    """Back-compat shim: True if a process with the given PID is running."""
    return _pid_cmdline(pid) is not None


def is_already_running(role: str) -> int | None:
    """
    If a celery *role* ('fetch', 'discovery', or 'beat') process is already
    running, return its PID. Otherwise return None and clean up the stale PID
    file. A PID that is alive but no longer belongs to our celery role
    (because the OS reused the PID for another program) is treated as stale.
    """
    pf = _pid_file(role)
    PID_DIR.mkdir(parents=True, exist_ok=True)

    if pf.exists():
        try:
            pid = int(pf.read_text().strip())
        except (ValueError, OSError):
            pid = None

        if pid:
            cmdline = _pid_cmdline(pid)
            if cmdline is not None:
                low = cmdline.lower()
                if all(sig.lower() in low for sig in _role_signature(role)):
                    return pid
                # PID is alive but is not our celery role -> the OS reused the
                # PID for an unrelated program (e.g. svchost). Reclaim it.
                print(f"WARN: PID {pid} is alive but is not the expected "
                      f"'{role}' celery process (PID reused) - reclaiming.",
                      file=sys.stderr)
        # PID is dead, invalid, or reused by another program - clean up and proceed
        pf.unlink(missing_ok=True)

    return None


def claim_pid(role: str, pid: int) -> None:
    """Write the PID file after launching."""
    pf = _pid_file(role)
    PID_DIR.mkdir(parents=True, exist_ok=True)
    pf.write_text(str(pid))