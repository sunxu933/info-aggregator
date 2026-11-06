"""政策文件的结构化字段抽取（纯规则，不调 LLM）。

为什么要抽
----------
政策域的文章标题长且格式乱："建督撤字〔2026〕279号"、"重庆市住房和城乡建设
委员会-\n公示公告"、"市住房城乡建设委关于印发《…》的通知"。要"及时了解各地
新政"，用户真正关心的是四件事：

- **谁发的**（发布机构）
- **哪发的**（地区）
- **哪份文件**（文号，如 建督撤字〔2026〕279号）
- **什么类型**（文种：通知/办法/意见/条例…）
- **什么时候生效**（生效日期）

规则而不是 LLM
--------------
公文的这几项都有稳定的外部形式（文号有固定括号格式、文种有固定词、
生效日期有"自X年X月X日起施行"句式），规则抽取**免费、瞬时、可复现**，
而且不引入 LLM 的日配额竞争。判断不了就留空 —— 空值比猜错强。

抽取不到不是失败：返回的 dataclass 里未命中的字段就是 None。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date

# ---------------------------------------------------------------------------
# 文号
# ---------------------------------------------------------------------------

# 机关代字 + 〔年份〕 + 序号 + 号
#   建督撤字〔2026〕279号 / 住保售〔2026〕077号 / 京建发〔2021〕15号
_DOC_NUMBER_FULL = re.compile(
    r"(?P<authority>[一-龥]{1,10})\s*"
    r"[〔【\[（(]\s*(?P<year>\d{4})\s*[〕】\]）)]\s*"
    r"(?P<serial>\d{1,6})\s*号"
)

# 没有机关代字的形式：〔2026〕279号
_DOC_NUMBER_BARE = re.compile(
    r"[〔【\[（(]\s*(?P<year>\d{4})\s*[〕】\]）)]\s*(?P<serial>\d{1,6})\s*号"
)

# 本文件自己的文号：紧跟在《文件名》后面的括号文号
#   《天津市新建商品房预售资金监管办法》（津政办规〔2021〕11号）
# 没有这条规则时，正文里**引用**的别的文件的文号会被误取（实测把
# 北京市的通知标成了"国办发〔2021〕22号"）。
_DOC_NUMBER_OWN = re.compile(
    r"[》】\]]\s*[（(【\[]\s*"
    r"(?P<full>[一-龥]{0,10}[〔【\[（(]\s*\d{4}\s*[〕】\]）)]\s*\d{1,6}\s*号)"
    r"\s*[）)】\]]"
)

# ---------------------------------------------------------------------------
# 文种
# ---------------------------------------------------------------------------

# 长词优先：先匹配"实施细则"再匹配"细则"，否则会被短词截胡。
#
# **公文种类优先**：一份公文可能同时含两个文种 —— "关于印发《管理办法》的
# 通知" 里的"管理办法"是被引文件的名称，真正的文种是"通知"。所以先看
# 公文种类（通知/公告/通告/公示/决定/批复/意见），没有才退到文件名类
# 文种（条例/办法/规定/细则/方案/指引/解读…）。
DOC_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # 公文种类
    ("通知", ("通知", "通知书")),
    ("公告", ("公告",)),
    ("通告", ("通告",)),
    ("公示", ("公示",)),
    ("决定", ("决定",)),
    ("批复", ("批复",)),
    ("意见", ("实施意见", "指导意见", "若干意见", "意见")),
    # 文件名类文种
    ("实施细则", ("实施细则",)),
    ("管理办法", ("管理办法", "实施办法", "暂行办法")),
    ("若干规定", ("若干规定",)),
    ("条例", ("条例",)),
    ("规定", ("规定",)),
    ("办法", ("办法",)),
    ("细则", ("细则",)),
    ("行动计划", ("行动计划", "行动方案")),
    ("工作方案", ("工作方案", "实施方案", "三年行动方案", "专项整治方案")),
    ("规划", ("规划", "专项规划", "五年规划")),
    ("指引", ("指引", "导则", "守则", "准则")),
    ("规则", ("规则",)),
    ("解读", ("政策解读", "解读")),
)

# ---------------------------------------------------------------------------
# 发布机构
# ---------------------------------------------------------------------------

# 标题里的"动作词"，它之前的那一段就是发布机构
_AUTHORITY_ACTION_WORDS = (
    "关于印发",
    "关于发布",
    "关于公布",
    "关于公布",
    "关于制定",
    "关于修订",
    "关于废止",
    "关于同意",
    "关于开展",
    "关于申报",
    "关于组织",
    "关于做好",
    "关于加强",
    "关于进一步",
    "关于调整",
    "关于规范",
    "印发",
    "发布",
    "公布",
    "制定",
    "修订",
    "废止",
    "同意",
    "批复",
    "转发",
    "关于",
)

# 机构名必须含这些特征词之一，否则不算机构名。
#
# 为什么: "关于印发《…》的通知" 这种标题，动作词"印发"前面只有"关于"
# 两个字 —— 直接切出来会得到机构名"关于"。加上特征词校验后它会被拒绝，
# 转而回退到信源名（更接近真实发文机关）。
_INSTITUTION_HINTS = (
    "委员会", "管委会", "办公厅", "办公室", "住房和城乡建设", "住房保障",
    "城乡", "住建", "房管", "城管", "规划", "自然资源", "公积金", "中心",
    "集团", "公司", "政府", "总局", "局", "委", "部", "厅", "院", "所",
    "总队", "大队", "署",
)

# ---------------------------------------------------------------------------
# 地区
# ---------------------------------------------------------------------------

# 省级行政区 + 计划单列市 + 主要地级市（长的排前面，避免"海南"抢"海口"）
REGIONS: tuple[str, ...] = (
    "内蒙古", "广西", "西藏", "宁夏", "新疆", "香港", "澳门", "台湾",
    "黑龙江", "吉林", "辽宁", "河北", "山西", "北京", "天津", "上海", "重庆",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海",
    "大连", "青岛", "宁波", "厦门", "深圳",
    "石家庄", "太原", "沈阳", "长春", "哈尔滨", "南京", "杭州", "苏州", "无锡",
    "常州", "南通", "合肥", "福州", "泉州", "济南", "郑州", "武汉", "长沙",
    "广州", "东莞", "佛山", "南宁", "海口", "成都", "贵阳", "昆明", "西安",
    "兰州", "西宁", "银川", "乌鲁木齐", "拉萨", "呼和浩特",
)

# ---------------------------------------------------------------------------
# 生效日期
# ---------------------------------------------------------------------------

_EFFECTIVE_DATE = re.compile(
    r"自\s*(?P<year>\d{4})\s*年\s*(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*日"
    r"\s*起\s*(?:施行|实施|执行|实行)"
)


@dataclass
class PolicyFields:
    """一份政策文件的结构化字段（抽不到就是 None）。"""

    issuing_authority: str | None = None
    region: str | None = None
    doc_number: str | None = None
    doc_type: str | None = None
    effective_date: date | None = None

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["effective_date"] = (
            self.effective_date.isoformat() if self.effective_date else None
        )
        return d

    @property
    def is_empty(self) -> bool:
        return not any(
            (
                self.issuing_authority,
                self.region,
                self.doc_number,
                self.doc_type,
                self.effective_date,
            )
        )


def _pick_doc_number(
    candidates: list[tuple[str, str | None, int]], authority: str | None
) -> tuple[str | None, str | None]:
    """在多个文号候选里挑最像"本文件自己"的那个。

    正文里常常先出现**引用**的别的文件（"根据《国务院办公厅关于…的通知》
    （国办发〔2021〕22号）的要求"），再出现本文件的文号。位置优先会取错。

    所以用发文机关校准：机关代字与机构名有共同字（"京建规" ↔ 北京市住房
    和城乡建设委员会）的那个才是本文件的文号。

    Args:
        candidates: [(文号, 机关代字, 出现位置)]，位置越小越靠前
        authority: 已知/推测的发文机关

    Returns:
        (文号, 机关代字)
    """
    if not candidates:
        return None, None

    def score(item: tuple[str, str | None, int]) -> tuple[int, int]:
        _number, code, position = item
        if not authority or not code:
            return (0, -position)
        auth = authority
        hits = sum(1 for ch in code if ch in auth)
        if code[0] in auth:
            hits += 1
        return (hits, -position)

    best = max(candidates, key=score)
    return best[0], best[1]


def extract_doc_number(
    text: str, content: str | None = None, authority: str | None = None
) -> tuple[str | None, str | None]:
    """抽文号，返回 (文号, 机关代字)。

    "建督撤字〔2026〕279号" -> ("建督撤字〔2026〕279号", "建督撤字")
    "〔2026〕279号"          -> ("〔2026〕279号", None)

    标题里没有就翻正文前 3000 字 —— 实测标题里有文号的只占 1%，
    公文的文号基本都写在正文抬头（"…（穗建规字〔2023〕2号）"）。

    Args:
        text: 标题
        content: 正文
        authority: 发文机关（已知时用来校准"引用文号"与"本文件文号"）
    """
    candidates: list[tuple[str, str | None, int]] = []

    if text:
        for m in _DOC_NUMBER_FULL.finditer(text):
            candidates.append((m.group(0).strip(), m.group("authority"), m.start()))
        if not candidates:
            for m in _DOC_NUMBER_BARE.finditer(text):
                candidates.append((m.group(0).strip(), None, m.start()))

    if not candidates and content:
        # 正文里的所有文号都作为候选，靠发文机关校准挑出"本文件那个"。
        #
        # 为什么不按位置取?: 中国公文的文号在**抬头**（"京建发〔2026〕460号
        # 各有关单位："），引用别的文件在**正文里**，而政府网站的正文页
        # **大多不带落款文号** —— 所以"取最后一个"会取到引用，"取第一个"
        # 在引用出现在开头时也会错。可靠做法是**多候选 + 机构校准**：
        # 机关代字与机构名有共同字的那个才是本文件的（"京建发" ↔ 北京市
        # 住房和城乡建设委员会；"杭房局" ↔ 杭州市住房保障和房产管理局）。
        for m in _DOC_NUMBER_FULL.finditer(content):
            candidates.append((m.group(0).strip(), m.group("authority"), m.start()))
        if not candidates:
            for m in _DOC_NUMBER_OWN.finditer(content):
                own = m.group("full").strip()
                inner = _DOC_NUMBER_FULL.search(own)
                candidates.append(
                    (own, inner.group("authority") if inner else None, m.start())
                )
        if not candidates:
            for m in _DOC_NUMBER_BARE.finditer(content):
                candidates.append((m.group(0).strip(), None, m.start()))

    return _pick_doc_number(candidates, authority)


def hits_required_groups(
    title: str, required_groups: dict[str, list[str]]
) -> bool:
    """必需语义组（白名单）：命中任意一组即算通过。

    与 ``_off_topic_penalty`` 相反的判定：负向表说"什么不要"，
    白名单说"要什么" —— 后者更可靠，因为要什么可以穷举，不要什么列不全。

    **只看标题**：公文文种写在标题里（"…的通知""…办法"），而摘要里
    经常顺带提到"政策""措施"这类词。实测用标题+摘要判定时，
    "存量时代下核心城市发挥稳楼市带动作用"这类评论稿会因为摘要里的
    "政策"二字混进榜单。

    Args:
        title: 文章标题
        required_groups: 组名 -> 关键词列表

    Returns:
        True = 命中至少一组（通过）
    """
    t = (title or "").lower()
    if not required_groups:
        # 没有配置必需组 = 没有要求，一律通过
        return True
    for _group, keywords in required_groups.items():
        for kw in keywords:
            if kw and kw.lower() in t:
                return True
    return False


def hits_off_topic_groups(
    title: str, off_topic_groups: dict[str, list[str]]
) -> bool:
    """标题级跑题判定：命中任一 off_topic 组就算跑题。

    与 ``hits_required_groups`` / ``hits_title_exclude_groups`` 同源，
    榜单与速览都要用 —— 两边口径不一致时，速览里会出现"榜单上没有、
    筛选器点了却没结果"的条目。

    **只看标题**：政策文件的摘要里引用中央表述（"贯彻党中央决策部署"）
    是常态，摘要里出现跑题词不代表这篇跑题。标题才是文书性质的载体。

    Args:
        title: 文章标题
        off_topic_groups: 组名 -> 关键词列表

    Returns:
        True = 命中跑题组
    """
    t = (title or "").lower()
    if not t:
        return False
    for _group, keywords in off_topic_groups.items():
        for kw in keywords:
            if kw and kw.lower() in t:
                return True
    return False


def _looks_like_column_page(title: str) -> bool:
    """标题里带换行 => 是栏目页拼出来的，不是公文。

    公文的标题是一行文字，不会换行。而"机构名 - \\n 栏目名"这种形态是
    抓取时把站点名和栏目名拼在一起产生的 —— 它看着像公文（"…委员会-\n
    公示公告"），实际是栏目索引页。

    实测政策域 Top20 第 3 位就是这种："重庆市住房和城乡建设委员会-\n
    公示公告"。抓取层的 ``_is_junk_link_text`` 认的是"机构名 + 分隔符 +
    短栏目名"，而这条的标题里换行把两段拆开了，链接文本本身只有
    "公示公告"四个字，认不出来 —— 只能靠标题结构兜底。
    """
    return "\n" in (title or "") or "\r" in (title or "")


def hits_title_exclude_groups(
    title: str, exclude_groups: dict[str, list[str]]
) -> bool:
    """标题层排除组：命中任意一组就**不该**算该域要的东西。

    与 ``hits_required_groups``（白名单）配对使用：白名单说"要什么"，
    这里说"哪些明确不要"。

    为什么单独一层，而不是塞进 ``off_topic_groups``
    ------------------------------------------------
    ``off_topic_groups`` 有两个副作用：既参与阶段一相关性的**乘性惩罚**，
    判定文本又是 ``标题 + 摘要``。两个都不适合标题层排除：

    - 参与打分惩罚 -> 排除词会把相关性压低，挤掉真正的边缘政策；
    - 判定含摘要 -> 摘要里顺带提一句"公开征求意见"就误杀。

    所以排除只在**标题**里判，且只在**聚合期**硬过滤，不回写任何分数。

    两个典型用途（政策域）：

    - **征求意见稿**：还没生效的草案，不是"新政"。标题里稳定带
      "公开征求"/"意见征集"这类标记词。
    - **住建系统的非房产领域**：施工安全、管廊、燃气、计价定额、档案……
      这些确实是公文（能过白名单），但和"房地产政策"无关。

    Args:
        title: 文章标题
        exclude_groups: 组名 -> 关键词列表

    Returns:
        True = 命中排除组（应当剔除）
    """
    t = (title or "").lower()
    if not t:
        return False
    if _looks_like_column_page(title):
        return True
    for _group, keywords in exclude_groups.items():
        for kw in keywords:
            if kw and kw.lower() in t:
                return True
    return False


def _strip_site_suffix(title: str) -> str:
    """去掉标题尾部的站点名（"…_中国政府网" / "… - 上海市房屋管理局"）。

    只认普通分隔符 ``-`` 和 ``_``，**不认破折号 "—"** —— 标题里
    "（2026—2028年）》的通知" 这种日期区间含破折号，当成分隔符会把文种
    连同"的通知"一起切掉。

    而且尾部必须含机构特征词（政府/局/部/网…），否则 "…_最新政策" 这种
    栏目后缀不会被误切。
    """
    m = re.search(r"[-_]\s*([^-_]{2,24})$", title)
    if not m:
        return title
    tail = m.group(1)
    if any(h in tail for h in ("政府", "局", "部", "委", "厅", "中心", "网", "站", "平台")):
        return title[: m.start()]
    return title


def extract_doc_type(title: str) -> str | None:
    """抽文种（通知 / 办法 / 意见 / 条例 …）。

    取标题**末尾**最靠后的那个文种词，而不是第一个。

    为什么: 公文的文种在标题末尾（"…的通知""…的意见"）。标题中间出现的
    文种词通常是被引文件的名称或"征求意见"这类过程词：
    - "关于印发《…办法》的通知"   -> 末尾是"通知"，不是"办法"
    - "…的意见_最新政策_中国政府网" -> 去掉站点后缀后末尾是"意见"

    先清洗掉尾部噪声（"（…）"括号、" - 站点名"后缀），再看最后 12 个字。
    """
    if not title:
        return None
    t = _strip_site_suffix(title)
    t = re.sub(r"[（(][^）)]*[）)]\s*$", "", t)                  # 去掉尾部括号
    t = re.sub(r"\s+", "", t)
    window = t[-12:]

    best: tuple[int, int, str] | None = None
    for label, keywords in DOC_TYPES:
        for kw in keywords:
            start = window.find(kw)
            while start != -1:
                end = start + len(kw)
                cand = (end, len(kw), label)
                # 右端点更靠后的优先；右端点相同时取更长的词
                # （"评价管理办法" 里的 "办法" 右端相同，但该报 "管理办法"）
                if best is None or (cand[0], cand[1]) > (best[0], best[1]):
                    best = cand
                start = window.find(kw, start + 1)
    return best[2] if best else None


def extract_authority(title: str) -> str | None:
    """抽发布机构：标题里第一个"动作词"之前的那一段。

    "北京市住房和城乡建设委员会等4部门关于发布…的实施意见"
        -> "北京市住房和城乡建设委员会等4部门"
    "住房城乡建设部 中国人民银行关于印发《…》的通知"
        -> "住房城乡建设部 中国人民银行"
    """
    if not title:
        return None
    best: tuple[str, int] | None = None  # (机构名, 动作词位置)
    for word in _AUTHORITY_ACTION_WORDS:
        idx = title.find(word)
        if idx > 0 and (best is None or idx < best[1]):
            best = (title[:idx], idx)
    if not best:
        return None
    authority = best[0].strip(" 　的-—_|、,，。;；:：")
    # 标题前缀里的噪声："一图读懂|关于…"、"图解|…"、"解读|…"
    for noise in ("一图读懂", "图解", "政策解读", "解读", "一图看懂"):
        if authority.startswith(noise):
            authority = authority[len(noise) :].strip(" 　|")
    if len(authority) < 2 or len(authority) > 60:
        return None
    # 必须像个机构名（含量特征词），否则宁可留空
    if not any(hint in authority for hint in _INSTITUTION_HINTS):
        return None
    return authority


def extract_region(*texts: str | None) -> str | None:
    """抽地区：在给定文本里找第一个行政区/城市名。"""
    for text in texts:
        if not text:
            continue
        for region in REGIONS:
            if region in text:
                return region
    return None


def extract_effective_date(content: str) -> date | None:
    """抽生效日期："自2026年1月1日起施行"。"""
    if not content:
        return None
    m = _EFFECTIVE_DATE.search(content)
    if not m:
        return None
    try:
        return date(
            int(m.group("year")), int(m.group("month")), int(m.group("day"))
        )
    except ValueError:
        return None


def extract_policy_fields(
    title: str,
    content: str | None = None,
    source_name: str | None = None,
) -> PolicyFields:
    """从一篇政策文章里抽结构化字段。

    Args:
        title: 文章标题（机构、文号、文种主要在这里）
        content: 正文（生效日期在这里）
        source_name: 信源名（作为机构的兜底）

    Returns:
        PolicyFields —— 抽不到的字段是 None
    """
    title = (title or "").strip()

    doc_type = extract_doc_type(title)
    authority = extract_authority(title)

    # 机关代字比标题前缀更可靠："建督撤字〔2026〕279号" 这种纯文号标题
    # 抽不出标题前缀，但文号里的代字就是发文机关。
    if not authority:
        _num, code = extract_doc_number(title, content, None)
        # 代字也得像个机关（"建房规" 不像），否则宁可留空
        #
        # 还要**短**：机关代字通常是 2-5 字（"京建发""杭房局""川建行规"
        # "建办城函"），而"住房城乡建设部"（7 字）是**机关全称**。新闻报道
        # 的正文里常常引用部级文号（"住房城乡建设部〔2026〕xx号"），把全称
        # 当成代字就会给一条南京的报道填上"住房城乡建设部"当发文机关 ——
        # 填错比留空更糟。
        if code and len(code) <= 5 and any(hint in code for hint in _INSTITUTION_HINTS):
            authority = code

    if not authority and source_name:
        # 信源名形如 "北京市住建委-政策文件"，取第一段
        head = source_name.split("-")[0].strip()
        if 2 <= len(head) <= 30:
            authority = head

    # 文号要用机构校准：正文里引用的别的文件文号会排在本文件文号前面
    doc_number, number_authority = extract_doc_number(title, content, authority)
    if not authority and number_authority:
        if any(hint in number_authority for hint in _INSTITUTION_HINTS):
            authority = number_authority

    region = extract_region(authority, title, source_name)
    effective = extract_effective_date(content or "")

    return PolicyFields(
        issuing_authority=authority,
        region=region,
        doc_number=doc_number,
        doc_type=doc_type,
        effective_date=effective,
    )
