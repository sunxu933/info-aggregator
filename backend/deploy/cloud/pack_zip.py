"""打包微信云托管上传用的代码 zip。

微信云托管「本地上传代码」要求 Dockerfile 位于压缩包根目录, 而本仓库的
Dockerfile 在 backend/deploy/cloud/ 下 —— 本脚本负责组装合法的包结构:

    zip 根/
    ├── Dockerfile            (来自 deploy/cloud/Dockerfile)
    ├── supervisord.conf      (来自 deploy/cloud/)
    ├── entrypoint.sh         (来自 deploy/cloud/)
    ├── alembic.ini
    ├── alembic/
    ├── app/
    └── requirements/requirements.txt

用法:
    python deploy/cloud/pack_zip.py [输出路径.zip]

排除: __pycache__ / *.pyc / .env (密钥不进包, 走云托管环境变量) / tests / htmlcov。
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent.parent
CLOUD = BACKEND / "deploy" / "cloud"
DEFAULT_OUT = CLOUD / "cloud-upload.zip"

EXCLUDE_DIRS = {"__pycache__", "htmlcov", ".pytest_cache", "node_modules", "deploy", "tests", "scripts"}
EXCLUDE_SUFFIX = (".pyc", ".log", ".md")


def add_tree(zip_file: zipfile.ZipFile, src_dir: Path, arc_prefix: str) -> None:
    for path in sorted(src_dir.rglob("*")):
        if path.is_dir():
            continue
        if any(part in EXCLUDE_DIRS for part in path.parts):
            continue
        if path.name.endswith(EXCLUDE_SUFFIX):
            continue
        if path.name == ".env":  # 密钥走云托管环境变量, 不进镜像
            continue
        zip_file.write(path, arc_prefix + path.relative_to(src_dir).as_posix())


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    # (源路径, 包内路径) — Dockerfile 在包根; supervisord/entrypoint/migrate_once 保留
    # deploy/cloud/ 原始目录结构 (Dockerfile COPY 路径与其保持一致)
    root_files = [
        (CLOUD / "Dockerfile", "Dockerfile"),
        (CLOUD / "supervisord.conf", "deploy/cloud/supervisord.conf"),
        (CLOUD / "entrypoint.sh", "deploy/cloud/entrypoint.sh"),
        (CLOUD / "migrate_once.py", "deploy/cloud/migrate_once.py"),
        (BACKEND / "alembic.ini", "alembic.ini"),
    ]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for src, arc in root_files:
            zf.write(src, arc)
        add_tree(zf, BACKEND / "alembic", "alembic/")
        add_tree(zf, BACKEND / "app", "app/")
        add_tree(zf, BACKEND / "requirements", "requirements/")
    size_mb = out.stat().st_size / 1048576
    print(f"[ok] {out} ({size_mb:.1f} MB) — 上传到云托管「服务设置-代码上传」")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
