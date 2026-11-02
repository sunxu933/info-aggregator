"""创建「房地产政策」领域 + 入库已验证的政策信源种子。

幂等：可重复执行。域按 name 查重，信源按 url 查重。

词表设计
--------
primary（权重 1.5）= 政策发布本体信号：
    出现这些词基本就是一份政策/新政。

secondary（权重 1.0）= 政策周边信号：
    单独出现不足以判定是政策，但组合出现能提高相关性。

**刻意不放城市名**：域 1 的教训 —— 泛词（如 "AI"）会把泛 AI 站点放行，
城市名（如 "上海"）会让"提到上海的普通新闻"也算相关。城市维度由信源
（各城市住建局栏目页）承载，而不是由词表承载。

用法::
    python -u scripts/_seed_policy_domain.py            # 建域 + 入库信源
    python -u scripts/_seed_policy_domain.py --dry-run   # 只打印不写库
"""
import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.db.base import engine  # noqa: E402

# admin（username=admin, role=admin）持有现有 6 个域 / 1640 个信源。
# 用户作用域按 sources.user_id 过滤 —— 新源必须挂到同一个 user_id，
# 否则前端看不到文章。
ADMIN_USER_ID = "e8dcfbc6-e575-45b4-85c1-696528a091b7"

DOMAIN_NAME = "房地产政策"
DOMAIN_DESC = "全国各地房地产新政：部委与地方住建/房管部门的政策发布、解读与执行口径"

DOMAIN_KEYWORDS: dict[str, float] = {
    # 政策发布本体 —— 出现这些基本就是一份政策/新政
    "房地产政策": 1.5,
    "楼市新政": 1.5,
    "住房政策": 1.5,
    "限购": 1.5,
    "限售": 1.5,
    "限贷": 1.5,
    "首付比例": 1.5,
    "房贷利率": 1.5,
    "公积金政策": 1.5,
    "购房补贴": 1.5,
    "住房保障": 1.5,
    "保障性租赁住房": 1.5,
    "收储": 1.5,
    "以旧换新": 1.5,
    # 政策周边（工具/计划类）—— 单独出现不足以判定是政策
    "城市更新": 1.0,
    "老旧小区改造": 1.0,
    "土地供应": 1.0,
    "容积率": 1.0,
    "契税": 1.0,
    "租购并举": 1.0,
    "商品房销售制度": 1.0,
    "购房资格": 1.0,
    "住宅专项维修资金": 1.0,
    "房地产税": 1.0,
}

# 已用生产解析器实测通过的源（见 logs/_probe_policy_sources3.json）。
# fetch_interval_minutes=60：政策源需要"及时"，默认 web_scrape 每天一次太慢。
POLICY_SOURCES: list[dict[str, str]] = [
    # ---- 部委级 ----
    {"name": "住房城乡建设部", "url": "https://www.mohurd.gov.cn/", "tier": "ministry"},
    {"name": "中国政府网-政策", "url": "https://www.gov.cn/zhengce/", "tier": "ministry"},
    {"name": "中国人民银行-沟通交流", "url": "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html", "tier": "ministry"},
    {"name": "自然资源部-要闻动态", "url": "https://www.mnr.gov.cn/dt/ywbb/", "tier": "ministry"},
    # ---- 一线城市 ----
    {"name": "北京市住建委-政策文件", "url": "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml", "tier": "city"},
    {"name": "北京市住建委-政务公开", "url": "https://zjw.beijing.gov.cn/bjjs/zwgk46/index.shtml", "tier": "city"},
    {"name": "北京市住建委-公共租赁住房", "url": "https://zjw.beijing.gov.cn/bjjs/zfbz/ggzlzf/index.shtml", "tier": "city"},
    {"name": "上海市房管局-政策解读", "url": "https://fgj.sh.gov.cn/zcjd/index.html", "tier": "city"},
    {"name": "广州市住建局-政策法规", "url": "http://zfcj.gz.gov.cn/zwgk/zcfg/index.html", "tier": "city"},
    {"name": "广州市住建局-通知公告", "url": "http://zfcj.gz.gov.cn/zjyw/wygl/tzgg/index.html", "tier": "city"},
    {"name": "广州市住建局-房屋征收补偿", "url": "http://zfcj.gz.gov.cn/zjyw/fwgl/zwxx/fwzscq/index.html", "tier": "city"},
    {"name": "深圳市住建局-通知公告", "url": "https://zjj.sz.gov.cn/xxgk/tzgg/", "tier": "city"},
    # ---- 其他重点城市 ----
    {"name": "天津市住建委-图片新闻", "url": "https://zfcxjs.tj.gov.cn/xwzx_70/tpxw/", "tier": "city"},
    {"name": "天津市住建委-规范性文件", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/zcwj/wfwj/zcxwj/", "tier": "city"},
    {"name": "天津市住建委-政策解读", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/zcjdx/", "tier": "city"},
    {"name": "天津市住建委-房地产市场管理公示", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/fdcscglgsgg/", "tier": "city"},
    {"name": "重庆市住建委-政府公告", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/gsgg/", "tier": "city"},
    {"name": "重庆市住建委-住房保障动态", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/bmdt/bmdt_23631/", "tier": "city"},
    {"name": "南京市住建局-政务动态", "url": "https://fcj.nanjing.gov.cn/dtxx/zwdt/", "tier": "city"},
    # ---- 权威媒体 ----
    {"name": "证券时报", "url": "https://www.stcn.com/", "tier": "media"},
    {"name": "每日经济新闻", "url": "https://www.nbd.com.cn/", "tier": "media"},
]

FETCH_INTERVAL_MINUTES = 60


async def seed(dry_run: bool) -> None:
    async with engine.begin() as conn:
        # ---- 1) 域 ----
        domain_id = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = :n"), {"n": DOMAIN_NAME}
            )
        ).scalar()
        if domain_id is None:
            if dry_run:
                print(f"[dry-run] 将创建域 {DOMAIN_NAME}")
                domain_id = -1
            else:
                domain_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO domains (name, description, keywords, status, user_id, created_at, updated_at)
                            VALUES (:n, :d, CAST(:k AS jsonb), 'active', :u, now(), now())
                            RETURNING id
                            """
                        ),
                        {
                            "n": DOMAIN_NAME,
                            "d": DOMAIN_DESC,
                            "k": json.dumps(DOMAIN_KEYWORDS, ensure_ascii=False),
                            "u": ADMIN_USER_ID,
                        },
                    )
                ).scalar()
                print(f"创建域 id={domain_id} name={DOMAIN_NAME}")
        else:
            print(f"域已存在 id={domain_id} name={DOMAIN_NAME}")
            if not dry_run:
                await conn.execute(
                    text(
                        """
                        UPDATE domains
                        SET description = :d,
                            keywords = CAST(:k AS jsonb),
                            status = 'active',
                            updated_at = now()
                        WHERE id = :i
                        """
                    ),
                    {
                        "d": DOMAIN_DESC,
                        "k": json.dumps(DOMAIN_KEYWORDS, ensure_ascii=False),
                        "i": domain_id,
                    },
                )
                print("  已更新词表与描述")

        # ---- 2) 信源 ----
        created = skipped = 0
        for src in POLICY_SOURCES:
            exists = (
                await conn.execute(
                    text("SELECT id FROM sources WHERE url = :u LIMIT 1"), {"u": src["url"]}
                )
            ).scalar()
            if exists is not None:
                skipped += 1
                print(f"  跳过（已存在 id={exists}）: {src['name']}")
                continue
            if dry_run:
                print(f"[dry-run] 将插入信源: {src['name']}  60 分钟")
                created += 1
                continue
            await conn.execute(
                text(
                    """
                    INSERT INTO sources
                        (domain_id, user_id, name, url, rss_url, fetch_strategy, source_type,
                         status, is_active, fetch_interval_minutes, discovery_method,
                         authority_samples, crawl_success_rate, consecutive_failures,
                         created_at, updated_at)
                    VALUES
                        (:dom, :u, :n, :url, NULL, 'web_scrape', 'web',
                         'active', true, :iv, 'policy_seed',
                         0, 0.0, 0,
                         now(), now())
                    """
                ),
                {
                    "dom": domain_id,
                    "u": ADMIN_USER_ID,
                    "n": src["name"],
                    "url": src["url"],
                    "iv": FETCH_INTERVAL_MINUTES,
                },
            )
            created += 1
            print(f"  插入信源: {src['name']:<28} {src['url']}")

        print(f"\n域 id={domain_id}；新建信源 {created}，跳过 {skipped}")
        if not dry_run:
            cnt = (
                await conn.execute(
                    text("SELECT count(*) FROM sources WHERE domain_id = :d"), {"d": domain_id}
                )
            ).scalar()
            print(f"该域现有信源数: {cnt}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    import asyncio

    asyncio.run(seed(args.dry_run))
