"""Celery 业务队列名的唯一真源。

**为什么必须有这份清单**: 2026-11-24 在云托管容器里发现, 21 个 beat 定时
任务中有 6 个把消息发到了名为 ``default`` 的队列, 而容器 worker 的 ``-Q``
清单里没有这个队列 —— 消息进了队列却没有任何 worker 消费, 任务从未执行过
(采集调度、监控快照、日期回填、政策字段抽取全部停摆), 而监控只探测 4 个
队列, 于是系统一路自报 healthy。

Celery 落队的真实优先级 (``celery/app/routes.py``):
``lpmerge(route, options)`` 右侧优先 —— **beat 里显式写的
``options.queue`` 压过 ``task_routes``**, 所以 ``task_routes`` 里
``app.tasks.fetch_tasks.*`` 并没有把采集调度从 ``default`` 队列救回来。

这份清单被三处共用, 任何一处漏改都会被
``tests/test_celery_queue_coverage.py`` 拦下:

1. 本机 worker: ``scripts/launch_worker.py --queues``
2. 容器 worker: ``backend/deploy/cloud/supervisord.conf -Q``
3. 队列积压探测: ``admin._worker_status`` / ``monitoring.checks.check_queues``
"""

from __future__ import annotations

#: 平台上会出现的全部业务队列。
#: - ``celery``     Celery 默认队列 (未被 task_routes 接走的任务)
#: - ``fetch``      采集
#: - ``discovery``  信源发现
#: - ``scoring``    评分 / 翻译
#: - ``default``    beat 里显式指定的"调度与它创建的工作分队列"
BUSINESS_QUEUES: tuple[str, ...] = (
    "celery",
    "fetch",
    "discovery",
    "scoring",
    "default",
)
