"""
Standalone embedding generation script.

This script is called by celery tasks to generate embeddings WITHOUT
triggering celery/nest_asyncio side effects that break httpx in eager mode.

Usage:
    python scripts/generate_embeddings.py --domain 1
    python scripts/generate_embeddings.py --articles --domain 1
"""
import argparse
import asyncio
import sys
from pathlib import Path

from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from dotenv import load_dotenv
# Load .env from backend directory
env_path = Path(__file__).parent.parent / "backend" / ".env"
load_dotenv(env_path)

from app.db.base import get_db_context
from app.models.domain import Domain
from app.models.article import Article
from app.services.embedding.factory import get_embedding_service
from sqlalchemy import select, update


async def generate_domain_center(domain_id: int):
    """Generate and store center embedding for a domain."""
    async with get_db_context() as db:
        result = await db.execute(select(Domain).where(Domain.id == domain_id))
        domain = result.scalar_one_or_none()
        if not domain:
            print(f"Domain {domain_id} not found")
            return

        # Build text from domain metadata
        keywords = domain.keywords or []
        if isinstance(keywords, dict):
            kw_text = ", ".join(keywords.keys())
        elif isinstance(keywords, list):
            kw_text = ", ".join(keywords)
        else:
            kw_text = ""
        combined_text = " ".join(filter(None, [
            domain.name or "",
            domain.description or "",
            f"Keywords: {kw_text}" if kw_text else ""
        ]))

        print(f"Generating center embedding for: {domain.name}")
        print(f"Text: {combined_text[:80]}...")

    # Generate embedding
    svc = get_embedding_service()
    results = await svc.embed([combined_text])
    embedding = results[0].embedding

    print(f"Embedding dimension: {len(embedding)}")
    print(f"First 3 values: {embedding[:3]}")

    # Save to DB
    async with get_db_context() as db:
        await db.execute(
            update(Domain).where(Domain.id == domain_id).values(embedding=embedding)
        )
        await db.commit()

    print(f"✅ Domain center embedding saved for '{domain.name}' (domain_id={domain_id})")


async def generate_article_embeddings(domain_id: int | None = None):
    """Generate embeddings for all articles without embedding."""
    async with get_db_context() as db:
        query = select(Article).where(Article.embedding.is_(None))
        if domain_id is not None:
            query = query.where(Article.domain_id == domain_id)
        result = await db.execute(query)
        articles = result.scalars().all()

    if not articles:
        print("No articles need embedding")
        return

    print(f"Generating embeddings for {len(articles)} articles...")

    svc = get_embedding_service()
    texts = []
    ids = []
    for article in articles:
        parts = [article.title or "", article.excerpt or "",
                 (article.content or "")[:1000]]
        texts.append(" ".join(filter(None, parts)))
        ids.append(article.id)

    # Batch embed
    all_embeddings = []
    batch_size = 8
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i+batch_size]
        print(f"  Batch {i//batch_size + 1}: embedding {len(batch)} articles...")
        results = await svc.embed(batch)
        for r in results:
            all_embeddings.append(r.embedding)

    # Save to DB
    async with get_db_context() as db:
        for article_id, embedding in zip(ids, all_embeddings, strict=False):
            await db.execute(
                update(Article).where(Article.id == article_id).values(embedding=embedding)
            )
        await db.commit()

    print(f"✅ {len(all_embeddings)} article embeddings saved")


def main():
    parser = argparse.ArgumentParser(description="Generate embeddings")
    parser.add_argument("--domain", type=int, help="Domain ID")
    parser.add_argument("--articles", action="store_true", help="Generate article embeddings")
    args = parser.parse_args()

    if args.domain:
        asyncio.run(generate_domain_center(args.domain))
    if args.articles:
        asyncio.run(generate_article_embeddings(args.domain))


if __name__ == "__main__":
    main()
