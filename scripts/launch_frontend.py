"""Detached launcher for Next.js frontend (node.exe 直跑 next JS, 绕过 next.cmd 的 cmd 窗口)."""
import os
import shutil
import subprocess
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
LOG_FILE = str(PROJECT_DIR / "logs" / "frontend.log")
PID_FILE = PROJECT_DIR / "logs" / "frontend.pid"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

node_exe = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
next_js = str(FRONTEND_DIR / "node_modules" / "next" / "dist" / "bin" / "next")
env = os.environ.copy()
env["PYTHONUTF8"] = "1"

with open(LOG_FILE, "ab") as logf:
    proc = subprocess.Popen(
        [node_exe, next_js, "dev", "-p", "3000"],
        cwd=str(FRONTEND_DIR), env=env,
        stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
Path(PID_FILE).write_text(str(proc.pid))
print(f"FRONTEND_PID={proc.pid}")
