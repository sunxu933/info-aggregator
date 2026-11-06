"""列表页发布日期提取（共享工具）。

为什么需要它
------------
中文政府站把发布日期放在**列表页**上，不在正文页里：

    广州    <span class="time">2026-10-28</span>
    住建部  <span class="date-info">2026-10-30</span>
    上海    <td>2026.09.29</td>

正文页往往没有标准的 ``article:published_time`` meta 或 JSON-LD，
于是两套解析器的日期提取全部返回 None。实测：280 篇政策文章的
``published_at`` 100% 为空 —— 时效性评分与"今日新政"排序都拿不到时间。

列表页的日期反而是权威的（发布/更新时间），所以在**列表页取链接时
顺手把日期带上**，正文页能提取到时仍优先用正文页的。

支持的日期写法：``2026-10-28`` / ``2026.09.29`` / ``2026/10/28`` /
``2026年10月29日``。
"""

import re
from datetime import datetime
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from bs4 import BeautifulSoup, Tag

# 列表页/正文页里出现的日期文本
DATE_IN_TEXT_PATTERN = re.compile(
    r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})"
)

# 就近查找日期时，单层容器的文本长度上限。
# 不加限制时，链接直接挂在 body 下的场景会扫到整页文本，
# 把页面上任意一个日期配给任意一篇文章。
_MAX_SCOPE_TEXT = 300

# 向上查找的层数（链接 -> 父 -> 祖父）
_MAX_PARENT_LEVELS = 3

# 日期文本节点的长度上限（超过就不像"一个日期"了）
_MAX_DATE_TEXT = 40


def collect_listing_dates(
    soup: "BeautifulSoup | None", base_url: str
) -> dict[str, datetime]:
    """从列表页批量提取 {文章URL: 发布日期}。

    为什么不用"链接旁边找日期"
    -------------------------
    表格排版里日期在**兄弟节点**而不是祖先容器里::

        <tr><td><a href="/x.html">标题</a></td><td>2026-09-29</td></tr>

    只看祖先容器（find_date_near）拿不到它 —— 实测回填命中率 0。

    这里的做法：**按文档顺序**把链接与日期节点排成一条序列，然后给每个日期
    配"它前面最近的链接"。列表页几乎都是"标题在前、日期在后"，往前回溯
    最多几个事件即可命中；同一条链接只保留第一次配到的日期。

    Args:
        soup: 列表页的 BeautifulSoup 对象
        base_url: 列表页地址（用于把相对链接补成绝对地址）

    Returns:
        {绝对URL: datetime}
    """
    if soup is None:
        return {}

    from urllib.parse import urljoin, urlparse

    from bs4 import NavigableString, Tag

    events: list[tuple[str, Tag | datetime]] = []
    for el in soup.descendants:
        if isinstance(el, Tag) and el.name == "a" and el.get("href"):
            events.append(("link", el))
        elif isinstance(el, NavigableString):
            raw = str(el).strip()
            if raw and len(raw) <= _MAX_DATE_TEXT:
                parsed = parse_date_from_text(raw)
                if parsed is not None:
                    events.append(("date", parsed))

    base_host = urlparse(base_url).netloc
    out: dict[str, datetime] = {}

    for idx, (kind, value) in enumerate(events):
        if kind != "date":
            continue
        # 往前找最近的链接（最多回溯 6 个事件）
        anchor = None
        for back in range(idx - 1, max(-1, idx - 7), -1):
            if events[back][0] == "link":
                anchor = events[back][1]
                break
        if anchor is None:
            # 少数列表页日期在标题前面，往后找
            for fwd in range(idx + 1, min(len(events), idx + 3)):
                if events[fwd][0] == "link":
                    anchor = events[fwd][1]
                    break
        if anchor is None:
            continue

        # kind == "link" 的事件 value 恒为 Tag（datetime 只挂在 "date" 上）；
        # href 属性在 html.parser 下恒为单个 str —— mypy 看不到这两点，cast 收窄
        href = cast("str | None", cast(Tag, anchor).get("href")) or ""
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        full = urljoin(base_url, href)
        if urlparse(full).netloc != base_host:
            continue
        # kind == "date" 的事件 value 恒为 datetime，mypy 无法从 tuple 推知
        out.setdefault(full, cast(datetime, value))

    return out


def find_date_near_title(soup: "BeautifulSoup | None") -> datetime | None:
    """在正文页的标题附近找发布日期。

    很多站点（政府站、媒体站）把日期放在**标题下方**那一行，形如::

        <h1>关于印发《…》的通知</h1>
        <div class="info">2026-10-29 10:00  来源: xx局</div>

    meta 里没有 published_time、JSON-LD 里也没有 datePublished 时，
    只有这条路能拿到日期。实测全库 web_scrape 来源的文章有 78% 缺日期，
    大部分就卡在这里。

    Args:
        soup: BeautifulSoup 解析后的正文页

    Returns:
        datetime 或 None
    """
    if soup is None:
        return None

    title_el = soup.find("h1") or soup.find("h2")
    if title_el is None:
        return None

    node = title_el
    for _ in range(3):
        # bs4 的 parent 可能为 None，循环内的 None 检查会兜底；cast 保持类型连续
        node = cast("Tag", node.parent)
        if node is None:
            break
        text = node.get_text(" ", strip=True)
        if not text or len(text) > _MAX_SCOPE_TEXT:
            break
        parsed = parse_date_from_text(text)
        if parsed is not None:
            return parsed
    return None


def parse_date_from_text(text: str) -> datetime | None:
    """从一段文本里提取日期。

    Args:
        text: 待解析文本，例如 "发布于 2026-10-28"

    Returns:
        datetime 或 None（没找到 / 不是合法日期）
    """
    if not text:
        return None
    match = DATE_IN_TEXT_PATTERN.search(text)
    if not match:
        return None
    year, month, day = match.groups()
    try:
        return datetime(int(year), int(month), int(day))
    except ValueError:
        return None


def find_date_near(anchor: "Tag | None") -> datetime | None:
    """在链接附近找发布日期（向上最多 3 层，每层文本不超过 300 字符）。

    覆盖三种实测结构：
        兄弟节点   <a>标题</a><span class="time">2026-10-28</span>
        表格同列   <td><a>标题</a></td><td>2026.09.29</td>
        祖先内嵌   <li class="date"><a>标题</a><ul>2026-10-30</ul></li>

    Args:
        anchor: BeautifulSoup 的 <a> 节点（可为 None）

    Returns:
        datetime 或 None
    """
    if anchor is None:
        return None

    node = anchor
    for _ in range(_MAX_PARENT_LEVELS):
        # bs4 的 parent 可能为 None，循环内的 None 检查会兜底；cast 保持类型连续
        node = cast("Tag", node.parent)
        if node is None:
            break
        text = node.get_text(" ", strip=True)
        if not text or len(text) > _MAX_SCOPE_TEXT:
            # 这一层太大（多半是整个列表容器），继续往上只会更糟
            break
        parsed = parse_date_from_text(text)
        if parsed is not None:
            return parsed
    return None
