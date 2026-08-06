import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F5 — 领域详情阅读页 (/domains/[id])
 * 内容流 / 今日Top20 两个 Tab + 「管理此领域」跳转设置中心。
 */

const DOMAIN = {
  id: 1,
  name: '房产科技 PropTech',
  description: '聚焦地产科技',
  status: 'active',
  keywords: { BIM: 1, 智慧建筑: 1 },
}

const FEED = {
  total: 1,
  skip: 0,
  limit: 20,
  items: [
    {
      id: 501,
      title: '领域头条文章',
      url: 'https://example.com/x',
      excerpt: '领域内容摘要',
      source_name: '示例信源',
      published_at: '2026-08-06T08:00:00+08:00',
      final_rank_score: 0.91,
    },
  ],
}

const TOP20 = {
  domain_id: 1,
  domain_name: '房产科技 PropTech',
  score_date: '2026-08-06',
  total_articles: 1,
  generated_at: '2026-08-06T09:00:00+08:00',
  items: [
    {
      rank: 1,
      article_id: 501,
      title: '领域头条文章',
      url: 'https://example.com/x',
      source_name: '示例信源',
      published_at: '2026-08-06T08:00:00+08:00',
      final_score: 0.91,
      percentile: 0.99,
      excerpt: '',
    },
  ],
}

test.describe('F5 — 领域详情阅读页', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/1', response: DOMAIN },
      { method: 'GET', matcher: '/content/items', response: FEED },
      { method: 'GET', matcher: '/articles/top20/1', response: TOP20 },
    ])
  })

  test('渲染领域标题、状态与内容流', async ({ page }) => {
    await page.goto('/domains/1')
    await expect(page.getByRole('heading', { name: '房产科技 PropTech' })).toBeVisible()
    await expect(page.getByText('活跃')).toBeVisible()
    await expect(page.getByText('领域头条文章').first()).toBeVisible()
  })

  test('内容流与今日Top20 Tab 切换', async ({ page }) => {
    await page.goto('/domains/1')
    await expect(page.getByRole('tab', { name: '内容流' })).toBeVisible()
    await expect(page.getByRole('tab', { name: '今日Top20' })).toBeVisible()
    await page.getByRole('tab', { name: '今日Top20' }).click()
    await expect(page.getByText('领域头条文章').first()).toBeVisible()
  })

  test('「管理此领域」跳转到设置中心信源分区', async ({ page }) => {
    await page.goto('/domains/1')
    await page.getByRole('link', { name: '管理此领域' }).click()
    await expect(page).toHaveURL(/\/settings\?tab=sources&domain_id=1/)
  })
})
