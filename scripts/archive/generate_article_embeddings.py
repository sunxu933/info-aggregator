"""Generate article embeddings - one-shot inline"""
import os, sys, asyncio
sys.path.insert(0, r'F:\学习\opensearch\info-aggregator\backend')

from dotenv import load_dotenv
load_dotenv(r'F:\学习\opensearch\info-aggregator\backend\.env')

from app.services.embedding.factory import get_embedding_service
from app.db.base import get_db_context
from app.models.article import Article
from sqlalchemy import select, update


async def main():
    svc = get_embedding_service()
    print(f'Provider: {type(svc).__name__}')

    # Get articles without embedding
    async with get_db_context() as db:
        query = select(Article).where(
            Article.embedding.is_(None),
            Article.is_duplicate == False,
            Article.is_deleted == False,
            Article.domain_id == 1,
        )
        result = await db.execute(query)
        articles = result.scalars().all()

    if not articles:
        print('No articles need embedding')
        return

    print(f'Found {len(articles)} articles without embedding')

    # Step 2: generate embeddings (synchronous - outside DB session)
    texts = []
    ids = []
    for a in articles:
        parts = [a.title or '', a.excerpt or '', (a.content or '')[:1000]]
        texts.append(' '.join(filter(None, parts)))
        ids.append(a.id)

    print(f'Generating embeddings for {len(texts)} articles...')

    all_embeddings = []
    batch_size = 8
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i+batch_size]
        batch_ids = ids[i:i+batch_size]
        print(f'  Batch {i//batch_size + 1}/{(len(texts)+batch_size-1)//batch_size}: {len(batch)} articles...', flush=True)
        try:
            results = svc._sync_embed(batch)
            all_embeddings.extend(zip(batch_ids, (r.embedding for r in results)))
        except Exception as e:
            print(f'  Batch failed: {e}', flush=True)
            raise

    # Step 3: save all embeddings to DB
    async with get_db_context() as db:
        for article_id, embedding_vector in all_embeddings:
            await db.execute(
                update(Article).where(Article.id == article_id).values(embedding=list(embedding_vector))
            )
        await db.commit()

    print(f'✅ {len(all_embeddings)} article embeddings saved!')


asyncio.run(main())
