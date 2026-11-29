"""文本度量与清洗的小工具（采集/存储/接口共用，无第三方依赖）。

三件事，都源于同一次复盘（2026-11-25）:

1. **字数**: ``content.split()`` 与 ``\\w+`` 对中文完全失效 —— 中文没有空格,
   一整段被算成 1 个"词"。实测中文文章字数中位数 108 vs 英文 341, 而阶段一
   的"重要性"按字数加分 (≥2000 +0.2 / <300 -0.2), 中文源因此被系统性压低。
   口径: CJK 字符逐字计数 + 非 CJK 按词计数。

2. **中文占比**: 判断"要不要翻译"不能只看 language 列 (入库粗判, 可空)。
   中文字符占字母数字的比例 ≥ 0.3 即视为中文。

3. **标题清洗**: ``<title>`` 常带站名后缀 ("文章标题 - 某某网站"), 实测 37%
   的标题带后缀。规则: 多段时从末尾往前丢弃"短段"(≤ 16 字符), 保留最长
   前缀; 单段不动。
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

_CJK_CHAR = re.compile(r"[\u4e00-\u9fff]")
_NON_CJK_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-]*")

# "文章标题 - 站名" / "标题 | 栏目" / "标题_频道" / 全角竖线
_TITLE_SEGMENT_RE = re.compile(r"\s*[|｜\-–—_]\s+")

# 末段短于等于这个数就当站名/栏目丢掉。实测站名多为 2~8 字; 16 已经
# 容得下 "Harvard Business Review" 级别的站点名, 同时不伤正文长段。
_TITLE_SUFFIX_MAX = 16

# 中文站名的典型结尾: "…通知-广东省住房和城乡建设厅" (无空格分隔)。
# 机构名结尾字符/词的判定 —— "广东省住房和城乡建设厅" 结尾是"建设厅",
# 按"住建厅"整词匹配永远打不中, 所以用**结尾字符/短词**判定。
_ORG_TAIL_RE = re.compile(
    r"(?:局|厅|委员会|人民政府|研究院|研究所|大学|学院|中心|网站|门户"
    r"|新闻网|电视台|日报|晚报|时报|平台|协会|学会|馆)$"
)

# 无空格分隔的机构尾: "…通告-深圳市住房和建设局" (生产 Top20 实测)。
# 空格分段规则对它无效 (分隔符后无空白), 需单独处理。
_NO_SPACE_TAIL_MAX = 26  # "广东省住房和城乡建设厅" 11 字, 26 容得下最长的
_HEAD_MIN = 6            # 标题本体太短时不剥 (避免把短标题剥空)


def _strip_nospace_org_tail(text: str) -> str:
    """剥掉无空格分隔的机构名尾段: "A-某某住建厅" → "A"。

    从最后一个分隔符往右看, 尾段以机构后缀收尾 (局/厅/委/府/大学/
    网站…) 且长度合理即剥。尾段不是机构名 ("COVID-19" 的 "19") 则
    不动 —— 保守优先, 剥错比漏剥更伤。
    """
    for i in range(len(text) - 1, 3, -1):
        if text[i] in "|｜-–—_":
            tail = text[i + 1:]
            head = text[:i].rstrip("-–—_|｜ ")
            if (
                6 <= len(tail) <= _NO_SPACE_TAIL_MAX
                and _ORG_TAIL_RE.search(tail)
                and len(head) >= _HEAD_MIN
            ):
                return head
    return text


def count_words(text: str | None) -> int:
    """字数: CJK 逐字 + 其余按词。中英文同一把尺子。"""
    if not text:
        return 0
    cjk = len(_CJK_CHAR.findall(text))
    words = len(_NON_CJK_WORD.findall(text))
    return cjk + words


def looks_chinese(text: str | None, threshold: float = 0.3) -> bool:
    """中文字符占字母数字总量的比例 ≥ threshold 即视为中文。"""
    if not text:
        return False
    alnum = 0
    cjk = 0
    for ch in text:
        if ch.isalnum():
            alnum += 1
            if "\u4e00" <= ch <= "\u9fff":
                cjk += 1
    if not alnum:
        return False
    return cjk / alnum >= threshold


# 标题正文里偶发的 HTML 残留: <br> 系列当分隔符, 其余标签剥掉,
# 常见实体解码 (og:title 的 content / RSS 标题都可能是编码态)
_TITLE_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TITLE_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_ENTITIES = {
    "&nbsp;": " ",
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&quot;": '"',
    "&#39;": "'",
    "&apos;": "'",
    "&ldquo;": "“",
    "&rdquo;": "”",
    "&middot;": "·",
    "&mdash;": "—",
    "&hellip;": "…",
}
_TITLE_ENTITY_RE = re.compile(
    "|".join(re.escape(k) for k in _TITLE_ENTITIES)
    + r"|&#\d+;|&#x[0-9a-fA-F]+;",
    re.IGNORECASE,
)


def _decode_title_fragments(text: str) -> str:
    # <br> 是"换行分隔" —— 转成 " - " 让后缀剥离逻辑能继续处理
    # ("文章标题<br/>站名" 的典型形态); 其余标签剥掉, 常见实体解码。
    text = _TITLE_BR_RE.sub(" - ", text)
    text = _TITLE_TAG_RE.sub("", text)
    def _decode_entity(m: re.Match) -> str:
        token = m.group(0)
        named = _TITLE_ENTITIES.get(token.lower())
        if named:
            return named
        # 数字/十六进制实体: &#39; / &#x27;
        if token.startswith("&#x", 1) or token.lower().startswith("&#x"):
            return chr(int(token[3:-1], 16))
        return chr(int(token[2:-1]))

    text = _TITLE_ENTITY_RE.sub(_decode_entity, text)
    return re.sub(r"[\t \u00a0]+", " ", text).strip()


def clean_title(title: str | None) -> str:
    """清洗 ``<title>`` / og:title / RSS 标题:

    1. 剥掉 HTML 残留 (``<br/>`` 当空格、其余标签删除) 并解码常见实体
       —— 实测生产 Top20 出现 "西安市住建局<br/>西安市自然资源和规划局
       关于印发…" 和 "&nbsp;" 直穿界面;
    2. 站名/栏目后缀段剥离: 多段且末段 ≤ 16 字符时丢末段, 重复直到
       条件不满足。单段标题只做第 1 步。
    """
    if not title:
        return ""
    text = _decode_title_fragments(title)
    if not text:
        return ""
    # 无空格机构尾优先: "…通告-深圳市住房和建设局" 不经过空格分段
    text = _strip_nospace_org_tail(text)
    while True:
        segments = _TITLE_SEGMENT_RE.split(text)
        if len(segments) < 2:
            break
        last = segments[-1].strip()
        # 末段是站名/栏目的典型形态: 短, 或以机构后缀词收尾。
        # 2026-11-28 补后者: 生产 Top20 实测 "…融合-广东省住房和城乡建设厅"
        # 这类无空格分隔的政府站名, 由 _strip_nospace_org_tail 处理。
        if (len(last) > _TITLE_SUFFIX_MAX) or not last:
            break
        text = " - ".join(segments[:-1]).strip()
        if not text:
            return text or title.strip()
    return text


def sanitize_published_at(
    published_at: datetime | None,
    *,
    now: datetime | None = None,
    max_future: timedelta = timedelta(hours=2),
    max_age: timedelta = timedelta(days=20 * 365),
    normalize_naive: bool = False,
) -> datetime | None:
    """发布时间的合理性闸门: 明显在未来或过旧的日期一律丢弃。

    源站的 meta 日期经常是错的: 研讨会页面写"将于 12 月举行"被当成
    发布日期 (生产实测时间榜前 4 名全是未来日期), 一年前的 lastmod
    让旧文顶着新鲜日期上榜。丢掉后存储层回退 fetched_at, 前端显示
    "收录于"而不是冒充发布时间。
    未来容忍 2026-11-29 从 24h 收紧到 2h: 时区双算已由 normalize_naive
    根治, 24h 的旧容忍只剩放行"活动日期型"垃圾 (研讨会明天开场) 的作用;
    2h 足以覆盖源站时钟偏差。

    normalize_naive=True (仅存储层入库路径使用): naive 且带时间分量的
    值按 +08:00 归一为 UTC。中文站 (InfoQ 中文/住建系统) 的 meta 是
    "北京时间且无时区标记", 原样当 UTC 入库让文章凭空"新" 8 小时
    —— 生产实测 62 篇, 偏移整齐落在 7~7.7h (= 8h - 抓取延迟)。
    纯日期 (零点, 无时间分量) 的时区归属无从谈起, 保持零点。
    只在入库时调用: 对已按本约定存好的存量值二次归一会双重移位。
    """
    if published_at is None:
        return None
    ref = now or datetime.now(UTC)
    dt = published_at
    # 归一只针对"输入即为 naive"的值 —— aware 值先转 UTC 再判 naive 会
    # 双重移位 (12:07 UTC 又被当北京时间 +8 回去)
    was_naive = dt.tzinfo is None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    if (
        normalize_naive
        and was_naive
        and (dt.hour, dt.minute, dt.second, dt.microsecond) != (0, 0, 0, 0)
    ):
        dt = (
            dt.replace(tzinfo=timezone(timedelta(hours=8)))
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
    if ref.tzinfo is not None:
        ref = ref.replace(tzinfo=None)
    if dt > ref + max_future:
        return None
    if dt < ref - max_age:
        return None
    return dt
