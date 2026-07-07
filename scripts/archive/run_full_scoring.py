"""
Standalone scoring workflow using embedding-based Stage 1.
Runs the complete pipeline: Stage1 → Stage2 → Aggregate → Top20
"""
import os, sys, asyncio, json, math
sys.path.insert(0, r'F:\学习\opensearch\info-aggregator\backend')

from dotenv import load_dotenv
load_dotenv(r'F:\学习\opensearch\info-aggregator\backend\.env')

from app.db.base import get_db_context
from app.models.article import Article
from app.models.domain import Domain
from app.schemas.article import ArticleResponse
from sqlalchemy import select, text
from datetime import datetime, timedelta


def cosine_similarity(a, b):
    if a is None or b is None or len(a) != len(b):
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    norm_a = math.sqrt(sum(float(x) * float(x) for x in a))
    norm_b = math.sqrt(sum(float(y) * float(y) for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def run_scoring_workflow(domain_id: int, date_str: str = None):
    if not date_str:
        date_str = datetime.now().strftime('%Y-%m-%d')

    print(f'=== Scoring workflow: domain={domain_id}, date={date_str} ===')

    async with get_db_context() as db:
        # Get domain
        result = await db.execute(select(Domain).where(Domain.id == domain_id))
        domain = result.scalar_one_or_none()
        if not domain:
            print(f'Domain {domain_id} not found')
            return

        domain_embedding = domain.embedding
        has_embedding = domain_embedding is not None
        print(f'Domain: {domain.name} (embedding: {"✅" if has_embedding else "❌"})')

        # Get articles
        from app.models.article import Article
        query = select(Article).where(
            Article.domain_id == domain_id,
            Article.is_deleted == False,
            Article.embedding.isnot(None),  # Only articles with embeddings
        )
        result = await db.execute(query)
        articles = result.scalars().all()

    print(f'Found {len(articles)} articles')

    # Stage 1: Embedding-based scoring
    print(f'\n=== Stage 1: Embedding-based scoring ===')
    stage1_scores = []
    embedding_used_count = 0

    for article in articles:
        embedding_relevance = 0.5  # default
        confidence = 'fallback_keyword'

        art_emb = article.embedding
        if art_emb is not None and has_embedding:
            cos_sim = cosine_similarity(art_emb, domain_embedding)
            embedding_relevance = (cos_sim + 1.0) / 2.0  # normalize [-1,1] → [0,1]
            if cos_sim < 0.3:
                embedding_relevance *= 0.5  # penalty
            confidence = f'embedding_cos={cos_sim:.4f}'
            embedding_used_count += 1

        # Timeliness score (newer = better)
        now = datetime.utcnow()
        age_hours = (now - article.published_at.replace(tzinfo=None)).total_seconds() / 3600
        timeliness = max(0, 1 - age_hours / 168)  # 7 days = 0

        # Importance (dummy for now)
        importance = 0.5

        # Weighted score (Section 6.2)
        weights = {'relevance': 0.40, 'timeliness': 0.30, 'importance': 0.30}
        total = (embedding_relevance * weights['relevance'] +
                 timeliness * weights['timeliness'] +
                 importance * weights['importance'])

        stage1_scores.append({
            'article_id': article.id,
            'title': article.title,
            'score': round(total, 4),
            'embedding_relevance': round(embedding_relevance, 4),
            'timeliness': round(timeliness, 4),
            'importance': importance,
            'confidence': confidence,
        })

    # Sort by score
    stage1_scores.sort(key=lambda x: x['score'], reverse=True)

    print(f'Embedding used for {embedding_used_count}/{len(articles)} articles')
    print(f'\nTop 5 by Stage 1:')
    for s in stage1_scores[:5]:
        print(f'  {s["score"]:.4f} | {s["confidence"]} | {s["title"][:60]}')

    # Save Stage 1 scores to article_scores table
    print(f'\n=== Saving Stage 1 scores to DB... ===')
    async with get_db_context() as db:
        for s in stage1_scores:
            # Check if score record exists
            existing = await db.execute(
                text("SELECT id FROM article_scores WHERE article_id = :aid AND stage = 'stage1' AND date = :dt"),
                {'aid': s['article_id'], 'dt': date_str}
            )
            if existing.scalar_one_or_none():
                await db.execute(
                    text("""
                        UPDATE article_scores SET score = :score, metadata = :meta, updated_at = NOW()
                        WHERE article_id = :aid AND stage = 'stage1' AND date = :dt
                    """),
                    {'score': s['score'], 'meta': json.dumps({
                        'embedding_relevance': s['embedding_relevance'],
                        'timeliness': s['timeliness'],
                        'importance': s['importance'],
                        'confidence': s['confidence'],
                    }), 'aid': s['article_id'], 'dt': date_str}
                )
            else:
                await db.execute(
                    text("""
                        INSERT INTO article_scores (article_id, domain_id, stage, score, date, metadata)
                        VALUES (:aid, :did, 'stage1', :score, :dt, :meta)
                    """),
                    {'aid': s['article_id'], 'did': domain_id, 'score': s['score'],
                     'dt': date_str, 'meta': json.dumps({
                         'embedding_relevance': s['embedding_relevance'],
                         'timeliness': s['timeliness'],
                         'importance': s['importance'],
                         'confidence': s['confidence'],
                     })}
                )
        await db.commit()
    print('✅ Stage 1 scores saved')

    # Stage 2: LLM scoring (using DeepSeek)
    print(f'\n=== Stage 2: LLM scoring (top candidates) ===')
    candidates = stage1_scores[:20]  # Top 20 for LLM

    import requests
    SCORING_API_KEY = os.getenv('SCORING_API_KEY', '')

    stage2_scores = []
    for idx, candidate in enumerate(candidates):
        print(f'  [{idx+1}/20] LLM scoring: {candidate["title"][:50]}...', flush=True)
        article_id = candidate['article_id']

        # Get article content
        async with get_db_context() as db:
            result = await db.execute(select(Article).where(Article.id == article_id))
            article = result.scalar_one()

        prompt = f"""Evaluate this article's relevance to {domain.name} ({domain.description}).
Score from 0.0 (completely irrelevant) to 1.0 (highly relevant).

TITLE: {article.title or ''}
EXCERPT: {article.excerpt or ''}
CONTENT: {(article.content or '')[:2000]}

Return ONLY a JSON object: {{"llm_score": 0.XX, "reason": "brief explanation"}}"""

        try:
            resp = requests.post(
                'https://api.deepseek.com/v1/chat/completions',
                headers={'Authorization': f'Bearer {SCORING_API_KEY}', 'Content-Type': 'application/json'},
                json={'model': 'deepseek-chat', 'messages': [{'role': 'user', 'content': prompt}], 'temperature': 0.3, 'max_tokens': 200},
                timeout=30,
                proxies={'http': None, 'https': None},
            )
            resp_data = resp.json()
            content = resp_data['choices'][0]['message']['content']
            # Parse JSON from response
            llm_result = json.loads(content)
            llm_score = llm_result.get('llm_score', 0.5)
            print(f'    LLM score: {llm_score:.4f}')
        except Exception as e:
            print(f'    LLM error: {e}')
            llm_score = candidate['score']

        stage2_scores.append({
            'article_id': article_id,
            'score': round(llm_score, 4),
            'stage1_score': candidate['score'],
            'reason': '',
        })

        # Save Stage 2 score
        async with get_db_context() as db:
            existing = await db.execute(
                text("SELECT id FROM article_scores WHERE article_id = :aid AND stage = 'stage2' AND date = :dt"),
                {'aid': article_id, 'dt': date_str}
            )
            if existing.scalar_one_or_none():
                await db.execute(
                    text("UPDATE article_scores SET score = :score, metadata = :meta, updated_at = NOW() WHERE article_id = :aid AND stage = 'stage2' AND date = :dt"),
                    {'score': llm_score, 'meta': json.dumps({'stage1_score': candidate['score']}), 'aid': article_id, 'dt': date_str}
                )
            else:
                await db.execute(
                    text("INSERT INTO article_scores (article_id, domain_id, stage, score, date, metadata) VALUES (:aid, :did, 'stage2', :score, :dt, :meta)"),
                    {'aid': article_id, 'did': domain_id, 'score': llm_score, 'dt': date_str, 'meta': json.dumps({'stage1_score': candidate['score']})}
                )
            await db.commit()

    print('✅ Stage 2 scores saved')

    # Generate Top20
    print(f'\n=== Generating Top20 ===')
    all_scored = []
    for s in stage1_scores:
        s2 = next((x for x in stage2_scores if x['article_id'] == s['article_id']), None)
        combined = s2['score'] if s2 else s['score']
        all_scored.append({
            'article_id': s['article_id'],
            'title': s['title'],
            'stage1_score': s['score'],
            'stage2_score': s2['score'] if s2 else None,
            'combined_score': round(combined, 4),
        })

    all_scored.sort(key=lambda x: x['combined_score'], reverse=True)
    top20 = all_scored[:20]

    print(f'\nTop 20:')
    for i, s in enumerate(top20, 1):
        print(f'  {i:2d}. {s["combined_score"]:.4f} | {s["title"][:60]}')

    # Save Top20
    async with get_db_context() as db:
        # Remove old Top20 for this domain/date
        await db.execute(
            text("DELETE FROM top20_articles WHERE domain_id = :did AND date = :dt"),
            {'did': domain_id, 'dt': date_str}
        )
        # Insert new Top20
        for rank, s in enumerate(top20, 1):
            await db.execute(
                text("""
                    INSERT INTO top20_articles (domain_id, article_id, rank, combined_score, date)
                    VALUES (:did, :aid, :rank, :score, :dt)
                """),
                {'did': domain_id, 'aid': s['article_id'], 'rank': rank,
                 'score': s['combined_score'], 'dt': date_str}
            )
        await db.commit()

    print(f'\n✅ Top20 saved!')
    print(f'=== Workflow complete ===')


if __name__ == '__main__':
    asyncio.run(run_scoring_workflow(domain_id=1, date_str='2026-06-25'))
