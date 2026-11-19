"""把后端代码装配成微信云托管可上传的目录树 (deploy/cloud/_upload_dir)。

云托管 CLI 的 `run:deploy <dir>` 会把 <dir> 整体打包上传, 并在包内按
BuildDir(=--targetDir) 找 Dockerfile。这里生成的目录结构与 Dockerfile
的 COPY 路径一一对应:

    _upload_dir/
    ├── Dockerfile
    ├── alembic.ini
    ├── alembic/
    ├── app/
    ├── requirements/requirements.txt
    └── deploy/cloud/{migrate_once.py,supervisord.conf,entrypoint.sh}

用法:
    python deploy/cloud/prepare_upload.py
"""
from __future__ import annotations

import shutil
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent.parent
CLOUD = BACKEND / "deploy" / "cloud"
OUT = CLOUD / "_upload_dir"

EXCLUDE_DIRS = {"__pycache__", "htmlcov", ".pytest_cache", "node_modules", "tests", "scripts"}
EXCLUDE_SUFFIX = (".pyc", ".log", ".md")


def copy_tree(src: Path, dst: Path) -> int:
    count = 0
    for path in sorted(src.rglob("*")):
        if path.is_dir():
            continue
        if any(part in EXCLUDE_DIRS for part in path.parts):
            continue
        if path.name.endswith(EXCLUDE_SUFFIX) or path.name == ".env":
            continue
        target = dst / path.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        count += 1
    return count


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    shutil.copy2(CLOUD / "Dockerfile", OUT / "Dockerfile")
    shutil.copy2(BACKEND / "alembic.ini", OUT / "alembic.ini")

    n = 0
    n += copy_tree(BACKEND / "app", OUT / "app")
    n += copy_tree(BACKEND / "alembic", OUT / "alembic")
    n += copy_tree(BACKEND / "requirements", OUT / "requirements")

    for name in ("migrate_once.py", "supervisord.conf", "entrypoint.sh"):
        target = OUT / "deploy" / "cloud" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CLOUD / name, target)

    total = sum(1 for p in OUT.rglob("*") if p.is_file())
    size_mb = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1048576
    print(f"[ok] {OUT} — {total} 个文件 / {size_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
