"""把 CLAUDE.md.new-section 追加进 CLAUDE.md 末尾，然后删除临时文件。

（用 Python 做而不是 PowerShell，避免中文编码在 Windows 上的坑。）
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

root = Path(r"F:\学习\opensearch\info-aggregator")
main = root / "CLAUDE.md"
new_section = root / "CLAUDE.md.new-section"

if not new_section.exists():
    print("CLAUDE.md.new-section 不存在，无需合并")
    raise SystemExit(0)

section = new_section.read_text(encoding="utf-8").rstrip("\n")
current = main.read_text(encoding="utf-8").rstrip("\n")

if "### 2026-11-01 房地产政策域" in current:
    print("章节已存在，跳过追加（请手工检查）")
else:
    main.write_text(current + "\n\n" + section + "\n", encoding="utf-8")
    print(f"已追加 {len(section)} 字符")

new_section.unlink()
print(f"已删除临时文件 {new_section.name}")
print(f"CLAUDE.md 现在 {len(main.read_text(encoding='utf-8').splitlines())} 行")
