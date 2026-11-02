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


def find_date_near(anchor) -> datetime | None:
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
        node = node.parent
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
