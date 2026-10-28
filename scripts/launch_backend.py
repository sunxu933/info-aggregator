"""Detached launcher for backend uvicorn (no console window via pythonw.exe)."""
import os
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
