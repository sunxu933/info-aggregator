"""
Start/verify Redis (Windows service: Memurai) and wait until it answers.

Why Memurai (Windows native, D:\\Memurai): Redis used to run inside WSL
Ubuntu, which made it the weakest link of the whole stack -- the distro was
torn down when the last WSL client session left (taking Redis with it), and
the Windows->WSL localhost relay could die on its own with no way for the
application to tell "connection refused" from "relay is gone". Memurai 4.1.8
(Redis 7.2 API compatible) runs as an automatic Windows service, so the
application stack no longer depends on WSL for anything.

The connection string did not change (127.0.0.1:6379), so no application
configuration had to be touched: redis-py and kombu reconnect on their own
after a service restart.

Usage:
    python scripts/start_redis.py          # start if needed, then verify
    python scripts/start_redis.py --check  # verify only, never start
"""
from __future__ import annotations

import argparse
import locale
import socket
import subprocess
import sys
import time

REDIS_PORT = 6379
REDIS_HOST = "127.0.0.1"
MEMURAI_SERVICE = "Memurai"

CREATE_NO_WINDOW = 0x08000000
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

# ServiceControllerStatus numeric values. The textual form is localized
# ("正在运行" on zh-CN), so only the number may be compared.
_SERVICE_STATES = {
    1: "Stopped",
    2: "StartPending",
    3: "StopPending",
    4: "Running",
}


def _decode(raw: bytes) -> str:
    """Decode bytes coming from a Windows console tool without ever raising."""
    enc = locale.getpreferredencoding(False) or "utf-8"
    return raw.decode(enc, errors="replace")


def redis_ping(
    host: str = REDIS_HOST, port: int = REDIS_PORT, timeout: float = 3.0
) -> str:
    """Send a real RESP PING and return the reply ("PONG" when healthy).

    A TCP connect is not enough: a half-open port -- or the old WSL relay
    accepting connections but never answering -- looks perfectly healthy to
    a plain socket probe while every real command times out.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(b"*1\r\n$4\r\nPING\r\n")
            data = sock.recv(64)
    except OSError as exc:
        return f"ERROR {exc!r}"
    reply = data.decode("utf-8", errors="replace").strip()
    if reply.startswith("+PONG"):
        return "PONG"
    if reply.startswith("-"):
        return reply.lstrip("-")
    return reply or "EMPTY"


def service_state(name: str = MEMURAI_SERVICE) -> str:
    """Return the Windows service state: Running / Stopped / NotInstalled.

    The numeric ``ServiceControllerStatus`` is read on purpose: the textual
    form is localized, which would break any string comparison.
    """
    script = (
        f"$s = Get-Service -Name '{name}' -ErrorAction SilentlyContinue; "
        "if ($null -eq $s) { 'NotInstalled' } else { [int]$s.Status }"
    )
    try:
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Unknown"
    out = _decode(result.stdout or b"").strip()
    if out == "NotInstalled":
        return "NotInstalled"
    if out.isdigit():
        return _SERVICE_STATES.get(int(out), f"State{out}")
    return "Unknown"


def service_action(action: str, name: str = MEMURAI_SERVICE) -> tuple[int, str]:
    """Run Start/Restart/Stop on a Windows service.

    Returns ``(returncode, last_error_line)``.
    """
    script = f"{action}-Service -Name '{name}' -ErrorAction Stop"
    try:
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, repr(exc)
    err = _decode(result.stderr or b"").strip().splitlines()
    return result.returncode, (err[-1] if err else "")


def start_redis() -> bool:
    """Ensure the Memurai service runs and answers PING."""
    reply = redis_ping()
    if reply == "PONG":
        print(f"  Redis already answers PING on {REDIS_HOST}:{REDIS_PORT}")
        return True

    state = service_state()
    print(f"  Redis does not answer ({reply}); Memurai service state = {state}")

    if state == "NotInstalled":
        print("  !! The Memurai service is not installed on this machine.")
        print("     Install it (D:\\Memurai) or point the app at another Redis.")
        return False
    if state == "Unknown":
        print("  !! Cannot read the Memurai service state.")
        return False

    # A service that claims to be running but does not answer is stuck:
    # restarting it is the only reliable repair.
    action = "Restart" if state == "Running" else "Start"
    rc, err = service_action(action)
    if rc != 0:
        print(f"  !! {action}-Service failed: {err or '?'}")
        return False
    print(f"  {action}-Service issued")

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if redis_ping() == "PONG":
            print(f"  Redis ready on {REDIS_HOST}:{REDIS_PORT}")
            return True
        time.sleep(1)

    print("  !! Redis did not answer PING within 30s")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Start/verify Redis for info-aggregator"
    )
    parser.add_argument(
        "--check", action="store_true", help="verify only, never start"
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  Redis check (Windows service: Memurai)")
    print("=" * 60)

    if args.check:
        reply = redis_ping()
        print(f"  {REDIS_HOST}:{REDIS_PORT} PING -> {reply}")
        print(f"  Memurai service: {service_state()}")
        return 0 if reply == "PONG" else 1

    ok = start_redis()
    print()
    if ok:
        print(f"  Redis OK -> redis://{REDIS_HOST}:{REDIS_PORT}/0")
        return 0
    print("  Redis NOT available. Celery worker/beat and the API's Redis paths")
    print("  (rate limiting, dedup cache, scoring cache) will not work.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
