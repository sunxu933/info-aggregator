"""一键写入微信小程序 AppID（正式部署第 3 步）。

用法:
    python tools/apply_appid.py wx1234567890abcdef

动作:
    1. miniprogram/project.config.json  appid: touristappid -> <appid>
    2. backend/.env (存在时)            追加/更新 WECHAT_APPID=<appid>
       (WECHAT_SECRET 仍需手动从 mp后台「开发设置」复制填写)

AppSecret 出于安全不进任何脚本参数, 必须手动写进 backend/.env。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT_CONFIG = ROOT / "project.config.json"
BACKEND_ENV = ROOT.parent / "backend" / ".env"


def main() -> int:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("wx"):
        print(__doc__)
        return 1
    appid = sys.argv[1].strip()

    config = json.loads(PROJECT_CONFIG.read_text(encoding="utf-8"))
    old = config.get("appid", "(missing)")
    config["appid"] = appid
    PROJECT_CONFIG.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[ok] project.config.json: {old} -> {appid}")

    if BACKEND_ENV.exists():
        env_text = BACKEND_ENV.read_text(encoding="utf-8")
        line = f"WECHAT_APPID={appid}"
        if re.search(r"^WECHAT_APPID=.*$", env_text, flags=re.M):
            env_text = re.sub(r"^WECHAT_APPID=.*$", line, env_text, flags=re.M)
        else:
            env_text = env_text.rstrip("\n") + f"\n\n# 微信小程序登录\n{line}\n"
        BACKEND_ENV.write_text(env_text, encoding="utf-8")
        print(f"[ok] backend/.env: WECHAT_APPID -> {appid}")
        if not re.search(r"^WECHAT_SECRET=\S", env_text, flags=re.M):
            print("[!!] backend/.env 尚未填写 WECHAT_SECRET —— 请从 mp.weixin.qq.com "
                  "「开发设置」复制 AppSecret 手动填入, 然后重启后端")
    else:
        print(f"[!!] 未找到 {BACKEND_ENV}, 请手动在后端环境配置 WECHAT_APPID")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
