"""
LLM Scoring Prompts

Prompt templates for article quality scoring.

2026-11-29 文体感知校准: 旧版深度/独特性档位按"分析型内容"锚定, 政策
公文/通知怎么写都上不了 0.5, 政策域文章被系统性压低 (离线 A/B: 现行
深度中位 0.21 vs 文体感知 0.75, 幅度为噪声底 0.055 的 ~9 倍; AI 域
变化全部在噪声内, 无膨胀)。新标准按"同文体内的信息密度上限"评分。
"""

QUALITY_SCORING_PROMPT_VERSION = "2026-12-01.section-coverage.v2"

QUALITY_SCORING_PROMPT = """你是一个专业的内容质量评估专家。请严格按照以下标准对文章进行评分。

【输入信息】
文章标题: {title}
文章摘要: {summary}
正文分段采样（开头/中部/结尾，覆盖全文结构）: {content_preview}
领域关键词: {keywords}
发布时间: {published_date}

【评分标准】请严格按照以下标准，不要偏离：

1. 深度评分 (0-1之间的小数)
   先判断文体：政策公文/通知/公告、新闻报道、分析研究/深度解读、产品/官网页、博客观点/经验分享。
   按【同文体内的信息密度上限】评分：要素齐全、表述严谨的政策公文在其文体内可达 0.7-0.9，
   不应因文体天然缺乏数据分析而一律压到 0.5 以下；有原创数据与洞察的分析文章仍在 0.7-1.0；
   信息量天然极低的文体（目录页、活动预告、纯转载）才落在 0-0.3；营销软文照旧压低。

2. 独特性评分 (0-1之间的小数)
   同样按文体内判断：官方首发文件/一手信源在其文体内属"独家"可 0.7-0.9；
   常规角度但有自己见解 0.5-0.7；转载/通稿/复述 0-0.3。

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
   First identify the genre: policy document/notice/announcement, news report,
   analysis/research piece, product/company page, or blog/opinion piece.
   Score by the [information-density ceiling WITHIN the genre]: a complete,
   rigorous policy document can reach 0.7-0.9 within its genre and must not
   be capped below 0.5 merely for lacking data analysis; analysis pieces with
   original data and insight still belong in 0.7-1.0; only genres with
   inherently low information content (index pages, event announcements,
   reposts) fall in 0-0.3; marketing fluff stays suppressed.

2. Uniqueness Score (0-1)
   Judge within genre as well: an official first-hand document/source is
   "exclusive" within its genre and can reach 0.7-0.9; conventional angle
   with own insight 0.5-0.7; repost/press-release paraphrase 0-0.3.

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
