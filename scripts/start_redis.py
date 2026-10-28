"""
Start Redis (inside WSL Ubuntu) and wait until it answers.

Why WSL: this box has no Windows Redis build and no Docker. The WSL Ubuntu
distro ships ``/usr/bin/redis-server``. WSL2's localhost forwarding now
reaches it from Windows on the normal port 6379.

The old setup pointed Redis at 127.0.0.1:6380, a leftover ``netsh interface
portproxy`` rule pointing at a WSL IP that no longer existed. Every
Redis-backed request then hung until its socket timeout -- that is what made
``POST /domains/{id}/discover`` and ``GET /articles/`` appear to freeze.

Usage:
    python scripts/start_redis.py          # start if needed, then verify
    python scripts/start_redis.py --check  # verify only, never start
"""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time

WSL_DISTRO = "Ubuntu"
REDIS_PORT = 6379
REDIS_HOST = "127.0.0.1"

CREATE_NO_WINDOW = 0x08000000


def redis_reachable(host: str = REDIS_HOST, port: int = REDIS_PORT, timeout: float = 2.0) -> bool:
    """Return True when something accepts a TCP connection on the Redis port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _wsl(*args: str, timeout: float = 60.0) -> subprocess.CompletedProcess:
    """Run a command inside the WSL distro, hidden."""
    return subprocess.run(
        ["wsl", "-d", WSL_DISTRO, "-e", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def start_redis() -> bool:
    """Start redis-server inside WSL. Returns True when it comes up."""
    if redis_reachable():
        print(f"  Redis already listening on {REDIS_HOST}:{REDIS_PORT}")
        return True

    print(f"  Starting redis-server inside WSL ({WSL_DISTRO})...")
    # Probe the distro first: a cold WSL start can take a while.
    probe = _wsl("echo", "ok", timeout=120)
    if probe.returncode != 0:
        print(f"  !! WSL {WSL_DISTRO} is not available: {probe.stderr.strip()[:200]}")
        print("     Start WSL with `wsl -d Ubuntu` and re-run.")
        return False

    # --daemonize keeps redis running after this command returns; no
    # persistence is configured because this Redis only holds caches and
    # Celery queues.
    result = _wsl(
        "bash", "-lc",
        "redis-server --daemonize yes --port 6379 --bind 127.0.0.1 "
        "--save '' --appendonly no --protected-mode no",
        timeout=90,
    )
    if result.returncode != 0:
        print(f"  !! redis-server failed to start: {result.stderr.strip()[:300]}")
        return False

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if redis_reachable():
            print(f"  Redis ready on {REDIS_HOST}:{REDIS_PORT}")
            return True
        time.sleep(1)

    print(f"  !! Redis did not become reachable on {REDIS_HOST}:{REDIS_PORT} within 30s")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Start/verify Redis for info-aggregator")
    parser.add_argument("--check", action="store_true", help="verify only, never start")
    args = parser.parse_args()

    print("=" * 60)
    print("  Redis check")
    print("=" * 60)

    if args.check:
        ok = redis_reachable()
        print(f"  {REDIS_HOST}:{REDIS_PORT} reachable: {ok}")
        return 0 if ok else 1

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
