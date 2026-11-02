"""把 translation service 里那段写坏的 SQL 条件改干净。"""
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

p = pathlib.Path(
    r"F:\学习\opensearch\info-aggregator\backend\app\services\translation\service.py"
)
s = p.read_text(encoding="utf-8")

bad = """                        Article.is_duplicate == False,  # noqa: E712
                        # 只要标题里没有中文字符的 —— 中文文章在 SQL 里就滤掉，
                        # 否则会先取回一堆中文文章再在 Python 里丢掉
                        # （实测 limit=5 时 skipped=14，白白扫了 15 篇）。
                        Article.title.op("~", r"[\\u4e00-\\u9fff]")  # noqa: E712
                        .is_(True)
                        if False
                        else Article.title.notlike("%"),
                    )
                    .order_by(Article.id)
                    .limit(limit * 3)"""

good = """                        Article.is_duplicate == False,  # noqa: E712
                        # "标题含中文"没法在 SQL 里过滤 —— PostgreSQL 支持 ~ 正则
                        # 运算符但 SQLite 不支持，而测试跑 SQLite。所以在下面
                        # 用 needs_translation 过滤，这里多取一些补偿。
                    )
                    .order_by(Article.id)
                    .limit(limit * 3)"""

if bad not in s:
    # 退一步：用行区间替换
    lines = s.split("\n")
    out = []
    i = 0
    while i < len(lines):
        if "只要标题里没有中文字符的" in lines[i]:
            # 跳过注释三行 + 那个坏表达式三行
            while i < len(lines) and "else Article.title.notlike" not in lines[i]:
                i += 1
            i += 1  # 跳过 else 行
            out.extend([
                "                        # \"标题含中文\"没法在 SQL 里过滤 —— PostgreSQL 支持 ~ 正则",
                "                        # 运算符但 SQLite 不支持，而测试跑 SQLite。所以在下面",
                "                        # 用 needs_translation 过滤，这里多取一些补偿。",
            ])
            continue
        out.append(lines[i])
        i += 1
    s = "\n".join(out)
else:
    s = s.replace(bad, good)

p.write_text(s, encoding="utf-8")
print("patched")
