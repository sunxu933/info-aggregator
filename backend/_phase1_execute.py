"""
Phase 1 (D-class): 给 12 个旭哥保留的 source 跑 AuthorityEvaluator, 填 4 个字段,
并把 status 改为 'whitelisted'。

设计:
- 默认 dry-run, --execute 才真写
- 4 字段写入:
    1. authority_score       (0-100)
    2. authority_samples     (++)
    3. authority_confidence  (0-1, 累计递增)
    4. status = 'whitelisted' (代替 is_whitelisted 字段 — 旭哥拍板, 零迁移)
- 审计: discovery_metadata.phase1_authority 记录执行时间 + evaluator 版本
- 4 字段写入后, 再 commit + flush
- 任何一 source 失败, log error 但不中断其他 source
- SEED_WHITELIST 已扩展 10 个品牌根域 (AuthorityEvaluator module-level)

执行:
    python _phase1_execute.py             # dry-run, 只 print
    python _phase1_execute.py --execute   # 真改 DB
"""
import asyncio
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.base import async_session_maker
from app.models.source import Source
from app.utils.logger import get_logger

# 绕过 app.services.source_management.evaluators.__init__ 的 import chain
# (它会触发 influence_evaluator / originality_evaluator, 缺 networkx)
# 直接 import authority_evaluator.py 文件
_AE_PATH = Path(__file__).parent / "app" / "services" / "source_management" / "evaluators" / "authority_evaluator.py"
_spec = importlib.util.spec_from_file_location("authority_evaluator", _AE_PATH)
assert _spec and _spec.loader
_ae_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ae_mod)
AuthorityEvaluator = _ae_mod.AuthorityEvaluator

logger = get_logger(__name__)

# 12 个旭哥保留的 source (Phase 0 留下来的, 10 个品牌)
KEEP_IDS = [49, 60, 102, 109, 119, 126, 140, 178, 181, 187, 188, 196]

DRY_RUN = "--execute" not in sys.argv

EVAL_VERSION = "v1 (2026-07-01: 10 品牌白名单扩展 + RDAP/httpx/bs4 真实探测)"


async def main() -> None:
    print("=" * 80)
    print(f"Phase 1 AuthorityEvaluator Executor — {'DRY-RUN' if DRY_RUN else 'EXECUTING'}")
    print(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"目标: {len(KEEP_IDS)} 个 source (KEEP_IDS)")
    print(f"Evaluator: {EVAL_VERSION}")
    print("=" * 80)

    async with async_session_maker() as session:
        # 1) 拉 12 个 source
        result = await session.execute(
            select(Source)
            .where(Source.id.in_(KEEP_IDS))
            .order_by(Source.id)
        )
        sources = list(result.scalars().all())
        if len(sources) != len(KEEP_IDS):
            found_ids = {s.id for s in sources}
            missing = set(KEEP_IDS) - found_ids
            print(f"⚠️  警告: 找不到 source IDs: {missing}")
        print(f"\n拉到 {len(sources)} 个 source, 准备评估...\n")

        # 2) 实例化 evaluator (复用 HTTP client)
        evaluator = AuthorityEvaluator(db_session=session)

        # 3) 逐个评估
        updated_rows: list[tuple[Source, float, int, float]] = []
        for source in sources:
            try:
                old_score = source.authority_score
                old_samples = source.authority_samples

                # force=True: 跳过 7d 缓存, 强制重算
                updated = await evaluator.update_source_authority(source, force=True)

                # status 改成 'whitelisted' (Phase 0 时是 'active', Phase 1 升级)
                updated.status = "whitelisted"

                # 审计: discovery_metadata.phase1_authority
                existing_meta = updated.discovery_metadata or {}
                updated.discovery_metadata = {
                    **existing_meta,
                    "phase1_authority": {
                        "date": datetime.now().strftime("%Y-%m-%d"),
                        "evaluator_version": EVAL_VERSION,
                        "old_score": old_score,
                        "new_score": updated.authority_score,
                        "old_samples": old_samples,
                        "new_samples": updated.authority_samples,
                    },
                }

                # updated_at 必须 naive datetime (PostgreSQL TIMESTAMP WITHOUT TIME ZONE)
                updated.updated_at = datetime.now().replace(tzinfo=None)

                updated_rows.append(
                    (
                        updated,
                        old_score if old_score is not None else 0.0,
                        old_samples,
                        # 先用新 score 临时占位, commit 后再验证
                        updated.authority_score if updated.authority_score else 0.0,
                    )
                )
            except Exception as e:
                logger.error(f"source {source.id} 评估失败: {e}")
                print(f"   ✗ source {source.id} ({source.name[:30]}): 评估失败 — {e}")
                continue

        await evaluator.close()

        # 4) dry-run: print 结果不 commit
        if DRY_RUN:
            print("\n" + "=" * 80)
            print("DRY-RUN 结果 (未 commit, 可重新跑):")
            print("=" * 80)
            print(
                f"{'ID':<5} {'Name':<32} {'OldScore':<10} {'NewScore':<10} "
                f"{'OldSamples':<12} {'NewSamples':<12} {'Confidence':<12} URL"
            )
            print("-" * 140)
            for source, old_s, old_samp, new_s in updated_rows:
                print(
                    f"{source.id:<5} {source.name[:30]:<32} "
                    f"{old_s:<10.2f} {source.authority_score:<10.2f} "
                    f"{old_samp:<12} {source.authority_samples:<12} "
                    f"{source.authority_confidence:<12.4f} {source.url[:50]}"
                )
            print(f"\n  待 commit: {len(updated_rows)} 个 source")
            print("  确认无问题后加 --execute 重跑")
            # rollback 显式清理
            await session.rollback()
            return

        # 5) 真 commit
        try:
            await session.commit()
            print("\n" + "=" * 80)
            print("✓ EXECUTE 完成, 已 commit")
            print("=" * 80)
            print(
                f"{'ID':<5} {'Name':<32} {'NewScore':<10} {'Samples':<10} {'Conf':<8} {'Status':<13}"
            )
            print("-" * 100)
            for source, _, _, _ in updated_rows:
                print(
                    f"{source.id:<5} {source.name[:30]:<32} "
                    f"{source.authority_score:<10.2f} {source.authority_samples:<10} "
                    f"{source.authority_confidence:<8.4f} {source.status:<13}"
                )
            print(f"\n  共 {len(updated_rows)} 个 source 已更新 (score + status='whitelisted')")
        except SQLAlchemyError as e:
            await session.rollback()
            print(f"\n✗ commit 失败, 已 rollback: {e}")
            raise


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n用户中断")
    except Exception as e:
        logger.exception("Phase 1 执行失败")
        print(f"\n✗ 失败: {e}")
        sys.exit(1)
