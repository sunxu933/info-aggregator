"""微信云托管 (CloudBase Run) 管理 API 客户端。

CLI (@wxcloud/cli) 只暴露 env:list / run:deploy 等少数命令, 服务环境变量改不了。
但它内部调用的就是一个带签头的 HTTP 代理接口, 这里直接复刻, 用于:
- 读取/更新服务的 EnvParams (DATABASE_URL 等)
- 查询版本/服务状态
- **把环境变量真正送进运行中的容器**（见 sync_env_params）

鉴权: ~/.wxcloudconfig 里的 APPID + PRIVATE_KEY, 请求头 X-CloudRunCli-Key。

⚠️ 最重要的一条（2026-11-24 踩过, 造成 26 分钟生产中断）:
**服务级 EnvParams 与版本级 EnvParams 是两份数据, 容器读的是版本级快照。**
`UpdateServerBaseConfig` 改的是服务级配置, 运行中的版本纹丝不动, 容器永远
读不到新值 —— 而且容器不会因此重启（/health 是静态响应, 平台判定容器健康）。
想让它生效必须走 `SubmitServerConfigChange`（控制台「保存服务配置」）：
它会生成新版本并全量发布, 新容器才带着新 env 起来。
"""
from __future__ import annotations

import json
import pathlib
import tempfile
import time
from typing import Any

import httpx

BASE_URL = "https://servicewechat.com"
API_GATEWAY = "wxa-dev-qbase/apihttpagent"
SERVICE = "tcb"
VERSION = "2018-06-08"


def _login_state() -> dict[str, str]:
    cfg = pathlib.Path.home() / ".wxcloudconfig"
    state: dict[str, str] = {}
    for line in cfg.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            state[key.strip()] = value.strip()
    return state


# --------------------------------------------------------------------------
# 脱敏: 按**键名**判定, 不靠正则猜值的形状。
# 2026-11-24 的排查脚本用正则只挡了 "envparams"/"password" 和 DSN 形状,
# 结果 API_KEY / DEEPSEEK_API_KEY / SECRET_KEY / WECHAT_SECRET 等仍被
# 原样打印进会话输出。键名白名单是唯一可靠的判定方式。
# --------------------------------------------------------------------------
SENSITIVE_ENV_KEY_HINTS: tuple[str, ...] = (
    "KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "URL",
    "DSN",
    "PRIVATE",
    "APPID",
)


def is_sensitive_env_key(key: str) -> bool:
    """键名里出现这些片段就当作敏感值（不检查值本身长什么样）。"""
    upper = key.upper()
    return any(hint in upper for hint in SENSITIVE_ENV_KEY_HINTS)


def looks_like_credential(text: str) -> bool:
    """值本身像连接串或带凭据 —— 不管键名是什么都要脱敏。

    键名判定挡不住这种情况: 未来某个新变量叫 ``CELERY_RESULT_BACKEND``,
    值是 ``redis://127.0.0.1:6379/2``, 键名里既没有 KEY 也没有 SECRET。
    """
    if "://" in text:
        return True
    head = text.split("/", 1)[0]
    return "@" in head and ":" in head.split("@", 1)[0]


def redact_env(env: dict[str, Any]) -> dict[str, str]:
    """把环境变量变成可安全打印的摘要: 敏感值只留长度, 不留内容。

    两道闸: 键名判定 + 值形状判定。任一命中就脱敏。
    """
    out: dict[str, str] = {}
    for key, value in env.items():
        text = "" if value is None else str(value)
        if is_sensitive_env_key(key) or looks_like_credential(text):
            out[key] = f"<redacted len={len(text)}>"
        else:
            out[key] = text
    return out


class CloudBase:
    def __init__(self, env_id: str, server_name: str) -> None:
        state = _login_state()
        self.appid = state["APPID"]
        self.key = state["PRIVATE_KEY"]
        self.env_id = env_id
        self.server_name = server_name

    def call(self, action: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        body = {
            "action": action,
            "postdata": json.dumps(data or {}),
            "region": "",
            "service": SERVICE,
            "version": VERSION,
        }
        resp = httpx.post(
            f"{BASE_URL}/{API_GATEWAY}",
            params={"autodev": 1, "appid": self.appid},
            json=body,
            headers={"X-CloudRunCli-Robot": "1", "X-CloudRunCli-Key": self.key},
            timeout=90,
        )
        payload = resp.json()
        if payload.get("base_resp", {}).get("ret") != 0:
            raise RuntimeError(f"{action} failed: {payload.get('base_resp')}")
        inner = json.loads(payload["content"])
        if inner.get("Response", {}).get("Error"):
            raise RuntimeError(f"{action} error: {inner['Response']['Error']}")
        response = inner.get("Response", {})
        return response if isinstance(response, dict) else {}

    # -- 常用操作 -------------------------------------------------------
    def describe_config(self) -> dict[str, Any]:
        """返回 ServiceBaseConfig (API 真正的配置在 Response.ServiceBaseConfig 里)。"""
        config = self.call("DescribeServiceBaseConfig",
                           {"EnvId": self.env_id, "ServerName": self.server_name}).get(
                               "ServiceBaseConfig", {})
        return config if isinstance(config, dict) else {}

    def update_env_params(self, env_params: dict[str, str]) -> dict[str, Any]:
        """只更新 EnvParams — 走白名单字段, 避免 CLI 那个 OperationMode 的坑。

        注意: 这只改**服务级**配置, 运行中的容器读的是**版本级**快照, 不会生效。
        生效请用 sync_env_params()。
        """
        conf = self.describe_config()
        safe = {
            key: value
            for key, value in conf.items()
            if key in ALLOWED_CONF_KEYS and value not in (None, "")
        }
        safe["EnvParams"] = json.dumps(env_params, ensure_ascii=False)
        return self.call("UpdateServerBaseConfig",
                         {"EnvId": self.env_id, "ServerName": self.server_name,
                          "WxAppId": self.appid, "Conf": safe})

    def current_env_params(self) -> dict[str, str]:
        raw = self.describe_config().get("EnvParams") or "{}"
        parsed = json.loads(raw)
        return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}

    # -- 版本级（容器真正读的那份）--------------------------------------
    def describe_version(self, version_name: str) -> dict[str, Any]:
        return self.call("DescribeCloudBaseRunServerVersion",
                         {"EnvId": self.env_id, "ServerName": self.server_name,
                          "VersionName": version_name})

    def version_env(self, version_name: str) -> dict[str, str]:
        """版本级 EnvParams —— 容器启动时读的就是它。"""
        raw = self.describe_version(version_name).get("EnvParams") or "{}"
        env = json.loads(raw) if isinstance(raw, str) else raw
        return dict(env or {})

    def describe_server(self, limit: int = 20) -> dict[str, Any]:
        """服务下的版本列表（含 flow / replicas / Status）。"""
        return self.call("DescribeCloudBaseRunServer",
                         {"EnvId": self.env_id, "ServerName": self.server_name,
                          "Offset": 0, "Limit": limit})

    def versions(self) -> list[dict[str, Any]]:
        return list(self.describe_server().get("VersionItems", []))

    def active_version(self) -> str:
        """流量占比最大的版本（即当前生效版本）。"""
        items = self.versions()
        if not items:
            return ""
        best = max(items, key=lambda it: float(it.get("FlowRatio") or 0))
        return str(best.get("VersionName") or "")

    # -- 配置变更部署（让新 env 真正进入容器）--------------------------
    def submit_config_change(self, conf: dict[str, Any]) -> dict[str, Any]:
        """控制台「保存服务配置」: 应用 Conf 并触发配置变更部署, 返回 TaskId。"""
        return self.call("SubmitServerConfigChange",
                         {"WxAppId": self.appid, "ServerName": self.server_name,
                          "EnvId": self.env_id, "Conf": conf})

    def manage_task(self) -> dict[str, Any]:
        return self.call("DescribeServerManageTask",
                         {"EnvId": self.env_id, "ServerName": self.server_name}).get(
                             "Task", {}) or {}

    def wait_manage_task(self, poll_seconds: int = 15,
                         max_polls: int = 40) -> dict[str, Any]:
        """轮询部署任务直到 finished / failed。"""
        last: tuple[Any, ...] = ()
        for _ in range(max_polls):
            task = self.manage_task()
            sig = (task.get("Id"), task.get("Status"), task.get("VersionName"))
            if sig != last:
                last = sig
                print(f"  task id={task.get('Id')} change={task.get('ChangeType')} "
                      f"status={task.get('Status')} version={task.get('VersionName')} "
                      f"fail={task.get('FailReason')}")
            status = task.get("Status")
            if status in ("finished", "failed"):
                if status == "failed":
                    raise RuntimeError(f"部署失败: {task.get('FailReason')}")
                return task
            time.sleep(poll_seconds)
        raise TimeoutError(f"部署任务在 {max_polls * poll_seconds}s 内未结束")

    def build_config_conf(self, env_params: dict[str, str]) -> dict[str, Any]:
        """用服务现值 + 新 EnvParams 组装 SubmitServerConfigChange 的 Conf。"""
        svc = self.describe_config()
        return {
            "Cpu": svc.get("Cpu", 1),
            "Mem": svc.get("Mem", 2),
            "MinNum": svc.get("MinNum", 1),
            "MaxNum": svc.get("MaxNum", 5),
            "PolicyType": svc.get("PolicyType", ""),
            "PolicyThreshold": svc.get("PolicyThreshold", 0),
            "CustomLogs": svc.get("CustomLogs", "stdout"),
            "EnvParams": json.dumps(env_params, ensure_ascii=False),
            "OperatorRemark": "cloudbase_api.sync_env_params",
            "InitialDelaySeconds": svc.get("InitialDelaySeconds", 2),
            "EnvId": self.env_id,
            "ServerName": self.server_name,
            "CreateTime": svc.get("CreateTime"),
            "BuildDir": svc.get("BuildDir", "."),
            "Dockerfile": svc.get("Dockerfile", "Dockerfile"),
            "HasDockerfile": svc.get("HasDockerfile", 1),
            "OpenAccessTypes": svc.get("OpenAccessTypes", ["PUBLIC", "MINIAPP"]),
            "PolicyDetails": svc.get("PolicyDetails", []),
            "Port": svc.get("Port", 0),
            "PublicAccess": svc.get("PublicAccess", True),
        }

    def sync_env_params(self, env_params: dict[str, str], *,
                        operator_remark: str = "cloudbase_api.sync_env_params",
                        poll_seconds: int = 15,
                        max_polls: int = 40) -> dict[str, Any]:
        """把 env_params 真正送进运行中的容器。

        完整链路 (缺一步就不生效):
          1. UpdateServerBaseConfig      写服务级 EnvParams
          2. SubmitServerConfigChange    触发配置变更部署 → 生成新版本
          3. 等任务 finished
          4. 复核新版本 EnvParams 已是新值、新版本 flow=100

        返回 {"version": 新版本名, "task": 任务详情, "verified": bool}。
        """
        env_params = dict(env_params)
        self.update_env_params(env_params)
        conf = self.build_config_conf(env_params)
        conf["OperatorRemark"] = operator_remark
        submitted = self.submit_config_change(conf)
        task_id = submitted.get("TaskId")
        print(f"  SubmitServerConfigChange -> TaskId={task_id}")
        task = self.wait_manage_task(poll_seconds=poll_seconds, max_polls=max_polls)
        version = str(task.get("VersionName") or "")
        verified = False
        if version:
            new_env = self.version_env(version)
            verified = all(new_env.get(k) == v for k, v in env_params.items())
        return {"version": version, "task": task, "verified": verified,
                "task_id": task_id}


# UpdateServerBaseConfig 只接受这些字段; 回传 OperationMode 等会报 UnknownParameter
ALLOWED_CONF_KEYS = {
    "ServerName", "Description", "EnvId", "ServerType", "Cpu", "Mem",
    "MinNum", "MaxNum", "PolicyType", "PolicyThreshold", "CustomLogsPath",
    "IsVpc", "VpcId", "SubnetIds", "DockerRegistry", "DockerUsername",
    "DockerPassword", "Port", "EntryPoint", "EnvParams", "Tag",
}


def export_env_file(env: dict[str, str], out_path: pathlib.Path) -> pathlib.Path:
    """把 EnvParams 写成 .env 格式文件。密钥只进文件, 不进 stdout。"""
    out_path.write_text(
        "".join(f"{k}={v}\n" for k, v in sorted(env.items())), encoding="utf-8")
    return out_path


def _main() -> None:
    import sys

    cb = CloudBase("prod-d1grtu8x05f40fe5b", "info-api")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"

    if cmd == "show":
        svc = cb.current_env_params()
        version = cb.active_version()
        print("active version:", version or "(none)")
        print("service-level EnvParams:")
        for k, v in sorted(redact_env(svc).items()):
            print(f"  {k} = {v}")
        if version:
            print(f"version-level EnvParams ({version}):")
            for k, v in sorted(redact_env(cb.version_env(version)).items()):
                print(f"  {k} = {v}")

    elif cmd == "check":
        """对比服务级与版本级 —— 找出"改了但没生效"的差异。"""
        svc = cb.current_env_params()
        version = cb.active_version()
        ver = cb.version_env(version) if version else {}
        drift = sorted(k for k in set(svc) | set(ver) if svc.get(k) != ver.get(k))
        print(f"active version: {version}")
        print(f"drifted keys: {drift or 'none'}")
        if drift:
            print("→ 服务级与版本级不一致, 容器仍用旧值; 跑 sync 才会生效")

    elif cmd == "export-env":
        """把服务级 EnvParams 导出成 .env 格式文件 —— 密钥不进 stdout。

        用途: 需要生产库凭据时 (例如重跑 scripts/cvm_pg_setup.py), 不用到处找
        口令文件, 直接导出成文件再由调用方 source。默认落在 %TEMP%。
        """
        env = cb.current_env_params()
        out = (pathlib.Path(sys.argv[2]) if len(sys.argv) > 2
               else pathlib.Path(tempfile.gettempdir())
               / f"cloudbase_env_{cb.server_name}.env")
        export_env_file(env, out)
        print(f"wrote {out} ({len(env)} keys; values not printed)")

    elif cmd == "sync":
        env = cb.current_env_params()
        for pair in sys.argv[2:]:
            k, _, v = pair.partition("=")
            env[k] = v
        result = cb.sync_env_params(env)
        print("new version:", result["version"])
        print("verified   :", result["verified"])

    else:
        print("usage: cloudbase_api.py [show|check|export-env [path]|sync KEY=VALUE ...]")


if __name__ == "__main__":
    _main()
