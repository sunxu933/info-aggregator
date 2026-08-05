"""
info-aggregator 全栈无窗口一键启动。

启动顺序(每个启动器都 detach + CREATE_NO_WINDOW, 无弹窗):
  1. WSL keep-alive     保 redis 6380 端口转发稳定
  2. backend uvicorn    :8000
  3. celery worker      (信源发现/采集/评分消费)
  4. celery beat        (12 个定时调度)
  5. frontend next dev  :3000

用法:
  cd F:\\学习\\opensearch\\info-aggregator
  python scripts\\start_all.py
  # 或: backend\\venv\\Scripts\\python.exe scripts\\start_all.py

日志: logs/{backend,celery-worker,celery-beat,frontend}.log
停止: python scripts\\stop_all.py
"""
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PYTHON = sys.executable

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

LAUNCHERS = [
    ("WSL keep-alive",  "launch_wsl_keepalive.py", 8),
    ("backend uvicorn", "launch_backend.py",      3),
    ("celery worker",   "launch_worker.py",       3),
    ("celery beat",     "launch_beat.py",         3),
    ("frontend next",   "launch_frontend.py",     0),
]


def wait_for_port(host: str, port: int, timeout: float = 40.0) -> bool:
    """Wait until a TCP port accepts connections.

    On a cold boot the WSL2 native localhost forward that bridges the
    docker-exposed Redis port (6380) to Windows can lag behind WSL startup.
    This non-daemon check gates the app processes on Redis availability so
    Celery does not start before the broker is reachable.
    """
    import socket
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(1)
    return False


def main() -> None:
    print("=" * 60)
    print("  info-aggregator 全栈无窗口启动")
    print("=" * 60)
    for name, script, wait in LAUNCHERS:
        path = SCRIPT_DIR / script
        if not path.exists():
            print(f"  !!! {name}: {script} 不存在, 跳过")
            continue
        print(f"  -> 启动 {name} ({script})")
        subprocess.Popen(
            [PYTHON, str(path)],
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if wait:
            time.sleep(wait)
        if script == "launch_wsl_keepalive.py":
            if wait_for_port("127.0.0.1", 6380):
                print("  -> Redis 6380 ready (WSL2 native localhost forward)")
            else:
                print("  !! WARNING: Redis 6380 not reachable; Celery may fail to connect.")
                print("     Try `wsl --shutdown` then re-run, or check docker container info-redis.")
    print()
    print("  全部启动命令已发出(无窗口后台运行).")
    print("  等 ~30s 让 uvicorn 启动 + next 编译完成.")
    print()
    print("  访问:")
    print("    backend  : http://localhost:8000/docs")
    print("    frontend : http://localhost:3000")
    print("    health   : http://localhost:8000/health")
    print()
    print("  日志: info-aggregator/logs/*.log")
    print("  停止: python scripts/stop_all.py")


if __name__ == "__main__":
    main()
