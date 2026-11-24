"""锁住云托管环境变量操作的两条约定。

2026-11-24 实测踩过, 造成 26 分钟生产中断:

1) **服务级 EnvParams ≠ 版本级 EnvParams**。
   `UpdateServerBaseConfig` 改的是服务级配置, 运行中的版本快照纹丝不动,
   容器读的是版本级 —— 所以"云托管环境变量已经更新"**完全不代表容器生效**。
   正确改法是 `SubmitServerConfigChange`（控制台「保存服务配置」）：生成新版本
   并全量发布, 新容器才带着新 env 起来。这里把完整链路钉死。

2) **打印环境变量必须按键名脱敏**。
   当天的排查脚本用正则只挡了 "envparams"/"password" 和 DSN 形状,
   结果 API_KEY / DEEPSEEK_API_KEY / SECRET_KEY / WECHAT_SECRET 等
   被原样打印进会话输出。这里把「敏感键名一个都不许漏」钉死。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = BACKEND_DIR / "scripts"


def _load_module() -> Any:
    """scripts/ 不是包, 用文件路径直接加载。"""
    spec = importlib.util.spec_from_file_location(
        "cloudbase_api_under_test", SCRIPTS_DIR / "cloudbase_api.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cbmod = _load_module()


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------

# 这些键在 2026-11-24 真的被打印进过会话输出。
# 注: CELERY_RESULT_BACKEND 的值只是内部 Redis 地址(无凭据), 它是靠
# "值形状"那道闸脱敏的, 所以不在这个列表里 —— 见下面的形状用例。
LEAKED_KEYS = [
    "API_KEY",
    "DEEPSEEK_API_KEY",
    "EMBEDDING_API_KEY",
    "SECRET_KEY",
    "WECHAT_SECRET",
    "WECHAT_APPID",
    "DATABASE_URL",
    "REDIS_URL",
    "CELERY_BROKER_URL",
]


@pytest.mark.parametrize("key", LEAKED_KEYS)
def test_redact_env_never_leaks_sensitive_values(key: str) -> None:
    secret = "super-secret-value-do-not-print"
    redacted = cbmod.redact_env({key: secret})
    assert secret not in redacted[key]
    assert "<redacted" in redacted[key]


def test_redact_env_keeps_non_sensitive_values_readable() -> None:
    redacted = cbmod.redact_env({"APP_ENV": "production", "DEBUG": "false"})
    assert redacted["APP_ENV"] == "production"
    assert redacted["DEBUG"] == "false"


def test_redact_env_marks_every_key_containing_a_sensitive_hint() -> None:
    for key in ("FOO_KEY", "foo_bar_token", "MyPassword", "X_URL", "db_dsn"):
        assert cbmod.is_sensitive_env_key(key), key


def test_redact_env_also_redacts_by_value_shape() -> None:
    """键名不含敏感片段、但值本身就是连接串的变量也必须脱敏。"""
    out = cbmod.redact_env({"CELERY_RESULT_BACKEND": "redis://127.0.0.1:6379/2"})
    assert "redis://" not in out["CELERY_RESULT_BACKEND"]
    assert "<redacted" in out["CELERY_RESULT_BACKEND"]
    assert "6379" not in out["CELERY_RESULT_BACKEND"]


def test_looks_like_credential_catches_bare_user_pass_host() -> None:
    assert cbmod.looks_like_credential("user:pass@10.0.0.1:5432/db")
    assert cbmod.looks_like_credential("postgresql+asyncpg://u:p@h:5432/d")
    assert not cbmod.looks_like_credential("production")
    assert not cbmod.looks_like_credential("false")


def test_redact_env_output_is_json_serialisable() -> None:
    out = cbmod.redact_env({"A": 1, "B": None, "API_KEY": "x"})
    assert json.loads(json.dumps(out))["API_KEY"].startswith("<redacted")


# ---------------------------------------------------------------------------
# 同步链路
# ---------------------------------------------------------------------------


class _FakeCloudBase:
    """只实现 sync_env_params 用到的那几个方法, 记录调用顺序。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.service_env: dict[str, str] = {"APP_ENV": "production",
                                            "DATABASE_URL": "old"}

    def update_env_params(self, env: dict[str, str]) -> dict[str, Any]:
        self.calls.append(("update_env_params", dict(env)))
        self.service_env = dict(env)
        return {}

    def build_config_conf(self, env: dict[str, str]) -> dict[str, Any]:
        self.calls.append(("build_config_conf", dict(env)))
        return {"EnvParams": json.dumps(env, ensure_ascii=False),
                "EnvId": "e", "ServerName": "s"}

    def submit_config_change(self, conf: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("submit_config_change", dict(conf)))
        return {"TaskId": 2731065}

    def wait_manage_task(self, poll_seconds: int = 15,
                         max_polls: int = 40) -> dict[str, Any]:
        self.calls.append(("wait_manage_task", None))
        return {"Status": "finished", "VersionName": "info-api-035",
                "ChangeType": "CONFIG"}

    def version_env(self, version_name: str) -> dict[str, str]:
        self.calls.append(("version_env", version_name))
        # 部署完成后, 版本快照应当已经是新值
        return dict(self.service_env)


def test_sync_env_params_uses_the_config_change_deploy(monkeypatch: pytest.MonkeyPatch) -> None:
    """完整链路必须是: 更新服务级 → 发配置变更 → 等任务 → 复核版本快照。"""
    fake = _FakeCloudBase()
    new_env = {"APP_ENV": "production", "DATABASE_URL": "new"}

    monkeypatch.setattr(cbmod.CloudBase, "update_env_params",
                        lambda _self, env: fake.update_env_params(env))
    monkeypatch.setattr(cbmod.CloudBase, "build_config_conf",
                        lambda _self, env: fake.build_config_conf(env))
    monkeypatch.setattr(cbmod.CloudBase, "submit_config_change",
                        lambda _self, conf: fake.submit_config_change(conf))
    monkeypatch.setattr(cbmod.CloudBase, "wait_manage_task",
                        lambda _self, poll_seconds=15, max_polls=40:
                        fake.wait_manage_task(poll_seconds, max_polls))
    monkeypatch.setattr(cbmod.CloudBase, "version_env",
                        lambda _self, v: fake.version_env(v))

    cb = object.__new__(cbmod.CloudBase)
    result = cb.sync_env_params(new_env)

    order = [c[0] for c in fake.calls]
    assert order == [
        "update_env_params",
        "build_config_conf",
        "submit_config_change",
        "wait_manage_task",
        "version_env",
    ], order
    assert result["version"] == "info-api-035"
    assert result["verified"] is True


def test_sync_env_params_reports_verification_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """版本快照没跟上时必须报 verified=False, 不能假装成功。"""
    fake = _FakeCloudBase()

    monkeypatch.setattr(cbmod.CloudBase, "update_env_params",
                        lambda _self, env: fake.update_env_params(env))
    monkeypatch.setattr(cbmod.CloudBase, "build_config_conf",
                        lambda _self, env: fake.build_config_conf(env))
    monkeypatch.setattr(cbmod.CloudBase, "submit_config_change",
                        lambda _self, conf: fake.submit_config_change(conf))
    monkeypatch.setattr(cbmod.CloudBase, "wait_manage_task",
                        lambda _self, poll_seconds=15, max_polls=40:
                        fake.wait_manage_task(poll_seconds, max_polls))

    def _stale(self: Any, v: str) -> dict[str, str]:
        return {"APP_ENV": "production", "DATABASE_URL": "old"}

    monkeypatch.setattr(cbmod.CloudBase, "version_env", _stale)

    cb = object.__new__(cbmod.CloudBase)
    result = cb.sync_env_params({"APP_ENV": "production", "DATABASE_URL": "new"})
    assert result["verified"] is False


def test_build_config_conf_carries_env_params_as_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Conf.EnvParams 必须是 JSON 字符串（平台按字符串解析, 不是 dict）。"""
    service_config = {
        "Cpu": 1, "Mem": 2, "MinNum": 1, "MaxNum": 5,
        "CustomLogs": "stdout", "InitialDelaySeconds": 2,
        "CreateTime": "2026-11-09 21:42:16", "BuildDir": ".",
        "Dockerfile": "Dockerfile", "HasDockerfile": 1,
        "OpenAccessTypes": ["PUBLIC", "MINIAPP"],
        "PolicyDetails": [{"PolicyType": "cpu", "PolicyThreshold": 60}],
        "Port": 0,
    }
    monkeypatch.setattr(cbmod.CloudBase, "describe_config",
                        lambda _self: dict(service_config))

    cb = object.__new__(cbmod.CloudBase)
    cb.env_id = "e"
    cb.server_name = "s"
    env = {"DATABASE_URL": "postgresql+asyncpg://u:p@h:5432/d"}
    conf = cb.build_config_conf(env)
    assert isinstance(conf["EnvParams"], str)
    assert json.loads(conf["EnvParams"]) == env
    assert conf["EnvId"] == "e" and conf["ServerName"] == "s"
    assert conf["Cpu"] == 1 and conf["MinNum"] == 1
