"""One-off: define domain 9's semantic_config and measure its effect offline.

Nothing is written to the database unless ``--apply`` is passed.

The vocabulary was mined from real articles (see _mine_vocab.py): the
on-topic side from the domain's Top20 hitters and top-quartile relevance
sources, the off-topic side from the sources that were just deactivated
(local government / lottery / sports / lifestyle / legal / forums).

Why the config alone was not enough: ``semantic_config`` used to be read
ONLY on the no-embedding fallback path, and every domain and every article
has embeddings -- so the S5 migration put the vocabulary into
``domains.semantic_config`` where it was never evaluated. The merge into
the cosine path lives in ``app/tasks/scoring_tasks.py``.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.services.scoring.aggregator import ScoreAggregator  # noqa: E402
from app.tasks.scoring_tasks import _calculate_relevance  # noqa: E402

DOMAIN = 9

NEW_CONFIG = {
    "tech_groups": {
        # 组 1 刻意用"AI + 常见搭配"而不是裸 "AI": 匹配是子串匹配,
        # 裸 "ai" 会命中 email / detail / maintain 之类的英文单词。
        # 标题里实际出现的是「AI预算」「AI电影」「AI助手」「AI平台」这类搭配。
        "AI应用与产品": [
            "AI应用", "AI产品", "AI公司", "AI平台", "AI助手", "AI模型", "AI服务",
            "AI业务", "AI工具", "AI系统", "AI生态", "AI场景", "AI产品线", "AI品牌",
            "AI创业", "AI融资", "AI独角兽", "AI赛道", "AI公司", "AI应用公司",
            "大模型公司", "人工智能公司",
        ],
        "AI落地与转型": [
            "AI落地", "AI应用落地", "AI转型", "智能化转型", "数字化转型", "AI赋能",
            "AI工作流", "AI编程", "Copilot", "AI客服", "AI办公", "AI智能体", "AI Agent",
            "企业AI", "AI业务场景", "AI场景落地", "AI应用实践",
        ],
        "大模型与基础模型": [
            "大模型", "大语言模型", "LLM", "GPT", "生成式", "生成式AI", "GenAI",
            "AIGC", "多模态", "智能体", "预训练", "模型训练", "微调", "推理",
            "Transformer", "RAG", "MCP", "Agent", "基础模型",
        ],
        "AI算力与基础设施": [
            "算力", "AI芯片", "GPU", "数据中心", "云原生", "Kubernetes",
            "向量数据库", "MLOps", "模型部署", "推理服务", "云计算", "Bedrock",
            "AI基础设施", "AI服务器", "智算",
        ],
        "AI技术方法": [
            "机器学习", "深度学习", "神经网络", "算法模型", "训练数据", "强化学习",
            "自然语言处理", "计算机视觉", "智能搜索", "智能推荐", "AI算法", "人工智能",
            "智能识别", "大模型推理",
        ],
        "AI行业场景": [
            "智能制造", "智能驾驶", "AI医疗", "AI金融", "AI教育", "AI安全", "AI治理",
            "智能硬件", "AI内容", "AI营销", "AI Agent", "AI应用案例", "AI落地案例",
            "具身智能", "机器人",
        ],
    },
    "off_topic_groups": {
        "地方政务与经信": [
            "工业和信息化厅", "信息化厅", "经信局", "经信厅", "自治区工业", "市工业",
            "省工业", "政府信息公开", "管理办法", "申报", "公示", "齐鲁网", "政务",
            "应急管理厅", "发展和改革委员会", "教育厅", "财政厅", "管委会",
            "地方新闻", "民生频道", "齐鲁频道", "山东新闻",
        ],
        "彩票博彩": ["彩票", "体彩", "足彩", "网易彩票", "开奖", "大乐透", "双色球"],
        "体育赛事": ["体育", "赛事", "足球", "篮球", "NBA", "世界杯", "英超", "西甲"],
        "生活时尚美食": [
            "生活频道", "美食", "时尚", "旅游", "星座", "菜谱", "情感", "婚恋", "育儿",
        ],
        "法治司法": [
            "法治频道", "法院", "检察院", "司法", "普法", "案件", "判决", "检察日报",
            "正义网", "民警", "被执行人", "开庭",
        ],
        "消费娱乐营销": [
            "直播带货", "直播电商", "明星代言", "代言人", "种草", "私域流量", "新消费",
            "双十一购物", "618大促", "内卷价格战", "白嫖", "网红经济", "饭圈",
        ],
        "学术社科与军事": [
            "马克思主义", "哲学", "考古", "方志", "地方志", "学报", "历史研究",
            "军事", "思政", "史料", "碑刻",
        ],
    },
}


async def evaluate(domain_id: int, config: dict | None, days: int = 30) -> list[dict]:
    async with get_db_context() as db:
        q = text(
            """
            SELECT a.id, a.title, a.excerpt, a.score_date::text,
                   a.embedding::real[] AS emb,
                   a.p1_timeliness_score, a.p1_importance_score,
                   a.p2_raw_score, a.p1_raw_score, a.is_top20,
                   d.embedding::real[] AS domain_emb, d.keywords, d.name, d.description
            FROM articles a JOIN domains d ON d.id = a.domain_id
            WHERE a.domain_id = :d
              AND a.fetched_at > now() - make_interval(days => :days)
              AND a.p1_raw_score IS NOT NULL
            ORDER BY a.score_date DESC NULLS LAST
            """
        )
        rows = (await db.execute(q, {"d": domain_id, "days": days})).all()
        out = []
        for r in rows:
            # 列顺序: 0 id, 1 title, 2 excerpt, 3 score_date, 4 a.embedding,
            #         5 timeliness, 6 importance, 7 p2_raw, 8 p1_raw, 9 is_top20,
            #        10 d.embedding, 11 d.keywords, 12 d.name, 13 d.description
            kw = r[11] or {}
            kw_list = list(kw.keys()) if isinstance(kw, dict) else list(kw or [])
            kw_w = kw if isinstance(kw, dict) else {k: 1.0 for k in kw_list}
            rel, _conf = _calculate_relevance(
                _FakeArticle(title=r[1], excerpt=r[2], embedding=r[4]),
                domain_keywords=kw_list,
                domain_keywords_with_weights=kw_w,
                domain_name=r[12] or "",
                domain_description=r[13] or "",
                domain_embedding=r[10],
                semantic_config=config,
            )
            p1_new = ScoreAggregator().aggregate_stage1({
                "p1_relevance_score": rel,
                "p1_timeliness_score": r[5],
                "p1_importance_score": r[6],
            })
            p2 = r[7] if r[7] is not None else 0.5
            out.append({
                "id": r[0], "title": r[1], "score_date": r[3],
                "rel_old": r[6] is not None and None,  # placeholder
                "p1_old": r[8], "p1_new": p1_new, "p2": p2,
                "final_old": (r[8] or 0.5) * 0.3 + p2 * 0.7,
                "final_new": p1_new * 0.3 + p2 * 0.7,
                "is_top20": r[9],
            })
        return out


class _FakeArticle:
    """Minimal stand-in for the ORM object the scorer reads."""

    def __init__(self, title, excerpt, embedding):
        self.title = title
        self.excerpt = excerpt
        self.embedding = embedding
        self.content = ""


async def main() -> None:
    apply = "--apply" in sys.argv

    # 每个域用它自己的配置: domain 9 用新挖的词表, 其余域用库里已有的
    async with get_db_context() as db:
        rows = (
            await db.execute(text("SELECT id, semantic_config FROM domains"))
        ).all()
    existing = {r[0]: r[1] for r in rows}

    for did in (9, 1):
        config = NEW_CONFIG if did == 9 else existing.get(did)
        if did != 9 and not config:
            print(f"  domain {did} 没有 semantic_config, 跳过")
            continue
        old = await evaluate(did, None)
        new = await evaluate(did, config)
        print("=" * 84)
        print(f"  domain {did} 的相关性分布 (近30天, {len(old)} 篇)")
        print("=" * 84)
        if not old:
            print("  (无数据)")
            continue

        def stats(rows, key):
            vals = sorted(x[key] for x in rows)
            n = len(vals)
            mean = sum(vals) / n
            sd = (sum((v - mean) ** 2 for v in vals) / n) ** 0.5
            return mean, sd, vals[n // 2]

        m_o, s_o, md_o = stats(old, "p1_old")
        m_n, s_n, md_n = stats(new, "p1_new")
        print(f"  p1_raw_score  旧: 均值 {m_o:.3f} 标准差 {s_o:.3f} 中位 {md_o:.3f}")
        print(f"  p1_raw_score  新: 均值 {m_n:.3f} 标准差 {s_n:.3f} 中位 {md_n:.3f}")
        # rank 变化: 按 final 分排出来的名次是否变了
        def ranks(rows, key):
            order = sorted(rows, key=lambda x: -x[key])
            return {x["id"]: i for i, x in enumerate(order)}

        r_old = ranks(old, "final_old")
        r_new = ranks(new, "final_new")
        moved = sum(1 for k in r_old if r_old[k] != r_new.get(k))
        print(f"  Top20 名次变化      : {moved} / {len(old)} 篇的名次变了")

        # Top20 simulation on the most recent score_date that actually has
        # scored articles -- the current UTC day is still being scored.
        latest = max(
            (x["score_date"] for x in old
             if x["score_date"] and x["p2"] is not None),
            default=None,
        )
        if latest:
            day_old = [x for x in old if x["score_date"] == latest]
            day_new = [x for x in new if x["score_date"] == latest]
            t_old = sorted(day_old, key=lambda x: -x["final_old"])[:20]
            t_new = sorted(day_new, key=lambda x: -x["final_new"])[:20]
            ids_old = {x["id"] for x in t_old}
            ids_new = {x["id"] for x in t_new}
            print(f"\n  模拟 Top20 (score_date={latest}, 候选 {len(day_old)} 篇)")
            print(f"    旧 Top20 {len(t_old)} 篇, 新 Top20 {len(t_new)} 篇, 重合 {len(ids_old & ids_new)} 篇")
            print("    新 Top20 前 20:")
            for i, x in enumerate(sorted(day_new, key=lambda y: -y["final_new"])[:20], 1):
                mark = "*" if x["id"] in ids_old else " "
                print(f"     {mark}#{i:<3}{x['final_new']:.4f}  {str(x['title'])[:56]}")
        print()

    if apply:
        async with get_db_context() as db:
            await db.execute(
                text("UPDATE domains SET semantic_config = :cfg WHERE id = :d"),
                {"cfg": json.dumps(NEW_CONFIG, ensure_ascii=False), "d": DOMAIN},
            )
            await db.commit()
            r = (await db.execute(text(
                "SELECT semantic_config IS NOT NULL FROM domains WHERE id=:d"), {"d": DOMAIN}
            )).scalar()
            print(f"已写入 domain {DOMAIN} 的 semantic_config (存在={r})")
    else:
        print("(加 --apply 才会写库)")


asyncio.run(main())
