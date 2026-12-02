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


def test_clean_title_strips_nospace_gov_suffix():
    """生产 Top20 实测: 无空格分隔的政府站名尾段。"""
    assert clean_title(
        "广东出台两项重要指引，推动历史文化保护与城市更新深度融合-广东省住房和城乡建设厅"
    ) == "广东出台两项重要指引，推动历史文化保护与城市更新深度融合"
    assert clean_title(
        "关于安居型商品房配售有关事项的通告-深圳市住房和建设局"
    ) == "关于安居型商品房配售有关事项的通告"
    assert clean_title("关于XX管理办法的通知_某某省住建厅") == "关于XX管理办法的通知"
    assert clean_title("住建部关于印发管理办法的通知-某某市住建局") == (
        "住建部关于印发管理办法的通知"
    )


def test_clean_title_keeps_non_org_nospace_tail():
    """尾段不是机构名 ("COVID-19" / "-健康报") 则不动 —— 保守优先。"""
    assert clean_title("COVID-19 variants study shows progress") == (
        "COVID-19 variants study shows progress"
    )
    assert clean_title("研究显示AI辅助诊断准确率提升-健康报") == (
        "研究显示AI辅助诊断准确率提升-健康报"
    )


def test_clean_title_decodes_numeric_entities():
    assert clean_title("标题 &#x3010;试点&#x3011; 通知") == "标题 【试点】 通知"
    assert clean_title("标题 &#39;引用&#39; 通知") == "标题 '引用' 通知"


def test_clean_title_never_empties():
    # 极端形态: 全是短段 —— 至少保留一段, 不会清空
    assert clean_title("a - b - c").strip() != ""


def test_sanitize_published_at_future_date_dropped():
    now = datetime.now(UTC)
    assert sanitize_published_at(now + timedelta(days=30), now=now) is None
    # 2 小时以内的轻微未来偏移容忍 (源站时钟偏差; 时区双算已由
    # normalize_naive 根治, 24h 的旧容忍只会放行"活动日期型"垃圾)
    assert sanitize_published_at(now + timedelta(minutes=30), now=now) is not None
    assert sanitize_published_at(now + timedelta(hours=6), now=now) is None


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


# ---------------------------------------------------------------------------
# sanitize_published_at(normalize_naive=True) —— 中文站"北京时间无标记"
# ---------------------------------------------------------------------------


class TestSanitizeNormalizeNaive:
    def test_naive_with_time_shifted_minus_8h(self) -> None:
        from datetime import datetime as dt

        v = sanitize_published_at(dt(2026, 11, 28, 20, 7, 31), normalize_naive=True)
        assert v is not None
        assert v.strftime("%Y-%m-%d %H:%M") == "2026-11-28 12:07"

    def test_naive_date_only_stays_midnight(self) -> None:
        from datetime import datetime as dt

        v = sanitize_published_at(dt(2026, 11, 28), normalize_naive=True)
        assert v == dt(2026, 11, 28)

    def test_aware_value_normalized_as_before(self) -> None:
        from datetime import datetime as dt
        from datetime import timedelta, timezone

        v = sanitize_published_at(
            dt(2026, 11, 28, 20, 7, 31, tzinfo=timezone(timedelta(hours=8))),
            normalize_naive=True,
        )
        assert v is not None
        assert v.strftime("%Y-%m-%d %H:%M") == "2026-11-28 12:07"

    def test_default_keeps_naive_passthrough(self) -> None:
        """不传 normalize_naive 时行为不变 (校验型调用方不受影响)。"""
        from datetime import datetime as dt

        v = sanitize_published_at(dt(2026, 11, 28, 20, 7, 31))
        assert v == dt(2026, 11, 28, 20, 7, 31)

    def test_future_after_shift_still_dropped(self) -> None:
        """移位之后再做未来判定: 研讨会"12月举行"照样被丢。"""
        from datetime import datetime as dt

        v = sanitize_published_at(dt(2026, 12, 24, 10, 0, 0), normalize_naive=True)
        assert v is None
