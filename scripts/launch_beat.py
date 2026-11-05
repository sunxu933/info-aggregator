"""Detached launcher for celery beat (no console window via pythonw.exe)."""
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import claim_pid, find_role_pids, launch_lock, prune_extra

# Check-then-spawn must be atomic across processes (watchdog tick racing a
# manual start_all would otherwise both pass the guard and double-spawn beat:
# double schedule = double fetches = double LLM billing). The lock is WAITED
# for: start_all launches worker-then-beat only 3s apart, and giving up on a
# busy lock would leave beat unstarted (observed 2026-11-05).
with launch_lock() as locked:
    if not locked:
        # Only reached when another launcher held the lock for the full wait
        # window -- i.e. it is stuck, not merely mid-spawn.
        print("SKIP: celery start lock stayed busy; another launcher stuck?")
        sys.exit(0)

    alive = find_role_pids("beat")
    if alive:
        print(f"SKIP: celery beat already running (PID={alive[-1][0]}), not starting a duplicate.")
        if len(alive) > 1:
            # Several beat processes would fire the same periodic schedule
            # repeatedly (repeated fetches, repeated LLM billing).
            prune_extra("beat")
        sys.exit(0)

    PROJECT_DIR = SCRIPT_DIR.parent
    BACKEND_DIR = PROJECT_DIR / "backend"
    PYTHON_EXE = str(BACKEND_DIR / "venv" / "Scripts" / "pythonw.exe")
    LOG_FILE = PROJECT_DIR / "logs" / "celery-beat.log"
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    CREATE_NO_WINDOW = 0x08000000

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["CELERY_WORKER"] = "1"  # NullPool DB engine (per-task loop isolation)
    env["PYTHONUTF8"] = "1"  # .env 含中文注释, 避免 GBK 解码崩溃

    with open(LOG_FILE, "ab") as logf:
        proc = subprocess.Popen(
            [PYTHON_EXE, "-m", "celery",
             "-A", "app.tasks.celery_app:celery_app",
             "beat",
             "--loglevel=info",
             "--schedule=celerybeat-schedule",
            ],
            cwd=str(BACKEND_DIR), env=env,
            stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            close_fds=True,
        )

    claim_pid("beat", proc.pid)
    print(f"BEAT_PID={proc.pid} (PID file written)")
