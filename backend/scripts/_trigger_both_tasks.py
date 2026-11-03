"""手动触发 backfill / translate 任务，验证它们能真正执行。"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.tasks.fetch_tasks import backfill_published_dates_task  # noqa: E402
from app.tasks.translation_tasks import translate_pending_articles_task  # noqa: E402


def main() -> None:
    r1 = backfill_published_dates_task.delay(limit=15)
    print("backfill:", r1.get(timeout=300))

    r2 = translate_pending_articles_task.delay(limit=5)
    print("translate:", r2.get(timeout=300))


if __name__ == "__main__":
    main()
