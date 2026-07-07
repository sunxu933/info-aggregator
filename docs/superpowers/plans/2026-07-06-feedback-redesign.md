# 反馈功能改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让"今日 Top20"反馈 UI 从「20 套完整表单」瘦身为「一行快捷按钮」,并使负反馈(差/不相关)立即把目标文章从 Top20 移除、补位下一名。

**Architecture:** 后端在 `Article` 上加 `hidden_by_feedback: bool` 标志位,负反馈时置位,Top20 查询与每日生成任务两处过滤该位;前端 `FeedbackForm` 重写为 3 个 ghost 按钮 + 折叠备注,`Top20List` 在反馈返回 `hidden_from_top20=true` 时失效 React Query 查询触发重排。

**Tech Stack:** Python 3.11 / FastAPI / SQLAlchemy 2.0 (async) / Alembic / PostgreSQL / pytest-asyncio;Next.js 14 / TypeScript / @tanstack/react-query / shadcn-ui。

**Spec:** `info-aggregator/docs/superpowers/specs/2026-07-06-feedback-redesign-design.md`

**Git 注意:** 本工作区当前**非 git 仓库**(`git status` 不可用)。各任务末尾的 commit 步骤在非 git 环境下**跳过**;改为运行该任务测试确认全绿作为完成检查点。若执行期已在 git worktree 中,则正常执行 commit。

---

## File Structure

| 文件 | 动作 | 责任 |
|------|------|------|
| `backend/app/models/article.py` | Modify (line 240-256 区域) | 新增 `hidden_by_feedback` 字段 |
| `backend/alembic/versions/2026-07-06_<hash>_add_hidden_by_feedback.py` | Create (autogenerate) | 数据库迁移 |
| `backend/app/schemas/feedback.py` | Modify (line 28-33) | `FeedbackResponse` 加 `hidden_from_top20` |
| `backend/app/api/routers/feedback.py` | Modify (line 28-83) | 负反馈置位 + 响应字段 |
| `backend/app/api/routers/articles.py` | Modify (line 307-320) | Top20 实时查询过滤 |
| `backend/app/tasks/scoring_tasks.py` | Modify (line 1157-1171) | Top20 生成任务过滤 |
| `backend/tests/api/__init__.py` | Create (空) | 测试包占位 |
| `backend/tests/api/test_feedback.py` | Create | 反馈接口单测 |
| `backend/tests/api/test_articles_top20.py` | Create | Top20 查询过滤单测 |
| `frontend/lib/api.ts` | Modify (line 68-71) | `feedback.submit` 加返回类型 |
| `frontend/components/feedback-form.tsx` | Rewrite | 快捷按钮 UI |
| `frontend/components/top20-list.tsx` | Modify (line 85-100) | 反馈后 invalidateQueries |

---

## Task 1: 后端模型新增 `hidden_by_feedback` 字段

**Files:**
- Modify: `info-aggregator/backend/app/models/article.py:240-256`

- [ ] **Step 1: 加字段到 Article 模型**

打开 `info-aggregator/backend/app/models/article.py`,定位到 `# Content flags` 区块(约 240 行),在 `is_top20` 与 `daily_rank` 之后、`duplicate_of` 之前(紧接 `daily_rank` 行下方)插入:

```python
    # Negative user feedback hides this article from Top20 (score <= 2)
    hidden_by_feedback: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="True if a negative feedback (score<=2) hid this from Top20",
    )
```

`Boolean` 已在文件顶部 import(line 19),无需新增 import。

- [ ] **Step 2: 验证模型可导入**

Run:
```bash
cd info-aggregator/backend && python -c "from app.models.article import Article; print('hidden_by_feedback' in [c.name for c in Article.__table__.columns])"
```
Expected output: `True`

- [ ] **Step 3: 生成 Alembic 迁移**

确保 PostgreSQL + Redis 已启动(从 `info-aggregator/` 根):
```bash
cd info-aggregator && docker-compose -f docker/docker-compose.yml up -d postgres redis
```

生成迁移(需在 backend 目录,激活 venv):
```bash
cd info-aggregator/backend
python -m venv venv 2>/dev/null || true
source venv/Scripts/activate 2>/dev/null || source venv/bin/activate 2>/dev/null || true
alembic revision --autogenerate -m "add hidden_by_feedback to articles"
```
Expected: 在 `alembic/versions/` 下生成新文件,文件名形如 `2026-07-06_<hash>_add_hidden_by_feedback_to_articles.py`。

- [ ] **Step 4: 人工检查迁移文件**

打开生成的迁移文件,确认 `upgrade()` 含:
```python
op.add_column('articles', sa.Column('hidden_by_feedback', sa.Boolean(), nullable=False, server_default=sa.text('false')))
```
且 `downgrade()` 含:
```python
op.drop_column('articles', 'hidden_by_feedback')
```

如果 autogenerate 没给 `server_default`,手动在 upgrade 里加上 `server_default=sa.text('false')`(否则 NOT NULL 列在已有数据的表上 upgrade 会失败)。ORM 层 `default=False` 不变。

- [ ] **Step 5: 验证迁移可逆**

```bash
alembic upgrade head
alembic downgrade -1
alembic upgrade head
```
Expected: 三条命令都成功,无报错。

- [ ] **Step 6: 检查点(非 git 环境)**

确认模型导入成功 + 迁移 up/down 都通过。若在 git worktree,提交:
```bash
git add backend/app/models/article.py backend/alembic/versions/*add_hidden_by_feedback*.py
git commit -m "feat(model): add Article.hidden_by_feedback flag"
```

---

## Task 2: 后端 `FeedbackResponse` 加 `hidden_from_top20` 字段

**Files:**
- Modify: `info-aggregator/backend/app/schemas/feedback.py:28-33`

- [ ] **Step 1: 加响应字段**

打开 `info-aggregator/backend/app/schemas/feedback.py`,把 `FeedbackResponse` 改为:

```python
class FeedbackResponse(FeedbackBase, TimestampSchema):
    """Schema for feedback response."""

    id: int = Field(..., description="Feedback ID")
    notes: str | None = Field(None, description="Feedback notes")
    hidden_from_top20: bool = Field(
        False,
        description="True if this feedback hid the article from Top20 (negative feedback)",
    )
    model_config = ConfigDict(from_attributes=True)
```

`Field` 已在文件顶部 import(line 7)。

- [ ] **Step 2: 验证 schema 可导入**

```bash
cd info-aggregator/backend && python -c "from app.schemas.feedback import FeedbackResponse; print('hidden_from_top20' in FeedbackResponse.model_fields)"
```
Expected: `True`

- [ ] **Step 3: 检查点 / commit**

确认导入成功。git 环境:
```bash
git add backend/app/schemas/feedback.py
git commit -m "feat(schema): add hidden_from_top20 to FeedbackResponse"
```

---

## Task 3: 后端 `submit_feedback` 负反馈置位 (TDD)

**Files:**
- Create: `info-aggregator/backend/tests/api/__init__.py` (空)
- Create: `info-aggregator/backend/tests/api/test_feedback.py`
- Modify: `info-aggregator/backend/app/api/routers/feedback.py:28-83`

- [ ] **Step 1: 新建测试目录占位**

```bash
mkdir -p info-aggregator/backend/tests/api
```
创建空文件 `info-aggregator/backend/tests/api/__init__.py`。

- [ ] **Step 2: 写失败测试**

创建 `info-aggregator/backend/tests/api/test_feedback.py`,内容如下:

```python
"""Tests for POST /feedback/ — negative feedback hides article from Top20."""

import pytest
from sqlalchemy import select
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


async def _seed_article(session: AsyncSession, *, hidden: bool = False) -> tuple[int, int]:
    """Insert one domain + source + article, return (domain_id, article_id)."""
    domain = Domain(name="TestPropTech", slug="test-proptech")
    session.add(domain)
    await session.flush()
    source = Source(
        name="TestSource",
        url="https://example.com/feed.xml",
        domain_id=domain.id,
        source_type="rss",
    )
    session.add(source)
    await session.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Test Article",
        url="https://example.com/article-1",
        content="body",
        final_rank_score=0.85,
        is_top20=True,
        daily_rank=1,
        hidden_by_feedback=hidden,
    )
    session.add(article)
    await session.flush()
    return domain.id, article.id


@pytest.mark.asyncio
async def test_negative_feedback_hides_article(client: AsyncClient, db_session: AsyncSession):
    _, article_id = await _seed_article(db_session)

    resp = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": article_id,
            "relevance_score": 1,
            "quality_score": 1,
            "notes": None,
        },
    )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["hidden_from_top20"] is True

    result = await db_session.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one()
    assert article.hidden_by_feedback is True
    assert article.is_top20 is False
    assert article.daily_rank is None


@pytest.mark.asyncio
async def test_neutral_feedback_does_not_hide(client: AsyncClient, db_session: AsyncSession):
    _, article_id = await _seed_article(db_session)

    resp = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": article_id,
            "relevance_score": 3,
            "quality_score": 3,
            "notes": None,
        },
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["hidden_from_top20"] is False

    result = await db_session.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one()
    assert article.hidden_by_feedback is False
    assert article.is_top20 is True


@pytest.mark.asyncio
async def test_positive_feedback_does_not_hide(client: AsyncClient, db_session: AsyncSession):
    _, article_id = await _seed_article(db_session)

    resp = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": article_id,
            "relevance_score": 5,
            "quality_score": 5,
            "notes": "great",
        },
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["hidden_from_top20"] is False

    result = await db_session.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one()
    assert article.hidden_by_feedback is False


@pytest.mark.asyncio
async def test_repeated_negative_feedback_idempotent(
    client: AsyncClient, db_session: AsyncSession
):
    _, article_id = await _seed_article(db_session)

    for _ in range(2):
        resp = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article_id,
                "relevance_score": 1,
                "quality_score": 1,
                "notes": None,
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["hidden_from_top20"] is True

    result = await db_session.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one()
    assert article.hidden_by_feedback is True
```

> **注**: `Domain` / `Source` 的必填字段以模型实际定义为准;若运行报 `NOT NULL` 缺字段,按报错补字段(如 `Domain.slug` / `Source.source_type`)。

- [ ] **Step 3: 跑测试,确认失败**

```bash
cd info-aggregator/backend
pytest tests/api/test_feedback.py -v
```
Expected: 4 个测试**全部 FAIL**(接口未返回 `hidden_from_top20`,也未置位)。错误可能是 `KeyError: 'hidden_from_top20'` 或断言失败。

> 若失败是 `Field name 'hidden_by_feedback' not found`:回到 Task 1 确认字段已加且模型导入正常。

- [ ] **Step 4: 改造 `submit_feedback` 接口**

打开 `info-aggregator/backend/app/api/routers/feedback.py`。

在 `router = APIRouter(...)` 之后(line 25 之后)加常量:

```python
# Negative feedback (relevance_score <= 2) immediately hides the article from Top20.
NEGATIVE_FEEDBACK_THRESHOLD = 2
```

把 `submit_feedback` 函数(line 28-83)整体替换为:

```python
@router.post("/", response_model=FeedbackResponse, status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    feedback: FeedbackCreate,
    session: AsyncSession = Depends(get_db),
):
    """
    Submit human feedback on article quality.

    Side effect: a negative relevance_score (<= NEGATIVE_FEEDBACK_THRESHOLD) sets
    Article.hidden_by_feedback=True so the article drops out of Top20 immediately.
    """
    # Verify article exists
    article_result = await session.execute(
        select(Article).where(Article.id == feedback.article_id)
    )
    article = article_result.scalar_one_or_none()
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Article with id {feedback.article_id} not found",
        )

    # Create feedback record
    new_feedback = ScoringFeedback(
        article_id=feedback.article_id,
        feedback_type="correction",
        phase="final",
        corrected_relevance_score=feedback.relevance_score / 5.0,
        corrected_final_score=feedback.quality_score / 5.0,
        notes=feedback.notes,
    )

    session.add(new_feedback)

    # Update article with feedback
    article.human_relevance_score = feedback.relevance_score
    article.human_quality_score = feedback.quality_score
    article.human_feedback_notes = feedback.notes
    article.human_reviewed_at = datetime.utcnow()

    # Negative feedback hides the article from Top20 immediately.
    hidden = feedback.relevance_score <= NEGATIVE_FEEDBACK_THRESHOLD
    if hidden:
        article.hidden_by_feedback = True
        article.is_top20 = False
        if article.daily_rank is not None:
            article.daily_rank = None

    await session.commit()
    await session.refresh(new_feedback)

    return FeedbackResponse(
        id=new_feedback.id,
        article_id=new_feedback.article_id,
        relevance_score=feedback.relevance_score,
        quality_score=feedback.quality_score,
        notes=new_feedback.notes,
        created_at=new_feedback.created_at,
        updated_at=new_feedback.updated_at,
        hidden_from_top20=hidden,
    )
```

- [ ] **Step 5: 跑测试,确认全绿**

```bash
pytest tests/api/test_feedback.py -v
```
Expected: 4 passed。

- [ ] **Step 6: 检查点 / commit**

```bash
git add backend/tests/api/__init__.py backend/tests/api/test_feedback.py backend/app/api/routers/feedback.py
git commit -m "feat(feedback): negative feedback hides article from Top20"
```

---

## Task 4: 后端 Top20 查询两处加过滤 (TDD)

**Files:**
- Create: `info-aggregator/backend/tests/api/test_articles_top20.py`
- Modify: `info-aggregator/backend/app/api/routers/articles.py:307-320`
- Modify: `info-aggregator/backend/app/tasks/scoring_tasks.py:1157-1171`

- [ ] **Step 1: 写失败测试**

创建 `info-aggregator/backend/tests/api/test_articles_top20.py`:

```python
"""Tests for Top20 query filtering of hidden-by-feedback articles."""

import pytest
from sqlalchemy import select
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


async def _seed_21_articles(session: AsyncSession) -> int:
    """Seed one domain + one source + 21 scored articles. Return domain_id.

    Article k has final_rank_score = 0.90 - k*0.01, so article #0 is highest.
    """
    domain = Domain(name="Top20Filter", slug="top20-filter")
    session.add(domain)
    await session.flush()
    source = Source(
        name="Src",
        url="https://example.com/feed.xml",
        domain_id=domain.id,
        source_type="rss",
    )
    session.add(source)
    await session.flush()
    for k in range(21):
        session.add(
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Article {k}",
                url=f"https://example.com/a-{k}",
                content="x",
                final_rank_score=0.90 - k * 0.01,
            )
        )
    await session.flush()
    return domain.id


@pytest.mark.asyncio
async def test_top20_excludes_hidden_and_promotes_21st(
    client: AsyncClient, db_session: AsyncSession
):
    domain_id = await _seed_21_articles(db_session)

    # Hide article with url a-4 (rank 5 by score)
    result = await db_session.execute(select(Article).where(Article.url == "https://example.com/a-4"))
    article_5 = result.scalar_one()
    article_5.hidden_by_feedback = True
    await db_session.flush()

    resp = await client.get(f"/api/v1/articles/top20/{domain_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    urls = [item["url"] for item in body["items"]]
    assert len(urls) == 20, f"expected 20 items, got {len(urls)}"
    assert "https://example.com/a-4" not in urls, "hidden article must not appear"
    assert "https://example.com/a-20" in urls, "former #21 should be promoted into top20"
```

- [ ] **Step 2: 跑测试,确认失败**

```bash
cd info-aggregator/backend
pytest tests/api/test_articles_top20.py -v
```
Expected: FAIL —— 隐藏的文章仍出现在 Top20。

- [ ] **Step 3: 改 Top20 实时查询**

打开 `info-aggregator/backend/app/api/routers/articles.py`,定位 `get_top20`(line 266-362)。把查询构造(line 307-320)的 where 子句加一行:

```python
    # Get top 20 articles with highest final scores
    query = (
        select(Article)
        .options(selectinload(Article.source))
        .where(
            and_(
                Article.domain_id == domain_id,
                Article.final_rank_score.is_not(None),
                Article.hidden_by_feedback.is_not(True),   # NEW: skip feedback-hidden
                date_condition,
                Article.is_duplicate.is_not(True),
            )
        )
        .order_by(desc(Article.final_rank_score))
        .limit(20)
    )
```

仅新增一行 `Article.hidden_by_feedback.is_not(True),`。

- [ ] **Step 4: 改 Top20 生成任务**

打开 `info-aggregator/backend/app/tasks/scoring_tasks.py`,定位 `_generate_top20_async`(line 1108)。把 `qualified_query`(line 1157-1171)的 where 子句加一行:

```python
        qualified_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                    Article.final_rank_score.is_not(None),
                    Article.hidden_by_feedback.is_not(True),   # NEW: skip feedback-hidden
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                )
            )
            .order_by(desc(Article.final_rank_score))
            .limit(20)
        )
```

仅新增一行,风格匹配本文件 `.is_not()` / `== False` 混用现状。

- [ ] **Step 5: 跑这两个测试,确认全绿**

```bash
pytest tests/api/test_articles_top20.py -v
pytest tests/api/test_feedback.py -v   # 回归
```
Expected: 全 passed。

- [ ] **Step 6: 跑全量后端测试,确认无回归**

```bash
pytest --cov=app --cov-report=term-missing
```
Expected: 全绿,覆盖率不下降。

- [ ] **Step 7: 检查点 / commit**

```bash
git add backend/tests/api/test_articles_top20.py backend/app/api/routers/articles.py backend/app/tasks/scoring_tasks.py
git commit -m "feat(top20): exclude feedback-hidden articles from query and generation"
```

---

## Task 5: 前端 `apiClient.feedback.submit` 加返回类型

**Files:**
- Modify: `info-aggregator/frontend/lib/api.ts:67-71`

- [ ] **Step 1: 替换 feedback client 块**

打开 `info-aggregator/frontend/lib/api.ts`,把 `// 反馈相关` 区块(line 67-71)替换为:

```typescript
  // 反馈相关
  feedback: {
    submit: (data: {
      article_id: number
      relevance_score: number
      quality_score: number
      notes?: string | null
    }): Promise<{
      id: number
      article_id: number
      relevance_score: number
      quality_score: number
      notes?: string | null
      hidden_from_top20: boolean
      created_at: string
      updated_at: string
    }> => api.post('/feedback/', data).then(r => r.data),
    getByArticle: (articleId: number) => api.get(`/feedback/article/${articleId}`).then(r => r.data),
  },
```

- [ ] **Step 2: lint + 类型检查**

```bash
cd info-aggregator/frontend && npm run lint
```
Expected: 无类型错误。

- [ ] **Step 3: 检查点 / commit**

```bash
git add frontend/lib/api.ts
git commit -m "feat(api): type feedback.submit return incl. hidden_from_top20"
```

---

## Task 6: 前端 `FeedbackForm` 重写为快捷按钮

**Files:**
- Rewrite: `info-aggregator/frontend/components/feedback-form.tsx`

- [ ] **Step 1: 整体重写组件**

用以下内容**完全替换** `info-aggregator/frontend/components/feedback-form.tsx`:

```tsx
'use client'

import { useState } from 'react'
import { ThumbsDown, ThumbsUp, Ban, CheckCircle2 } from 'lucide-react'
import { Textarea } from '@/components/ui/textarea'

interface FeedbackFormProps {
  articleId?: number
  onSubmit?: (feedback: { relevance_score: number; notes?: string }) => Promise<void> | void
}

const QUICK_ACTIONS = [
  {
    value: 1,
    label: '差',
    Icon: ThumbsDown,
    aria: '差评,从 Top20 移除该文章',
    hoverClass: 'hover:text-red-600 hover:bg-red-50',
  },
  {
    value: 2,
    label: '不相关',
    Icon: Ban,
    aria: '不相关,从 Top20 移除该文章',
    hoverClass: 'hover:text-orange-600 hover:bg-orange-50',
  },
  {
    value: 5,
    label: '好',
    Icon: ThumbsUp,
    aria: '好评',
    hoverClass: 'hover:text-green-600 hover:bg-green-50',
  },
] as const

export function FeedbackForm({ articleId: _articleId, onSubmit }: FeedbackFormProps) {
  const [notes, setNotes] = useState('')
  const [showNotes, setShowNotes] = useState(false)
  const [submitted, setSubmitted] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  const handleQuick = async (value: number) => {
    if (submitting) return
    setSubmitting(true)
    try {
      if (onSubmit) {
        await onSubmit({ relevance_score: value, notes: notes || undefined })
      }
      setSubmitted(true)
      setTimeout(() => {
        setSubmitted(false)
        setNotes('')
        setShowNotes(false)
      }, 3000)
    } catch {
      // 父组件已弹 toast;此处保持表单可用
    } finally {
      setSubmitting(false)
    }
  }

  if (submitted) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground py-1">
        <CheckCircle2 className="h-3.5 w-3.5 text-green-600" />
        <span>已记录</span>
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-1 py-1">
      {QUICK_ACTIONS.map(({ value, label, Icon, aria, hoverClass }) => (
        <button
          key={value}
          type="button"
          onClick={() => handleQuick(value)}
          disabled={submitting}
          aria-label={aria}
          className={`
            inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs
            text-muted-foreground transition-colors
            disabled:opacity-50 disabled:cursor-not-allowed
            ${hoverClass}
          `}
        >
          <Icon className="h-3.5 w-3.5" />
          <span>{label}</span>
        </button>
      ))}

      <button
        type="button"
        onClick={() => setShowNotes(v => !v)}
        className="ml-1 px-1.5 py-1 text-xs text-muted-foreground/70 underline-offset-2 hover:underline"
        aria-expanded={showNotes}
      >
        {showNotes ? '收起' : '备注'}
      </button>

      {showNotes && (
        <div className="w-full mt-1 flex items-start gap-2">
          <Textarea
            placeholder="想补充几句?(选上面的评分按钮提交)"
            value={notes}
            onChange={e => setNotes(e.target.value)}
            rows={2}
            className="text-xs flex-1"
          />
        </div>
      )}
    </div>
  )
}
```

**关键点**:
- 三个 ghost 按钮,默认 `text-muted-foreground`(低调),悬停才显色。
- 点评分按钮 = 提交触发器;`notes` 状态在提交时一并送出(空则 undefined)。
- 「备注」链接只切换 textarea 显隐,不单独提交;填完备注后仍需点评分按钮。
- 不再使用 `Card`/`Button` 大块结构。
- `_articleId` 前缀下划线表示 prop 保留但当前未用(预留)。

- [ ] **Step 2: lint + typecheck**

```bash
cd info-aggregator/frontend && npm run lint
```
Expected: 无错。

- [ ] **Step 3: 检查点 / commit**

```bash
git add frontend/components/feedback-form.tsx
git commit -m "feat(ui): rewrite FeedbackForm as compact quick-action buttons"
```

---

## Task 7: 前端 `Top20List` 反馈后 invalidate

**Files:**
- Modify: `info-aggregator/frontend/components/top20-list.tsx:1-106`

- [ ] **Step 1: 引入 useQueryClient 并在负反馈后失效查询**

打开 `info-aggregator/frontend/components/top20-list.tsx`。

把第 3 行 `import { useQuery } from '@tanstack/react-query'` 替换为:
```typescript
import { useQuery, useQueryClient } from '@tanstack/react-query'
```

在 `Top20List` 函数体内,`const { toast } = useToast()` 之后加一行:
```typescript
  const queryClient = useQueryClient()
```

把 `onSubmit` 回调(原 line 85-100)替换为:
```typescript
              onSubmit={async (feedback) => {
                const id = article.article_id || article.id
                try {
                  const res = await apiClient.feedback.submit({
                    article_id: id,
                    relevance_score: feedback.relevance_score,
                    quality_score: feedback.relevance_score,
                    notes: feedback.notes,
                  })
                  toast({ title: '反馈已提交', description: '感谢您的评分！' })

                  // 负反馈:后端已隐藏该文章 → 失效 Top20 查询触发重排(原 #21 补位)
                  if (res.hidden_from_top20) {
                    await queryClient.invalidateQueries({
                      queryKey: ['top20', domainId, date],
                    })
                  }
                } catch (err: any) {
                  toast({
                    title: '提交失败',
                    description: err?.message || '请稍后重试',
                    variant: 'destructive',
                  })
                  throw err
                }
              }}
```

- [ ] **Step 2: lint + typecheck**

```bash
cd info-aggregator/frontend && npm run lint
```
Expected: 无错。

- [ ] **Step 3: 检查点 / commit**

```bash
git add frontend/components/top20-list.tsx
git commit -m "feat(ui): invalidate Top20 query on negative feedback to trigger re-rank"
```

---

## Task 8: 端到端浏览器手测

**Files:** 无代码改动,纯验证。

- [ ] **Step 1: 启动服务**

Windows 一键启动:
```bash
cd info-aggregator && ./start.bat
```
或分进程:
```bash
cd info-aggregator/backend && uvicorn app.main:app --reload --port 8000
# 另开终端:celery worker / beat
cd info-aggregator/frontend && npm run dev
```

- [ ] **Step 2: 打开 Top20 页**

浏览器 `http://localhost:3000`,导航到「今日 Top20」页(PropTech 领域)。

- [ ] **Step 3: 验收 UI 简化**

**预期**: 每张卡片底部只有一行 3 个小按钮 `[👎 差] [🚫 不相关] [👍 好]` + 一个「备注」链接,**无大块彩色评分表单 + 文本框**。

- [ ] **Step 4: 验收负反馈移除**

点某篇文章的 `[👎 差]`。
**预期**:
1. toast「反馈已提交」
2. 该文章在 ~1 秒内从列表消失
3. 列表仍为 20 条(原 #21 补位)
4. 刷新页面后,该文章不回来

- [ ] **Step 5: 验收「不相关」同样移除**

点 `[🚫 不相关]`,行为同 Step 4。

- [ ] **Step 6: 验收正反馈不移除**

点 `[👍 好]`。
**预期**:toast 弹出,文章**仍在**列表。

- [ ] **Step 7: 验收备注**

点「备注」链接 → 展开 textarea → 输入"测试备注" → 点 `[👎 差]`。
**预期**:反馈提交成功,DB 中 `ScoringFeedback.notes` 字段含"测试备注"(可用 `psql` 或后台查询验证)。

- [ ] **Step 8: 检查点**

所有验收点通过 → 任务完成。若在 git 环境:
```bash
git tag feedback-redesign-done
```

---

## 完成标准(回看 spec 验收清单)

- [ ] Top20 卡片底部只有一行 3 个小按钮,无大块表单 (Task 6)
- [ ] 点 [👎 差] 后,文章 ~1 秒内消失,列表仍 20 条 (Task 4 + 7)
- [ ] 点 [🚫 不相关] 同上 (Task 4 + 7)
- [ ] 点 [👍 好] 后,文章仍在 (Task 3 schema + 7 判断)
- [ ] 刷新页面后,被隐藏文章不回来 (Task 4 + DB 持久化)
- [ ] 「备注」可展开填写并随反馈送达 (Task 6 + 7)
- [ ] 后端单测全绿,覆盖率不下降 (Task 3 + 4)
- [ ] 迁移可正/反 (Task 1 Step 5)
