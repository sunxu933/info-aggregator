# 反馈功能改造设计 (Feedback Redesign)

**日期**: 2026-07-06
**状态**: 已确认,待实现
**作者**: 设计协作 (旭哥 + Claude)

---

## 1. 问题陈述

当前"今日 Top20"页面存在两个相互独立的缺陷:

1. **UI 过载**: 每张文章卡片底部常驻渲染一套完整反馈表单 —— 5 个彩色评分按钮(差/较差/一般/良好/优秀) + 多行文本框 + 提交按钮。20 张卡片 = 20 套表单堆叠,视觉重量严重超出阅读场景需要。
2. **反馈失效**: 用户提交反馈后,Top20 列表无任何变化。根因有两层:
   - **前端** (`components/top20-list.tsx:85-100`): 提交成功后只弹 toast,未调用 `queryClient.invalidateQueries` / `refetch`,Top20 缓存不刷新。
   - **后端** (`api/routers/feedback.py:55-83`、`tasks/scoring_tasks.py:1108-1203`): 反馈只写入 `Article.human_*` 字段和 `ScoringFeedback` 表,既不修改 `final_rank_score`,也不被 Top20 查询读取。反馈与排序链路完全脱节。

用户期望: **点"差"反馈后,该文章立刻从 Top20 列表消失**,规则清晰可预测。

---

## 2. 设计目标

- **G1**: 反馈 UI 视觉重量降低到与"文章阅读"场景相称,默认状态不抢内容焦点。
- **G2**: 负反馈 (差 / 不相关) 触发后,目标文章**立即**从可见 Top20 列表移除,且刷新页面后不会回来。
- **G3**: 移除后列表自动补位,保持满 20 条 (原 #21 提升为 #20)。
- **G4**: 规则一行能说清,无模糊的"降权再排"黑箱。
- **G5**: 可逆 —— 文章没有被物理删除,后续可恢复。

---

## 3. 范围

### 本次做什么

- 前端 `FeedbackForm` 组件重写为快捷按钮形式
- 前端 `Top20List` 反馈提交后乐观移除 + 失效查询
- 后端 `Article` 新增 `hidden_by_feedback` 字段 + Alembic 迁移
- 后端 `submit_feedback` 在负反馈时置位
- 后端 Top20 查询 (`articles.py` 路由 + `scoring_tasks.py` 生成器) 过滤该字段

### 本次不做 (YAGNI)

- ❌ 多用户隔离 / 按用户记住"谁隐藏的"。当前是个人聚合工具,全局隐藏即可。
- ❌ 反馈重训 LLM 评分模型 / 反馈进入评分流水线
- ❌ 反馈分析看板
- ❌ "好评"加权排名 (好评仅记录,不改变排序)
- ❌ 撤销 UI (字段是 bool,后续做管理界面时一键恢复即可,本期不做入口)

---

## 4. 详细设计

### 4.1 数据模型变更

**新增字段** (`models/article.py`):

```python
# User feedback visibility flag
hidden_by_feedback: Mapped[bool] = mapped_column(
    Boolean,
    default=False,
    nullable=False,
    comment="True if a negative feedback (score<=2) hid this article from Top20",
)
```

放在现有 `is_top20` / `is_deleted` / `is_duplicate` 这组 flag 旁边,命名风格一致。

**索引**: 该字段选择性好 (大部分文章为 False),Top20 查询会高频过滤它。但 Top20 查询已经按 `domain_id` + `final_rank_score` 限定,结果集很小 (单日单域 ~几十条),新增独立索引收益不大。**暂不加索引**,如未来出现性能问题再补 `(domain_id, hidden_by_feedback)` 复合索引。

**迁移文件** (`alembic/versions/`):
命名遵循仓库两种并存风格之一的 `YYYY-MM-DD_<desc>.py` 形式,例如 `2026-07-06_add_hidden_by_feedback_to_articles.py`,由 `alembic revision --autogenerate` 生成实际 revision hash。

### 4.2 后端: 反馈接口语义

`POST /feedback/` (`api/routers/feedback.py`) 现有逻辑保留 (写 `ScoringFeedback` 记录 + `human_*` 字段),**新增**一段置位逻辑:

```python
# Negative feedback hides the article from Top20 immediately.
# Rule: relevance_score <= 2  →  hidden_by_feedback = True
NEGATIVE_FEEDBACK_THRESHOLD = 2

if feedback.relevance_score <= NEGATIVE_FEEDBACK_THRESHOLD:
    article.hidden_by_feedback = True
    # 同时清掉当日 Top20 标记,保证一致性
    article.is_top20 = False
    if article.daily_rank is not None:
        article.daily_rank = None
```

**为什么阈值定在 `<= 2`**: 前端按钮语义为 1=差, 2=较差, 3=一般, 4=良好, 5=优秀。"差"和"较差"是明确的"不想再看"信号,触发移除;"一般"及以上的反馈只记录、不影响可见性。这条规则在代码里以命名常量出现,后续可调。

**返回值**: `FeedbackResponse` 增加一个字段 `hidden_from_top20: bool`,告知前端是否触发了移除 (前端据此决定是否做乐观动画 + 重排):

```python
# schemas/feedback.py
class FeedbackResponse(FeedbackBase):
    id: int
    article_id: int
    created_at: datetime
    updated_at: datetime
    hidden_from_top20: bool  # 新增
```

**幂等性**: 同一篇文章重复提交负反馈,`hidden_by_feedback` 仍为 True,无副作用。正反馈 (`relevance_score >= 3`) 提交后**不会自动恢复**可见性 —— 一旦标记隐藏,只能通过未来管理界面手动恢复。这点写入 FAQ。

### 4.3 后端: Top20 查询过滤

两处需要加同一个过滤条件 `Article.hidden_by_feedback.is_not(True)`:

**1. 实时查询** (`api/routers/articles.py:266-360`, `GET /articles/top20/{domain_id}`):
```python
query = (
    select(Article)
    .where(and_(
        Article.domain_id == domain_id,
        Article.final_rank_score.is_not(None),
        Article.hidden_by_feedback.is_not(True),   # 新增
        date_condition,
        Article.is_duplicate.is_not(True),
    ))
    .order_by(desc(Article.final_rank_score))
    .limit(20)
)
```

**2. 每日 Top20 生成任务** (`tasks/scoring_tasks.py:1108-1203`, `_generate_top20_async`):
- 候选查询 `qualified_query` 加同样的过滤,保证被反馈隐藏的文章不会被重新选入 Top20。
- 这保证了"刷新页面后不会回来"。

> **为什么两处都改**: 实时查询负责"立刻看不到",生成任务负责"明日重算时也不会被选入"。两者必须一致,否则用户刷新后又看到被反馈过的文章。

### 4.4 前端: `FeedbackForm` 重写

新组件签名保持兼容 (同样接收 `articleId` 和 `onSubmit`),内部 UI 完全重做:

**默认状态** —— 一行 3 个低调的 ghost 按钮,无文本框:
```
[ 👎 差 ]  [ 🚫 不相关 ]  [ 👍 好 ]              备注 »
```

- 三个按钮均为小号 (`size="sm"`, `variant="ghost"`),颜色低调 (悬停才显色)。
- 点击任一按钮 = **立即提交**,不再有独立"提交"按钮。
  - 👎 差 → `relevance_score: 1`
  - 🚫 不相关 → `relevance_score: 2` (语义上"不相关"等同"较差"档,触发移除)
  - 👍 好 → `relevance_score: 5`
- **"备注 »" 语义**: 点击后展开一个小文本框(不展开独立提交按钮)。用户输入文字后,**点默认行任一评分按钮**即把当前 notes 随该 score 一起提交。即:评分按钮始终是提交触发器;备注框只是"给下一次提交附加文字"。如果想不带文字直接反馈,点评分按钮即可,备注框保持折叠。
  - 设计约束: 后端 `relevance_score` 必填,因此不存在"纯备注无评分"的提交。这条规则让语义始终统一。
- 提交成功后整行替换为 "✓ 已记录" 3 秒,然后恢复(含备注框清空并折叠,与现有行为一致)。

**无障碍**: 三个按钮带 `aria-label`,颜色不作为唯一区分 (有图标 + 文字)。

**废弃**: 原 `Card` / `CardHeader` / `CardContent` / `Textarea` 常驻结构删除。`Textarea` 仅在展开"备注"时挂载。

### 4.5 前端: `Top20List` 反馈后行为

`components/top20-list.tsx:85-100` 的 `onSubmit` 回调改造:

```typescript
onSubmit={async (feedback) => {
  const id = article.article_id || article.id
  const res = await apiClient.feedback.submit({
    article_id: id,
    relevance_score: feedback.relevance_score,
    quality_score: feedback.relevance_score,
    notes: feedback.notes,
  })
  toast({ title: '反馈已提交', description: '感谢您的评分！' })

  // 若后端标记为隐藏,立即失效 Top20 查询以触发重排(原 #21 补位为 #20)
  if (res.hidden_from_top20) {
    await queryClient.invalidateQueries({ queryKey: ['top20', domainId, date] })
  }
}}
```

**乐观更新 vs 失效重取 —— 选择失效重取**:
- 乐观更新需要前端自己拼出"补位文章"(原 #21),但前端只取了 Top20,#21 不在缓存里,乐观更新会出现"少一条"的中间态。
- 失效重取让后端重新跑过滤后的 Top20 查询,自然把 #21 提上来,语义最干净。
- 代价是一次额外网络请求 (~90s timeout 已配置,Top20 查询本身很快)。
- 配合 React Query 的 `isFetching`,刷新按钮已有 spin 反馈,体验可接受。

**`queryClient` 获取**: 在 `Top20List` 内 `useQueryClient()` hook 取实例。

### 4.6 数据流总览

```
用户点 [👎 差]
  → 前端 POST /feedback/ {relevance_score: 1}
  → 后端:
      1. 写 ScoringFeedback 记录 (保留)
      2. 写 Article.human_* (保留)
      3. relevance_score <= 2 → Article.hidden_by_feedback = True
                                 Article.is_top20 = False
                                 Article.daily_rank = None
      4. commit
      5. 返回 {hidden_from_top20: true}
  → 前端:
      toast("已提交")
      invalidateQueries(['top20', domainId, date])
        → React Query 重取 GET /articles/top20/{domain_id}
        → 后端查询过滤掉 hidden_by_feedback=True
        → 返回新的 20 条(原 #21 进入 #20)
      → 列表自动重渲染,被反馈的文章消失,补位文章出现
```

---

## 5. 错误处理

| 场景 | 行为 |
|---|---|
| 反馈提交网络失败 | toast "提交失败",文章不移除,列表不变 |
| 后端返回非 2xx | 同上,前端 `throw err` 让 `FeedbackForm` 内部 catch 显示原状 |
| 后端 `hidden_from_top20=false` (即正反馈) | 仅 toast,不失效查询,列表不变 |
| 失效重取失败 | React Query 默认保留旧数据,toast 已弹,用户可手动点"刷新"重试 |
| 文章已被隐藏,再次收到负反馈 | 幂等,无副作用 |

---

## 6. 测试

### 6.1 后端 (pytest)

- `tests/api/test_feedback.py`
  - `test_submit_negative_feedback_hides_article`: 提交 `relevance_score=1`,断言 `Article.hidden_by_feedback == True`、`is_top20 == False`、`daily_rank is None`、响应 `hidden_from_top20 == True`。
  - `test_submit_neutral_feedback_does_not_hide`: `relevance_score=3`,断言 `hidden_by_feedback` 不变、`hidden_from_top20 == False`。
  - `test_submit_positive_feedback_does_not_hide`: `relevance_score=5`,同上。
  - `test_hidden_article_excluded_from_top20`: 构造 21 篇文章,隐藏 #5,GET `/articles/top20/{domain_id}` 返回不含 #5,且包含原 #21,长度仍为 20。
  - `test_repeated_negative_feedback_idempotent`: 两次负反馈,无异常,字段仍为 True。
- `tests/tasks/test_scoring_tasks.py`
  - `test_generate_top20_skips_hidden`: `_generate_top20_async` 不会把 `hidden_by_feedback=True` 的文章选入。

### 6.2 前端 (组件测试 + Playwright)

- `FeedbackForm` 组件测试: 三个按钮点击各自触发 `onSubmit` 带正确 `relevance_score`;"备注"默认折叠,点击后展开。
- Playwright E2E: 打开 Top20 页 → 点某文章 [👎 差] → 该文章从 DOM 消失 → 列表仍含 20 项 → 刷新页面后该文章仍不出现。

---

## 7. 实施顺序 (粗粒度,详细步骤见后续实现计划)

1. 后端模型 + 迁移 (字段先落地,可独立部署,默认 False 不影响现有行为)
2. 后端反馈接口置位 + schema 响应字段
3. 后端 Top20 查询两处加过滤
4. 后端测试
5. 前端 `FeedbackForm` 重写
6. 前端 `Top20List` invalidateQueries
7. 前端测试 + 浏览器手测
8. (可选) 把"备注 »"展开交互打磨

---

## 8. 风险与权衡

| 风险 | 评估 | 缓解 |
|---|---|---|
| 全局隐藏可能误伤 (用户随手点差) | 单用户工具,风险低;且不可逆入口不在本期 | 字段是 bool,后续可做"已隐藏"管理页 |
| 失效重取有网络开销 | Top20 查询本身快,且只在负反馈时触发 | 可接受 |
| `scoring_tasks.py` 与 `articles.py` 两处过滤需保持一致 | 维护负担 | 实现时可抽出共享查询构造函数 (可选,留给实现计划决定) |
| 历史 Top20 文章 (已生成 `is_top20=True`) 不会因新字段回溯 | 默认 False,旧数据不变 | 符合预期,本期不回填 |
| "备注"折叠影响发现性 | 多数反馈场景无需文字 | 文字链接始终可见 |

---

## 9. 验收标准

- [ ] Top20 页面打开,卡片底部只有一行 3 个小按钮,无大块表单
- [ ] 点 [👎 差] 后,该文章在 1 秒内从列表消失,列表仍为 20 条
- [ ] 点 [🚫 不相关] 同上
- [ ] 点 [👍 好] 后,文章仍在列表,仅 toast 提示
- [ ] 刷新页面后,被隐藏的文章不会回来
- [ ] "备注 »" 可展开填写,提交后随反馈一起送达
- [ ] 后端单测全绿,覆盖率 ≥ 80%
- [ ] 迁移可正向 + 反向 (`alembic upgrade head` / `downgrade -1`)
