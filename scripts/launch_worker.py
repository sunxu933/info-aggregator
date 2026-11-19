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
from _celery_guard import claim_pid, find_role_pids, launch_lock, prune_extra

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
env["PYTHONUTF8"] = "1"  # 统一源码/日志 UTF-8；.env 仍需保持 ASCII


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


def _rotate_log_if_large(max_bytes: int = 50 * 1024 * 1024) -> None:
    """启动前轮转超大日志，保留一份 .1。

    celery-worker.log 无内置 rotation，实测运行半年达 194MB。本函数只在
    两个 worker 角色都不存活时轮转——launcher 通常在 worker 死后被调，
    但若 worker 还活着（本轮会 SKIP 启动），进程持有日志句柄，rename
    必然失败且不该抢。
    """
    if find_role_pids("fetch") or find_role_pids("discovery"):
        return
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > max_bytes:
            rotated = LOG_FILE.with_name(LOG_FILE.name + ".1")
            if rotated.exists():
                rotated.unlink()
            LOG_FILE.rename(rotated)
            print(f"log rotated: {LOG_FILE.name} -> {rotated.name}")
    except OSError as exc:
        print(f"WARN: could not rotate {LOG_FILE}: {exc}")


# The guard inside _start_worker is check-then-spawn: without a cross-process
# lock, a watchdog tick racing a manual start_all could both pass the guard
# and each spawn a worker. The lock makes check+spawn atomic for every caller
# and is WAITED for (start_all launches worker-then-beat only 3s apart, so a
# busy lock usually means the other launcher is mid-spawn, not stuck).
with launch_lock() as locked:
    if not locked:
        # Only reached when another launcher held the lock for the full
        # wait window -- i.e. it is stuck, not merely mid-spawn (a normal
        # concurrent launch is absorbed by waiting for the lock).
        print("SKIP: celery start lock stayed busy; another launcher stuck?")
        sys.exit(0)

    _rotate_log_if_large()

    with open(LOG_FILE, "ab") as logf:
        # Worker 1: fetch + scoring (time-sensitive, must not be blocked)
        _start_worker("fetch", "fetch,scoring,celery,default", logf)

        # Worker 2: discovery (long-running crawling, OK to be slow)
        _start_worker("discovery", "discovery", logf)
