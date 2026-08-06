import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F1 — 内容流首页 (/)
 * 新首页 = 阅读内容流：领域 chips + 文章流 + 右侧 Top20/趋势栏。
 */

const DOMAINS = {
  items: [
    { id: 1, name: '房产科技 PropTech' },
    { id: 2, name: 'AI企业应用' },
  ],
  total: 2,
}

const FEED_ITEMS = {
  total: 2,
  skip: 0,
  limit: 20,
  items: [
    {
      id: 101,
      title: 'AI 企业应用新趋势',
      url: 'https://example.com/1',
      excerpt: '企业级 AI 应用正从单点工具走向端到端流程自动化。',
      source_name: '量子位',
      published_at: '2026-08-06T08:30:00+08:00',
      final_rank_score: 0.92,
    },
    {
      id: 102,
      title: '智能家居安全漏洞报告',
      url: 'https://example.com/2',
      excerpt: '主流智能家居设备固件更新率仍处于较低水平。',
      source_name: 'TechCrunch AI',
      published_at: '2026-08-06T07:45:00+08:00',
      final_rank_score: 0.88,
    },
  ],
}

const TOP20 = {
  domain_id: null,
  domain_name: 'All Domains',
  score_date: '2026-08-06',
  total_articles: 20,
  generated_at: '2026-08-06T09:00:00+08:00',
  items: [
    {
      rank: 1,
      article_id: 101,
      title: 'AI 企业应用新趋势',
      url: 'https://example.com/1',
      source_name: '量子位',
      published_at: '2026-08-06T08:30:00+08:00',
      final_score: 0.92,
      percentile: 0.99,
      excerpt: '',
    },
  ],
}

const TRENDING = {
  hours: 24,
  cutoff_time: '2026-08-05T09:00:00+08:00',
  total_items: 1,
  items: [
    {
      id: 101,
      title: 'AI 企业应用新趋势',
      url: 'https://example.com/1',
      source_name: '量子位',
      final_rank_score: 0.92,
    },
  ],
}

async function mockHome(page: Page) {
  await mockApi(page, [
    { method: 'GET', matcher: '/domains/', response: DOMAINS },
    { method: 'GET', matcher: '/content/items', response: FEED_ITEMS },
    { method: 'GET', matcher: '/articles/top20', response: TOP20 },
    { method: 'GET', matcher: '/content/trending', response: TRENDING },
  ])
}

test.describe('F1 — 内容流首页', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockHome(page)
  })

  test('渲染导航与页面标题', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: '内容流' })).toBeVisible()
    await expect(page.getByRole('link', { name: '每日Top20' })).toBeVisible()
    await expect(page.getByRole('link', { name: '搜索' })).toBeVisible()
    await expect(page.getByRole('link', { name: '设置' })).toBeVisible()
  })

  test('渲染领域 chips 与文章流卡片', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('button', { name: '全部领域' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'AI企业应用' })).toBeVisible()
    await expect(page.getByText('AI 企业应用新趋势').first()).toBeVisible()
    await expect(page.getByText('智能家居安全漏洞报告').first()).toBeVisible()
    await expect(page.getByText('来源: 量子位').first()).toBeVisible()
  })

  test('右侧栏展示今日 Top20 与趋势', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByText('今日 Top20')).toBeVisible()
    await expect(page.getByText('24小时趋势')).toBeVisible()
    await expect(page.getByText('AI 企业应用新趋势').nth(1)).toBeVisible()
  })

  test('文章流为空时显示空态', async ({ page }) => {
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: DOMAINS },
      { method: 'GET', matcher: '/content/items', response: { total: 0, skip: 0, limit: 20, items: [] } },
      { method: 'GET', matcher: '/articles/top20', response: { ...TOP20, items: [] } },
      { method: 'GET', matcher: '/content/trending', response: { ...TRENDING, items: [] } },
    ])
    await page.goto('/')
    await expect(page.getByText('暂无内容')).toBeVisible()
  })
})
