"""在指定版本上跑能力探针。

  python ia_run_probe.py <backend_dir> <out.json>

两版必须用**完全相同**的 env(隔离影子库 + 隔离 Redis db),
这样除了代码之外没有任何变量不同。

可用环境变量覆盖默认的隔离目标:
    PROBE_SHADOW_DB      默认 info_aggregator_shadow
    PROBE_REDIS_DB       默认 10(broker/result/ratelimit 依次 11/12/13)
    PROBE_PG_HOST        默认 localhost
    PROBE_PG_PORT        默认 5433
    PROBE_PG_USER        默认 postgres
    PROBE_PG_PASSWORD    默认 postgres
"""
import os
import subprocess
import sys
from pathlib import Path

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

BACKEND = str(Path(sys.argv[1]).resolve())
# 输出也必须绝对化:子进程 cwd 会被设成 BACKEND,相对路径会落到 backend/ 里
OUT = str(Path(sys.argv[2]).resolve())
PROBE = Path(__file__).with_name("ia_probe.py")

shadow_db = os.environ.get("PROBE_SHADOW_DB", "info_aggregator_shadow")
redis_db = os.environ.get("PROBE_REDIS_DB", "10")
pg_host = os.environ.get("PROBE_PG_HOST", "localhost")
pg_port = os.environ.get("PROBE_PG_PORT", "5433")
pg_user = os.environ.get("PROBE_PG_USER", "postgres")
pg_password = os.environ.get("PROBE_PG_PASSWORD", "postgres")
main_db = os.environ.get("PROBE_MAIN_DB", "info_aggregator")

env = os.environ.copy()
default_sample = str(Path(__file__).with_name("sample.json"))
env.update({
    "PROBE_BACKEND": BACKEND,
    "PROBE_MAIN_DSN": (
        f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{main_db}"
    ),
    # 默认使用入库的冻结样本 —— 输入必须跨轮次固定,否则主库一变就不可比
    "PROBE_SAMPLE_FILE": os.environ.get("PROBE_SAMPLE_FILE", default_sample),
    "PYTHONPATH": BACKEND,
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
    "DATABASE_URL": (
        f"postgresql+asyncpg://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{shadow_db}"
    ),
    "REDIS_URL": f"redis://127.0.0.1:6379/{redis_db}",
    "CELERY_BROKER_URL": f"redis://127.0.0.1:6379/{int(redis_db) + 1}",
    "CELERY_RESULT_BACKEND": f"redis://127.0.0.1:6379/{int(redis_db) + 2}",
    "RATE_LIMIT_STORAGE_URL": f"redis://127.0.0.1:6379/{int(redis_db) + 3}",
})

# 清掉影子 Redis 里的 LLM 分数缓存,避免跨版本/跨轮次串味。
# ⚠️ 必须连**探针真正在用的那个 db**(REDIS_URL 里的 db),不能连默认 db 0 ——
#    db 0 是生产库。连错了既误删生产缓存,又导致影子缓存根本没清掉,
#    于是"两轮结果一致"其实只是命中了缓存,什么也证明不了。
import redis  # noqa: E402

_r = redis.Redis.from_url(env["REDIS_URL"], decode_responses=True)
keys = list(_r.scan_iter("llm_score:*"))
if keys:
    _r.delete(*keys)
    print(f"cleared {len(keys)} cached LLM scores in {env['REDIS_URL']}")
else:
    print(f"no cached LLM scores in {env['REDIS_URL']}")
# 顺带清掉当天调用计数,否则每日上限会在第二轮直接拒掉
_counters = list(_r.scan_iter("llm:calls:*"))
if _counters:
    _r.delete(*_counters)
    print(f"cleared {len(_counters)} daily counters in {env['REDIS_URL']}")

res = subprocess.run(
    [sys.executable, str(PROBE), OUT],
    env=env, cwd=BACKEND, capture_output=True, text=True,
    # ⚠️ 必须显式指定 UTF-8:子进程带 PYTHONUTF8=1 输出 UTF-8,
    #    而父进程在中文 Windows 上默认按 cp936 解码 → UnicodeDecodeError。
    #    这正是本项目头号编码陷阱的又一个受害者。
    encoding="utf-8", errors="replace",
)
print(res.stdout[-4000:] if res.stdout else "")
if res.returncode != 0:
    print("STDERR:\n", (res.stderr or "")[-4000:])
sys.exit(res.returncode)
