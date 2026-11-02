"""手动触发一批翻译，验证 celery 任务链路。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.tasks.translation_tasks import translate_pending_articles_task  # noqa: E402


def main() -> None:
    result = translate_pending_articles_task.delay(limit=5)
    print(f"task_id={result.id}")
    try:
        print("结果:", result.get(timeout=300))
    except Exception as exc:
        print(f"等待结果失败: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
