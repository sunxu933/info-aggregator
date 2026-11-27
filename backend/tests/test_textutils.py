"""textutils: 中文字数 / 中文占比 / 标题去站名后缀 / 发布日期闸门。"""
from datetime import UTC, datetime, timedelta

from app.utils.textutils import (
    clean_title,
    count_words,
    looks_chinese,
    sanitize_published_at,
)


def test_count_words_chinese_counts_chars_not_split_tokens():
    # 旧实现 content.split() 把整段中文算 1 个"词"; 新实现逐字计数
    text = "这是一段中文内容它没有空格"
    assert count_words(text) == len(text)
    assert count_words("中文 mixed with english words") == 2 + 4  # 2 CJK 字 + 4 英文词
    assert count_words("") == 0
    assert count_words(None) == 0


def test_count_words_english_unchanged():
    assert count_words("one two three") == 3


def test_looks_chinese_threshold():
    assert looks_chinese("这是中文内容") is True
    assert looks_chinese("Mostly English words with one 中文") is False
    assert looks_chinese("") is False
    assert looks_chinese(None) is False


def test_clean_title_strips_site_suffix():
    assert clean_title("文章标题 - 某某新闻网") == "文章标题"
    assert clean_title("标题 | 财经频道") == "标题"
    assert clean_title("重磅发布：全新产品 - Apple") == "重磅发布：全新产品"


def test_clean_title_keeps_substantive_titles():
    # 末段不短 (> 16 字) —— 内容本身含分隔符, 不动
    long = "DeepSeek 发布新一代模型 - 推理能力较上一代有大幅提升超过所有竞品评测数据充分"
    assert clean_title(long) == long
    # 单段标题原样返回
    assert clean_title("只有一段的标题") == "只有一段的标题"
    assert clean_title("") == ""
    assert clean_title(None) == ""


def test_clean_title_never_empties():
    # 极端形态: 全是短段 —— 至少保留一段, 不会清空
    assert clean_title("a - b - c").strip() != ""


def test_sanitize_published_at_future_date_dropped():
    now = datetime.now(UTC)
    assert sanitize_published_at(now + timedelta(days=30), now=now) is None
    # 24 小时以内的轻微未来偏移容忍 (源站时区误差)
    assert sanitize_published_at(now + timedelta(hours=2), now=now) is not None


def test_sanitize_published_at_stale_date_dropped():
    now = datetime.now(UTC)
    assert sanitize_published_at(now - timedelta(days=25 * 365), now=now) is None
    assert sanitize_published_at(now - timedelta(days=30), now=now) is not None


def test_sanitize_published_at_none_passes_through():
    assert sanitize_published_at(None) is None


def test_clean_title_strips_html_and_entities():
    """生产 Top20 实测案例: <br/> 与 &nbsp; 直穿界面。"""
    assert clean_title(
        "西安市住房和城乡建设局<br/>西安市自然资源和规划局关于印发《通知》"
    ) == "西安市住房和城乡建设局 - 西安市自然资源和规划局关于印发《通知》"
    assert clean_title("住建部办公厅&nbsp;关于印发实施城市更新行动的通知") == (
        "住建部办公厅 关于印发实施城市更新行动的通知"
    )
    assert clean_title("标题 &amp; 副题 &lt;试点&gt;") == "标题 & 副题 <试点>"


def test_clean_title_html_in_suffix_segment():
    assert clean_title("关于印发管理办法的通知<br/>某某网站") == "关于印发管理办法的通知"
