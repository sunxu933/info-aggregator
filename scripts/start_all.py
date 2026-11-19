"""
info-aggregator 全栈无窗口一键启动 (Windows 原生).

启动顺序:
  1. Redis (Windows 服务 Memurai)      -- broker + 缓存
  2. backend uvicorn                  :8000
  3. celery worker (fetch/discovery) -- 消费队列
  4. celery beat                      -- 定时调度
  5. frontend next start              :3000

每个进程都 detach + CREATE_NO_WINDOW, 不弹窗; PID 写入 logs/*.pid,
停止用 scripts/stop_all.py。

用法:
    python scripts\\start_all.py
    # 或: backend\\venv\\Scripts\\python.exe scripts\\start_all.py
"""
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
PYTHON = sys.executable
PAUSE_FLAG = PROJECT_DIR / "logs" / "watchdog-pause"

# Make stdout/stderr safe on a Chinese Windows console (code page 936).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block startup on a console tweak
    pass

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

REDIS_HOST = "127.0.0.1"
REDIS_PORT = 6379

LAUNCHERS = [
    ("backend uvicorn", "launch_backend.py", 3),
    ("celery worker", "launch_worker.py", 3),
    ("celery beat", "launch_beat.py", 3),
    ("frontend next", "launch_frontend.py", 0),
]


def wait_for_port(host: str, port: int, timeout: float = 40.0) -> bool:
    """Wait until a TCP port accepts connections."""
    import socket

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(1)
    return False


def start_redis() -> bool:
    """Bring up Redis (the Memurai Windows service) and wait for it."""
    script = SCRIPT_DIR / "start_redis.py"
    result = subprocess.run(
        [PYTHON, str(script)], capture_output=True, text=True, timeout=180
    )
    print(result.stdout.rstrip())
    if result.returncode != 0:
        print(result.stderr.rstrip())
        return False
    return True


def main() -> None:
    print("=" * 60)
    print("  info-aggregator 全栈无窗口启动")
    print("=" * 60)

    if PAUSE_FLAG.exists():
        # stop_all.py paused the watchdog so it would not resurrect the stack;
        # starting the stack means auto-healing should resume.
        PAUSE_FLAG.unlink(missing_ok=True)
        print("  已清除看门狗暂停标记 (watchdog-pause)")

    if not start_redis():
        print("  !! Redis 启动失败. 继续启动其余进程, 但队列/缓存功能不可用.")
    print()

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

    print()
    if wait_for_port("127.0.0.1", 8000, timeout=60):
        print("  -> backend :8000 ready")
    else:
        print("  !! backend :8000 未就绪, 见 logs/backend.log")
    if wait_for_port("127.0.0.1", 3000, timeout=60):
        print("  -> frontend :3000 ready")
    else:
        print("  !! frontend :3000 未就绪, 见 logs/frontend.log")

    print()
    print("  访问:")
    print("    frontend : http://localhost:3000")
    print("    API      : http://localhost:8000")
    print("    Swagger  : http://localhost:8000/docs")
    print("    health   : http://localhost:8000/health")
    print()
    print("  日志: info-aggregator/logs/*.log")
    print("  停止: python scripts/stop_all.py (自动暂停看门狗, 下次 start_all 恢复)")


if __name__ == "__main__":
    main()
