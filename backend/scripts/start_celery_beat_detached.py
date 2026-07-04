"""Launch celery beat fully detached so it survives the parent shell exit.

Usage:
    python scripts/start_celery_beat_detached.py
"""
import subprocess
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
# celery defaults to writing INFO logs to stderr, so merge both streams
LOG_FILE = BACKEND_DIR / "logs" / "celery-beat.log"

# DETACHED_PROCESS (0x00000008) = no console
# CREATE_NEW_PROCESS_GROUP (0x00000200) = new process group, immune to Ctrl+C
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

PYTHON_EXE = r"C:\Program Files\Python311\pythonw.exe"  # pythonw.exe: no console, immune to console-buffer issues
CMD = [
    PYTHON_EXE,
    "-m", "celery",
    "-A", "app.tasks.celery_app:celery_app",
    "beat",
    "--loglevel=info",
]

with open(LOG_FILE, "wb") as log_f:
    proc = subprocess.Popen(
        CMD,
        cwd=str(BACKEND_DIR),
        stdout=log_f,
        stderr=subprocess.STDOUT,  # merge stderr into stdout
        stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )

print(f"celery beat detached-launched, PID={proc.pid}")
print(f"merged stdout/stderr -> {LOG_FILE}")
print(f"Log tail (after 5s):")
time.sleep(5)
if LOG_FILE.exists():
    print("\n".join(LOG_FILE.read_text(errors="replace").splitlines()[-5:]))