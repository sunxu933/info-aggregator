import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F2 — 每日 Top20 (/articles/daily)
 * 日期切换 + 领域 chips + 排名列表 + 折叠反馈。
 */

const DOMAINS = {
  items: [{ id: 1, name: '房产科技 PropTech' }, { id: 2, name: 'AI企业应用' }],
  total: 2,
}

function top20Response(overrides: Record<string, unknown> = {}) {
  return {
    domain_id: 1,
    domain_name: '房产科技 PropTech',
    score_date: '2026-08-06',
    total_articles: 2,
    generated_at: '2026-08-06T09:00:00+08:00',
    items: [
      {
        rank: 1,
        article_id: 201,
        title: '排名第一的文章标题',
        url: 'https://example.com/a',
        source_name: '示例信源',
        published_at: '2026-08-06T08:00:00+08:00',
        final_score: 0.95,
        percentile: 0.99,
        excerpt: '摘要内容',
      },
      {
        rank: 2,
        article_id: 202,
        title: '排名第二的文章标题',
        url: 'https://example.com/b',
        source_name: '未知',
        published_at: null,
        final_score: 0.9,
        percentile: 0.9,
        excerpt: null,
      },
    ],
    ...overrides,
  }
}

async function mockDaily(page: Page) {
  await mockApi(page, [
    { method: 'GET', matcher: '/domains/', response: DOMAINS },
    { method: 'GET', matcher: '/articles/top20/1', response: top20Response() },
    { method: 'GET', matcher: '/articles/top20/2', response: top20Response({ domain_id: 2, items: [] }) },
  ])
}

test.describe('F2 — 每日 Top20', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockDaily(page)
  })

  test('渲染排名文章列表与刷新按钮', async ({ page }) => {
    await page.goto('/articles/daily?domainId=1&date=2026-08-06')
    await expect(page.getByRole('heading', { name: '每日Top20文章' })).toBeVisible()
    await expect(page.getByText('排名第一的文章标题')).toBeVisible()
    await expect(page.getByText('排名第二的文章标题')).toBeVisible()
    await expect(page.getByText('来源: 示例信源')).toBeVisible()
    await expect(page.getByRole('button', { name: '刷新' })).toBeVisible()
  })

  test('日期切换组件存在并同步 URL', async ({ page }) => {
    await page.goto('/articles/daily?domainId=1&date=2026-08-06')
    const switcher = page.getByTestId('date-switcher')
    await expect(switcher).toBeVisible()
    await switcher.getByRole('button', { name: '前一天' }).click()
    await expect(page).toHaveURL(/date=2026-08-05/)
  })

  test('反馈表单默认折叠，点击后展开', async ({ page }) => {
    await page.goto('/articles/daily?domainId=1&date=2026-08-06')
    await expect(page.getByRole('button', { name: '反馈' }).first()).toBeVisible()
    // 默认折叠：无评分按钮。用 aria-label 精确匹配反馈表单的"质量差"
    // 按钮 —— 模糊 name='差' 会同时命中 Top20 卡片的"差评,从 Top20 移除
    // 该文章"按钮（strict mode violation；该歧义在 depth null 崩溃修复
    // 让页面首次完整渲染后暴露）。
    await expect(page.getByRole('button', { name: '质量差', exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: '反馈' }).first().click()
    await expect(page.getByRole('button', { name: '质量差', exact: true })).toBeVisible()
  })

  test('空列表显示空态', async ({ page }) => {
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: DOMAINS },
      { method: 'GET', matcher: '/articles/top20/1', response: top20Response({ items: [] }) },
    ])
    await page.goto('/articles/daily?domainId=1&date=2026-08-06')
    await expect(page.getByText('暂无Top20文章')).toBeVisible()
  })
})
