#!/usr/bin/env python3
"""初始化PropTech验证领域"""

import asyncio
import sys
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).parent.parent / "backend"
sys.path.insert(0, str(backend_dir))

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import async_session_maker
from app.models.domain import Domain
from app.models.source import Source
from app.services.embedding.factory import get_embedding

PROPTECH_CONFIG = {
    "name": "地产科技化",
    "description": "PropTech - 地产科技化领域，包括智能建筑、物业管理数字化、地产数据分析等",
    "keywords": [
        "PropTech",
        "地产科技",
        "智能建筑",
        "物业管理数字化",
        "地产数据分析",
        "地产SaaS",
        "建筑IoT",
        "智慧园区",
        "房地产科技",
        "商业地产数字化",
        "CRE Tech",
        "智慧社区",
        "楼宇智能化",
        "地产创新",
        "RE Tech",
        "设施管理",
        "空间管理",
        "楼宇经济",
        "绿色建筑",
        "ESG地产",
    ],
    "seed_sources": [
        {
            "name": "PropTech Blog示例",
            "url": "https://example.com/proptech",
            "rss_url": "https://example.com/proptech/feed",
            "source_type": "blog",
            "is_in_seed_whitelist": True,
            "description": "示例PropTech博客",
        },
        {
            "name": "JLL News",
            "url": "https://www.jll.com.cn/news",
            "rss_url": "https://www.jll.com.cn/rss/news",
            "source_type": "news",
            "is_in_seed_whitelist": True,
            "description": "仲量联行中国地产资讯",
        },
        {
            "name": "CBRE Research",
            "url": "https://www.cbre.com/research",
            "rss_url": "https://www.cbre.com/research/rss",
            "source_type": "report",
            "is_in_seed_whitelist": True,
            "description": "CBRE研究报告",
        },
        {
            "name": "明源地产研究院",
            "url": "https://www.mydc.com",
            "source_type": "blog",
            "is_in_seed_whitelist": True,
            "description": "地产数字化研究",
        },
        {
            "name": "克而瑞地产",
            "url": "https://www.cric.com",
            "source_type": "news",
            "is_in_seed_whitelist": True,
            "description": "地产数据和分析",
        },
    ],
}


async def init_proptech() -> None:
    """初始化PropTech领域"""
    async with async_session_maker() as session:
        # Check if domain already exists
        from sqlalchemy import select

        result = await session.execute(
            select(Domain).where(Domain.name == PROPTECH_CONFIG["name"])
        )
        existing_domain = result.scalar_one_or_none()

        if existing_domain:
            print(f"⚠ 领域 '{PROPTECH_CONFIG['name']}' 已存在 (ID: {existing_domain.id})")
            print("如需重新初始化，请先删除现有领域:")
            print(f"  DELETE FROM domains WHERE id = {existing_domain.id};")
            return

        # 1. 创建领域
        domain = Domain(
            name=PROPTECH_CONFIG["name"],
            description=PROPTECH_CONFIG["description"],
            keywords={"keywords": PROPTECH_CONFIG["keywords"]},
            status="active",
        )
        session.add(domain)
        await session.flush()

        # 2. 计算领域中心向量
        print("📊 正在计算领域嵌入向量...")
        embedding_service = get_embedding()
        keywords_text = " ".join(PROPTECH_CONFIG["keywords"])
        embedding = await embedding_service.encode(keywords_text)
        domain.embedding = embedding.tolist()

        # 3. 添加种子信源
        print("📝 添加种子信源...")
        for source_data in PROPTECH_CONFIG["seed_sources"]:
            # Extract fields that don't exist in Source model
            is_in_seed_whitelist = source_data.pop("is_in_seed_whitelist", False)
            description = source_data.pop("description", None)

            source = Source(
                domain_id=domain.id,
                **source_data,
                discovery_method="seed",
                discovery_metadata={
                    "is_in_seed_whitelist": is_in_seed_whitelist,
                    "description": description,
                },
                discovery_confidence=1.0,
                status="pending",
            )
            session.add(source)

        await session.commit()

        print(f"\n✅ 初始化完成!")
        print(f"✓ 创建领域: {domain.name} (ID: {domain.id})")
        print(f"✓ 关键词: {len(PROPTECH_CONFIG['keywords'])}个")
        print(f"✓ 种子信源: {len(PROPTECH_CONFIG['seed_sources'])}个")
        print("\n📋 下一步操作:")
        print("1. 运行信源发现:")
        print("   docker-compose exec backend python -m app.tasks.discovery_tasks discover_sources_task")
        print("\n2. 启动内容采集:")
        print("   docker-compose exec backend python -m app.tasks.fetch_tasks schedule_fetch_task")
        print("\n3. 等待文章采集完成后运行评分:")
        print("   docker-compose exec backend python -m app.tasks.quality_scorer score_daily_articles")
        print("\n4. 查看前端界面:")
        print("   打开浏览器访问 http://localhost:3000")


if __name__ == "__main__":
    try:
        asyncio.run(init_proptech())
    except Exception as e:
        print(f"❌ 初始化失败: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
