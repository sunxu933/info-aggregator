"""Detached launcher for celery worker (no console window via pythonw.exe)."""
import os
import subprocess

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

BACKEND_DIR = r"F:\学习\opensearch\info-aggregator\backend"
PYTHON_EXE = BACKEND_DIR + r"\venv\Scripts\pythonw.exe"  # pythonw = 无控制台
LOG_FILE = r"F:\学习\opensearch\info-aggregator\logs\celery-worker.log"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

env = os.environ.copy()
env["PYTHONPATH"] = BACKEND_DIR

with open(LOG_FILE, "ab") as logf:
    proc = subprocess.Popen(
        [PYTHON_EXE, "-m", "celery",
         "-A", "app.tasks.celery_app:celery_app",
         "worker",
         "--pool=solo",
         "--loglevel=info",
         "--queues=celery,fetch,discovery,scoring",
         "--without-gossip",
        ],
        cwd=BACKEND_DIR, env=env,
        stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
print(f"WORKER_PID={proc.pid}")
