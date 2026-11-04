"""重启后复验：看门狗 BootTrigger 是否自动把全栈拉起，且无残留告警。

用法: python -u scripts/_verify_boot_recovery.py

看四件事：
1. 四个端口 (8000/3000/5433/6379) 是否都活
2. 看门狗日志里有没有"开机后自动拉起"的记录
3. 计划任务 InfoAggregatorWatchdog 的 Last Run 时间（是不是开机后跑的）
4. 监控快照与活跃告警（有没有残留）
"""
import asyncio
import json
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

PORTS = (("backend", 8000), ("frontend", 3000), ("postgres", 5433), ("redis", 6379))


def tcp_up(port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def task_state() -> dict:
    out = subprocess.run(
        ["schtasks", "/Query", "/TN", "InfoAggregatorWatchdog", "/FO", "LIST", "/V"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    ).stdout
    info = {}
    for line in out.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            info[k.strip()] = v.strip()
    return info


def watchdog_log_tail(n: int = 40) -> list[str]:
    path = LOG_DIR / "watchdog.log"
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]


async def monitoring_state() -> dict:
    from app.db.base import get_db_context
    from app.models.monitoring import MonitoringAlert, MonitoringSnapshot
    from sqlalchemy import select

    async with get_db_context() as db:
        snap = (
            await db.execute(
                select(MonitoringSnapshot)
                .order_by(MonitoringSnapshot.checked_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        alerts = (
            await db.execute(
                select(MonitoringAlert).where(
                    MonitoringAlert.status.in_(["active", "acknowledged"])
                )
            )
        ).scalars().all()
    return {
        "snapshot_at": snap.checked_at.isoformat() if snap else None,
        "overall": snap.overall_status if snap else None,
        "alarm_count": snap.alarm_count if snap else None,
        "fetch": ((snap.metrics or {}) if snap else {}).get("fetch_success_rate"),
        "alerts": [
            {"key": a.metric_key, "severity": a.severity, "message": a.message}
            for a in alerts
        ],
    }


def main() -> None:
    print("=" * 66)
    print("重启后复验：看门狗 BootTrigger 自动恢复")
    print("=" * 66)

    print("\n[1] 端口")
    all_up = True
    for name, port in PORTS:
        up = tcp_up(port)
        all_up = all_up and up
        print(f"    {name:<9} :{port}  {'UP' if up else 'DOWN'}")

    print("\n[2] 计划任务 InfoAggregatorWatchdog")
    st = task_state()
    for k in ("Status:", "Last Run Time:", "Last Result:", "Next Run Time:"):
        if k in st:
            print(f"    {k:<18}{st[k]}")

    print("\n[3] 看门狗日志（最后 22 行）")
    for line in watchdog_log_tail(22):
        print("    " + line)

    print("\n[4] 监控状态")
    try:
        mon = asyncio.run(monitoring_state())
        print(f"    快照 {mon['snapshot_at']}  overall={mon['overall']}  "
              f"alarm_count={mon['alarm_count']}")
        fs = mon.get("fetch") or {}
        if fs:
            print(f"    采集健康度: alarm={fs.get('alarm')} value={fs.get('value')} "
                  f"window={fs.get('window_hours')}h failed={fs.get('failed')}/{fs.get('total')} "
                  f"stalled={fs.get('stalled_minutes')}min")
            print(f"    24h 参考: {fs.get('last_24h_success_rate')}")
        print(f"    活跃告警 {len(mon['alerts'])} 条:")
        for a in mon["alerts"]:
            print(f"      - {a['key']} | {a['severity']} | {a['message'][:80]}")
    except Exception as exc:  # noqa: BLE001
        print(f"    读取失败: {exc!r}")

    print("\n" + "=" * 66)
    print(f"结论: 四个端口 {'全部 UP' if all_up else '有 DOWN'}")
    print("=" * 66)


if __name__ == "__main__":
    main()
