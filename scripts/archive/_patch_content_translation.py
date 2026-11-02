"""把 content.py 里的 title/excerpt 换成译文版本。"""
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

p = pathlib.Path(r"F:\学习\opensearch\info-aggregator\backend\app\api\routers\content.py")
s = p.read_text(encoding="utf-8")

before = s.count('"title": article.title,') + s.count('"excerpt": article.excerpt,')
s = s.replace('"title": article.title,', '"title": display_title(article),')
s = s.replace('"excerpt": article.excerpt,', '"excerpt": display_excerpt(article),')
s = s.replace(
    "from ._display import time_fields",
    "from ._display import display_excerpt, display_title, time_fields",
)
p.write_text(s, encoding="utf-8")
print(f"replaced {before} occurrences")
