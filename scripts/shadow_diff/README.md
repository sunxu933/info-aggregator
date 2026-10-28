# 影子差分工具 (shadow differential)

> 目的:把「瘦身后能力没打折扣」从**我的断言**变成**可复现的实验结论**。
>
> 方法:让**瘦身+修复前的胖版**与**当前瘦版**在同一批输入上并行跑同一段代码,
> 逐字段比对产出。任何差异都必须能被指到具体代码行。
>
> 完整结论见 [`docs/CAPABILITY-MATRIX.md`](../../docs/CAPABILITY-MATRIX.md)。

---

## 核心原则

| 原则 | 具体做法 |
|---|---|
| 探针对两版中立 | 只调用两版**都公开存在**的任务入口(`app.tasks.scoring_tasks.*`),不碰任一版本内部结构 |
| 除代码外一切相同 | 两版共用**同一份 `.env`**、**同一个影子库**、**同一批 Redis db**,只有 `PYTHONPATH` 指向不同代码树 |
| **输入必须冻结** | 样本落成 `sample.json` 入库,所有轮次用同一份 —— 主库是活的,「最新 10 篇」会变 |
| **缓存必须清在正确的 db** | 清 `REDIS_URL` 指向的那个 db,**不能**连默认 db 0(db 0 是生产库) |
| **自差分必须冷缓存** | 同版本跑两遍只有在**缓存真的清掉**时才是 LLM 确定性实验;命中缓存等于没跑 |
| 真实输入 | 样本取自主库中**真正走过 Stage 2** 的 10 篇文章(合成文本走不到真实 LLM 解析路径) |
| 按序号对齐 | 两次 seed 的 `article_id` 必然不同,一切比对按 **seed 序号** 对齐 |
| 污染可证 | 差分只写影子库;`ia_archaeology.py` 会验主库 `PROBE-%` 记录数为 0 |
| **JSON 键会变字符串** | `per_article` 的键在 JSON 里是字符串,用 int 去 get 会全落空 → 两边都在比空字典 → 永远报"完全一致" |

---

## 前置条件

```powershell
cd F:\学习\opensearch\info-aggregator

# 1. 胖版工作树(在胖版的 commit 上开一个 worktree)
git worktree add .shadow-fat 0705238

# 2. 隔离影子库 + pgvector + Alembic 迁移到 head
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_setup_shadow.py

# 3. 冻结输入样本(只需做一次;sample.json 已入库)
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_dump_sample.py

# 4. 胖版最少可启动化:只需 UTF-8 环境变量 + 同一份 .env
#    (慢速 API 的 limit/timeout 用环境变量覆盖,不改胖版算法)
```

`.shadow-fat/` 已写入 `.git/info/exclude`,不会进版本库。

---

## 复现步骤

```powershell
cd F:\学习\opensearch\info-aggregator

# 跑胖版(3 轮)
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatA.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatB.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatC.json

# 跑瘦版(3 轮)
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimA.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimB.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimC.json

# 两两比对
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_diff.py probe_fatA.json probe_slimA.json

# 重复实验分析:把「代码差异」与「LLM 噪声」分开
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_repeat.py fat probe_fatA.json probe_fatB.json probe_fatC.json -- slim probe_slimA.json probe_slimB.json probe_slimC.json
```

> ⚠️ 阶段二走真实 LLM(DeepSeek)。**`temperature=0` 并不保证确定性** ——
> 实测同一份代码、同一份输入连跑两遍,10 篇里有 3 篇的 p2 分数不同。
> 所以 p2 层**不能**用单次两版比对来判定等价,必须用重复实验比较
> 「跨版本差距」与「同版本内噪声幅度」。

---

## 脚本清单

| 脚本 | 作用 |
|---|---|
| `ia_setup_shadow.py` | 建影子库 + 装 pgvector + `alembic upgrade head` |
| `ia_dump_sample.py` | 把主库「最新 10 篇已评分文章」冻结成 `sample.json` |
| `ia_probe.py` | 能力探针本体:seed 冻结样本 → 跑三阶段 → 回读分数 → 探四层去重 → 落 JSON |
| `ia_run_probe.py` | 在指定版本上跑探针(统一 env、**清对 db 的缓存**、绝对化路径) |
| `ia_diff.py` | 两份 JSON 的逐字段差分报告(含相关性分反推) |
| `ia_attrib.py` | Top20 排名差异归因 + 阶段一单独一致性判定 |
| `ia_repeat.py` | **重复实验分析**:gap vs 噪声带,判定代码差异 |
| `ia_witness.py` | 活库「见证值」+ API 端点清单(只查数据不看代码) |
| `ia_archaeology.py` | 活库污染检查 + git 考古(模块最后提交时间) |

---

## 实测结论(2026-10-28)

### 分层判定

| 层 | 判据 | 结果 |
|---|---|---|
| 阶段一 p1_*(确定性) | 同版本内多轮 spread 必须 = 0;跨版本 gap 必须 = 0 | ✅ **完全等价** |
| 四层去重(确定性) | kept 计数多轮一致 | 🔴 胖 **0** → 瘦 **3**,**唯一真实能力差异** |
| Top20 **集合** | 按 seed 序号 | ✅ **10/10 完全相同**(所有轮次) |
| Top20 **排序** | 按 seed 序号 | ⚠️ rank 互换,源于 p2 抖动 |
| 阶段二 p2_*(LLM) | 跨版本 gap vs 同版本内 spread | ⚠️ **落在噪声带内**,单次比对无法证明等价 |

### 关键机制:LLM 在 temperature=0 下仍不确定

实测 **fat vs fat**(同一份代码、同一份冻结样本、无缓存)→ **3/10 篇 p2 不同**;
**fat vs slim** → 同样 **3/10 篇**,差异落在相同序号上。
两者幅度一致 ⇒ **胖瘦之间观测到的 p2 差异无法与同版本噪声区分**。

> ⚠️ 早期我曾用「瘦版跑两遍 0/10 一致」当作确定性证据 —— **那个结论是错的**:
> 当时的缓存清理连的是 db 0(生产库)而不是影子库 db 10,影子缓存从未清过,
> 第二轮其实**命中了缓存**。修正后真相是 LLM 本身不确定。

### 胖版 kept=0 的根因(已在胖版源码坐实)

`app/services/content_fetcher/deduplicator/cross_source_dedup.py` 的 URL 去重层:

```python
duplicate_status = await self._batch_check_urls(urls)   # Redis 不可用时返回 {}
...
for article, is_dup in zip(articles, duplicate_status.values()):   # zip 产出 0 个元素
```

`zip()` 两边长度不一致时**静默截断到最短**,于是**整批文章被丢弃** ——
这不是「去重」,是「静默删除」。

同一处 bug 解释了三组历史异常:

- `articles.is_duplicate` 恒为 0(980 篇全是 0)
- 信源池 1661 个源只抓到 51 个
- `source_links` 表恒为空(出链扩散从未写出链接关系)

瘦版修法:URL 层按 key 取值(`duplicate_status.get(article.url, False)`),
Redis 不可用时全部视为非重复 → 批次保留。

### 附带发现:LLM 的阶段二相关性分从不落库

`p2_raw_score = 0.25*depth + 0.25*uniqueness + 0.25*relevance_s2 + 0.20*timeliness + 0.05*heuristic`,
其中 `relevance_s2` 是 LLM 产物、占 25% 权重,但 **`models/article.py` 里没有这一列**。
后果:占四分之一权重的信号**事后完全不可审计**。`ia_diff.py` 只能靠反推得到它。

---

## 这次差分**没有**覆盖什么(诚实边界)

| 未覆盖 | 原因 |
|---|---|
| 围栏解析失败(```` ```json ````)复现 | 需要特定 LLM 响应,本次样本未触发 |
| 信源发现全链路 | 需要真实 HTTP 外网抓取,非隔离可控 |
| 真实 HTTP 抓取 | 同上 |
| 反馈闭环端到端 | 需要人工反馈 + 聚合重算 |
| API 契约在胖版上的对照 | 12 项验收脚本只跑瘦版 —— **这是自证,不是差分**,本轮已明确标注 |

阶段二受 LLM 不确定性影响,**不能**用它证明两版行为完全等价;
能证明的是「确定性层等价、LLM 层的差异落在噪声带内」。

---

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `PROBE_SHADOW_DB` | `info_aggregator_shadow` | 影子库名 |
| `PROBE_MAIN_DB` | `info_aggregator` | 主库名(取样本用) |
| `PROBE_REDIS_DB` | `10` | 影子 Redis db(broker/result/ratelimit 依次 +1/+2/+3) |
| `PROBE_PG_HOST` / `PROBE_PG_PORT` | `localhost` / `5433` | PostgreSQL |
| `PROBE_PG_USER` / `PROBE_PG_PASSWORD` | `postgres` / `postgres` | PostgreSQL |
| `PROBE_MAIN_DSN` | 见上 | 直接指定主库 DSN 时优先 |
| `PROBE_SAMPLE_FILE` | `scripts/shadow_diff/sample.json` | 冻结样本;置空则实时取主库最新 10 篇 |
