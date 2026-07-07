"""Detached launcher for Next.js frontend (node.exe 直跑 next JS, 绕过 next.cmd 的 cmd 窗口)."""
import os
import subprocess

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

FRONTEND_DIR = r"F:\学习\opensearch\info-aggregator\frontend"
LOG_FILE = r"F:\学习\opensearch\info-aggregator\logs\frontend.log"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

node_exe = r"C:\Program Files\nodejs\node.exe"
next_js = FRONTEND_DIR + r"\node_modules\next\dist\bin\next"
env = os.environ.copy()

with open(LOG_FILE, "ab") as logf:
    proc = subprocess.Popen(
        [node_exe, next_js, "dev", "-p", "3000"],
        cwd=FRONTEND_DIR, env=env,
        stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
print(f"FRONTEND_PID={proc.pid}")
