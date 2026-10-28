"""Detached launcher for celery workers (no console window via pythonw.exe).

Starts TWO separate worker processes to prevent long-running discovery
tasks from blocking time-sensitive fetch/scoring tasks:

  1. fetch worker  — queues: fetch,scoring,celery,default  (high priority)
  2. discovery worker — queues: discovery                   (long-running)

Both use --pool=solo (Windows-safe, asyncio-compatible, single-threaded).
"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import claim_pid, find_role_pids, prune_extra

PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
PYTHON_EXE = str(BACKEND_DIR / "venv" / "Scripts" / "pythonw.exe")
LOG_FILE = PROJECT_DIR / "logs" / "celery-worker.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

env = os.environ.copy()
env["PYTHONPATH"] = str(BACKEND_DIR)
env["CELERY_WORKER"] = "1"  # NullPool DB engine (per-task loop isolation)
env["PYTHONUTF8"] = "1"  # .env 含中文注释, 避免 GBK 解码崩溃


def _start_worker(role: str, queues: str, logf):
    """Start a single celery worker process for the given queues."""
    # Count live processes, not just the PID file: an orphan from an earlier
    # run would otherwise keep consuming the queue next to the new worker.
    alive = find_role_pids(role)
    if alive:
        print(f"SKIP: celery {role} already running (PID={alive[-1][0]})")
        if len(alive) > 1:
            prune_extra(role)
        return None

    proc = subprocess.Popen(
        [PYTHON_EXE, "-m", "celery",
         "-A", "app.tasks.celery_app:celery_app",
         "worker",
         "--pool=solo",
         "--loglevel=info",
         f"--queues={queues}",
         f"--hostname={role}@%h",
         "--without-gossip",
        ],
        cwd=str(BACKEND_DIR), env=env,
        stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
    claim_pid(role, proc.pid)
    print(f"{role.upper()}_PID={proc.pid} (queues={queues})")
    return proc


with open(LOG_FILE, "ab") as logf:
    # Worker 1: fetch + scoring (time-sensitive, must not be blocked)
    _start_worker("fetch", "fetch,scoring,celery,default", logf)

    # Worker 2: discovery (long-running crawling, OK to be slow)
    _start_worker("discovery", "discovery", logf)
