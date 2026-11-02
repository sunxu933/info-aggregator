r"""清理政策域已入库文章里的噪音。

两类
----
1) **已移除源的文章**（媒体首页源：证券时报 116 篇、每日经济新闻 14 篇）
   —— 源已软删除，这些文章是股市/财经新闻，与房地产新政无关。

2) **活跃源里的栏目页/首页条目**（"法律声明""2026年""欢迎访问…网站"）
   —— 抓取侧已加链接文本过滤（``web_worker._is_junk_link_text``），
   但库里这些是修复前抓的。

判据只用**标题整体匹配**，不做 URL 推断
--------------------------------------
踩过的坑：URL 判据（"URL 不带文章 ID 就是栏目页"）会误杀真政策 ——
  "市住房城乡建设委 市民政局关于住房租赁补贴有关政策的通知_规范性文件_政务公开"
      URL .../202603/t20260331_7273553.html     ← 真政策，t20\d{6} 本该匹配
  "关于公开征求《广州市加快电网建设规定（修订稿）》意见的公告"
      URL /hdjlpt/yjzj/answer/52723             ← 真政策，栏目形态特殊
标题也不能用"包含"匹配 —— 真政策标题里就带"规范性文件"（栏目名后缀）。

所以：标题必须**整体等于**栏目词才算噪音。

用法::  python -u scripts/_clean_policy_noise.py [--dry-run]
"""
import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402

# 标题**整体**是这些词 → 栏目页/页脚，不是文章
NOISE_TITLE_EXACT = re.compile(
    r"^(?:"
    r"法律声明"
    r"|规范性文件"
    r"|法规规章"
    r"|部门动态"
    r"|科技创新与推广"
    r"|群众信访"
    r"|\d{4}年?"
    r"|合同|招标公告|信息公开|办事指南"
    r")\s*$"
)

# 以"欢迎访问"开头 → 站点首页
NOISE_TITLE_PREFIX = re.compile(r"^欢迎访问")

# "站点名-栏目名" / "站点名_栏目名" 形态（栏目页）
NOISE_TITLE_SUFFIX = re.compile(
    r"[-_]\s*(?:部门动态|政务动态|房地产市场管理公示公告|政策法规|通知公告|规划计划)$"
)

# 站点名里带"_复制" → 政府站 CMS 的列表页标题
NOISE_TITLE_COPY = re.compile(r"_复制")

# 标题形如"房屋征收拆迁 - 广州市住房和城乡建设局网站"（短词 + 站点名）
NOISE_TITLE_SITE_SUFFIX = re.compile(r"^.{1,10}\s*-\s*.{0,20}网站$")

# 多个部门名罗列（首页导航页）—— 计数而非连续匹配（部门名之间有空格）
DEPT_NAME = re.compile(r"[市省县区][\u4e00-\u9fa5]{1,8}(?:委|局|办|府|厅)")

# 查询表单页（"经适房上市出售承诺书查询"）
NOISE_TITLE_QUERY = re.compile(r"查询$")


def is_noise_title(title: str | None) -> bool:
    """标题整体是否是栏目页/页脚词。"""
    t = (title or "").strip()
    if not t:
        return True
    # 换行/多余空白归一（政府站标题常带换行与制表符）
    t = re.sub(r"\s+", " ", t).strip()
    if NOISE_TITLE_EXACT.match(t):
        return True
    if NOISE_TITLE_PREFIX.match(t):
        return True
    if NOISE_TITLE_SUFFIX.search(t):
        return True
    if NOISE_TITLE_COPY.search(t):
        return True
    if NOISE_TITLE_SITE_SUFFIX.match(t):
        return True
    if len(DEPT_NAME.findall(t)) >= 4:
        return True
    if NOISE_TITLE_QUERY.search(t) and len(t) <= 15:
        return True
    return False


async def main(dry_run: bool) -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT a.id, a.title, a.url, a.word_count, s.name, s.status
                    FROM articles a JOIN sources s ON s.id = a.source_id
                    WHERE a.domain_id = :d AND a.is_deleted = false
                    ORDER BY a.id
                    """
                ),
                {"d": dom},
            )
        ).all()

    from_removed_src = [r for r in rows if r[5] == "deleted"]
    title_noise = [r for r in rows if r[5] != "deleted" and is_noise_title(r[1])]
    noise_ids = {r[0] for r in from_removed_src} | {r[0] for r in title_noise}

    print(f"政策域共 {len(rows)} 篇")
    print(f"  已移除源的文章: {len(from_removed_src)} 篇（源已软删除）")
    print(f"  活跃源里的栏目页: {len(title_noise)} 篇")
    for r in title_noise:
        print(f"    [{r[0]}] (wc={r[3]}) {str(r[1])[:46]}")

    if dry_run:
        print("\n[dry-run] 未删除。去掉 --dry-run 执行。")
        return

    if not noise_ids:
        print("无需删除")
        return

    ids = sorted(noise_ids)
    async with engine.begin() as conn:
        # 软删除：articles.is_deleted 是既有的"不展示"标记
        res = await conn.execute(
            text(
                """
                UPDATE articles
                SET is_deleted = true,
                    updated_at = now()
                WHERE id = ANY(:ids)
                """
            ),
            {"ids": ids},
        )
        print(f"已软删除 {res.rowcount} 篇噪音文章")

        left = (
            await conn.execute(
                text(
                    """
                    SELECT count(*) FROM articles
                    WHERE domain_id = :d AND is_deleted = false
                    """
                ),
                {"d": dom},
            )
        ).scalar()
        print(f"政策域剩余有效文章: {left}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))
