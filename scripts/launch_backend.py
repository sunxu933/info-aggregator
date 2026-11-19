"""Detached launcher for backend uvicorn (no console window via pythonw.exe)."""
import os
import socket
import subprocess
import sys
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

# Derive every path from this file so the project can live anywhere.
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import launch_lock  # noqa: E402  (需要先有 SCRIPT_DIR)

PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
PYTHON_EXE = str(BACKEND_DIR / "venv" / "Scripts" / "pythonw.exe")  # pythonw = 无控制台
LOG_FILE = str(PROJECT_DIR / "logs" / "backend.log")
PID_FILE = PROJECT_DIR / "logs" / "backend.pid"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

env = os.environ.copy()
env["PYTHONPATH"] = str(BACKEND_DIR)
# 统一源码/日志 UTF-8；.env 仍需保持 ASCII 以兼容 starlette Config
env["PYTHONUTF8"] = "1"


def _port_up(port: int, timeout: float = 1.0) -> bool:
    """True when something already accepts connections on 127.0.0.1:port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


# 端口检查 + spawn + 写 PID 是 check-then-spawn: start_all 与 watchdog 可能
# 同时到达本 launcher, 无跨进程锁时双方都能通过检查各自 spawn 一个, 后 spawn
# 的死于 'address already in use' 且用死 PID 覆盖 backend.pid, 破坏 stop_all
# 的 PID 文件层 (observed 2026-11-05)。参照 launch_worker.py 用 launch_lock
# (与 celery launcher 共用一把) 把整段对所有调用方变为原子。
with launch_lock() as locked:
    if not locked:
        # 只在锁被卡住的 launcher 占满整个等待窗时到达; 正常并发会被等待吸收。
        print("SKIP: launch lock stayed busy; another launcher stuck?")
        raise SystemExit(0)

    if _port_up(8000):
        # start_all and the watchdog can both reach this launcher while a backend
        # is already serving. Spawning anyway would create a process that dies on
        # 'address already in use' AND overwrite backend.pid with that dead PID,
        # breaking stop_all's PID-file layer (observed 2026-11-05).
        print("SKIP: backend already listening on :8000")
        raise SystemExit(0)

    with open(LOG_FILE, "ab") as logf:
        # 绑定地址可配: 本机实测环境建议 API_HOST=127.0.0.1(不暴露局域网),
        # 需要局域网访问(手机/其他机器)时再显式设 0.0.0.0 —— 与登录页测试
        # 账密叠加时, 0.0.0.0 等于把管理员入口挂在局域网上 (诊断 P1-A2)。
        # .env 是后端应用自己加载的, launcher 的 OS 环境里没有 —— 这里直接
        # 读 backend/.env 里的 API_HOST, OS 环境变量优先。
        api_host = env.get("API_HOST", "").strip()
        if not api_host:
            dot_env = BACKEND_DIR / ".env"
            if dot_env.exists():
                for line in dot_env.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.strip().startswith("API_HOST="):
                        api_host = line.split("=", 1)[1].strip().strip('"').strip("'")
                        break
        proc = subprocess.Popen(
            [PYTHON_EXE, "-m", "uvicorn", "app.main:app",
             "--host", api_host or "0.0.0.0", "--port", "8000"],
            cwd=str(BACKEND_DIR), env=env,
            stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            close_fds=True,
        )
    Path(PID_FILE).write_text(str(proc.pid))
    print(f"BACKEND_PID={proc.pid}")
