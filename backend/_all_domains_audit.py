"""Cross-domain source audit - find article-as-source pattern across all 5 domains."""
import asyncio
from sqlalchemy import select, func
from app.db.base import async_session_maker
from app.models.source import Source
from app.models.domain import Domain


# Article-URL patterns (single-blog posts mistaken for sources)
ARTICLE_PATTERNS = [
    '/p/',         # 知乎 zhuanlan
    '/view/',      # 智源 hub
    '/article/',   # generic
    '/post/',      # generic
    '/posts/',     # generic
    '/blog/',      # medium-style
    '/news/',      # could be either - too aggressive, exclude
]


async def main():
    async with async_session_maker() as db:
        domains = (await db.execute(
            select(Domain).order_by(Domain.id)
        )).scalars().all()
        print(f'{"="*72}')
        print(f'{"Domain":35} {"total":>6} {"article-url":>12} {"pct":>6} {"auth=None":>10}')
        print(f'{"="*72}')

        grand_total = 0
        grand_articles = 0
        for d in domains:
            total = (await db.execute(
                select(func.count(Source.id)).where(Source.domain_id == d.id)
            )).scalar()

            # count sources whose url matches article patterns
            article_count = 0
            if total > 0:
                sources = (await db.execute(
                    select(Source.url).where(Source.domain_id == d.id)
                )).scalars().all()
                article_count = sum(
                    1 for u in sources if any(p in u for p in ARTICLE_PATTERNS)
                )

            # authority null count
            auth_null = (await db.execute(
                select(func.count(Source.id)).where(
                    Source.domain_id == d.id,
                    Source.authority_score.is_(None)
                )
            )).scalar()

            pct = (article_count / total * 100) if total else 0
            print(f'{d.name[:35]:35} {total:>6} {article_count:>12} {pct:>5.0f}% {auth_null:>10}')
            grand_total += total
            grand_articles += article_count

        print(f'{"="*72}')
        pct = (grand_articles / grand_total * 100) if grand_total else 0
        print(f'{"TOTAL":35} {grand_total:>6} {grand_articles:>12} {pct:>5.0f}%')

        # By pattern breakdown
        print()
        print('=== article-URL pattern 命中数 (跨所有 domain) ===')
        sources = (await db.execute(
            select(Source.url).where(Source.is_active == True)
        )).scalars().all()
        for pat in ARTICLE_PATTERNS:
            cnt = sum(1 for u in sources if pat in u)
            print(f'  含 "{pat}": {cnt}')

        # Most-common URL hostnames in active sources (so we know which sites are over-represented)
        print()
        print('=== top 10 URL hostnames in active sources (跨所有 domain) ===')
        from urllib.parse import urlparse
        hosts = {}
        for u in sources:
            try:
                h = urlparse(u).netloc
                hosts[h] = hosts.get(h, 0) + 1
            except Exception:
                pass
        for h, c in sorted(hosts.items(), key=lambda x: -x[1])[:15]:
            print(f'  {c:>4}  {h}')


if __name__ == '__main__':
    asyncio.run(main())