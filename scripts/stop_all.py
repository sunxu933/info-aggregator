"""
info-aggregator 全栈停止.

杀:
  - logs/*.pid 里登记的进程 (backend / celery worker / celery beat / frontend)
  - 兜底: 监听 8000 与 3000 的进程树
  - 命令行含 celery 且属于本项目的 pythonw.exe / python.exe

不杀 Redis (Memurai 服务) 与 PostgreSQL (Windows 原生服务) —— 两者都是常驻依赖,
下次启动会复用。

关于 wmic: 旧版本这里用 `wmic process ...` 找 celery 进程, 但 wmic 已在
Windows 11 / 新版 Windows 10 上被移除, 结果是"停止"后 celery 进程往往还活着。
现改用 PowerShell 的 Get-CimInstance (仓库内 _celery_guard.py 早已这么用)。

用法:
    python scripts\\stop_all.py
"""
from __future__ import annotations

import contextlib
import re
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_DIR / "logs"

# Make stdout/stderr safe on a Chinese Windows console (code page 936).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block shutdown on a console tweak
    pass

PID_FILES = [
    "backend.pid",
    "celery-worker.pid",
    "celery-fetch.pid",
    "celery-discovery.pid",
    "celery-beat.pid",
    "frontend.pid",
]


def get_listener_pid(port: int) -> str | None:
    """Return the PID listening on ``port`` (Windows only)."""
    result = subprocess.run(
        "netstat -ano", capture_output=True, text=True, shell=True
    )
    for line in result.stdout.splitlines():
        if "LISTENING" in line and f":{port} " in line:
            m = re.search(r"(\d+)\s*$", line.strip())
            if m:
                return m.group(1)
    return None


def kill_tree(pid: str) -> None:
    r = subprocess.run(
        f"taskkill /F /T /PID {pid}", shell=True, capture_output=True, text=True
    )
    print(f"    taskkill -> {r.stdout.strip() or r.stderr.strip() or 'ok'}")


def kill_from_pid_files() -> int:
    """Kill processes recorded in logs/*.pid."""
    killed = 0
    for name in PID_FILES:
        pf = LOG_DIR / name
        if not pf.exists():
            continue
        try:
            pid = pf.read_text(encoding="utf-8").strip()
        except OSError:
            pid = ""
        if pid.isdigit():
            print(f"  {name} PID={pid}")
            kill_tree(pid)
            killed += 1
        with contextlib.suppress(OSError):
            pf.unlink()
    return killed


def find_celery_processes() -> list[str]:
    """Return PIDs of celery processes belonging to this project.

    Uses PowerShell's Get-CimInstance. ``wmic`` has been removed from recent
    Windows builds, which silently left celery running after "stop".
    """
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'python(w)?\\.exe' -and "
        "$_.CommandLine -match 'celery' -and "
        "$_.CommandLine -match 'info-aggregator' } | "
        "Select-Object -ExpandProperty ProcessId"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=60,
    )
    pids: list[str] = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(line)
    return pids


def kill_celery() -> None:
    pids = find_celery_processes()
    if not pids:
        print("  (未找到 celery 进程, 可能已停)")
        return
    for pid in pids:
        print(f"  celery PID={pid}")
        kill_tree(pid)


def main() -> None:
    print("停止 info-aggregator 服务...")

    print("  PID 文件登记的进程:")
    kill_from_pid_files()

    print("  端口兜底:")
    for port, name in [(8000, "backend"), (3000, "frontend")]:
        pid = get_listener_pid(port)
        if pid:
            print(f"    {name} (port {port}) PID={pid}")
            kill_tree(pid)
        else:
            print(f"    {name} (port {port}) 未运行")

    print("  celery worker/beat:")
    kill_celery()

    print("完成. Redis(Memurai 服务) 与 PostgreSQL(Windows 服务)保留运行.")
    print("")
    print("注意: 已注册的看门狗计划任务 (InfoAggregatorWatchdog, 每 5 分钟)")
    print("会在下一个周期把 backend/celery/frontend/Redis 全部拉回.")
    print("如需长期停机, 先禁用计划任务:")
    print("    schtasks /Change /TN InfoAggregatorWatchdog /DISABLE")
    print("    schtasks /Change /TN InfoAggregatorWatchdogLogon /DISABLE")


if __name__ == "__main__":
    main()
