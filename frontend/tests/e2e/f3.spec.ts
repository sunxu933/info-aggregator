import { expect, test } from '@playwright/test'
import { mockApi } from './helpers'

/**
 * F3 — Daily articles list renders
 *
 * Route: /articles/daily
 * Source: frontend/app/articles/daily/page.tsx
 *
 * The page hardcodes domainId='1' and falls back to today's date
 * (YYYY-MM-DD). It then issues:
 *   GET http://localhost:8000/api/v1/articles/top20/1?date={YYYY-MM-DD}
 * and renders a ranked list of articles from `top20.items`.
 *
 * States under test:
 *   1. Loading state ("加载中...").
 *   2. Happy path — multiple ranked articles with source/score/summary.
 *   3. Empty state — items missing or empty ("暂无Top20文章").
 *   4. Error state — non-ok response (queryFn throws → React Query keeps
 *      top20=undefined, isLoading=false, so `!top20?.items` is true and the
 *      empty-state card "暂无Top20文章" is rendered; header persists).
 */

const TOP20_ENDPOINT = '/articles/top20/1'

function todayDate(): string {
  return new Date().toISOString().split('T')[0]
}

// Matches backend Top20Item schema (backend/app/schemas/article.py):
// rank, article_id, title, url, source_name, published_at, final_score,
// percentile, excerpt. The page also reads depth_score / uniqueness_score /
// content_summary, but the backend Top20Item schema NEVER includes them, so
// those badges/summary are dead code against real data and are intentionally
// omitted from this fixture.
function sampleItem(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    rank: 1,
    article_id: 1,
    id: 1,
    title: 'PropTech 行业深度报告',
    url: 'https://example.com/article-1',
    source_name: '示例信源',
    published_at: '2026-06-17T08:30:00Z',
    final_score: 0.92,
    percentile: 99.5,
    excerpt: '本文深入分析了 PropTech 领域的最新趋势。',
    ...overrides,
  }
}

test.describe('F3 — Daily articles list (/articles/daily)', () => {
  test('renders the ranked article list on a successful fetch', async ({
    page,
  }) => {
    await mockApi(page, [
      {
        method: 'GET',
        matcher: TOP20_ENDPOINT,
        response: {
          items: [
            sampleItem({
              id: 101,
              rank: 1,
              title: '排名第一的文章标题',
              final_score: 0.95,
            }),
            sampleItem({
              id: 102,
              rank: 2,
              title: '排名第二的文章标题',
              final_score: 0.9,
              source_name: undefined,
            }),
          ],
        },
      },
    ])

    await page.goto('/articles/daily')

    // Header is always present.
    await expect(page.getByRole('heading', { name: '每日Top20文章' })).toBeVisible()
    await expect(page.getByText(todayDate(), { exact: true })).toBeVisible()

    // Loading state should clear.
    await expect(page.getByText('加载中...')).toHaveCount(0)

    // Back link points to the PropTech domain (domain id 1).
    const backLink = page.locator('a[href="/domains/1"]')
    await expect(backLink).toBeVisible()

    // Ranked articles rendered in order with rank circles 1 and 2.
    await expect(page.getByText('排名第一的文章标题')).toBeVisible()
    await expect(page.getByText('排名第二的文章标题')).toBeVisible()

    // Source fallback ("未知") when source_name is missing.
    await expect(page.getByText('来源: 示例信源')).toBeVisible()
    await expect(page.getByText('来源: 未知')).toBeVisible()

    // Score badges render with toFixed(2) formatting.
    await expect(page.getByText('评分: 0.95')).toBeVisible()
    await expect(page.getByText('评分: 0.90')).toBeVisible()

    // Note: page reads article.depth_score / uniqueness_score / content_summary,
    // but the backend Top20Item schema never includes them, so those badges/
    // summary are dead code and are intentionally not asserted here.

    // External links open in a new tab.
    const articleLinks = page.locator('a[target="_blank"]')
    await expect(articleLinks).toHaveCount(2)

    // Refresh button is present (does a full reload — not clicked here).
    await expect(page.getByRole('button', { name: '刷新' })).toBeVisible()
  })

  test('shows the empty state when items is an empty array', async ({
    page,
  }) => {
    await mockApi(page, [
      {
        method: 'GET',
        matcher: TOP20_ENDPOINT,
        response: { items: [] },
      },
    ])

    await page.goto('/articles/daily')

    await expect(page.getByRole('heading', { name: '每日Top20文章' })).toBeVisible()
    await expect(page.getByText('暂无Top20文章')).toBeVisible()
    await expect(
      page.getByText('该日期可能还没有完成文章采集和评分'),
    ).toBeVisible()

    // No ranked article links in the empty state.
    await expect(page.locator('a[target="_blank"]')).toHaveCount(0)
  })

  test('shows the empty state when items is missing', async ({ page }) => {
    await mockApi(page, [
      {
        method: 'GET',
        matcher: TOP20_ENDPOINT,
        // Backend returns an object without an `items` field.
        response: { domain_id: 1 },
      },
    ])

    await page.goto('/articles/daily')

    await expect(page.getByText('暂无Top20文章')).toBeVisible()
  })

  test('keeps the header visible when the API responds with an error', async ({
    page,
  }) => {
    await mockApi(page, [
      {
        method: 'GET',
        matcher: TOP20_ENDPOINT,
        response: { status: 500, body: { detail: 'Internal server error' } },
      },
    ])

    await page.goto('/articles/daily')

    // Header persists regardless of fetch failure.
    await expect(page.getByRole('heading', { name: '每日Top20文章' })).toBeVisible()
    await expect(page.getByRole('button', { name: '刷新' })).toBeVisible()

    // queryFn throws on !ok → React Query keeps top20=undefined, isLoading=false,
    // so `!top20?.items` is true and the page renders the empty-state card
    // (NOT the loading spinner and NOT any article cards).
    await expect(page.getByText('暂无Top20文章')).toBeVisible()
    await expect(
      page.getByText('该日期可能还没有完成文章采集和评分'),
    ).toBeVisible()
    await expect(page.locator('a[target="_blank"]')).toHaveCount(0)
  })
})
