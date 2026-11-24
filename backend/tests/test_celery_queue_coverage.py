"""Celery 队列覆盖不变量 —— 2026-11-24 云托管容器事故的回归锁。

**事故**: 云托管容器里 21 个 beat 定时任务中有 6 个把消息发到名为
``default`` 的队列, 而容器 worker 的 ``-Q`` 清单里没有这个队列。
消息进了队列却没有任何 worker 消费, 于是:

- ``fetch-content-hourly`` (采集调度) 从未执行 → 生产库 fetch_tasks 停摆
- ``platform-monitor-5min`` (监控快照) 从未执行 → monitoring_snapshots 停摆
- ``backfill-published-dates`` / ``cleanup-old-articles`` /
  ``extract-policy-fields`` / ``monitor-cleanup-daily`` 同样从未执行

更糟的是监控与健康检查只探测 4 个队列, 漏掉了 ``default``,
于是那个越堆越大的队列**完全不可见**, 系统一路自报 healthy。

这里锁住三条不变量:

1. beat 每个定时任务的**实际落队**必须被两个 worker 消费 —
   容器 (``supervisord.conf`` 的 ``-Q``) 与本机 (``launch_worker.py``
   的 ``--queues``)。落队用 Celery 自己的路由器算, 不重新实现优先级:
   ``lpmerge(route, options)`` 右侧优先, **显式写的 options.queue 压过
   task_routes**。
2. 两个 worker 消费的队列集合必须一致(不能一个多一个少)。
3. 队列积压探测必须覆盖全部业务队列 —— 漏一个, 那条队列的积压就永远
   看不见, 事故会重演。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
SUPERVISORD_CONF = BACKEND_DIR / "deploy" / "cloud" / "supervisord.conf"
LOCAL_LAUNCHER = REPO_DIR / "scripts" / "launch_worker.py"


def _container_worker_queues() -> set[str]:
    """解析容器 worker 的 ``-Q`` 队列清单。"""
    text = SUPERVISORD_CONF.read_text(encoding="utf-8")
    block = re.search(r"\[program:worker\](.*?)(?=\n\[program:|\Z)", text, re.S)
    assert block, "supervisord.conf 里找不到 [program:worker]"
    # 注释里也出现过 "-Q" 字样(说明为什么必须写全), 先把 ';' 开头的行剔掉
    body = "\n".join(
        line for line in block.group(1).splitlines() if not line.lstrip().startswith(";")
    )
    m = re.search(r"-Q\s+([A-Za-z0-9_,]+)", body)
    assert m, "容器 worker 的命令行里找不到 -Q 队列清单"
    return set(m.group(1).split(","))


def _local_worker_queues() -> set[str]:
    """解析本机 worker 的全部 ``--queues`` 队列清单。"""
    text = LOCAL_LAUNCHER.read_text(encoding="utf-8")
    found: set[str] = set()
    for m in re.finditer(
        r"_start_worker\(\s*\"[^\"]+\"\s*,\s*\"([A-Za-z0-9_,]+)\"", text
    ):
        found.update(m.group(1).split(","))
    assert found, "launch_worker.py 里找不到 _start_worker(...) 的队列参数"
    return found


def _beat_effective_queues() -> dict[str, str]:
    """算出每个 beat 定时任务的实际落队。

    用 Celery 自己的路由器 (``celery_app.amqp.router.route``), 不自己实现
    优先级 —— 这正是 2026-11-24 判断失误的地方: 以为 task_routes 能盖住
    beat 里显式写的 queue。
    """
    from app.tasks.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule or {}
    assert schedule, "beat_schedule 为空 —— 本用例的前提不成立"

    out: dict[str, str] = {}
    for name, entry in schedule.items():
        routed = celery_app.amqp.router.route(
            dict(entry.get("options") or {}), entry["task"]
        )
        queue = routed.get("queue")
        assert queue is not None, f"beat 条目 {name} 算不出落队"
        out[name] = getattr(queue, "name", str(queue))
    return out


class TestQueueCoverage:
    def test_beat_tasks_all_land_on_consumed_queues(self) -> None:
        """beat 发布的每个队列, 容器 worker 与本机 worker 都必须消费。"""
        container = _container_worker_queues()
        local = _local_worker_queues()
        effective = _beat_effective_queues()

        missing_container = {
            n: q for n, q in effective.items() if q not in container
        }
        missing_local = {n: q for n, q in effective.items() if q not in local}

        assert not missing_container, (
            "云托管容器 worker 的 -Q 漏掉了这些队列, 对应的定时任务从未执行: "
            f"{missing_container}；容器消费 {sorted(container)}"
        )
        assert not missing_local, (
            f"本机 worker 的 --queues 漏掉了这些队列: {missing_local}；"
            f"本机消费 {sorted(local)}"
        )

    def test_container_and_local_workers_consume_same_queues(self) -> None:
        """两个运行时的队列集合必须一致 —— 差一个就会在某个环境里静默丢任务。"""
        assert _container_worker_queues() == _local_worker_queues()

    def test_queue_probes_cover_every_business_queue(self) -> None:
        """积压探测必须覆盖全部业务队列, 否则某条队列的积压永远看不见。"""
        from app.core.queues import BUSINESS_QUEUES

        probed: set[str] = set()
        for path in (
            BACKEND_DIR / "app" / "api" / "routers" / "admin.py",
            BACKEND_DIR / "app" / "services" / "monitoring" / "checks.py",
        ):
            text = path.read_text(encoding="utf-8")
            for m in re.finditer(r"BUSINESS_QUEUES", text):
                probed.add(path.name)
        assert probed == {"admin.py", "checks.py"}, (
            "队列探测处没有统一走 BUSINESS_QUEUES: " f"{probed}"
        )

        # 探测处引用的清单必须覆盖 worker 实际消费的全部队列
        assert set(BUSINESS_QUEUES) >= _container_worker_queues()


@pytest.mark.parametrize(
    "entry_name",
    [
        "platform-monitor-5min",
        "fetch-content-hourly",
        "backfill-published-dates",
        "cleanup-old-articles",
        "extract-policy-fields",
        "monitor-cleanup-daily",
    ],
)
def test_previously_orphaned_entries_now_have_a_consumer(entry_name: str) -> None:
    """这 6 个条目 2026-11-24 全都进了无人消费的 default 队列。"""
    effective = _beat_effective_queues()
    assert entry_name in effective, f"beat 里没有 {entry_name} 条目"
    queue = effective[entry_name]
    assert queue in _container_worker_queues(), (
        f"{entry_name} 落在队列 {queue}, 容器 worker 没消费它"
    )
    assert queue in _local_worker_queues(), (
        f"{entry_name} 落在队列 {queue}, 本机 worker 没消费它"
    )
