"""
info-aggregator 全栈停止。

杀:
  - 监听 8000 的进程树  (backend uvicorn)
  - 监听 3000 的进程树  (frontend next)
  - 命令行含 celery 的 pythonw.exe (worker/beat)

不杀 docker 容器 (postgres 5433 / redis 6380 在 WSL, 由 docker restart=always 管理).

用法:
  python scripts\\stop_all.py
"""
import re
import subprocess


def get_listener_pid(port: int) -> str | None:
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


def kill_celery() -> None:
    # wmic 查命令行含 celery 的 pythonw.exe
    result = subprocess.run(
        'wmic process where "name=\'pythonw.exe\'" get ProcessId,CommandLine /format:csv',
        shell=True, capture_output=True, text=True,
    )
    killed = 0
    for line in result.stdout.splitlines():
        if "celery" in line.lower() and "info-aggregator" in line.lower():
            parts = line.split(",")
            pid = parts[-1].strip()
            if pid.isdigit():
                print(f"  celery PID={pid}")
                kill_tree(pid)
                killed += 1
    # Clean up PID files
    from pathlib import Path
    pid_dir = Path(__file__).resolve().parent.parent / "logs"
    for pf in [pid_dir / "celery-worker.pid", pid_dir / "celery-beat.pid",
               pid_dir / "celery-fetch.pid", pid_dir / "celery-discovery.pid"]:
        if pf.exists():
            pf.unlink()
            print(f"    removed {pf.name}")

    if not killed:
        print("  (wmic 未找到 celery 进程, 可能已停或 wmic 不可用)")


def main() -> None:
    print("停止 info-aggregator 服务...")
    for port, name in [(8000, "backend"), (3000, "frontend")]:
        pid = get_listener_pid(port)
        if pid:
            print(f"  {name} (port {port}) PID={pid}")
            kill_tree(pid)
        else:
            print(f"  {name} (port {port}) 未运行")
    print("  celery worker/beat:")
    kill_celery()
    print("完成. docker 容器(postgres/redis)保留运行.")


if __name__ == "__main__":
    main()
