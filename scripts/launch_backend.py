"""Detached launcher for backend uvicorn (no console window via pythonw.exe)."""
import os
import socket
import subprocess
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

# Derive every path from this file so the project can live anywhere.
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
PYTHON_EXE = str(BACKEND_DIR / "venv" / "Scripts" / "pythonw.exe")  # pythonw = 无控制台
LOG_FILE = str(PROJECT_DIR / "logs" / "backend.log")
PID_FILE = PROJECT_DIR / "logs" / "backend.pid"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

env = os.environ.copy()
env["PYTHONPATH"] = str(BACKEND_DIR)
# .env 含中文注释, 强制 UTF-8 模式避免 GBK 解码崩溃
env["PYTHONUTF8"] = "1"


def _port_up(port: int, timeout: float = 1.0) -> bool:
    """True when something already accepts connections on 127.0.0.1:port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


if _port_up(8000):
    # start_all and the watchdog can both reach this launcher while a backend
    # is already serving. Spawning anyway would create a process that dies on
    # 'address already in use' AND overwrite backend.pid with that dead PID,
    # breaking stop_all's PID-file layer (observed 2026-11-05).
    print("SKIP: backend already listening on :8000")
    raise SystemExit(0)

with open(LOG_FILE, "ab") as logf:
    proc = subprocess.Popen(
        [PYTHON_EXE, "-m", "uvicorn", "app.main:app",
         "--host", "0.0.0.0", "--port", "8000"],
        cwd=str(BACKEND_DIR), env=env,
        stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
Path(PID_FILE).write_text(str(proc.pid))
print(f"BACKEND_PID={proc.pid}")
