"""微信云托管 (CloudBase Run) 管理 API 客户端。

CLI (@wxcloud/cli) 只暴露 env:list / run:deploy 等少数命令, 服务环境变量改不了。
但它内部调用的就是一个带签头的 HTTP 代理接口, 这里直接复刻, 用于:
- 读取/更新服务的 EnvParams (DATABASE_URL 等)
- 查询版本/服务状态

鉴权: ~/.wxcloudconfig 里的 APPID + PRIVATE_KEY, 请求头 X-CloudRunCli-Key。
"""
from __future__ import annotations

import json
import pathlib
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
        return inner.get("Response", {})

    # -- 常用操作 -------------------------------------------------------
    def describe_config(self) -> dict[str, Any]:
        """返回 ServiceBaseConfig (API 真正的配置在 Response.ServiceBaseConfig 里)。"""
        return self.call("DescribeServiceBaseConfig",
                         {"EnvId": self.env_id, "ServerName": self.server_name}).get(
                             "ServiceBaseConfig", {})

    def update_env_params(self, env_params: dict[str, str]) -> dict[str, Any]:
        """只更新 EnvParams — 走白名单字段, 避免 CLI 那个 OperationMode 的坑。"""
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
        return json.loads(raw)


# UpdateServerBaseConfig 只接受这些字段; 回传 OperationMode 等会报 UnknownParameter
ALLOWED_CONF_KEYS = {
    "ServerName", "Description", "EnvId", "ServerType", "Cpu", "Mem",
    "MinNum", "MaxNum", "PolicyType", "PolicyThreshold", "CustomLogsPath",
    "IsVpc", "VpcId", "SubnetIds", "DockerRegistry", "DockerUsername",
    "DockerPassword", "Port", "EntryPoint", "EnvParams", "Tag",
}


if __name__ == "__main__":
    import sys

    cb = CloudBase("prod-d1grtu8x05f40fe5b", "info-api")
    if len(sys.argv) > 1 and sys.argv[1] == "set":
        # set KEY=VALUE ...
        params = dict(p.split("=", 1) for p in sys.argv[2:])
        env = cb.current_env_params()
        env.update(params)
        cb.update_env_params(env)
        print("updated:", json.dumps(params, ensure_ascii=False))
    else:
        print(json.dumps(cb.current_env_params(), indent=2, ensure_ascii=False))
