"""锁住 alembic 版本图的结构约定。

2026-11-23 实测踩过: 2026-11-17 的 `add_articles_content_zh` 复制模板时沿用了
2026-08-05 的 revision id `a7b8c9d0e1f2`, down_revision 又和 2026-11-08 的
`add_users_openid` 一样指向 `f6a7b8c9d0e1`。同一个 id 出现两次会让 alembic 的
版本图成环 —— `alembic upgrade head` 直接抛 `CycleDetected`, 自 11-17 起
所有环境都迁移不了, 而容器启动脚本 `deploy/cloud/migrate_once.py` 只是
写日志不阻断, 所以这个故障可以静默很久。

这里把「版本图必须是一条单线」钉死: 新增迁移时手滑复制模板会立刻失败。
"""
import ast
from collections import Counter
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"


def _read_revisions() -> list[tuple[str, str | None, str | None]]:
    """返回 [(文件名, revision, down_revision)]。"""
    rows: list[tuple[str, str | None, str | None]] = []
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        revision: str | None = None
        down_revision: str | None = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            for target in targets:
                name = getattr(target, "id", None)
                if name == "revision" and isinstance(node.value, ast.Constant):
                    revision = node.value.value
                elif name == "down_revision" and isinstance(node.value, ast.Constant):
                    down_revision = node.value.value
        rows.append((path.name, revision, down_revision))
    return rows


@pytest.mark.unit
class TestRevisionGraph:
    """迁移版本图的结构不变量。"""

    def test_all_files_declare_a_revision(self) -> None:
        missing = [name for name, rev, _ in _read_revisions() if not rev]
        assert not missing, f"迁移文件缺少 revision 标识: {missing}"

    def test_no_duplicate_revision_ids(self) -> None:
        """同一个 revision id 只能出现一次 —— 重复会让版本图成环。"""
        counts = Counter(rev for _, rev, _ in _read_revisions() if rev)
        dupes = {rev: n for rev, n in counts.items() if n > 1}
        assert not dupes, f"revision id 重复: {dupes}"

    def test_every_down_revision_exists(self) -> None:
        known = {rev for _, rev, _ in _read_revisions() if rev}
        dangling = [
            (name, down)
            for name, _, down in _read_revisions()
            if down and down not in known
        ]
        assert not dangling, f"down_revision 指向不存在的 revision: {dangling}"

    def test_chain_is_linear(self) -> None:
        """一个父节点只能有一个子节点 —— 分叉就是环的种子。"""
        parents = [down for _, _, down in _read_revisions() if down]
        shared = {p: n for p, n in Counter(parents).items() if n > 1}
        assert not shared, f"多个迁移指向同一个父节点(分叉): {shared}"

    def test_exactly_one_head(self) -> None:
        revisions = {rev for _, rev, _ in _read_revisions() if rev}
        parents = {down for _, _, down in _read_revisions() if down}
        heads = revisions - parents
        assert len(heads) == 1, f"链尾应当只有一个, 实际: {sorted(heads)}"

    def test_alembic_can_build_the_revision_map(self) -> None:
        """真正跑一遍 alembic 的版本图解析 —— CycleDetected 就在这一步炸。"""
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        script = ScriptDirectory.from_config(cfg)
        heads = script.get_heads()
        assert len(heads) == 1, f"alembic 解析出的链尾不止一个: {heads}"

    def test_live_head_matches_database_version(self) -> None:
        """链尾 id 必须等于生产库里记录的版本号。

        生产库 (CVM) 与本机库的 alembic_version 记的都是 `a7b8c9d0e1f2`,
        而那个 id 现在指向 11-17 那份迁移 (链尾)。若有人再动 id, 这里会先炸,
        不会等到 `alembic upgrade head` 在生产上报错。
        """
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        head = ScriptDirectory.from_config(cfg).get_heads()[0]
        # 2026-11-26: 链尾推进到 c4d5e6f7a8b9 (articles.p2_reasoning)。
        # migrate_once 修复后, 生产容器的启动迁移开始真正执行,
        # 部署 info-api-050 时生产库 alembic_version 已同步到该值。
        assert head == "c4d5e6f7a8b9", (
            f"链尾变成了 {head}, 生产库 alembic_version 记的仍是 c4d5e6f7a8b9; "
            "改 id 前必须同时 stamp 两个库"
        )
