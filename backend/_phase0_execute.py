"""
Phase 0 实际执行：PropTech 软删 160 个 source。

旭哥指定保留 12 个（10 个品牌），其余 160 个软删。
- is_active = False
- error_message = '[Phase 0 quarantine 2026-07-01: <reason>]'
- 不删行（保留审计痕迹）

跑前/跑后打印对比。
"""

import asyncio
from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy import select, update, func

from app.db.base import async_session_maker
from app.models import Source, Domain

# ===== 旭哥指定保留的 12 个 source ID（10 个品牌）=====
KEEP_IDS = {
    49: 'Autodesk BIM360 Archives',
    60: '住建部 mohurd.gov.cn',
    102: '深圳大学 BIM 研究所',
    109: '中科院 IoT 物联网',
    119: 'home-touch.cn',
    126: '绿联 digitalDetail',
    140: 'BAIR Berkeley',
    178: '广联达 news',
    181: '深圳大学 BIM VDC',
    187: '清华 CRE 中心',
    188: '普华永道 real-estate',
    196: '合志互联 物联网',
}

# 旭哥已下结论，不做二次 dry-run，直接执行。
# 留个 --dry-run 开关以防意外。
import sys
DRY_RUN = '--execute' not in sys.argv

REASON_TAG = '[Phase 0 quarantine 2026-07-01: '


def classify_reason(url: str) -> tuple[str, str]:
    """返回 (reason_type, reason_detail)。"""
    if not url:
        return ('empty', 'URL 为空')

    parsed = urlparse(url)
    host = (parsed.netloc or '').lower()
    path = parsed.path or ''

    # hostname 黑名单
    hostname_map = {
        'baijiahao.baidu.com': '百家号',
        'blog.csdn.net': 'CSDN blog',
        'mp.weixin.qq.com': '微信公众号',
        'zhuanlan.zhihu.com': '知乎专栏',
        'www.php.cn': 'PHP 中文网教程',
        'blog.51cto.com': '51CTO blog',
        'download.csdn.net': 'CSDN 下载页',
        'my.oschina.net': 'OSChina blog',
        'zhidao.baidu.com': '百度知道',
    }
    for h, name in hostname_map.items():
        if host == h or host.endswith('.' + h):
            return ('hostname', f'{h} ({name})')

    # URL pattern 黑名单
    pattern_map = {
        '/p/': '/p/',
        '/view/': '/view/',
        '/article/': '/article/',
        '/post/': '/post/',
        '/posts/': '/posts/',
        '/blog/': '/blog/',
    }
    for pat, label in pattern_map.items():
        if pat in path:
            return ('pattern', f'path 含 "{label}"')

    return ('unknown', '未命中黑名单')


async def main():
    async with async_session_maker() as session:
        # 找 PropTech
        d = await session.execute(select(Domain).where(Domain.name.like('%PropTech%')))
        proptech = d.scalar_one_or_none()
        if not proptech:
            print('❌ 找不到 PropTech domain')
            return
        print(f'PropTech domain_id = {proptech.id}')

        # BEFORE
        before_total = await session.execute(
            select(func.count(Source.id)).where(Source.domain_id == proptech.id)
        )
        before_active = await session.execute(
            select(func.count(Source.id)).where(
                Source.domain_id == proptech.id, Source.is_active == True
            )
        )
        print(f'\n=== BEFORE ===')
        print(f'  total = {before_total.scalar()}')
        print(f'  active = {before_active.scalar()}')

        # 取出所有 PropTech source
        rows = await session.execute(
            select(Source).where(Source.domain_id == proptech.id).order_by(Source.id)
        )
        all_sources = rows.scalars().all()
        print(f'\n实际取出 {len(all_sources)} 个 PropTech source')

        # 分流 — 旭哥意图：不在 KEEP_IDS 的全部软删
        # reason 优先级: 1) hostname 黑名单 2) URL pattern 黑名单 3) manual_quarantine
        to_quarantine = []  # (source, reason_type, detail)
        keep_list = []
        for src in all_sources:
            if src.id in KEEP_IDS:
                keep_list.append(src)
            else:
                rt, det = classify_reason(src.url)
                if rt == 'unknown':
                    rt, det = ('manual', '不在旭哥保留清单')
                to_quarantine.append((src, rt, det))

        print(f'\n  待软删: {len(to_quarantine)} 个')
        print(f'  保留:   {len(keep_list)} 个 (含 {len(KEEP_IDS)} 个旭哥指定 + 0 个边界)')

        # 展示保留明细（10 行）
        print(f'\n=== 保留清单 ({len(keep_list)} 个) ===')
        for s in sorted(keep_list, key=lambda x: x.id):
            brand = KEEP_IDS.get(s.id, '(未指定品牌)')
            url_short = (s.url or '')[:80]
            print(f'  id={s.id:>3}  {brand:<25}  {url_short}')

        # 展示待软删明细（前 30 + 末尾 5 + hostname Top）
        print(f'\n=== 待软删清单 ({len(to_quarantine)} 个) — 前 30 ===')
        for src, rt, det in to_quarantine[:30]:
            url_short = (src.url or '')[:60]
            print(f'  id={src.id:>3}  [{rt}] {det:<30}  {url_short}')

        print(f'  ... 中间省略 {len(to_quarantine) - 35} 个 ...')

        print(f'\n=== 待软删 — 末尾 5 ===')
        for src, rt, det in to_quarantine[-5:]:
            url_short = (src.url or '')[:60]
            print(f'  id={src.id:>3}  [{rt}] {det:<30}  {url_short}')

        # hostname 分布
        print(f'\n=== 待软删 hostname 分布 ===')
        host_count = {}
        for src, _, _ in to_quarantine:
            host = urlparse(src.url).netloc if src.url else '(no host)'
            host_count[host] = host_count.get(host, 0) + 1
        for h, c in sorted(host_count.items(), key=lambda x: -x[1]):
            print(f'  {c:>3}  {h}')

        if DRY_RUN:
            print(f'\n=== DRY RUN 模式（加 --execute 实际执行） ===')
            return

        # ===== 实际执行 =====
        print(f'\n=== 开始执行 UPDATE ===')
        # TimestampMixin 的 updated_at 是 TIMESTAMP WITHOUT TIME ZONE (per memory)
        now_naive = datetime.now().replace(tzinfo=None)
        affected = 0
        for src, rt, det in to_quarantine:
            # 合并 discovery_metadata（保留原有 + 加 phase0_reason）
            existing_meta = src.discovery_metadata or {}
            if not isinstance(existing_meta, dict):
                existing_meta = {'_legacy': existing_meta}
            new_meta = {
                **existing_meta,
                'phase0_quarantine': {
                    'date': '2026-07-01',
                    'reason_type': rt,
                    'reason_detail': det,
                }
            }
            result = await session.execute(
                update(Source)
                .where(Source.id == src.id)
                .values(
                    is_active=False,
                    status='quarantined',
                    discovery_metadata=new_meta,
                    updated_at=now_naive,
                )
            )
            affected += result.rowcount

        await session.commit()
        print(f'  UPDATE 影响行数 = {affected}')

        # AFTER — 用变量避免 Result 多次 close
        after_total_n = (await session.execute(
            select(func.count(Source.id)).where(Source.domain_id == proptech.id)
        )).scalar()
        after_active_n = (await session.execute(
            select(func.count(Source.id)).where(
                Source.domain_id == proptech.id, Source.is_active == True
            )
        )).scalar()
        after_quarantined_n = (await session.execute(
            select(func.count(Source.id)).where(
                Source.domain_id == proptech.id,
                Source.status == 'quarantined'
            )
        )).scalar()
        print(f'\n=== AFTER ===')
        print(f'  total = {after_total_n} (未变，保留审计痕迹)')
        print(f'  active = {after_active_n} (172 → {after_active_n})')
        print(f'  status=quarantined = {after_quarantined_n}')

        # 健康度快照
        print(f'\n=== PropTech 健康度对比 ===')
        print(f'  软删前: 172 active / 172 total = 100% 噪音')
        ratio = after_active_n / after_total_n * 100 if after_total_n else 0
        print(f'  软删后: {after_active_n} active / {after_total_n} total = {ratio:.1f}% 噪音')


asyncio.run(main())