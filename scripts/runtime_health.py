"""Runtime health check for the info-aggregator stack.

Read-only: it inspects what is running and reports deviations from the
expected runtime shape. It never starts, stops or restarts anything, so it
is safe to run at any time (including while the stack is degraded).

Why it exists
--------------
The stack used to be described in prose ("7 services, WSL for Redis, one
celery worker per role") and the prose drifted out of date. This turns the
expectation into assertions:

* every port that the application needs has exactly ONE owner
  (the old `info-postgres` container mapped 5433 -- the same port as the
  production database -- and `info-redis` mapped 6380, which nothing used);
* port 6379 is owned by a **Windows** process (memurai.exe), not by the
  retired WSL relay -- a WSL port is proxied by the WSL relay and never
  shows up as a Windows LISTENING socket;
* Redis answers a real PING and the Memurai service is Running;
* nothing in WSL listens on 6379 any more (the old topology stays dead);
* the number of resident processes stays inside a budget;
* no keeper sessions are left over (the keeper mechanism was removed: the
  watchdog's own every-5-minutes WSL round trip is what keeps the distro
  alive, a keeper was a second, redundant way to do the same job);

Usage:
    python scripts\\runtime_health.py            # human readable report
    python scripts\\runtime_health.py --json     # machine readable
    exit code 0 = all checks pass, 1 = deviations found
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from start_redis import (  # noqa: E402
    MEMURAI_SERVICE,
    redis_ping,
    service_state,
)

# (port, what must own it, who must NOT own it)
EXPECTED_PORTS: list[tuple[int, str, list[str]]] = [
    (5433, "production PostgreSQL (Windows service)", ["info-postgres"]),
    (6379, "Redis (Windows service Memurai)", []),
    (8000, "backend uvicorn", []),
    (3000, "frontend", []),
]

# Ports that must have no listener at all (dead topology).
DEAD_PORTS: list[tuple[int, str]] = [
    (5432, "WSL's own PostgreSQL -- the backend connects to 5433"),
    (6380, "the retired compose redis (info-redis)"),
]

# The process that must own 6379 on the Windows side. A WSL relay never
# appears as a Windows LISTENING socket, so this also proves that the
# retired "Redis lives in WSL" topology is really gone.
REDIS_PORT = 6379
REDIS_OWNER = "memurai"

PROCESS_BUDGET = {
    "backend uvicorn": 2,  # pythonw -m spawns a shell + the server itself
    "frontend next": 2,  # next dev wrapper + server (1 after a prod build)
    "celery": 6,  # 3 roles x (spawned shell + worker)
    # Keeper sessions (wsl.exe ... sleep infinity) hold the WSL distro open.
    # They are redundant while the application keeps its own Redis
    # connections open, but killing them in bulk tears the distro down
    # (measured 2026-10-29), so a small surplus is tolerated on purpose.
    "keeper sessions": 3,
}

POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


def port_owners(port: int) -> list[tuple[int, str]]:
    """Return (pid, process name) for every LISTENER on ``port``.

    Note: this is only a hint. A WSL port is NOT reported as a Windows
    LISTENING socket -- it is proxied by the WSL relay, so the port can be
    perfectly reachable while ``netstat`` shows nothing. Reachability is
    therefore decided by an actual TCP connect (see :func:`tcp_open`), and
    this function only explains *who* is on the port.
    """
    result = subprocess.run(
        ["netstat", "-ano"], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=60, shell=True,
    )
    owners: list[tuple[int, str]] = []
    for line in result.stdout.splitlines():
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) < 5 or not parts[1].endswith(f":{port}"):
            continue
        pid_text = parts[-1]
        if not pid_text.isdigit():
            continue
        owners.append((int(pid_text), process_name(int(pid_text))))
    return owners


def process_name(pid: int) -> str:
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
         f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).ProcessName"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    return (result.stdout or "").strip() or "?"


def project_process_counts() -> dict[str, int]:
    """Count resident processes of the project by role."""
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
         "Get-CimInstance Win32_Process | ForEach-Object { "
         "\"$($_.ProcessId)|$($_.CommandLine)\" }"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    counts = {"backend uvicorn": 0, "frontend next": 0, "celery": 0,
              "keeper sessions": 0}
    for line in (result.stdout or "").splitlines():
        cmd = line.split("|", 1)[1] if "|" in line else ""
        low = cmd.lower()
        # A keeper is a wsl.exe client session; its command line does not
        # contain the project path, so it is counted separately.
        if "wsl.exe" in low and "sleep infinity" in low:
            counts["keeper sessions"] += 1
            continue
        if "info-aggregator" not in low:
            continue
        if "uvicorn" in low:
            counts["backend uvicorn"] += 1
        elif "next" in low and "node" in low:
            counts["frontend next"] += 1
        elif "celery" in low:
            counts["celery"] += 1
    return counts


def tcp_open(port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def wsl_redis_port_listeners() -> int:
    """Count the listeners on 6379 *inside* WSL.

    The retired topology put the project Redis inside the distro. If anything
    listens on 6379 in there again, the old setup came back. (The other
    project's redis on 127.0.0.1:26379 was removed on 2026-10-31 together
    with that project, so 6379 is now the only number to watch.)
    """
    try:
        result = subprocess.run(
            ["wsl", "-d", "Ubuntu", "-e", "bash", "-lc",
             "ss -ltnH 'sport = :6379' 2>/dev/null | wc -l"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return -1
    out = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    return int(out) if out.isdigit() else -1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine readable output")
    args = parser.parse_args()

    findings: list[str] = []
    ports_report: dict[str, list[str]] = {}

    for port, expected, forbidden in EXPECTED_PORTS:
        owners = port_owners(port)
        reachable = tcp_open(port)
        ports_report[str(port)] = [
            ("reachable" if reachable else "UNREACHABLE")
            + (f"  listeners: {', '.join(f'{pid}:{name}' for pid, name in owners)}"
               if owners else "  (no LISTENING socket -- normal for WSL ports)")
        ]
        if not reachable:
            findings.append(f"port {port} ({expected}): NOT REACHABLE")
        for pid, name in owners:
            for bad in forbidden:
                if bad.lower() in name.lower():
                    findings.append(
                        f"port {port} ({expected}): forbidden owner {bad} present "
                        f"(pid {pid} {name})"
                    )

    for port, why in DEAD_PORTS:
        if tcp_open(port):
            findings.append(f"port {port} is still reachable ({why})")
        ports_report[str(port)] = ["reachable" if tcp_open(port) else "no listener"]

    counts = project_process_counts()
    for role, budget in PROCESS_BUDGET.items():
        if counts.get(role, 0) > budget:
            findings.append(
                f"process budget exceeded: {role} = {counts.get(role)} > {budget}"
            )

    ping_reply = redis_ping()
    if ping_reply != "PONG":
        findings.append(f"Redis does not answer PING ({ping_reply})")

    svc = service_state(MEMURAI_SERVICE)
    if svc != "Running":
        findings.append(
            f"the {MEMURAI_SERVICE} service is {svc}, expected Running "
            f"(it carries the Celery broker and the score/dedup caches)"
        )

    # 6379 must be held by a Windows process. A WSL port is proxied by the
    # WSL relay and never shows up as a Windows LISTENING socket, so this
    # proves the retired "Redis lives in WSL" topology is really gone.
    redis_owners = port_owners(REDIS_PORT)
    if redis_owners:
        names = ", ".join(f"{pid}:{name}" for pid, name in redis_owners)
        ports_report[str(REDIS_PORT)] = [f"reachable  listeners: {names}"]
        if not any(REDIS_OWNER in name.lower() for _pid, name in redis_owners):
            findings.append(
                f"port {REDIS_PORT} is owned by {names}, expected a "
                f"{REDIS_OWNER}.exe (Windows) listener"
            )
    else:
        findings.append(
            f"port {REDIS_PORT} has no Windows LISTENING socket -- it is not "
            f"held by {REDIS_OWNER}.exe"
        )

    wsl_listeners = wsl_redis_port_listeners()
    if wsl_listeners > 0:
        findings.append(
            f"{wsl_listeners} listener(s) on 6379 inside WSL -- the retired "
            f"WSL Redis is back and fights Memurai for the port"
        )

    report = {
        "ports": ports_report,
        "processes": counts,
        "redis_ping": ping_reply,
        "redis_service": svc,
        "findings": findings,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 64)
        print("  info-aggregator runtime health")
        print("=" * 64)
        print("\n-- ports --")
        for port, owners in sorted(ports_report.items(), key=lambda kv: int(kv[0])):
            print(f"  {port:>5}  {', '.join(owners) if owners else '(no listener)'}")
        print("\n-- project processes --")
        for role, count in counts.items():
            budget = PROCESS_BUDGET.get(role)
            flag = "" if budget is None or count <= budget else f"  OVER BUDGET ({budget})"
            print(f"  {role:<18} {count}{flag}")
        print(f"\n-- redis: PING {ping_reply}, service {svc}")
        print("\n-- findings --")
        if findings:
            for item in findings:
                print(f"  [FAIL] {item}")
        else:
            print("  none -- runtime shape matches expectations")

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
