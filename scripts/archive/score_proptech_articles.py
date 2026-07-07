"""
PropTech领域文章相关性评分脚本

使用增强版评分算法：
1. 关键词加权匹配
2. PropTech语义关联检查
3. 领域门槛惩罚
"""
import asyncio
import asyncpg
import json
from datetime import datetime

# PropTech核心概念关联词（包含中英文）
# 注意：分为两类 - 真正的PropTech科技 vs 普通房产新闻
PROPTECH_TECH_GROUPS = {
    # 真正的PropTech技术 - 高权重
    "地产科技": ["PropTech", "proptech", "PropTech", "房产科技", "地产科技", "property technology", "proptech startup"],
    "智慧空间": ["智能家居", "智慧楼宇", "智慧社区", "智慧园区", "全屋智能", "智能门锁", "智能安防", "智能照明", "homekit", "米家", "鸿蒙", "smart home system", "building automation"],
    "物联网AI": ["物联网", "IoT", "iot", "智能硬件", "传感器", "zigbee", "z-wave", "Matter协议", "edge computing", "connected device"],
    "BIM与数字化": ["BIM", "bim", "数字孪生", "智慧工地", "智慧消防", "能耗管理", "智能抄表", "digital twin", "3D modeling"],
    "机器人服务": ["建筑机器人", "巡检机器人", "清洁机器人", "配送机器人", "服务机器人", "construction robot", "inspection robot", "drone scanning"],
    "AI房产应用": ["AI listing", "AI valuation", "AI mortgage", "algorithmic pricing", "machine learning real estate", "AI home search", "predictive analytics"],
    "虚拟现实": ["virtual tour", "3D tour", "VR tour", "metaverse real estate", "augmented reality home", "immersive viewing"],
    "智能建筑": ["smart building", "intelligent building", "building management system", "HVAC automation", "energy efficient", "LEED certified"],
}

# 普通房产新闻 - 低权重或惩罚
REALESTATE_NEWS_GROUPS = {
    "房产买卖": ["housing market", "home price", "mortgage rate", "real estate market", "home sales", "buyer's market", "seller's market"],
    "租金报告": ["rent report", "rental market", "affordable housing", "landlord", "tenant", "lease rate"],
    "房产数据": ["zillow", "redfin", "compass", "opendoor", "listing", "housing starts", "existing home sales"],
}

# 离题惩罚关键词
OFF_TOPIC_INDICATORS = {
    "通用AI": ["ChatGPT", "GPT-4", "OpenAI", "大语言模型", "LLM", "AI聊天", "AI写作", "AI绘画", "artificial general intelligence", "AGI"],
    "电商消费": ["双十一", "618", "直播带货", "网红", "抖音带货", "shopping", "e-commerce", "Amazon Prime", "retail sale"],
    "游戏娱乐": ["游戏", "电竞", "王者荣耀", "吃鸡", "原神", "gaming", "esports", "video game", "PlayStation", "Xbox"],
    "汽车科技": ["汽车", "电动车", "新能源车", "自动驾驶", "特斯拉", "比亚迪", "electric vehicle", "EV", "Tesla", "self-driving"],
    "医疗健康": ["医院", "医生", "药品", "医疗", "医保", "healthcare", "hospital", "medical", "drug", "pharma"],
    "教育": ["学校", "教育", "培训", "课程", "学生", "university", "school", "education", "student"],
    "社交媒体": ["twitter", "instagram", "facebook", "tiktok", "社交媒体", "网红", "influencer"],
}


def calculate_relevance(title: str, excerpt: str, keywords_with_weights: dict) -> tuple[float, float]:
    """
    计算文章与PropTech领域的相关性分数

    Returns:
        (relevance_score, confidence)
    """
    title_lower = (title or "").lower()
    excerpt_lower = (excerpt or "").lower()
    search_text = title_lower + " " + excerpt_lower

    # ========== 1. 关键词加权匹配 ==========
    matched_score = 0.0
    for keyword, weight in keywords_with_weights.items():
        keyword_lower = keyword.lower()
        if keyword_lower in title_lower:
            matched_score += weight * 0.5
        elif keyword_lower in excerpt_lower:
            matched_score += weight * 0.3

    max_possible = sum(keywords_with_weights.values()) * 0.5
    keyword_score = min(1.0, matched_score / max_possible) if max_possible > 0 else 0.0

    # ========== 2. PropTech科技语义关联检查 ==========
    # 区分真正的PropTech科技 vs 普通房产新闻
    matched_tech_groups = []
    for group_name, group_keywords in PROPTECH_TECH_GROUPS.items():
        for kw in group_keywords:
            if kw.lower() in search_text:
                matched_tech_groups.append(group_name)
                break

    matched_news_groups = []
    for group_name, group_keywords in REALESTATE_NEWS_GROUPS.items():
        for kw in group_keywords:
            if kw.lower() in search_text:
                matched_news_groups.append(group_name)
                break

    # PropTech科技得分（最多匹配8个group，每组0.12分）
    tech_score = min(1.0, len(matched_tech_groups) / 8.0) * 0.6

    # 只有房产新闻但没有科技 = 降权
    if len(matched_news_groups) > 0 and len(matched_tech_groups) == 0:
        news_penalty = min(0.3, len(matched_news_groups) * 0.1)
        semantic_score = -news_penalty
    else:
        semantic_score = tech_score

    # ========== 3. 离题惩罚 ==========
    off_topic_penalty = 0.0
    for category, keywords in OFF_TOPIC_INDICATORS.items():
        for kw in keywords:
            if kw.lower() in search_text:
                off_topic_penalty += 0.15
                break

    # ========== 4. 综合计算 ==========
    # 最终分数 = 关键词得分 * 0.4 + 语义科技得分 * 0.5 + (1 - 惩罚) * 0.1
    # 科技权重提高到0.5，因为我们需要的是PropTech而不是普通房产新闻
    if semantic_score < 0:
        # 只有房产新闻没有科技，降低整体分数
        final_score = keyword_score * 0.3 + semantic_score + max(0, 1.0 - off_topic_penalty) * 0.1
    else:
        final_score = keyword_score * 0.4 + semantic_score + max(0, 1.0 - off_topic_penalty) * 0.1
    
    final_score = max(0.0, min(1.0, final_score))

    # 置信度
    match_count = sum(1 for kw in keywords_with_weights if kw.lower() in search_text)
    confidence = min(1.0, 0.2 + match_count * 0.15 + len(matched_tech_groups) * 0.1)

    return final_score, confidence


async def score_articles():
    """对所有PropTech文章进行相关性评分"""
    conn = await asyncpg.connect(
        host='localhost',
        port=5433,
        user='sunxu',
        password='sunxu123',
        database='info_aggregator'
    )

    try:
        # 获取领域关键词
        domain = await conn.fetchrow('SELECT name, keywords FROM domains WHERE id = 1')
        keywords_with_weights = json.loads(domain['keywords'])
        print(f"领域: {domain['name']}")
        print(f"关键词权重: {keywords_with_weights}")
        print()

        # 获取所有文章
        articles = await conn.fetch('''
            SELECT id, title, excerpt, source_id
            FROM articles
            WHERE domain_id = 1
            ORDER BY id
        ''')

        print(f"开始评分 {len(articles)} 篇文章...")
        print("=" * 60)

        scored_articles = []
        for article in articles:
            score, conf = calculate_relevance(
                article['title'],
                article['excerpt'],
                keywords_with_weights
            )

            scored_articles.append({
                'id': article['id'],
                'title': article['title'],
                'score': score,
                'confidence': conf
            })

            # 更新数据库
            await conn.execute('''
                UPDATE articles
                SET p1_relevance_score = $1,
                    p1_relevance_confidence = $2,
                    p1_timeliness_score = 0.7,
                    p1_timeliness_confidence = 0.5,
                    p1_importance_score = 0.5,
                    p1_importance_confidence = 0.3,
                    p1_raw_score = $1,
                    p1_raw_confidence = $2,
                    final_rank_score = $1,  -- 使用相关性分作为最终排名分
                    final_rank_percentile = 50.0,  -- 默认百分位
                    processing_status = 'stage1_completed'
                WHERE id = $3
            ''', score, conf, article['id'])

        # 按分数排序显示
        scored_articles.sort(key=lambda x: x['score'], reverse=True)

        print("\n评分结果（按相关性排序）:")
        print("-" * 60)
        for a in scored_articles:
            relevance_label = "高" if a['score'] >= 0.5 else "中" if a['score'] >= 0.3 else "低"
            print(f"[{relevance_label}] {a['score']:.3f} | {a['title'][:55]}")

        # 统计
        high = sum(1 for a in scored_articles if a['score'] >= 0.5)
        medium = sum(1 for a in scored_articles if 0.3 <= a['score'] < 0.5)
        low = sum(1 for a in scored_articles if a['score'] < 0.3)

        print()
        print("=" * 60)
        print(f"评分统计:")
        print(f"  高相关性 (≥0.5): {high} 篇")
        print(f"  中相关性 (0.3-0.5): {medium} 篇")
        print(f"  低相关性 (<0.3): {low} 篇")
        print(f"  总计: {len(scored_articles)} 篇")

        # 标记Top20（提高阈值到0.2，因为只有真正的PropTech文章才应该入选）
        top_articles = [a for a in scored_articles if a['score'] >= 0.2][:20]

        # 清除旧Top20标记
        await conn.execute('''
            UPDATE articles SET is_top20 = false, daily_rank = NULL
            WHERE domain_id = 1
        ''')

        # 标记新Top20
        for rank, article in enumerate(top_articles, 1):
            await conn.execute('''
                UPDATE articles
                SET is_top20 = true, daily_rank = $1, final_rank_score = $2
                WHERE id = $3
            ''', rank, article['score'] + 0.1, article['id'])  # +0.1确保Top20排名高于非Top20

        print(f"\n已标记 {len(top_articles)} 篇文章为 Top20")

        # 标记低相关性文章
        low_articles = [a for a in scored_articles if a['score'] < 0.2]
        for article in low_articles:
            await conn.execute('''
                UPDATE articles SET processing_status = 'low_relevance'
                WHERE id = $1
            ''', article['id'])

        if low_articles:
            print(f"已将 {len(low_articles)} 篇低相关性文章标记为 'low_relevance'")

    finally:
        await conn.close()


if __name__ == "__main__":
    print("PropTech 文章相关性评分工具")
    print("=" * 60)
    asyncio.run(score_articles())
