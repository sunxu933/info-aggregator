"""
Standalone scoring workflow using embedding-based Stage 1.
Saves scores directly into Article model fields.
"""
import os, sys, asyncio, json, math
sys.path.insert(0, r'F:\学习\opensearch\info-aggregator\backend')

from dotenv import load_dotenv
load_dotenv(r'F:\学习\opensearch\info-aggregator\backend\.env')

from app.db.base import get_db_context
from app.models.article import Article
from app.models.domain import Domain
from sqlalchemy import select


def cosine_similarity(a, b):
    if a is None or b is None or len(a) != len(b):
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    norm_a = math.sqrt(sum(float(x) * float(x) for x in a))
    norm_b = math.sqrt(sum(float(y) * float(y) for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def main():
    domain_id = 1
    print(f'=== Scoring workflow: domain={domain_id} ===')

    async with get_db_context() as db:
        # Get domain
        result = await db.execute(select(Domain).where(Domain.id == domain_id))
        domain = result.scalar_one_or_none()
        domain_embedding = domain.embedding if domain else None
        has_emb = domain_embedding is not None
        print(f'Domain: {domain.name} (embedding: {"✅" if has_emb else "❌"})')

        # Get articles with embeddings
        result = await db.execute(
            select(Article).where(
                Article.domain_id == domain_id,
                Article.is_deleted == False,
                Article.embedding.isnot(None),
            )
        )
        articles = result.scalars().all()

    print(f'Found {len(articles)} articles with embeddings')

    # Stage 1: Embedding-based scoring
    print(f'\n=== Stage 1: Embedding-based scoring ===')
    embedding_used_count = 0

    for article in articles:
        art_emb = article.embedding
        if art_emb is not None and domain_embedding is not None:
            cos_sim = cosine_similarity(art_emb, domain_embedding)
            embedding_relevance = (cos_sim + 1.0) / 2.0  # normalize [-1,1] → [0,1]
            if cos_sim < 0.3:
                embedding_relevance *= 0.5  # penalty
            embedding_used_count += 1
        else:
            embedding_relevance = 0.5

        # Timeliness score
        from datetime import datetime, timezone, timedelta
        now = datetime.utcnow()
        pub = article.published_at
        if pub.tzinfo is not None:
            pub = pub.replace(tzinfo=None)
        age_hours = (now - pub).total_seconds() / 3600
        timeliness = max(0, 1 - age_hours / 168)  # 7 days = 0

        importance = 0.5

        # Weighted score
        weights = {'relevance': 0.40, 'timeliness': 0.30, 'importance': 0.30}
        total = (embedding_relevance * weights['relevance'] +
                 timeliness * weights['timeliness'] +
                 importance * weights['importance'])

        # Save to article fields
        article.p1_relevance_score = embedding_relevance
        article.p1_timeliness_score = timeliness
        article.p1_importance_score = importance
        article.p1_raw_score = round(total, 4)

    print(f'Embedding used for {embedding_used_count}/{len(articles)} articles')

    # Sort and show top 5
    articles_sorted = sorted(articles, key=lambda a: a.p1_raw_score or 0, reverse=True)
    print(f'\nTop 5 by Stage 1:')
    for a in articles_sorted[:5]:
        print(f'  {a.p1_raw_score:.4f} (cos={a.p1_relevance_score:.4f}) | {a.title[:60]}')

    # Commit Stage 1
    async with get_db_context() as db:
        for a in articles:
            await db.merge(a)
        await db.commit()
    print('✅ Stage 1 scores saved')

    # Stage 2: LLM scoring (top 20 candidates)
    print(f'\n=== Stage 2: LLM scoring ===')
    import requests
    SCORING_API_KEY = os.getenv('SCORING_API_KEY', '')

    candidates = articles_sorted[:20]
    for idx, article in enumerate(candidates):
        print(f'  [{idx+1}/20] {article.title[:50]}...', flush=True)

        prompt = f"""You are a content relevance judge for a PropTech (property technology) news aggregator.
Evaluate how relevant this article is to the domain "{domain.name}" - which covers {domain.description}.

Scoring criteria:
- 0.8 - 1.0: Directly about property technology, real estate tech startups, AI in real estate, PropTech innovation
- 0.5 - 0.7: About real estate/housing market trends, mortgage rates, housing policy (indirectly relevant)
- 0.2 - 0.4: Tangentially related (finance, construction, urban planning)
- 0.0 - 0.1: Not relevant to real estate or property at all

TITLE: {article.title or ''}
EXCERPT: {article.excerpt or ''}
CONTENT: {(article.content or '')[:2000]}

Return ONLY valid JSON: {{"llm_score": 0.XX, "reason": "one sentence explanation"}}"""

        try:
            resp = requests.post(
                'https://api.deepseek.com/v1/chat/completions',
                headers={'Authorization': f'Bearer {SCORING_API_KEY}', 'Content-Type': 'application/json'},
                json={'model': 'deepseek-v4-pro', 'messages': [{'role': 'user', 'content': prompt}], 'temperature': 0.3, 'max_tokens': 1000},
                timeout=30,
                proxies={'http': None, 'https': None},
            )
            content = resp.json()['choices'][0]['message']['content']
            llm_result = json.loads(content)
            llm_score = llm_result.get('llm_score', 0.5)
            print(f'    LLM score: {llm_score:.4f}', flush=True)
        except Exception as e:
            print(f'    LLM error: {e}', flush=True)
            llm_score = article.p1_raw_score or 0.5

        article.p2_raw_score = round(llm_score, 4)

    # Commit Stage 2
    async with get_db_context() as db:
        for a in candidates:
            await db.merge(a)
        await db.commit()
    print('✅ Stage 2 scores saved')

    # Generate Top20
    print(f'\n=== Generating Top20 ===')
    all_scored = []
    for article in articles_sorted:
        combined = article.p2_raw_score if article.p2_raw_score is not None else (article.p1_raw_score or 0)
        all_scored.append((article, combined))

    all_scored.sort(key=lambda x: x[1], reverse=True)
    top20 = all_scored[:20]

    print(f'\nTop 20:')
    for i, (a, s) in enumerate(top20, 1):
        print(f'  {i:2d}. {s:.4f} | {a.title[:60]}')

    # Save Top20
    async with get_db_context() as db:
        for rank, (article, combined_score) in enumerate(top20, 1):
            result = await db.execute(select(Article).where(Article.id == article.id))
            a = result.scalar_one()
            a.is_top20 = True
            a.daily_rank = rank
            a.final_rank_score = combined_score
        await db.commit()
    print(f'✅ Top20 saved!')

    # Summary
    print(f'\n=== Final Top 5 ===')
    for i, (a, s) in enumerate(top20[:5], 1):
        print(f'  {i}. Score={s:.4f} | {a.title}')

    print(f'\n=== Workflow complete ===')


if __name__ == '__main__':
    asyncio.run(main())
