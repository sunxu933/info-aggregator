"""
LLM Scoring Prompts

Prompt templates for article quality scoring.
"""

QUALITY_SCORING_PROMPT = """你是一个专业的内容质量评估专家。请严格按照以下标准对文章进行评分。

【输入信息】
文章标题: {title}
文章摘要: {summary}
正文前500字: {content_preview}
领域关键词: {keywords}
发布时间: {published_date}

【评分标准】请严格按照以下标准，不要偏离：

1. 深度评分 (0-1之间的小数)
   - 0.9-1.0: 有原创数据分析、行业洞察、技术细节
   - 0.7-0.9: 有深入分析，引用数据或案例，观点明确
   - 0.5-0.7: 有基本分析，但数据支撑不足
   - 0.3-0.5: 仅描述现象，无深入分析
   - 0-0.3: 纯新闻简讯或转载

2. 独特性评分 (0-1之间的小数)
   - 0.9-1.0: 独家观点或数据，行业内首发
   - 0.7-0.9: 角度独特，非主流观点但有价值
   - 0.5-0.7: 常规角度，但有自己的见解
   - 0.3-0.5: 常规观点，与主流认知一致
   - 0-0.3: 完全重复或转载

3. 相关性精排 (0-1之间的小数)
   - 0.9-1.0: 完全命中领域核心话题
   - 0.7-0.9: 高度相关，属于领域重要话题
   - 0.5-0.7: 中度相关，属于领域周边话题
   - 0.3-0.5: 低度相关，仅有间接关系
   - 0-0.3: 几乎不相关

【输出格式】请严格按JSON格式输出，不要添加任何其他文字：
{{
  "depth_score": 0.75,
  "uniqueness_score": 0.80,
  "relevance_score": 0.85,
  "reasoning": "简要说明各分数的理由（不超过100字）"
}}
"""

QUALITY_SCORING_PROMPT_EN = """You are a professional content quality assessment expert. Please score the article according to the following standards.

【Input Information】
Article Title: {title}
Article Summary: {summary}
First 500 characters: {content_preview}
Domain Keywords: {keywords}
Published Date: {published_date}

【Scoring Standards】

1. Depth Score (0-1)
   - 0.9-1.0: Original data analysis, industry insights, technical details
   - 0.7-0.9: In-depth analysis with data/citations, clear viewpoints
   - 0.5-0.7: Basic analysis but insufficient data support
   - 0.3-0.5: Only describes phenomena, no in-depth analysis
   - 0-0.3: Pure news brief or repost

2. Uniqueness Score (0-1)
   - 0.9-1.0: Exclusive viewpoint or data, industry first
   - 0.7-0.9: Unique angle, non-mainstream but valuable
   - 0.5-0.7: Conventional angle but with own insights
   - 0.3-0.5: Conventional viewpoint, consistent with mainstream
   - 0-0.3: Complete duplicate or repost

3. Relevance Score (0-1)
   - 0.9-1.0: Perfectly matches core domain topics
   - 0.7-0.9: Highly relevant, important domain topic
   - 0.5-0.7: Moderately relevant, peripheral domain topic
   - 0.3-0.5: Low relevance, only indirect relation
   - 0-0.3: Almost irrelevant

【Output Format】Please output strictly in JSON format:
{{
  "depth_score": 0.75,
  "uniqueness_score": 0.80,
  "relevance_score": 0.85,
  "reasoning": "Brief explanation (under 100 words)"
}}
"""


def get_quality_scoring_prompt(
    title: str,
    summary: str,
    content_preview: str,
    keywords: str,
    published_date: str,
    language: str = "zh"
) -> str:
    """
    格式化评分Prompt

    Args:
        title: 文章标题
        summary: 文章摘要
        content_preview: 正文预览
        keywords: 领域关键词
        published_date: 发布时间
        language: 语言 ("zh" 或 "en")

    Returns:
        格式化后的Prompt
    """
    template = QUALITY_SCORING_PROMPT if language == "zh" else QUALITY_SCORING_PROMPT_EN
    return template.format(
        title=title or "N/A",
        summary=summary or "N/A",
        content_preview=content_preview or "N/A",
        keywords=keywords or "N/A",
        published_date=published_date or "N/A"
    )
