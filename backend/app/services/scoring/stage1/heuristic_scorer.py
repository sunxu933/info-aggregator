"""
Heuristic Scorer - Content structure and quality-based scoring.

Implements heuristic evaluation of article quality based on:
- Content length
- Structural elements (headings, lists, paragraphs)
- Title quality
- Data and reference presence
"""

import re

from app.utils.logger import get_logger

logger = get_logger(__name__)


class HeuristicScorer:
    """
    启发式评分器 - 基于内容结构和质量的启发式评分

    评估文章的写作质量、结构完整性和信息密度。
    """

    # 评分权重配置
    LENGTH_WEIGHT = 0.5
    STRUCTURE_WEIGHT = 0.3
    TITLE_WEIGHT = 0.2

    # 内容长度阈值
    MIN_ACCEPTABLE_LENGTH = 200
    OPTIMAL_MIN_LENGTH = 500
    OPTIMAL_MAX_LENGTH = 1500
    MAX_USEFUL_LENGTH = 5000

    def __init__(
        self,
        length_weight: float = LENGTH_WEIGHT,
        structure_weight: float = STRUCTURE_WEIGHT,
        title_weight: float = TITLE_WEIGHT,
    ):
        """
        初始化启发式评分器

        Args:
            length_weight: 长度评分权重
            structure_weight: 结构评分权重
            title_weight: 标题评分权重
        """
        # 归一化权重
        total = length_weight + structure_weight + title_weight
        self.length_weight = length_weight / total
        self.structure_weight = structure_weight / total
        self.title_weight = title_weight / total

    def calculate_heuristic(self, article: dict) -> float:
        """
        综合启发式分数

        加权组合各维度评分。

        Args:
            article: 文章数据

        Returns:
            启发式分数 (0-1)
        """
        try:
            length_score = self.score_length(article)
            structure_score = self.score_structure(article)
            title_score = self.score_title(article)

            # 加权平均
            score = (
                length_score * self.length_weight +
                structure_score * self.structure_weight +
                title_score * self.title_weight
            )

            return float(max(0.0, min(1.0, score)))

        except Exception as e:
            logger.error(f"Error calculating heuristic score: {e}")
            return 0.5

    def score_length(self, article: dict) -> float:
        """
        长度评分 (0-1)

        评估文章内容长度是否适中。

        Args:
            article: 文章数据

        Returns:
            长度分数
        """
        word_count = article.get("word_count")

        # 如果没有word_count，从内容估算
        if word_count is None:
            content = article.get("content", "") or article.get("excerpt", "")
            # 中文按字符数估算，英文按单词数估算
            chinese_chars = len(re.findall(r'[一-鿿]', content))
            english_words = len(re.findall(r'\b[a-zA-Z]{3,}\b', content))
            word_count = chinese_chars + english_words

        # 分段评分
        if word_count < self.MIN_ACCEPTABLE_LENGTH:
            # 内容太少，质量低
            return 0.3
        elif word_count < self.OPTIMAL_MIN_LENGTH:
            # 内容偏少但可接受
            return 0.3 + 0.3 * (word_count - self.MIN_ACCEPTABLE_LENGTH) / (self.OPTIMAL_MIN_LENGTH - self.MIN_ACCEPTABLE_LENGTH)
        elif word_count < self.OPTIMAL_MAX_LENGTH:
            # 理想长度
            return 0.9
        elif word_count < self.MAX_USEFUL_LENGTH:
            # 内容较长但仍有价值
            return 0.9 - 0.2 * (word_count - self.OPTIMAL_MAX_LENGTH) / (self.MAX_USEFUL_LENGTH - self.OPTIMAL_MAX_LENGTH)
        else:
            # 内容过长，可能是垃圾内容
            return max(0.5, 1.0 - 0.5 * (word_count - self.MAX_USEFUL_LENGTH) / self.MAX_USEFUL_LENGTH)

    def score_structure(self, article: dict) -> float:
        """
        结构评分 - 检查标题、段落、列表等

        Args:
            article: 文章数据

        Returns:
            结构分数 (0-1)
        """
        content = article.get("content", "") or ""

        # 处理HTML和Markdown
        score = 0.0

        # 1. 检查小标题 (HTML标签或Markdown)
        if re.search(r'<h[2-4]>', content) or re.search(r'^#{2,4}\s', content, re.MULTILINE):
            score += 0.3

        # 2. 检查列表
        if re.search(r'<[ou]l>', content) or re.search(r'^[\*\-\+]\s', content, re.MULTILINE):
            score += 0.15

        # 3. 检查段落数量
        html_paragraphs = len(re.findall(r'<p>', content))
        md_paragraphs = len(re.findall(r'\n\s*\n', content))
        total_paragraphs = max(html_paragraphs, md_paragraphs)

        if total_paragraphs >= 5:
            score += 0.25
        elif total_paragraphs >= 3:
            score += 0.20
        elif total_paragraphs >= 1:
            score += 0.10

        # 4. 检查数据引用 (百分比、数字+单位)
        if re.search(r'\d+%', content) or re.search(r'\d+\s*(亿|万|千|百|million|billion)', content):
            score += 0.15

        # 5. 检查引用/链接
        if re.search(r'<a\s+href', content) or re.search(r'\[.*?\]\(.*?\)', content):
            score += 0.15

        return min(score, 1.0)

    def score_title(self, article: dict) -> float:
        """
        标题质量评分

        Args:
            article: 文章数据

        Returns:
            标题分数 (0-1)
        """
        title = article.get("title", "")
        if not title:
            return 0.0

        score = 0.5

        # 1. 长度适中 (10-50字)
        title_length = len(title.strip())
        if 10 <= title_length <= 50:
            score += 0.2
        elif 5 <= title_length < 10:
            score += 0.1
        elif title_length > 100:
            # 标题过长
            score -= 0.2

        # 2. 包含数字 (通常更有吸引力)
        if re.search(r'\d', title):
            score += 0.1

        # 3. 不是转载标题
        if not re.search(r'转载|原创|来源:|【.*?转载.*?】', title):
            score += 0.1

        # 4. 不含敏感词或低质量标记
        low_quality_patterns = [
            r'震惊', r'必看', r'不看后悔', r'刚刚发生',
            r'疯传', r'曝光', r'内幕', r'删前速看',
        ]
        if any(re.search(pattern, title) for pattern in low_quality_patterns):
            score -= 0.3

        # 5. 包含问号或感叹号过多
        question_count = title.count('?') + title.count('？')
        exclamation_count = title.count('!') + title.count('！')
        if question_count > 1 or exclamation_count > 1:
            score -= 0.15

        return max(0.0, min(1.0, score))

    async def batch_calculate(self, articles: list[dict]) -> list[float]:
        """
        批量计算启发式分数

        Args:
            articles: 文章列表

        Returns:
            启发式分数列表
        """
        scores = []

        for article in articles:
            try:
                score = self.calculate_heuristic(article)
                scores.append(score)
            except Exception as e:
                logger.error(f"Error calculating heuristic for article {article.get('id')}: {e}")
                scores.append(0.5)

        return scores

    def score_data_density(self, article: dict) -> float:
        """
        数据密度评分

        评估文章中数据、事实、引用的密度。

        Args:
            article: 文章数据

        Returns:
            数据密度分数 (0-1)
        """
        content = article.get("content", "") or ""
        if not content:
            return 0.0

        score = 0.0
        content_length = len(content)

        # 1. 数字占比
        digits = len(re.findall(r'\d', content))
        digit_ratio = digits / content_length if content_length > 0 else 0
        if digit_ratio > 0.05:  # 5%以上
            score += 0.3

        # 2. 专有名词 (连续大写或中文术语)
        proper_nouns = len(re.findall(r'\b[A-Z][a-z]+\b', content))
        chinese_terms = len(re.findall(r'[一-鿿]{2,}', content))
        term_density = (proper_nouns + chinese_terms) / content_length if content_length > 0 else 0
        if term_density > 0.1:
            score += 0.2

        # 3. 引用标记
        citation_patterns = [
            r'据.*?报道', r'.*?表示', r'.*?指出', r'数据显示',
            r'says', r'according to', r'reported',
        ]
        for pattern in citation_patterns:
            if re.search(pattern, content, re.IGNORECASE):
                score += 0.1

        return min(score, 1.0)

    def score_readability(self, article: dict) -> float:
        """
        可读性评分

        评估文章的可读性，基于句子长度和段落结构。

        Args:
            article: 文章数据

        Returns:
            可读性分数 (0-1)
        """
        content = article.get("content", "") or ""
        if not content:
            return 0.0

        score = 0.5

        # 移除HTML标签
        clean_content = re.sub(r'<[^>]+>', ' ', content)

        # 1. 句子长度 (中文按标点分割)
        sentences = re.split(r'[。！？\.!?]', clean_content)
        sentences = [s.strip() for s in sentences if s.strip()]

        if sentences:
            avg_sentence_length = sum(len(s) for s in sentences) / len(sentences)
            # 理想句子长度 30-60 字
            if 30 <= avg_sentence_length <= 60:
                score += 0.2
            elif avg_sentence_length < 30:
                score += 0.1
            elif avg_sentence_length > 100:
                score -= 0.2

        # 2. 段落长度
        paragraphs = clean_content.split('\n\n')
        paragraphs = [p.strip() for p in paragraphs if p.strip()]

        if paragraphs:
            avg_paragraph_length = sum(len(p) for p in paragraphs) / len(paragraphs)
            # 理想段落长度 100-300 字
            if 100 <= avg_paragraph_length <= 300:
                score += 0.2
            elif avg_paragraph_length > 500:
                score -= 0.1

        return max(0.0, min(1.0, score))
