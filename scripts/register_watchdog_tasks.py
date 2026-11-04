"""
Register the Windows scheduled tasks that keep the info-aggregator stack
alive (idempotent: /F overwrites existing definitions).

  InfoAggregatorWatchdog        every 5 minutes   -> scripts/watchdog.py --once
                                   + at system boot (as SYSTEM, no logon needed)

  （原 InfoAggregatorWatchdogLogon 已停用 —— 纯冗余，且开机无人登录时
  S4U 必然登录失败，每次开机留下一条误导性的 ERROR 日志。）

Both run as S4U (``Run whether user is logged on or not``, no stored
password), so they fire even with nobody logged on and never flash a
console window in the user's session -- the previous InteractiveToken
registration popped a visible python.exe console every 5 minutes.
The watchdog brings up Redis (Memurai), PostgreSQL, backend, celery and
frontend, so one task per trigger point is enough. S4U runs the process in
session 0 with no desktop access; the watchdog only does local TCP checks,
``Start-Service`` and process listing, so that restriction is harmless.

The task is registered from an XML template instead of the ``schtasks /SC``
shorthand, because the shorthand cannot express the settings that decide
whether the watchdog runs at all:

  DisallowStartIfOnBatteries   the shorthand leaves this ON. The machine
                                runs on battery often, so the task simply
                                never fired again -- the whole stack lost
                                its protection silently.
  StopIfGoingOnBatteries       same story: switching to battery stopped the
                                running task.
  IdleSettings/StopOnIdleEnd   the shorthand leaves this ON, so the task was
                                stopped after 10 minutes of idle input --
                                exactly when a self-healing stack matters
                                most.
  RunLevel=HighestAvailable    the watchdog has to start Windows services
                                (Memurai, PostgreSQL); a least-privilege
                                token cannot do that.
  ExecutionTimeLimit           a hung pass must be killed by the scheduler
                                instead of blocking every later run with
                                "an instance is already running".

Uninstall:
    schtasks /Delete /TN InfoAggregatorWatchdog /F
    schtasks /Delete /TN InfoAggregatorWatchdogLogon /F

Usage:
    backend\\venv\\Scripts\\python.exe scripts\\register_watchdog_tasks.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
PYTHON = PROJECT_DIR / "backend" / "venv" / "Scripts" / "python.exe"
WATCHDOG = SCRIPT_DIR / "watchdog.py"

# Make stdout safe on a Chinese Windows console (schtasks prints localized text).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console  # noqa: E402

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block on a console tweak
    pass

TASK_WATCHDOG = "InfoAggregatorWatchdog"
TASK_LOGON = "InfoAggregatorWatchdogLogon"
INTERVAL = "PT5M"  # every 5 minutes
EXECUTION_TIME_LIMIT = "PT10M"  # hard cap for a single pass


def current_user_sid() -> str:
    """Return the SID of the user running this script."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
        capture_output=True, timeout=30,
    )
    sid = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    return sid or "S-1-5-21-3674171633-3280118193-900249947-1204"


def _task_xml(
    trigger_xml: str, sid: str, *, as_system: bool = False
) -> str:
    """Build the task XML.

    ``as_system=True`` runs the task as NT AUTHORITY\\SYSTEM instead of the
    interactive user (S4U). See ``_principal_xml`` for why the boot-triggered
    task must use SYSTEM.
    """
    principal = _principal_xml(sid, as_system=as_system)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>info-aggregator</Author>
    <Description>Self-healing watchdog for the info-aggregator stack.</Description>
  </RegistrationInfo>
  <Triggers>
{trigger_xml}
  </Triggers>
  <Principals>
{principal}
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>{EXECUTION_TIME_LIMIT}</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{escape(str(PYTHON))}"</Command>
      <Arguments>"{escape(str(WATCHDOG))}" --once</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _principal_xml(sid: str, *, as_system: bool) -> str:
    """主体定义。

    开机触发的那个任务**必须用 SYSTEM**，不能用 S4U 用户。

    实测 2026-11-04 重启复验: BootTrigger 确实触发了（事件日志 ID 101），
    但任务启动失败 —— ID 104 "任务计划程序无法登录 \\InfoAggregatorWatchdog。
    在 LogonUserS4U 中发生故障"，错误值 2147943711 (0x8007052E 登录尝试失败)。

    原因: 任务是用 XML 注册的、**没有存密码**，S4U 拿不到本地凭据。
    机器刚重启、用户还没登录时 S4U 登录一定失败 —— 于是"开机自动恢复"
    这条路在真正需要它的时刻（重启后没人登录）恰恰不通。用户在 08:34 那
    次能跑，是因为那时用户已登录，有活动会话令牌可用。

    SYSTEM 不需要任何凭据，开机即用；看门狗要做的 `Start-Service`
    (Memurai / PostgreSQL) 它本来就有权限。应用进程随之以 SYSTEM 身份
    运行 —— 用户侧是管理员会话，``stop_all.py`` 的 ``taskkill /F`` 照常
    停得掉。
    """
    if as_system:
        # 注意：**不写 <LogonType>**。SYSTEM 账户是默认主体，而
        # ``<LogonType>ServiceAccount</LogonType>`` 会被 schtasks 拒绝
        # （"The task XML contains a value which is incorrectly formatted or
        # out of range"，实测卡在 LogonType 那一行）。Windows 自己用
        # ``schtasks /SC ONSTART /RU SYSTEM`` 生成的 XML 就是只有
        # ``<UserId>S-1-5-18</UserId>``，照它写。
        return """    <Principal id="Author">
      <!-- NT AUTHORITY\\SYSTEM: 开机即可用，不依赖用户登录 -->
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>"""
    return f"""    <Principal id="Author">
      <UserId>{escape(sid)}</UserId>
      <!-- S4U = run whether user is logged on or not, no password stored.
           Runs in session 0: no console window flash every 5 minutes. -->
      <LogonType>S4U</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>"""


def _time_trigger() -> str:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return f"""    <TimeTrigger>
      <StartBoundary>{start.strftime('%Y-%m-%dT%H:%M:%S')}</StartBoundary>
      <Enabled>true</Enabled>
      <Repetition>
        <Interval>{INTERVAL}</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </TimeTrigger>"""


def _boot_trigger() -> str:
    """系统启动时触发一次。

    为什么必须有它: 机器重启/关机后再开机, ``LogonTrigger`` 只在**用户
    登录**时触发 —— 开机后没人登录（或者用 S4U 上下文没匹配上）就没人
    拉回整套栈。实测 2026-11-04: 机器 18:45 挂掉、21:29 重启, 开机后
    看门狗**一次都没跑**, 整个栈空转了 1.7 小时, 采集完全停摆, 而
    周期任务那条的 "错过补跑" 也没生效（Last Run 停在 18:45）。

    BootTrigger 不依赖用户是否登录 —— 开机就跑一次看门狗, 把 backend /
    celery / frontend 拉回来, 之后才由周期触发器每 5 分钟巡检。
    """
    return """    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT1M</Delay>
    </BootTrigger>"""


def _logon_trigger(sid: str) -> str:
    return f"""    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(sid)}</UserId>
    </LogonTrigger>"""


def _create(name: str, xml: str) -> bool:
    """Register a task from an XML definition."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".xml", delete=False, encoding="utf-16"
    ) as handle:
        handle.write(xml)
        path = handle.name
    try:
        result = subprocess.run(
            ["schtasks", "/Create", "/F", "/TN", name, "/XML", path],
            capture_output=True, timeout=60,
        )
    finally:
        Path(path).unlink(missing_ok=True)
    out = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (result.stderr or b"").decode("utf-8", errors="replace").strip()
    print(f"[{name}] rc={result.returncode}: {out or err}")
    return result.returncode == 0


def main() -> int:
    sid = current_user_sid()
    print(f"Registering watchdog tasks for SID {sid}")

    ok = True
    # 周期任务带 **两个**触发器：开机时（BootTrigger）+ 每 5 分钟，
    # 并且用 **SYSTEM** 账户 —— S4U 用户在"开机且无人登录"时登录失败
    # （实测 0x8007052E），那条路恰好在真正需要它的时候不通。
    ok &= _create(
        TASK_WATCHDOG,
        _task_xml(_boot_trigger() + "\n" + _time_trigger(), sid, as_system=True),
    )

    # **不再注册** InfoAggregatorWatchdogLogon。
    #
    # 它原本是"用户登录时再跑一次"的兜底，但周期任务每 5 分钟就巡检一次，
    # 已经完全覆盖；而它的 LogonTrigger + S4U 在"开机且无人登录"时必然登录
    # 失败（事件日志 ID 104: LogonUserS4U 中发生故障，0x8007052E），每次开机
    # 都留下一条 ERROR —— 那条日志会被当成真故障来查（2026-11-05 就被它
    # 带偏过一次）。
    #
    # 如果要恢复它，先 ``schtasks /Delete /TN InfoAggregatorWatchdogLogon /F``
    # 再把下面的注册打开。

    if not ok:
        print(
            "\nAt least one task failed to register. If this is an access-denied\n"
            "error, run this script from an elevated shell, or fall back to the\n"
            "HKCU Run key for the logon trigger (the MINUTE task needs no admin)."
        )
        return 1

    print("\nRegistered tasks:")
    for name in (TASK_WATCHDOG,):
        subprocess.run(["schtasks", "/Query", "/TN", name])
    return 0


if __name__ == "__main__":
    sys.exit(main())
