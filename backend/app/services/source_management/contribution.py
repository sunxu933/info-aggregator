"""信源贡献分与零贡献信源自动停用。

系统里信源池只进不出: 自动晋升可以无限往里加源, 但没有"这个源值不值得
继续抓"的退出机制。30 天窗口的实测 (2026-11-25, 生产副本):

- 116 个有产出的源里, 16 个对题率 ≤ 10%; 其中 COINOTAG 一个源 30 天抓了
  331 篇、0 篇对题、0 次上榜 —— 全部白抓 (抓取 + embedding + 评分 + 存储)。
- 注意**不能**只看对题率: 临沂/南昌住建局的对题率只有 6~8%, 但它们是政策
  域的核心一手源, 都上过榜。对题率低在政府站上是相关性打分的已知短板
  (词面匹配), 不是源真的没用。

停用条件 (任一路径命中即停, 都要求"0 次上榜"豁免):

    路径 1 (零对题): 30 天评分文章数 >= MIN_SCORED_ARTICLES (20)
                     且 on_topic_ratio <= MAX_ON_TOPIC_RATIO (0.10)
                     且 30 天内 0 次 Top20
    路径 2 (负反馈, 2026-11-27 新增): 30 天评分文章数 >= MIN_SCORED_ARTICLES
                     且 负反馈篇数 >= NEGATIVE_FEEDBACK_MIN (3)
                     且 0 次 Top20

    负反馈 (读者点"差") 是**直接的人的信号**, 比相关性代理可靠 —— 相关性
    打分对政府站有已知短板 (词面匹配), 但读者说"差"就是差。路径 2 的
    样本门槛更低 (无 10% 对题率要求), 因为它是人工判断。

只处理 status=active 的源, 永不覆盖人工停用; 停用写 status="inactive"
(不是 "suspended" —— 那个状态过了熔断冷却期会被调度器重新拾起), 原因
与统计写进 discovery_metadata.auto_suspended, 可在 PC/小程序里手动重新启用。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, select

from app.models.article import Article
from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 停用门槛 (见模块 docstring 的实测依据)
WINDOW_DAYS = 30
MIN_SCORED_ARTICLES = 20
MAX_ON_TOPIC_RATIO = 0.10
ON_TOPIC_THRESHOLD = 0.3  # 与 /content 入场门槛同一把尺子
# 负反馈路径的样本门槛: 3 篇被读者点"差"且 0 次上榜 (无对题率要求,
# 人工判断比相关性代理可靠; 样本要求比路径 1 低但仍是 3 篇起)
NEGATIVE_FEEDBACK_MIN = 3
# 政府域名豁免: 相关性打分对政府站有系统性短板 (词面匹配, 住建厅类
# 源对题率仅 0~8% 但都是一手权威源且上过榜)。dry-run 实测曾把
# "浙江省住房和城乡建设厅"列入停用名单 —— 一旦误停, 损失的是最
# 有价值的信源类别。这类源只进报告, 永不自动停用。
GOV_EXEMPT_MARKER = ".gov.cn"


@dataclass
class SourceContribution:
    """单个信源在一个窗口内的产出画像。"""

    source_id: int
    name: str
    fetched: int = 0
    scored: int = 0
    on_topic: int = 0
    top20: int = 0
    feedback_negative: int = 0

    @property
    def on_topic_ratio(self) -> float:
        return self.on_topic / self.scored if self.scored else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "name": self.name,
            "fetched": self.fetched,
            "scored": self.scored,
            "on_topic": self.on_topic,
            "on_topic_ratio": round(self.on_topic_ratio, 3),
            "top20": self.top20,
            "feedback_negative": self.feedback_negative,
        }


@dataclass
class ContributionReport:
    window_days: int = WINDOW_DAYS
    evaluated: int = 0
    suspended: list[dict[str, Any]] = field(default_factory=list)
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_days": self.window_days,
            "evaluated": self.evaluated,
            "suspended_count": len(self.suspended),
            "suspended": self.suspended,
            "dry_run": self.dry_run,
        }


async def compute_contributions(
    db: Any,
    window_days: int = WINDOW_DAYS,
    min_scored: int = 1,
) -> dict[int, SourceContribution]:
    """按聚合查询算出每个源的产出画像（一次 SQL，不在 Python 里累明细）。"""
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=window_days)
    scored_expr = func.count(
        case((Article.p1_relevance_score.is_not(None), Article.id))
    )
    on_topic_expr = func.count(
        case((Article.p1_relevance_score >= ON_TOPIC_THRESHOLD, Article.id))
    )
    top20_expr = func.count(case((Article.is_top20.is_(True), Article.id)))
    negative_expr = func.count(case((Article.hidden_by_feedback.is_(True), Article.id)))

    rows = (await db.execute(
        select(
            Source.id,
            Source.name,
            func.count(Article.id).label("fetched"),
            scored_expr.label("scored"),
            on_topic_expr.label("on_topic"),
            top20_expr.label("top20"),
            negative_expr.label("feedback_negative"),
        )
        .join(Article, Article.source_id == Source.id)
        .where(
            Article.fetched_at >= since,
            Article.is_deleted.is_not(True),
            Article.is_duplicate.is_not(True),
        )
        .group_by(Source.id, Source.name)
        .having(func.count(Article.id) > 0)
    )).all()

    out: dict[int, SourceContribution] = {}
    for r in rows:
        if int(r.scored or 0) < min_scored and int(r.fetched or 0) < min_scored:
            continue
        out[int(r.id)] = SourceContribution(
            source_id=int(r.id),
            name=str(r.name),
            fetched=int(r.fetched or 0),
            scored=int(r.scored or 0),
            on_topic=int(r.on_topic or 0),
            top20=int(r.top20 or 0),
            feedback_negative=int(r.feedback_negative or 0),
        )
    return out


def is_ineffective(c: SourceContribution) -> bool:
    """是否满足自动停用门槛（见模块 docstring 的两条路径）。"""
    if c.scored < MIN_SCORED_ARTICLES or c.top20 != 0:
        return False
    # 路径 1: 零对题
    if c.on_topic_ratio <= MAX_ON_TOPIC_RATIO:
        return True
    # 路径 2: 负反馈 —— 读者点了"差"且从未上过榜
    if c.feedback_negative >= NEGATIVE_FEEDBACK_MIN:
        return True
    return False


async def suspend_ineffective_sources(
    db: Any,
    *,
    dry_run: bool = False,
    window_days: int = WINDOW_DAYS,
) -> ContributionReport:
    """评估全部 active 源, 把零贡献源置为 inactive 并记录原因。

    dry_run=True 时只报告不动库 —— 上线前先用它核对一遍候选名单。
    """
    report = ContributionReport(window_days=window_days, dry_run=dry_run)
    contributions = await compute_contributions(db, window_days=window_days)

    active_rows = (await db.execute(
        select(Source).where(
            and_(Source.status == "active", Source.is_active.is_(True))
        )
    )).scalars().all()

    for source in active_rows:
        c = contributions.get(source.id)
        if c is None:
            continue
        report.evaluated += 1
        if not is_ineffective(c):
            continue
        if GOV_EXEMPT_MARKER in (source.url or ""):
            logger.warning(
                "信源 %s (%s) 满足停用门槛但为政府域名 —— 按豁免规则跳过",
                source.id, source.name,
            )
            continue

        reason = (
            f"30 天抓 {c.fetched} 篇/评分 {c.scored} 篇, 对题率 "
            f"{c.on_topic_ratio:.0%}, 0 次上榜, 负反馈 {c.feedback_negative} 篇"
            " —— 自动停用"
        )
        entry = {
            **c.to_dict(),
            "reason": reason,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        report.suspended.append(entry)
        if not dry_run:
            meta = dict(source.discovery_metadata or {})
            history = meta.get("auto_suspended") or []
            meta["auto_suspended"] = history + [entry]
            source.discovery_metadata = meta
            source.status = "inactive"
            source.is_active = False
            logger.warning(
                "信源自动停用 id=%s %s: %s", source.id, source.name, entry["reason"],
            )

    if not dry_run:
        await db.flush()
    logger.info(
        "信源贡献评估完成: 窗口 %d 天, 评估 %d 个 active 源, 停用 %d 个 (dry_run=%s)",
        window_days, report.evaluated, len(report.suspended), dry_run,
    )
    return report
