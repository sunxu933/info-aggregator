# 能力矩阵与影子差分报告

> 生成日期:2026-10-28
> 对比基线:`0705238`(瘦身前)vs `babd2a7`(修复+瘦身后)
> 方法:两版代码在**隔离的影子库**(`info_aggregator_shadow`)+**隔离 Redis db(10/11/12/13)**
> 上并行跑**同一份探针脚本**、**同一份冻结样本**,**各跑 3 轮**,逐篇比对产出。
>
> 证据分级:
> - **[D]** 影子差分实测(最强,机器可复现)
> - **[DB]** 活库统计(机器可复现)
> - **[R]** 需求文档仲裁(`docs/信息聚合平台设计方案.md`)
> - **[G]** git 考古 / 静态分析(机器可复现)
> - **[自证]** 仅由我陈述,无外部见证 —— **需人工复核**

---

## 0. 一句话结论

**在可证等价的部分,瘦身对能力是行为中性的;并且顺带修掉了一个会静默删除全部文章的致命 bug。**

- **确定性层(阶段一 p1_\*)**:同版本内 3 轮 spread = 0,跨版本 gap = 0 → **可证等价** **[D]**
- **四层去重**:胖版 `kept=0`、瘦版 `kept=3`,3 轮全部一致 → **唯一真实能力差异(瘦版更优)** **[D]**
- **Top20 集合**:6 轮(胖 3 + 瘦 3)**恒定为同一集合** → **完全相同** **[D]**
- **LLM 层(阶段二 p2_\*)**:跨版本差距**从未超出**同版本内噪声带 → **无证据表明存在代码差异,但也不足以证明等价** **[D]**

---

## 1. 影子差分报告

### 1.1 实验设计

| 要素 | 胖版 (0705238) | 瘦版 (babd2a7) |
|---|---|---|
| 代码 | `git worktree .shadow-fat 0705238` | 工作区 |
| 数据库 | `info_aggregator_shadow` | `info_aggregator_shadow`(同一影子库,串行跑) |
| Redis | db 10/11/12/13 | db 10/11/12/13 |
| 输入 | **冻结样本** `scripts/shadow_diff/sample.json`(主库中真正走过 Stage 2 的 10 篇真实文章) | 同左(逐字节相同) |
| 轮次 | **3 轮** | **3 轮** |
| 探针 | `scripts/shadow_diff/ia_probe.py`(只调两版都有的公开任务入口) | 同左 |

三条防串味措施:

1. **输入冻结** —— 主库是活的,「最新 10 篇」会随抓取变化;样本落成 JSON 入库,所有轮次用同一份。
2. **缓存清在正确的 db** —— 清 `REDIS_URL` 指向的 db 10,**不能**连默认 db 0(db 0 是生产库)。
3. **冷缓存自差分** —— 同版本跑两遍只有在缓存真清掉时才是 LLM 确定性实验。

主库未被污染(实测 `PROBE-%` 文章 0 条、领域 0 个)。

### 1.2 结果(分层判定)

#### 第一层:确定性维度 —— 可证等价

| 指标 | 同版本内 spread(fat / slim) | 跨版本 max&#124;Δmean&#124; | 判定 |
|---|---|---|---|
| `p1_relevance_score` | 0 / 0 | 0 | ✅ 行为等价 |
| `p1_timeliness_score` | 0 / 0 | 0 | ✅ 行为等价 |
| `p1_importance_score` | 0 / 0 | 0 | ✅ 行为等价 |
| `p1_raw_score` | 0 / 0 | 0 | ✅ 行为等价 |

阶段一是纯启发式,**没有任何随机性**,3 轮完全一致 → 这一层胖瘦**可证等价**。

#### 第二层:LLM 维度 —— 差异落在噪声带内

判据:`gap = |mean(fat) - mean(slim)|`,`spread = 同版本 3 轮的极差`。
只有 `gap > spread` 才算真实代码差异。

| 指标 | 超出噪声带的文章 | 说明 |
|---|---|---|
| `p2_depth_score` | **0 / 10** | 仅第 7 篇有差异(gap 0.0167 < fat 自身 spread 0.05) |
| `p2_uniqueness_score` | **0 / 10** | 仅第 7 篇(gap 0.0333 < fat 自身 spread 0.10) |
| `p2_raw_score` | **0 / 10** | 第 4 篇(gap 0.0167 < slim spread 0.05)、第 7 篇(gap 0.0208 < fat spread 0.0625) |
| `final_rank_score` | **0 / 10** | 同上两篇 |

**关键测量:LLM 在 `temperature=0` 下并不确定。**

`fat vs fat`(同一份代码、同一份冻结输入、无缓存)→ **3/10 篇 p2 不同**;
`fat vs slim` → 同样 **3/10 篇**,且差异落在相同序号上。
两者幅度一致 ⇒ 胖瘦之间观测到的 p2 差异**无法与同版本噪声区分**。

#### 第三层:确定性能力位 —— 唯一真实差异

| 能力 | 胖版 3 轮 | 瘦版 3 轮 | 判定 |
|---|---|---|---|
| 四层去重(5 篇输入:3 同内容同标题 + 2 唯一) | `kept = [0, 0, 0]` ❌ | `kept = [3, 3, 3]` ✅ | **瘦版严格更优,可复现** |
| Top20 **集合**(按 seed 序号) | `[1..10]` × 3 轮 | `[1..10]` × 3 轮 | **完全相同** |
| Top20 **排序** | 4/9 轮对胖版逐位一致 | — | rank 互换,源于 p2 抖动 |
| 两版错误日志 | 空 | 空 | 一致 |

### 1.3 关键发现一:胖版的去重是"静默删除"

胖版 `cross_source_dedup.py`:

```python
duplicate_status = await self.hash_dedup.batch_check_urls(urls)   # Redis 不可用时返回 {}
for article, is_duplicate in zip(articles, duplicate_status.values(), strict=False):
```

而胖版 `hash_dedup.py`:

```python
if not self._redis_available:
    return {}          # Redis 不可用 -> 空字典
```

`zip(articles, {})` **产出零个元素** → `unique_articles = []` → **整批文章被丢弃**。

这解释了历史上的一连串现象:

| 现象 | 解释 |
|---|---|
| 日志里反复出现 `Redis unavailable ... proceeding without Redis cache` | 去重层在 Redis 挂掉时把整批文章丢掉 |
| `articles.is_duplicate` 实测 **0 / 980** | 没有任何一篇能活到"被标记为重复"这一步 |
| 信源池里 1661 个源只抓到 51 个 | 大部分抓取轮次产出的文章在落库前就被丢弃 |
| `source_links` 恒 0 行 | 同上,出链扩散的结果从未进入过库 |

**触发条件正是本项目长期存在的 Redis 配置错误**(`127.0.0.1:6380` 指向已失效的
netsh portproxy)——Redis 一挂,抓取就归零,而日志只有一行 WARNING。

瘦版改为按 key 取值(`duplicate_status.get(article.url, False)`),Redis 不可用时
全部视为非重复 → 批次保留。

### 1.4 关键发现二:LLM 的阶段二相关性分**从不落库**

`p2_raw_score` 的聚合公式(`app/services/scoring/aggregator.py:142`):

```
p2_raw = 0.25*depth + 0.25*uniqueness + 0.25*relevance_s2
       + 0.20*timeliness + 0.05*heuristic
```

其中 `relevance_s2` 来自 LLM、占 **25% 权重**,但
`app/models/article.py` **没有这一列**(`grep p2_relevance` 无匹配)。

后果:占四分之一权重的信号**事后完全不可审计** ——
"这条为什么排第 5"这个问题,数据库答不出来。
本报告里的 `relevance_s2` 全部是**反推**出来的
(`scripts/shhadow_diff/ia_diff.py` 用聚合公式倒解)。

顺带暴露的次生问题:`aggregator.py:127` 用
`article.get("p2_relevance_score") or ...`,当 LLM 返回 `0.0` 时会被当成假值,
静默降级为默认 `0.5`。

### 1.5 我在方法论上犯过的三个错(已修正)

这一节保留,因为**错误的方法论比错误的结果更危险**。

| # | 错误 | 后果 | 修正 |
|---|---|---|---|
| 1 | 差分脚本用 int 键去 get JSON 里的 `per_article` | JSON 键是字符串 → 两边都在比**空字典** → 报出"逐文章 0/10 完全一致"的**假结论** | 转回 int,并加**防呆**:行取不全直接 `SystemExit` |
| 2 | 缓存清理连的是默认 **db 0(生产库)**,而不是影子 db 10 | 影子缓存从未清过 → "瘦版跑两遍 0/10 一致"其实**命中了缓存** → 我据此差点宣称"LLM 是确定性的" | 改为从 `REDIS_URL` 取 db;并把生产库被误清缓存一事记入下表 |
| 3 | 探针每次都从主库取"最新 10 篇" | 主库是活的,输入会漂移 → 跨轮次不可比 | 样本冻结成 `sample.json` 入库 |

> **错误 2 的连带影响**:差分工具在开发期间**误清了生产库 db 0 的 `llm_score:*` 缓存**
> (当天调用计数 `llm:calls:*` 未被动)。影响范围 = 缓存失效后这些文章会被重新
> 评分(多花 LLM 费用、多花时间),**无数据丢失、无正确性影响**。
> 事后已确认 db 0 的 `llm_score` 键为 0。

### 1.6 本轮差分**没有**覆盖的部分(诚实边界)

| 未覆盖 | 原因 | 计划 |
|---|---|---|
| 生产日志里的 `Failed to parse DeepSeek response`(围栏解析失败) | 本次样本**未触发**围栏(两版都解析成功) | 需要另一批触发围栏的输入;生产日志本身是证据 |
| 信源发现全链路 | 需要外网 + 长时间运行,不适合放进影子差分 | 用 7 天生产遥测对比替代 |
| 抓取(真实 HTTP) | 同上 | 同上 |
| 反馈闭环端到端 | 需要跨任务的二次聚合 | 单独设计探针 |
| API 契约 | 12 项验收脚本覆盖,但那是**瘦版自测** | 需要胖版同跑一遍才叫差分 |

> **这最后一条是我上一轮的方法论错误**:12 项验收脚本只跑了瘦版,是"自证",
> 不是差分。本报告补上的是真正的差分。

> **LLM 层证明力的上限**:因为 DeepSeek 在 `temperature=0` 下仍不确定,
> 单次两版比对**永远无法证明** p2 层等价。本报告能给出的是:
> 「跨版本差距从未超出同版本噪声带」+「确定性层可证等价」+「Top20 集合恒定」。
> 要更强地证明 p2 等价,需要把 LLM 输出固定(录制回放)再做逐字节比对。

---

## 2. 能力矩阵

需求仲裁者:`docs/信息聚合平台设计方案.md` §1.1 的 8 条核心需求。
每条能力给出**机器可判定的见证**(可直接重跑的 SQL / 命令)。

| # | 需求(R) | 能力 | 见证(可复跑) | 当前值 | 证据 |
|---|---|---|---|---|---|
| R1 | 领域探索 | 创建/管理领域 | `select count(*) from domains` | 6 | [DB] |
| R2 | 持续扩展信源池 | 发现→校验→提升 | `select discovery_method,count(*) from source_discoveries group by 1` | link 5101 / web_crawl 1689 / search 258 / **rss_directory 0** / **seed 0** | [DB] |
| R3 | 信源持续更新 | 定时抓取 | `select count(*) from sources where last_fetch_at is not null` | 1661/1661 | [DB] |
| R4 | 信源质量评价 | 4 维评分落库 | `authority_score` 有值 / `update_frequency` 有值 | **19/1661** / **0/1661** | [DB] |
| R5 | 每日轮询采集 | 去重后落库 | 影子差分 dedup 探针 | 胖 0 → 瘦 3 | **[D]** |
| R6 | 资讯质量评分 | 阶段一 + 阶段二 | `p1_raw_score` / `p2_raw_score` 有值 | 5629 / 1602 | [DB]+[D] |
| R7 | Top20 筛选 | 每日 Top20 | `select count(*) from articles where is_top20` | 195 | [DB]+[D] |
| R8 | 反馈闭环 | 反馈→隐藏→重算 | `scoring_feedback` 行数 / `hidden_by_feedback` 行数 | **3** / 1 | [DB] |

### 2.1 结构性证据(非死代码,而是"从未生效的能力")

| 能力 | 设计位置 | 实测产出 | 结论 |
|---|---|---|---|
| `rss_directory` 发现 | `strategies/rss_directory.py`(743 行) | **0 条** | 从未产出 **[DB]** |
| `seed_strategy` 发现 | `strategies/seed_strategy.py`(315 行) | **0 条** | 从未产出 **[DB]** |
| `APIWorker` 抓取 | `workers/api_worker.py`(342 行) | `fetch_strategy='api'` **0 个信源** | 从未使用 **[DB]** |
| `FrequencyEvaluator` | `evaluators/frequency_evaluator.py`(270 行) | `update_frequency` **0/1661** | 从未调用 **[DB]** |
| `link_analyzer` 影响力 | `link_analyzer.py`(432 行) | `source_links` **0 行** | 无数据源 **[DB]** |
| 4 个未用 embedding provider | `embedding/factory.py` | `EMBEDDING_PROVIDER=minimax` | 冻结即可 **[DB]** |
| 4 层去重 | `deduplicator/` | 修复前拦下 **0** 篇 | **曾从未生效** **[D]** |
| LLM 阶段二相关性分 | `aggregator.py` 权重 0.25 | **无对应列** | **不可审计** **[D]** |

### 2.1.1 「每日 Top20」在数据层没有日期维度 —— 三处语义漂移

> **已于 2026-10-28 修复(S8+S7)**。下面保留**修复前**的实测证据作为对照,
> 修复内容与验证结果见本节末尾的「修复记录」。

**实测证据**(活库,修复前):

```
articles.is_top20 = TRUE 的文章:195 篇,分布在 4 个 domain
domain 9: 84 篇,daily_rank 1..20 —— 每个 rank 值重复 4~5 次
         created_at 跨 2026-07-27 → 2026-10-27
(domain_id, daily_rank) 出现重复的组合:46 个
```

**根因链**:

| # | 事实 | 位置 |
|---|---|---|
| 1 | `articles` 表**没有** `score_date` / `top20_date` 列 —— 「当日」只能用 `fetched_at` 近似 | `models/article.py` |
| 2 | 任务清除旧标记的范围是 `fetched_at` 落在当天的文章,**不是**"上一次标记的全部" → 跨天**叠加**而非替换 | `scoring_tasks.py:1296-1307` |
| 3 | `daily_rank` 是**只写列** —— 全仓无任何读取点 | `grep Article.daily_rank` 零命中 |
| 4 | `list_articles(is_top20=...)` 过滤的是 `final_rank_percentile BETWEEN 95 AND 100`,**与 `is_top20` 列无关**;而且**参数的值根本没被使用** —— 只有 `if is_top20 is not None:` 的判断,`is_top20=false` 会加上**完全相同**的 percentile 过滤 | `api/routers/articles.py:158-164` |
| 5 | `/articles/top20/{domain_id}` 完全**不读** `is_top20`/`daily_rank`,而是现算 `ORDER BY final_rank_score DESC LIMIT 20` | `api/routers/articles.py:329-343` |

**后果**:

- 后台统计里的「Top20 篇数」是**累计值**(195),不是当期值(4×20=80)。
- `content.py` 的 `is_top20` 过滤会返回 domain 9 的 **84 篇**,而不是 20 篇。
- **`list_articles(is_top20=false)` 会返回和 `is_top20=true` 完全一样的行** ——
  参数值被丢弃,只剩 `is not None` 的分支判断。
- **用户看到的「Top20」与任务算出的「当日 Top20」不是同一个东西** —— 二者只在日期过滤恰好命中时一致。
- 同一个参数名 `is_top20` 在 `articles.py` 与 `content.py` 两个端点里**含义不同**
  (`articles.py` = percentile ≥ 95;`content.py` = 真的读列)。

> 这一条正是「按文件组织」掩盖问题的典型:任务、API、统计三处各自正确,
> 合起来「每日 Top20」这个能力在数据层是破的。ADR-001 的能力层收敛能顺带解决它。

#### 修复记录(S8 + S7,2026-10-28)

| 项 | 修复前 | 修复后 |
|---|---|---|
| 日期维度 | 无 `score_date` 列,「当日」= `fetched_at` 近似 | 新增 `articles.score_date`(Date),stage1 打分时盖 `target_date.date()` |
| 清除范围 | 只清 `fetched_at` 落在当天的 → 跨天叠加 | **清该 domain 全部旧标记**,再按 `score_date == 目标日` 评选 |
| `daily_rank` | 只写不读 | 两个 top20 端点按它排序(有读取点了) |
| `list_articles(is_top20=)` | 恒套 `percentile 95..100`,忽略参数值 | 真读 `is_top20` 列,true/false 语义分开 |
| `score_date` 过滤 | 走 `fetched_at` 区间 | 走 `score_date` 列 |
| `/articles/top20[/{domain_id}]` | 现算 `ORDER BY final_rank_score DESC LIMIT 20` | 读 `is_top20` 标记(与任务产出同一个集合) |
| LLM 阶段二相关性 | 算但**不落库**(占 25% 权重) | 落 `p2_relevance_score` 并在 API 暴露 |

**验证**:
- 单元:新增 `test_generate_top20_does_not_accumulate_across_days`(连续两天跑,
  断言标记数 = 当日篇数、`daily_rank` 唯一、旧日标记被清);
- 影子库:造脏数据(同 (domain, daily_rank) 重复 7 次)→ 迁移后只剩 2 篇、
  `downgrade -1` 干净回滚、`re-upgrade` 成功;
- 真库:`pg_dump` 备份 40MB → `alembic upgrade head` → **195 篇 → 62 篇**,
  每 domain 仅 1 个评分日,`(domain_id, score_date, daily_rank)` 重复数 **0**;
- 生产复跑 Top20 任务后重复数仍为 0。

**顺带修的 bug**:`ScoreAggregator` 用 `a or b` 做分数回退 → 真实的 `0.0` 分数
(0.0 是 falsy)被静默升级成 0.5 默认值,阶段一/阶段二都受影响。
改为「取第一个非 None」,并补了 0.0 回归测试。

### 2.1.2 死列的机械重算(S2,2026-10-28)

> **更正(2026-10-29)**:本节引用的 `scripts/_split_dead_columns.py` 是**一次性分析脚本,
> 已随 S2 提交删除**,结论已固化在迁移 `d2e3f4a5b6c7` 与 §6 表格里。
> 同时 §2.2 的「40/129 个模块自 2026-06-23 起从未被提交触碰」这个数字**不可复现**:
> 实测(含与排除 2026-10-28 当天提交两种口径)均为 **0/129** —— 该统计是在瘦身当天做的,
> 而当天的瘦身提交本身 touch 了 40+ 模块,自己的改动把自己的结论推翻了。该条作废。

方法:一次性脚本对**每个 public 表的每一列**做两件事 ——
(1) 在全仓统计该列名的出现位置,(2) 查生产表的非空行数。判据:

- **档 A(可删)**:列名只出现在 ORM 映射 / 测试夹具 / 历史迁移里,
  **schema、router、service、task、前端一处都没有**,且生产表无值;
- **档 B(需 API 联动)**:被 schema(线格式)/router/service/task 引用,
  删它会改变行为而不只是改表结构。

结果:档 A = **8** 列,档 B = **120** 列,泛用名(notes/tags/language/metadata 等,
名字匹配无法证明归属)= 72 列未分类。

**已删(档 A,迁移 `d2e3f4a5b6c7`)**:

| 列 | 非空行 | 为什么安全 |
|---|---|---|
| `fetch_tasks.backoff_seconds` | 0 | 重试延迟写死在 worker 里;`record_retry()` 的同名参数一并删除 |
| `scoring_feedback.corrected_timeliness_score` | 0 | 反馈 API 只收集相关性 + 总分 |
| `scoring_feedback.corrected_importance_score` | 0 | 同上 |
| `scoring_feedback.corrected_citation_score` | 0 | 同上 |
| `scoring_feedback.is_incorporated` | 3 | 只有 `mark_incorporated()` 写它,而该方法**零调用** |

**没删,留到下一轮**:

| 列 | 为什么不在这轮删 |
|---|---|
| `source_links.target_url` / `link_text` / `is_internal` | 整表 0 行(`link_analyzer` 零调用),但 `target_url` 是该表 NOT NULL 的语义核心列,删 3 列只会让表更残缺 → **整表列入下一轮决策** |
| `articles.p2_reference_count` / `p2_reference_quality` | 恒 NULL,但 `schemas/article.py` 暴露、`quality.py` 读取 → 删要连带改线格式 |
| `articles.duplicate_of` | 恒 NULL,但 `article_storage.py` 会写、`content.py` 会读 |
| `sources.update_frequency` / `update_frequency_confidence` | 恒 NULL,但 `frequency_evaluator.py` 会写 → 属「接线还是废弃」(S4) |
| `sources.originality_confidence` / `impact_confidence` | 恒 NULL,对应评估器同上 |
| 其余档 B 列(共 120) | 需要一次「API 联动 + 前端回归」才能动 |

> 这就是"诚实拆分":**只删能被证明无人用的**,其余逐条给出理由,
> 而不是把 120 个列一次性砍掉再让前端报错。

### 2.2 git 考古:40/129 个生产模块自 2026-06-23 起从未被提交触碰 **[G]**

其中与上面"零产出"名单高度重合:
`frequency_evaluator.py`、`title_dedup.py`、`quality_validator.py`、
`prompts.py`、`timeliness_scorer.py`、`models/source_link.py`、`db/session.py`(4 行)等。

**解读**:这批模块多数不是"写了没上线",而是**上线后从未被真正接线**——
`frequency_evaluator` 只在 `manager.py:268` 被引用,而那个方法没有生产调用者。

---

## 3. 决策表(保留 / 冻结 / 删除 / 降级)

> 判据:**边际产出 / 维护成本**。产出为 0 且维护成本高 → 冻结或删除。
> "冻结"= 保留代码但不再测试/不接进调度,成本近零。

| 对象 | LOC | 产出 | 维护成本 | **决策** | 能力风险 |
|---|---|---|---|---|---|
| 4 层去重(已修) | ~1200 | **修复后生效** | 中 | **保留** | 无 |
| `services/scoring/` 死子树 | 1697 | 0 | 高(每进程加载) | **已删除** | 无 |
| 3 份 SQL schema | 1051 | 0 | 高(误导) | **已删除** | 无 |
| 3 个 LLM client | 660 | deepseek 在用 | 高(3 份复制) | **已折叠为基类** | 无 |
| `rss_directory` | 743 | **0** | 中(每次发现跑一遍) | **冻结**(移出 `DEFAULT_STRATEGIES`,保留代码) | 低:唯一不经链接扩散的获取渠道,但从未产出 |
| `seed_strategy` | 315 | **0** | 低 | **删除** | 低:`init_proptech.py` 已覆盖种子 |
| `APIWorker` | 342 | **0 个信源** | 低 | **删除** | 低 |
| `FrequencyEvaluator` | 270 | 0 | 低 | **接线 或 正式弃用该列** | 中:弃用 = `update_frequency` 永久 NULL |
| `link_analyzer` | 432 | 0 | 中 | **接线 或 正式废弃 `source_links` 表** | 中 |
| 4 个未用 embedding provider | ~200 | 0 | 低 | **冻结** | 低:保留厂商故障切换价值 |
| `glm`/`kimi` client | 436 | 0 | 低(已折叠) | **冻结** | 低 |
| 47 个未用前端 API 方法 | ~99 | 0 | 中(手工同步) | **已删除** | 无 |
| 32 个只写不读/只读不写列 | — | 0 | 中(schema 债) | **一次 Alembic 迁移清理** | 低 |
| 14 个死 Settings | — | 0 | 低 | **已删除** | 无 |
| LLM 阶段二相关性分(无列) | — | 参与 25% 权重 | 中(不可审计) | **补列**(可选) | 低 |

---

## 4. 需求挑战清单(可能被过度设计的需求)

| 需求 | 挑战 | 依据 | 谁会因此受损 |
|---|---|---|---|
| R2「持续扩展的信源池」 | 7,051 条发现只产出 1,661 个信源,其中 **1,689 条 `web_crawl` 是脚本批量插入**(时间戳完全相同),真正靠策略发现的是 5,359 条。**这个能力是否值得 4 个策略 + 3 个校验器 ≈ 1,800 行?** | [DB] | 想要"信源自动滚雪球"的人 |
| R4「信源质量评价模型」 | 4 个评估器 + 评分字段,实际只有 `quality_score` 有 97.8% 填充率,其余 3 维 ≈1%。**质量评价是否只需要一个综合分?** | [DB] | 需要信源权威性排序的人 |
| 多租户 | 8 个用户、1 个有数据。**多租户是需求还是早年的预留?** | [DB] | 真的要隔离租户时 |
| LLM 精排 | 每篇 1 次调用,1,602 篇已评分。**embedding + 启发式是否已够?** | [DB]+[R] | 追求排名质量的人 |
| 反馈闭环 | 5,789 篇文章只收到 **3 条**反馈。**在有人用之前,闭环是资产还是负债?** | [DB] | 会填反馈的人 |
| LLM 不确定性 | `temperature=0` 仍有 3/10 篇波动 → **同一篇文章重跑可能换排名**。这在"每日 Top20"语义下是否可接受? | [D] | 关心排名稳定的人 |

---

## 5. 目标架构(ADR-001:按能力而非按文件组织)

```
                    ┌──────────────── 能力层(对外唯一契约) ─────────────────┐
                    │  领域 → 信源 → 文章 → 评分 → Top20 → 反馈              │
                    │  80 个端点 → 收敛到 6 个动词 × 2 个作用域             │
                    └───────────────────────────────────────────────────────┘
                                      │
                    ┌──────────────── 机制层(可替换) ─────────────────────┐
   发现(1 活 + 3 冻结) │ 抓取(1 活 + 1 删) │ 去重(4 层全活) │ 评分(1 活) │ 评估(0 活)
                    └───────────────────────────────────────────────────────┘
                                      │
                    ┌──────────────── 基础设施层 ─────────────────────────┐
                    │  Postgres+pgvector │ Redis(WSL) │ Celery(2 队列)      │
                    └───────────────────────────────────────────────────────┘
```

**核心原则(用 import-linter 落成 CI 门禁)**:

1. **能力层不许 import 机制层的具体实现** —— 端点只依赖能力接口
2. **机制层不许反向 import 能力层**
3. **`services/**` 里不许出现生产入口不可达的模块**(用 grimp/vulture 建门禁)

---

## 6. 分阶段迁移计划

| 阶段 | 内容 | 验证方式 | 见证人 | 回滚 |
|---|---|---|---|---|
| S0(已完成) | 修复 + 瘦身 | 3484 测试 + 12 项验收 + **影子差分(3×3 重复实验)** | 我 + 测试套件 | `git revert babd2a7` |
| S1 | `rss_directory` / `seed_strategy` 冻结:移出 `DEFAULT_STRATEGIES`,保留代码不测 | `select discovery_method,count(*) from source_discoveries` 增量对比 | 我 + 7 天遥测 | 改回 `DEFAULT_STRATEGIES` 一行 |
| S2 | ~~删 32 个死列(一次 Alembic 迁移)~~ **重算后只删 5 个(2026-10-28)**:机械扫描全部列,档 A(生产零引用+零值)= 8,删 5 个;`source_links` 整表 + 120 个档 B 列(API 暴露/评估器写)转入下一轮 | `alembic upgrade head` + `alembic downgrade -1`(影子库演练通过) | 我 + 真库回滚演练 | `alembic downgrade -1`(已验证) |
| S3 | 端点收敛:80 → ~40(合并同义端点,如 `/quality/score/{stage1,top20}` → 1 个带 `stage` 参数) | OpenAPI diff + 前端逐页回归 | 我 + **你**(控制台手点) | 保留旧端点一个版本做别名 |
| S4 | 反馈闭环探针 + 决策:接线 or 废弃 | 端到端探针:提交反馈 → 隐藏 → 聚合重算 → Top20 变化 | 我 + **你** | — |
| S5 | ~~语义分组数据化(PropTech → 通用)~~ **已完成(2026-10-28)**:新增 `domains.semantic_config`(JSONB,迁移 `e3f4a5b6c7d8`),两个地产 domain 回填原词表,其余 domain 不再被套用 PropTech 词表 | 等价性探针:PropTech domain `changed=0 / max\|delta\|=0.0000`(行为完全等价),其余 domain 变化 ≤0.045(即修复本身) | 我 | `alembic downgrade -1`(已在影子库演练) |
| S6 | ~~应用栈守护(现在会自己死)~~ **已完成(2026-10-28)**:`scripts/watchdog.py` + 两个计划任务(每 5 min / 登录)+ WSL boot 保活 | 杀进程 → 30s 内自愈(实测:backend/beat ≤60s in-run;Redis systemctl 冷启 ~15s;WSL 空闲自毁是历史死因根因) | 我 | `schtasks /Delete` + 删 wsl.conf boot 行 |
| S7(可选) | ~~补 `p2_relevance_score` 列~~ **已完成(2026-10-28)**:与 S8 同一迁移 `c1d2e3f4a5b6`;stage2 落库 + API 暴露 | 列存在 + stage2 写入 + `ArticleResponse.p2_relevance_score` 可读 | 我 | `alembic downgrade -1` |
| **S8(新,P1)** | ~~修「每日 Top20」的日期维度~~ **已完成(2026-10-28)**:`articles.score_date` 列 + 清除范围改为"该 domain 全部" + 评选按 `score_date` + 两个端点都读 `is_top20` 标记 | 连续两天跑 Top20,断言 domain 内 `is_top20` 篇数 = 当日篇数且 `daily_rank` 唯一(单元测试 `test_generate_top20_does_not_accumulate_across_days`);真库实测 195 篇 → 62 篇、重复 (domain,score_date,daily_rank) = 0 | 我 + **你**(控制台看日报) | `alembic downgrade -1`(已在影子库演练) |
| **S9(新,P0,2026-10-29)** | **运行时依赖收敛**:删掉两个与生产端口冲突的废弃 compose 容器、停用 WSL 里没人用的 PostgreSQL、看门狗自愈 WSL 中断、体检脚本 | `scripts/runtime_health.py` findings 为空;故障注入(`wsl --terminate`)→ 看门狗一轮内自愈 | 我 | 容器 `docker start`;`systemctl start postgresql@16-main` |
| **S10(新,P0,2026-10-29)** | **能力契约**:把"能力不变"固化成会红的断言(API 端点基线 83 条 + Top20 不变量 + 聚合语义 + 租户隔离) | 篡改基线 → 契约测试确实变红(负向验证);全量 3493 passed | 我 + **你**(独立复核断言是否覆盖你关心的能力) | 还原基线 |

---

## 6.1 运行时依赖清单与「脆弱」的真正成因(2026-10-29)

> 这是「更深版本」的产出:前五个阶段都在**能力层**做深,而用户描述的"脆弱"在
> **运行时依赖层**。以下全部来自第一手取证(`netstat -ano` 端口→进程→服务全链、
> `wsl --list --verbose`、容器清单、`Get-ScheduledTask`、`pg_stat_user_tables`)。

### 依赖清单

| 组件 | 形态 | 端口 | 判定 |
|---|---|---|---|
| PostgreSQL 16 | Windows 服务 | 5433 | ✅ 必要(后端在用) |
| Redis (Memurai 4.1.8) | **Windows 服务** | 6379 | ✅ 已移出 WSL(2026-10-29,见下) |
| WSL 发行版 | 虚拟机 | — | ✅ 本栈已不再需要(仅为同发行版里的第三方容器保留) |
| `postgresql@16-main` | WSL systemd | 5432 | ❌ 后端从不连 → **已 mask**(注意:`systemctl disable` 不够,`postgresql.service` 这个元单元会 `Wants` 它,发行版一重启又被拉起 → 实测复现,必须 `systemctl mask`) |
| `info-postgres` | WSL 容器 | **5433** | ❌ **与生产库同端口** → **已删除** |
| `info-redis` | WSL 容器 | 6380 | ❌ 从未使用 → **已删除** |
| `octo-*` ×15 | WSL 容器 | 多 | **已于 2026-10-31 按用户要求全部清除**(容器+6 卷+网络+7 镜像;属另一个项目,与本项目零代码/零端口关联) |
| backend / frontend / celery | 进程 | 8000/3000 | ✅ |

项目自身常驻进程 **10 个**:backend 2(uvicorn 的 spawn 壳 + 服务)、frontend 2、
celery 6(3 角色 × 壳 + worker)。

### 脆弱的因果链(全部实测,非推断)

```
Redis(在 WSL 内)断  →  backend/celery 断连
                     →  最后一个 WSL 客户端离开 → 发行版被拆除
                     →  Redis 再无人拉起(没有客户端去启动它)
                     →  死循环:系统反复倒下
```

- 2026-10-29 21:46 实测:批量杀 keeper 会触发发行版拆除 → Redis 随之中断;
  看门狗 20 秒的等待窗把一次**健康恢复**误报为"仍故障"(WSL 冷启动实测需 30–60 秒)。
- 2026-10-29 21:52 实测:`wsl --shutdown` + 重启可重建 Windows→WSL 转发隧道;
  仅 `Start-Service WinNAT` 不足以恢复。
- 2026-10-29 22:06 实测:故障注入 `wsl --terminate Ubuntu` → 看门狗**一轮内**自愈
  (keeper 补位 → 发行版拉起 → systemd 自启 Redis → 端口恢复)。

### 靶子的结论:**已命中**(2026-10-29)

**Redis 住在 WSL 是整套架构最脆弱的一环** —— 它同时依赖"发行版不被拆除"和
"Windows→WSL 转发隧道不断"两件事,而这两件都不由本项目控制。

**根治方向:把 Redis 移出 WSL** —— **已执行**:

| 项 | 落地 |
|---|---|
| Redis | Windows 服务 `Memurai` 4.1.8(Redis 7.2 API 兼容),装在 `D:\Memurai`,自动启动 |
| 地址 | `127.0.0.1:6379` **未变** → 应用侧零配置改动,redis-py/kombu 自动重连 |
| WSL 内的 redis | `redis-server` 单元 **stop + disable**;宿主上已无 6379 监听(`ss -ltnH 'sport = :6379'` = 0 行) |
| 转发隧道 | **整条链消失** —— 不再有"隧道断了但端口还开着"这一类故障 |
| 看门狗 | Redis 检查改为**重启 Windows 服务**;不再有 `wsl --shutdown` 重建隧道分支 |
| 体检 | 新增不变量:**6379 必须由 Windows 的 `memurai.exe` 持有**(WSL 端口在 netstat 里不是 LISTENING,这条同时证明旧拓扑真的没了) |

实测证据:

- 故障注入 `Stop-Service Memurai` → 看门狗一轮内自愈(3 秒恢复 PONG);
  走 `schtasks /Run` 的计划任务路径同样自愈(证明 `RunLevel=HighestAvailable` 够控制服务);
- 连杀两次服务,12–17 个客户端自动回到 `connected_clients`(应用侧无感);
- 登录 + `/api/v1/articles/` + `/api/v1/admin/stats` + `/api/v1/analytics/overview` 全部 200;
- `scripts/runtime_health.py` findings 为空。

**新暴露的脆弱点(已一并处理)**:Developer Edition 有"10 天后自动关机"的限制。
对策:服务配 `sc failure Memurai reset= 86400 actions= restart/60000/restart/60000/restart/300000`,
加上看门狗每 5 分钟 PING 兜底;根治是换 Vendor Edition。

### 已完成的收敛(2026-10-29)

| 项 | 前 | 后 |
|---|---|---|
| 与生产端口冲突的容器 | `info-postgres`(5433)+ `info-redis`(6380) | **0** |
| WSL 内无人用的服务 | `postgresql@16-main`(5432) | **masked** |
| 前端运行时 | `next dev`(2 进程,冷访问 50–80s) | `next start`(1 进程,**371ms**) |
| 前端构建目录 | dev 与 prod 共用 `.next`(互相覆盖 → prod 全路由 500) | 分离 `.next` / `.next-prod` |
| 常驻进程总数(项目自身) | 10 | **9**(前端省 1) |
| Redis 运行时 | WSL systemd + localhost 转发链 | **Windows 服务 Memurai**(转发链整条消失) |
| 看门狗计划任务 | 电池/空闲时**被系统停掉**(静默失灵) | XML 注册,三项全关 + `HighestAvailable` + 执行时限 |
| 看门狗单轮 | 卡死即永久失灵(后续每轮被跳过) | 240s 硬熔断 + 每项检查隔离 |
| celery 进程快照 | cp936 解码崩溃 → 角色全判"没在跑" | 强制 UTF-8 + 字节级容错解码 |

**影子差分**(`scripts/frontend_shadow_diff.py`):11 个路由,dev 与 prod 的状态码
与标题全部一致(含 404)—— 能力等价,只有编译开销被去掉。

### 与 WSL 的关系:**已彻底断开**(2026-10-31)

| 项 | 前 | 后 |
|---|---|---|
| keeper 会话(常驻 `wsl.exe ... sleep infinity`) | 3 个,只为撑住共享发行版 | **0** —— 看门狗已移除整个机制 |
| 看门狗是否连 WSL | 每轮 `wsl -d Ubuntu -e ...` | **完全不连** |
| 体检脚本是否连 WSL | 是(探测发行版内 6379) | **完全不连** |
| WSL 内 docker/containerd | running,132MB 内存,8.7GB 镜像 | **disable --now**,内存 0MB,镜像/缓存已 prune 4.5GB |
| 本项目对 WSL 的依赖 | Redis 住在里面 | **无** —— Redis=Windows 服务、PG=Windows 服务、应用=Windows 原生进程 |

**为什么连体检脚本里的探针也删了**:任何 `wsl -d ...` 调用都会**把发行版拉起来**,
等于一个隐形的 keeper —— 留着它就等于没断开。

**代价(已知且已接受)**:WSL 发行版现在只为同发行版里的 MiniMax Codex 代理链
(`ambient-fix` / `mimo2codex-8788` / `mimo2codex-8789`)存在,空闲时可能被拆除,
那套代理链会随之中断 —— **与本栈无关**,本栈已不依赖它。

**实测**:杀掉全部 keeper 后,看门狗一轮 `all_ok=True`(全程未连 WSL),
`runtime_health.py` findings 为空。

### 6.2 死代码见底之后:空间转移到队列/内存/数据(2026-10-31)

**先修正一个差点酿成事故的测量错误**:第一版可达性扫描报"9,849 行生产不可达(37%)",
差了两处 Python 导入语义 ——

| 漏掉的语义 | 后果 | 修正后 |
|---|---|---|
| **相对导入**(`from .deduplicator import ...`) | `content_fetcher` / `source_discovery` 整棵子树被误判为死代码 | 加入父包解析 |
| `from pkg import submodule` | `monitoring.checks` 被误判为死代码 | 解析 `node.names` |

三轮修正后的真实结论:**129 个模块里 126 个可达,生产不可达只剩 44 行 / 0.17%**
(其中 36 行 `app/utils/console.py` 只被 `scripts/archive/` 引用)。

> **如果按第一版数字动手,会砍掉正在工作的四层去重。** 这是本轮最重要的方法论教训:
> 可达性分析必须用**真实入口**(FastAPI app + 全部 router + 全部 celery task + beat 调度)
> 且解析**相对导入**,否则数字是错的。

结论:**按可达性做代码瘦身,空间已经没了。** 真正的空间在下面四处,每条都有一手证据。

| # | 靶子 | 一手证据 | 前 | 后 |
|---|---|---|---|---|
| 1 | **入队自我放大** | `Source.last_fetch_at` 只在抓取**结束**时更新(`fetch_tasks.py:399/422`),调度器却按"超期"挑信源入队(`:726`),且**无"已在队列"守卫**;beat 每 15 分钟一次 | Redis `fetch` 队列 **43,457 条 / 1,656 个信源 = 26 份副本** | **940 条 / 940 个信源 = 1 份** |
| 2 | **只写不读的向量资产** | `pg_stat_user_indexes.idx_scan = 0`;`app/` 内无任何 SQL 向量算子(ripgrep `cosine_distance\|<=>\|ivfflat\|hnsw` 只命中 `models/` 里的 `Vector(...)` 类型声明);相似度在 Python 侧算(`scoring_tasks.py:281/296`) | `ix_articles_embedding` **70MB**,占全库 36% | **已删**(迁移 `f4a5b6c7d8e9`),真库 195MB → **125MB** |
| 3 | **每个进程都在为用不到的依赖买单** | `celery_app.include` 无条件导入全部 5 个任务模块 → sklearn(+95MB,拖 scipy)、trafilatura(+32MB)、networkx(+21MB) | 4 进程 Private **3.07GB → 1.62GB(空闲)/ 2.12GB(稳态)** |
| 4 | **清理任务是摆设** | `cleanup_old_articles` 排在被塞满的 `fetch` 队列后面;且只匹配 `processing_status='completed'`,`stage1_completed`/`fetch_error` 在任何保留策略之外 | 一条也删不掉 | **735 篇文章 + 617 行快照** |

**靶子 1 的机制(队列怎么自我放大的)**:

```
调度器每 15 分钟挑「last_fetch_at 超期」的信源
        ↓
但 last_fetch_at 只在任务**跑完**时才写
        ↓
还在队列里的信源 → 看起来一直"超期" → 每 15 分钟被重新入队一次
        ↓
队列越堵 → 信源越超期 → 入队越多 → 越堵
```

**修法**:入队时预建 `status='pending'` 的 `FetchTask` **锚点行**当去重闸门
(DB 权威,Redis 挂了也不重复),任务入口复用该行(`pending → running`),
超过 2 小时未推进的行由调度器回收成 `failed`(上线即回收 **16 条卡了 4 天的僵尸行**)。

> 顺带修好可观测性:入队但尚未开始的任务**此前在库里完全查不到**
> —— 43,457 个待处理任务,`fetch_tasks` 表里一行都没有。

**靶子 1 还牵出第二个问题:调度器与它创建的工作同队列 → 自我饿死**

`schedule_fetch_task` 与 `cleanup_old_articles` 都排在 `fetch` 队列,
也就是**排在它们自己创建的工作后面**。实测 beat 每 15 分钟确实派发了调度任务
(18:30 / 18:45 / 19:00 各一次),但 worker 日志里**一次都没执行到** ——
调度消息要等整条队列排空才轮得到。
`cleanup_old_articles` 同样如此,**这才是它从来没回收过数据的真正原因**
(不是删除条件写错了;条件写错是第二层原因,见靶子 4)。

修法:两者改挂 `default` 队列 —— 同一个 worker 按 round-robin 消费多个队列,
`default` 是空的,调度任务不会被 fetch 积压挡住。
**其它调度项(scoring / discovery / monitor)原本就不在 fetch 队列,无需改。**

效果(手动触发模拟一次 beat tick):

```
第 1 次: sources_queued=5   skipped_already_queued=927
第 2 次: sources_queued=0   skipped_already_queued=932
          "All 932 due sources are already queued or running"
```

**真机 beat tick 验证(19:30 那一轮,修复后)**:

```
[19:30:00] beat: Sending due task fetch-content-hourly (schedule_fetch_task)
[19:31:02] Scheduling fetch for 1 sources (rss=1, web_scrape=0, skipped_already_queued=903)
[19:31:02] Task schedule_fetch_task succeeded in 5.82s
```

对照修复前的同一件事(2026-10-30 09:30 的日志):

```
[09:30:43] Scheduling fetch for 1370 sources (rss=115, web_scrape=1255)
[09:30:50] Scheduling fetch for 1370 sources (rss=115, web_scrape=1255)   ← 12 秒内第 3 次
[09:30:55] Scheduling fetch for 1370 sources (rss=115, web_scrape=1255)
```

**修复前**:调度器每 5 秒就把 1,370 个信源再排一遍,队列自己养自己。
**修复后**:63 秒内执行一次,只补入 1 个真正到期的信源,跳过 903 个已在队列的。

**靶子 3 的两个数字要分清**:

- **import 期**(进程刚起、还没干活):`app.main` 182.9 → **106.3MB**,
  `app.tasks.fetch_tasks` ~213 → **86MB**,且 sklearn/scipy/trafilatura/networkx/playwright
  在 import 期**一次都没出现**;
- **稳态**(worker 真的开始抓取后):合计 3.07GB → **2.12GB**。
  降幅集中在**不用**这些依赖的进程:backend -47%、beat -48%、discovery -35%;
  **fetch worker 只省 -4%** —— 因为标题去重确实要用 TF-IDF(sklearn),
  懒加载只是把这笔开销推迟到第一次调用,不是消灭它。

> ⚠️ 中途我按"刚重启"的读数报过 -47%。那个数是真的,但只是**空闲态**;
> 稳态是 -31%。写进 commit message 的是空闲态数字,以本节为准。

**靶子 3 的一个坑**:懒加载**不能用 PEP 562 的模块 `__getattr__`** ——
它不参与函数体内的全局名查找,照那样改会让 `nx.DiGraph` 变成 `NameError`
(实测 25 个 link_analyzer 用例挂掉)。正确做法是**模块级代理对象**
(`backend/app/utils/lazy_import.py` 的 `LazyModule` / `LazyAttr`):
它是 `__dict__` 里的普通名字,`patch("module.heavy_dep")` 照常能替换,
原有 334 个相关测试全绿。

**验证**:全量 pytest **3513 passed / 1 skipped / 0 failed**;`ruff` 全绿;
契约断言 13 条全过;`tsc --noEmit` + `eslint` 全绿;`runtime_health.py` findings 为空;
实跑 domain 9 阶段一打分 `embedding_used_count=1`(证明删索引没伤到向量链路)。

**复现**:`backend/scripts/_reachability_scan.py` / `_data_weight.py` /
`_import_weight.py` / `_entrypoint_weight.py` / `_queue_weight.py` /
`_queue_backlog.py` / `_throughput.py` / `_cleanup_audit.py` / `_db_state.py` /
`_verify_dedup.py` / `_verify_scoring.py` / `_run_cleanups.py` / `_purge_fetch_queue.py`

### 6.3 评分管道的日期断链(2026-10-31,比数据积压更严重)

**"每日 Top20"失效的根因不是数据太多,是三步管道里只有一步丢了日期。**

`daily_scoring_workflow`(`scoring_tasks.py:1401-1414`)把同一个 `date`
一路传给六个步骤,但各步对它的用法不一致:

| 步骤 | 对 date 的用法 | |
|---|---|---|
| `score_stage1_task` | `article.score_date = target_date.date()` | 写入 ✓ |
| **`score_stage2_task`** | **完全忽略** | **断点 ✗** |
| `aggregate_scores_task` | 不需要日期(聚合全部有 p2 的) | 无关 |
| `generate_top20_task` | `Article.score_date == target_date.date()` | 读取 ✓ |

**断点的具体形状**(`scoring_tasks.py:796-811`,修复前):

```python
select(Article).where(and_(
    Article.domain_id == domain_id,
    Article.p1_raw_score.is_not(None),
    Article.processing_status.in_([STAGE1_COMPLETED, STAGE2_FAILED]),
    ...
)).order_by(desc(Article.p1_raw_score)).limit(candidate_count)
```

没有日期条件 → 候选 = 该域**全部** `stage1_completed` 文章里 p1 分数最高的 N 篇。

**后果(全部一手实测)**:

| 现象 | 数据 |
|---|---|
| 日预算被历史文章吃掉 | 旧逻辑一天约 **125 篇配额(占 200 的 62%)**花在非当天的文章上 |
| 老文章霸占精排 | 8 月老文章覆盖率 **100%**(7/7、61/61、55/55…);10-31 当天 **0%** |
| Top20 停在历史 | 修复前 23 篇 Top20 **全部** `score_date=10-29`,当天发布 0 篇 |
| 在制品堆积 | **5,470 / 7,339 篇(74.5%)**卡在 `stage1_completed`(无 p2、无最终分) |

**为什么日预算不是瓶颈**:`scoring_daily_limit=200` 计的是**新增文章数**
(`_check_and_increment_daily(len(pending_indices))`),缓存命中不占预算;
而 Top20 实际需求是 6 域 × 20 篇 = **120 篇 < 200**。预算够用,
**是选文口径把预算花错了地方**。

**修法**:

1. 候选查询加 `Article.score_date == 目标日`;日期解析抽成 `_resolve_score_date`,
   与 stage1/top20 完全同口径;候选条件抽成 `_stage2_candidate_filters`,
   供选文与配额计数共用(两处口径漂移会让"计数说有 10 篇、选文挑出别的域")。
2. 多域配额公平性:`scoring_daily_limit` 是**全局**预算,原按 domain id 顺序
   处理会让候选最多的域吃光配额、小域一篇都精排不到 → 改为按该域在目标日的
   候选数**升序**处理。

**验证(影子库端到端 + 真库实跑)**:

| | LLM 配额 | Top20 篇数 | score_date |
|---|---|---|---|
| 影子库 · 旧逻辑 | 310 篇 | 23 篇 | {10-30: 23} |
| 影子库 · 新逻辑 | **154 篇** | **42 篇** | {10-30: 42} |
| 真库 · 修复前 | — | 23 篇 | {10-29: 23} |
| 真库 · 修复后(真实 LLM) | 164 次额外调用 | **44 篇** | **{10-31: 44}** |

真库 Top20 按域从 {1: 3, 9: 20} 变成 **{1: 20, 9: 20, 12: 4}**,
内容也从 10-29 的存量换成了当日的 AI 企业应用新闻。

**新增护栏**:契约断言「有 `p1_raw_score` 必有 `score_date`」——
这是日期窗口的**前提不变式**(stage1 原子地写这两个字段,真库 0 例外),
stage1 一旦被改坏,阶段二会静默地漏掉文章,这条断言会立刻变红。

**代价(如实记录)**:历史积压的 5,470 篇不再被自动精排 —— 日预算 200 篇本来就
喂不饱它们,而 Top20 只需要每域 20 篇。需要回填时显式传日期
(`score_stage2_task(domain_id, date="2026-10-27")`)。日志里会打
`backlog_outside_date` 暴露这个规模。

**⚠️ 口径提醒**:Top20 用的是 **UTC 日期**,不是北京时间。实测 Top20 在
10-30 03:11(北京)被标记而 `score_date=10-29` —— 那时 UTC 还是 10-29(19:11)。

**复现**:`backend/scripts/_stage2_audit.py`(定位覆盖率断层)/
`_stage2_select_diff.py`(新旧选文逐篇对照,只读)/
`_shadow_stage2_rehearsal.py`(影子库端到端演练)/
`_llm_budget.py`(日预算与实际用量)/ `_capacity_audit.py`(吞吐与转化率)/
`_top20_snapshot.py`(Top20 快照与对照)



---

## 7. 仍未解决的结构性问题

1. ~~**相关性算法硬编码 8 组 PropTech 语义词**,对所有领域生效 → 平台还不是通用平台。~~
   **已修(S5, 2026-10-28)**:语义分组搬进 `domains.semantic_config`
   (`tech_groups` / `news_groups` / `off_topic_groups`),两个地产 domain 回填原词表
   (等价性探针:changed=0、max|delta|=0.0000),其余 domain 不再套用地产词表。
   **剩下的一步**:给非地产 domain 也各配一份语义分组(目前只有"不污染",没有"专属词表")。
2. **`source_links` 恒空 / `update_frequency` 恒 NULL** —— 两个"接线还是废弃"的决策项。
   `source_links` 整表 0 行(`link_analyzer` 零调用),其 `target_url` 是 NOT NULL 核心列,
   本轮没拆(见 §2.1.2)。
3. ~~**应用栈无守护**,本轮已自行倒下 3 次(Redis 在 WSL 里)。~~ **已修(S6)**:看门狗 + 计划任务 +
   WSL boot 保活三层;根因 = WSL 发行版空闲自毁,过去由一个僵尸 redis 进程偶然保活。
   **2026-10-29 追加**:Redis 已迁到 Windows 原生 Memurai(S9 收敛),看门狗的
   Redis 兜底从"重建 WSL 转发"改为"重启 Windows 服务";同时发现看门狗**自己**
   有三个静默失效(任务被电池/空闲设置停掉、单轮卡死后永不再跑、进程快照解码崩溃),
   一并修掉。
4. **测试跑在 SQLite**:pgvector 检索、JSONB 运算符、UUID 外键、Celery 序列化均无覆盖。
   影子差分是**唯一**跑在真 PG 上的验证。
5. **`mypy app/` 约 370 个历史报错**(strict 配置)。
6. **测试可信度未证明**:没有做变异测试,"3484 passed"的证明力未知。
7. **4 个历史测试账号**残留在库里。
8. **LLM 输出不可复现**:`temperature=0` 仍有 3/10 篇波动 → 日榜排名天生不稳定。
   ~~且 `relevance_s2` 不落库 → 连事后归因都做不到。~~
   **已修(S7)**:`p2_relevance_score` 现在落库,事后归因可行。
9. ~~**「每日 Top20」无日期维度**~~ **已修(S8)**:见 §2.1.1 修复记录 ——
   真库 195 篇 → 62 篇,`(domain, score_date, daily_rank)` 重复数 0。

---

## 8. 复现方式

工具全部入库在 `scripts/shadow_diff/`,**含冻结样本 `sample.json`**,不依赖本机临时文件。

```powershell
cd F:\学习\opensearch\info-aggregator

# 一次性准备
git worktree add .shadow-fat 0705238
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_setup_shadow.py

# 胖版 3 轮 / 瘦版 3 轮
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatA.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatB.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py .shadow-fat\backend probe_fatC.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimA.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimB.json
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_run_probe.py backend probe_slimC.json

# 单次比对
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_diff.py probe_fatA.json probe_slimA.json

# 重复实验分析(核心判据:gap vs 噪声带)
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_repeat.py fat probe_fatA.json probe_fatB.json probe_fatC.json -- slim probe_slimA.json probe_slimB.json probe_slimC.json

# 活库见证值 + git 考古
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_witness.py
backend\venv\Scripts\python.exe scripts\shadow_diff\ia_archaeology.py
```

各脚本职责与设计约束见 [`scripts/shadow_diff/README.md`](../scripts/shadow_diff/README.md)。
