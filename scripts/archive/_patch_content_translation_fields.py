"""给 content.py 的 items 补上译文字段（title_original / translated）。"""
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

p = pathlib.Path(
    r"F:\学习\opensearch\info-aggregator\backend\app\api\routers\content.py"
)
s = p.read_text(encoding="utf-8")

old = '                "title": display_title(article),'
new = '                **translation_fields(article),\n                "title": display_title(article),'

n = s.count(old)
s = s.replace(old, new)

s = s.replace(
    "from ._display import display_excerpt, display_title, time_fields",
    "from ._display import (\n"
    "    display_excerpt,\n"
    "    display_title,\n"
    "    time_fields,\n"
    "    translation_fields,\n"
    ")",
)

p.write_text(s, encoding="utf-8")
print(f"patched {n} item blocks")
