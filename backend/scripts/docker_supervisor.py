"""Docker 容器 supervisor —— 自动重启 info-* 容器。

背景：info-redis 会周期性 SIGTERM (40s 重启窗口)，frontend 「立即获取」30s timeout
被撞断。改 frontend timeout 是治标，supervisor 是治本——死容器 60s 内自动拉起，
用户完全无感。

用法:
    python scripts/docker_supervisor.py                # 前台跑（用于调试）
    python scripts/docker_supervisor.py --detach       # 后台常驻（生产用，推荐）

启停:
    启动:  nohup pythonw.exe scripts/docker_supervisor.py --detach &
    停止:  taskkill /F /IM pythonw.exe /FI "WINDOWTITLE eq DockerSupervisor*"
           或直接 taskkill /F /PID <pid>
    日志:  backend/logs/docker-supervisor.log
"""
import argparse
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
LOG_FILE = BACKEND_DIR / "logs" / "docker-supervisor.log"

# 监控的容器 (必须与 info-aggregator-startup skill Step 2 保持一致)
MONITORED_CONTAINERS = ["info-postgres", "info-redis"]

# 检查间隔 (秒)
CHECK_INTERVAL = 60

# 同一个容器启动后，最少要等这么久才会再次尝试 (避免 docker 启动中误判)
RESTART_COOLDOWN = 120

# wsl 内 docker 命令 (PowerShell 风格，避免 Git Bash PATH 污染)
# wsl docker ps 冷启动 ~9s，启动容器 ~5-10s，timeout 给宽一点
WSL_DOCKER = ["wsl", "-d", "Ubuntu", "/usr/bin/docker"]
WSL_TIMEOUT_PS = 30       # docker ps
WSL_TIMEOUT_START = 60    # docker start

# 防止 wsl.exe 每次调用都弹出黑色命令行窗口
CREATE_NO_WINDOW = 0x08000000


def log(msg: str) -> None:
    """写一行带时间戳的日志到 LOG_FILE，同时 stdout (前台模式可见)。

    stdout 在 Windows GBK 终端可能无法编码 emoji。文件写入已经强制 UTF-8，
    所以日志不会丢。前台模式下用 errors='replace' 兜底，避免单次编码错误
    把整个 supervisor 主循环打死 (历史教训: 7-04 17:52 因 ⚠ emoji GBK 错误崩)。
    """
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
        f.flush()
    if not _DETACHED:
        try:
            print(line)
        except UnicodeEncodeError:
            # GBK / cp936 终端编码不下 emoji，替换为 ? 让 stdout 还能继续
            print(line.encode("ascii", "replace").decode("ascii"))


_DETACHED = False


def list_running_containers() -> set[str]:
    """返回当前 Up 状态的 info-* 容器名集合。失败返回空集合 (调用方按"全挂了"处理)。"""
    try:
        result = subprocess.run(
            WSL_DOCKER + ["ps", "--filter", "name=info-", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=WSL_TIMEOUT_PS,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode != 0:
            log(f"docker ps 失败 (rc={result.returncode}): {result.stderr.strip()[:200]}")
            return set()
        return {line.strip() for line in result.stdout.splitlines() if line.strip()}
    except subprocess.TimeoutExpired:
        log(f"docker ps 超时 ({WSL_TIMEOUT_PS}s)，跳过本轮")
        return set()
    except Exception as exc:
        log(f"docker ps 异常: {exc!r}")
        return set()


def container_exists(name: str) -> bool:
    """容器是否存在 (不管是否运行)。用于区分 '被删了' vs '只是死了'。"""
    try:
        result = subprocess.run(
            WSL_DOCKER + ["ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=WSL_TIMEOUT_PS,
            creationflags=CREATE_NO_WINDOW,
        )
        return name in result.stdout
    except subprocess.TimeoutExpired:
        log(f"docker ps -a 超时 ({name}, {WSL_TIMEOUT_PS}s)")
        return False
    except Exception as exc:
        log(f"docker ps -a 异常 ({name}): {exc!r}")
        return False


def start_container(name: str) -> bool:
    """docker start <name>，返回是否成功。"""
    try:
        result = subprocess.run(
            WSL_DOCKER + ["start", name],
            capture_output=True,
            text=True,
            timeout=WSL_TIMEOUT_START,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            log(f"✓ {name} 已拉起: {result.stdout.strip()}")
            return True
        else:
            log(f"✗ {name} start 失败 (rc={result.returncode}): {result.stderr.strip()[:200]}")
            return False
    except subprocess.TimeoutExpired:
        log(f"✗ {name} start 超时 ({WSL_TIMEOUT_START}s)")
        return False
    except Exception as exc:
        log(f"✗ {name} start 异常: {exc!r}")
        return False


def check_once(last_restart: dict[str, float]) -> dict[str, float]:
    """单轮检查；返回更新后的 last_restart 字典。"""
    running = list_running_containers()

    if not running and not MONITORED_CONTAINERS:
        # docker 整体挂了，但不是我们的锅，记一行就跳过
        log("docker 完全无响应，跳过本轮")
        return last_restart

    for name in MONITORED_CONTAINERS:
        if name in running:
            # 健康，无需动作
            continue

        # 容器不在运行列表
        now = time.time()
        last = last_restart.get(name, 0.0)

        # 冷却期未到 → 不重复 start (避免 docker 启动中误判)
        if now - last < RESTART_COOLDOWN:
            continue

        log(f"⚠ 检测到 {name} 不在运行列表，开始拉起...")

        if not container_exists(name):
            log(f"  {name} 容器不存在 (可能被手动 rm)，跳过 start，请人工介入")
            continue

        if start_container(name):
            last_restart[name] = now
        else:
            # start 失败也记一个时间，避免疯狂重试
            last_restart[name] = now

    return last_restart


def main() -> None:
    parser = argparse.ArgumentParser(description="info-* 容器 supervisor")
    parser.add_argument(
        "--detach",
        action="store_true",
        help="后台常驻模式 (用 subprocess.DETACHED_PROCESS 启动)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=CHECK_INTERVAL,
        help=f"检查间隔秒数 (默认 {CHECK_INTERVAL})",
    )
    args = parser.parse_args()

    if args.detach:
        _spawn_detached(args.interval)
        return

    # 前台模式
    log(f"=== supervisor 启动 (前台模式) ===")
    log(f"监控容器: {MONITORED_CONTAINERS}")
    log(f"检查间隔: {args.interval}s")
    log(f"日志文件: {LOG_FILE}")

    last_restart: dict[str, float] = {}
    try:
        while True:
            try:
                last_restart = check_once(last_restart)
            except Exception as exc:
                log(f"check_once 未捕获异常: {exc!r}")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        log("=== supervisor 收到 KeyboardInterrupt，正常退出 ===")


def _spawn_detached(interval: int) -> None:
    """复用 celery beat 同款的 DETACHED_PROCESS 模式启子进程。"""
    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_PROCESS_GROUP = 0x00000200

    PYTHON_EXE = r"C:\Program Files\Python311\pythonw.exe"
    CMD = [
        PYTHON_EXE,
        str(Path(__file__).resolve()),
        "--interval",
        str(interval),
    ]

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "ab") as log_f:
        proc = subprocess.Popen(
            CMD,
            cwd=str(BACKEND_DIR),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )

    print(f"docker supervisor detached-launched, PID={proc.pid}")
    print(f"merged stdout/stderr -> {LOG_FILE}")
    print(f"\n管理命令:")
    print(f"  查看日志: tail -f {LOG_FILE}")
    print(f"  停止:     taskkill /F /PID {proc.pid}")


if __name__ == "__main__":
    main()