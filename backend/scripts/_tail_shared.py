"""One-off: tail a file that another process holds open (Windows share mode)."""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = Path(sys.argv[1])
tail_bytes = int(sys.argv[2]) if len(sys.argv) > 2 else 20000

with open(path, "rb") as fh:
    fh.seek(0, 2)
    size = fh.tell()
    fh.seek(max(0, size - tail_bytes))
    data = fh.read()

sys.stdout.write(data.decode("utf-8", errors="replace"))
