"""
Phase 0 dry-run: 找出 PropTech 领域待软删的 article-as-source URLs.

不动 DB. 只输出清单 + 统计.

黑名单两层:
1. hostname 黑名单 (高效一刀切)
2. URL pattern 黑名单 (兜底)

软删策略: is_active=False + 加注释 (不真 DELETE)
"""
import asyncio
from urllib.parse import urlparse
from sqlalchemy import select, update
from app.db.base import async_session_maker
from app.models.source import Source
from app.models.domain import Domain

# Layer 1: hostname 黑名单 (整站都是内容平台, 直接一刀切)
HOSTNAME_BLACKLIST = {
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

# Layer 2: URL pattern 黑名单 (path 命中就算文章页)
URL_PATTERN_BLACKLIST = [
    '/p/',          # 知乎专栏 / 简书等
    '/view/',       # baai hub / 通用 view 路由
    '/article/',    # 通用 article 路由
    '/post/',       # 通用 post 路由
    '/posts/',      # 通用 posts 路由
    '/blog/',       # 个人 blog (通常非 source)
]


def classify_reason(url: str) -> tuple[str, str]:
    """返回 (reason_type, reason_detail). reason_type 是 'hostname' 或 'pattern' 或 None."""
    if not url:
        return (None, '')
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()

    # Layer 1: hostname
    for blocked_host, desc in HOSTNAME_BLACKLIST.items():
        if host == blocked_host or host.endswith('.' + blocked_host):
            return ('hostname', f'{blocked_host} ({desc})')

    # Layer 2: URL pattern
    for pattern in URL_PATTERN_BLACKLIST:
        if pattern in path:
            return ('pattern', f'path 含 "{pattern}"')

    return (None, '')


async def main():
    async with async_session_maker() as db:
        # 找 PropTech domain
        proptech = (await db.execute(
            select(Domain).where(Domain.name.like('%PropTech%'))
        )).scalars().first()

        if not proptech:
            print("ERROR: PropTech domain not found")
            return

        print(f"Domain: {proptech.name} (id={proptech.id})\n")

        # 拉所有 active sources
        sources = (await db.execute(
            select(Source)
            .where(Source.domain_id == proptech.id)
            .where(Source.is_active == True)
            .order_by(Source.id)
        )).scalars().all()

        print(f"Active sources in PropTech: {len(sources)}\n")

        # 分类
        to_quarantine = []
        clean = []
        for s in sources:
            reason_type, reason_detail = classify_reason(s.url)
            if reason_type:
                to_quarantine.append((s, reason_type, reason_detail))
            else:
                clean.append(s)

        # 输出待删清单
        print(f"=== 待软删清单 (is_active=False) ===\n")
        print(f"{'id':>5}  {'reason':>10}  {'name':<35}  url")
        print('-' * 120)

        by_reason = {'hostname': [], 'pattern': []}
        for s, reason_type, reason_detail in to_quarantine:
            by_reason[reason_type].append(s)
            name_short = (s.name or '')[:33]
            url_short = (s.url or '')[:80]
            print(f"{s.id:>5}  {reason_type:>10}  {name_short:<35}  {url_short}")

        print()
        print(f"=== 统计 ===")
        print(f"  hostname 命中: {len(by_reason['hostname'])} 个")
        print(f"  pattern 命中: {len(by_reason['pattern'])} 个")
        print(f"  总待软删: {len(to_quarantine)} 个")
        print(f"  保留活跃: {len(clean)} 个")
        print(f"  清理比例: {len(to_quarantine)/len(sources)*100:.1f}%")

        # hostname 命中 Top 列表
        print(f"\n=== hostname 命中 Top (待清) ===")
        host_count = {}
        for source, _, _ in to_quarantine:
            host = urlparse(source.url).netloc if source.url else None
            host = host or '(no host)'
            host_count[host] = host_count.get(host, 0) + 1
        for host, count in sorted(host_count.items(), key=lambda x: -x[1]):
            print(f"  {count:>3}  {host}")

        # 保留的 source hostname Top (让旭哥确认剩下的真的是资讯源)
        print(f"\n=== 保留的 source hostname Top (44 个) ===")
        keep_host_count = {}
        for source in clean:
            host = urlparse(source.url).netloc if source.url else None
            host = host or '(no host)'
            keep_host_count[host] = keep_host_count.get(host, 0) + 1
        for host, count in sorted(keep_host_count.items(), key=lambda x: -x[1]):
            print(f"  {count:>3}  {host}")

        # 保留的 source 明细
        print(f"\n=== 保留的 source 明细 ===")
        for s in clean:
            url_short = (s.url or '')[:80]
            print(f"  id={s.id:>3}  {(s.name or '')[:40]:<40}  {url_short}")

        # 写到磁盘
        output_path = '/tmp/phase0_quarantine.txt'
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(f"# Phase 0 dry-run 结果 (PropTech)\n")
            f.write(f"# total={len(sources)}, to_quarantine={len(to_quarantine)}, keep={len(clean)}\n\n")
            f.write(f"## 待软删清单 ({len(to_quarantine)} 个)\n")
            for source, rt, rd in to_quarantine:
                f.write(f"{source.id}\t{rt}\t{rd}\t{source.name or ''}\t{source.url or ''}\n")
            f.write(f"\n## 保留清单 ({len(clean)} 个)\n")
            for s in clean:
                f.write(f"{s.id}\t{s.name or ''}\t{s.url or ''}\n")
        print(f"\n完整清单已写入: {output_path}")


if __name__ == '__main__':
    asyncio.run(main())