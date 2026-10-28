#!/usr/bin/env python3
"""Check database connection"""
import asyncio
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).parent
sys.path.insert(0, str(backend_dir))
os.chdir(str(backend_dir))

import dotenv
dotenv.load_dotenv(backend_dir / ".env")

from sqlalchemy.ext.asyncio import AsyncSession
from app.db.base import async_session_maker
from sqlalchemy import text

async def check():
    # Never print the raw DATABASE_URL: it carries the DB password and
    # would end up in logs / screenshots.
    dsn = os.getenv('DATABASE_URL', '')
    print(f"DATABASE_URL: {dsn.split('@')[-1] if '@' in dsn else '<unset>'}")
    async with async_session_maker() as session:
        result = await session.execute(text("SELECT id, name FROM domains LIMIT 5"))
        rows = result.fetchall()
        print(f"Domains: {rows}")
        print(f"Count: {len(rows)}")

if __name__ == "__main__":
    asyncio.run(check())
