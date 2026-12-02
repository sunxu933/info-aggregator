import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F3 — 搜索页 (/search)
 */

const DOMAINS = {
  items: [{ id: 1, name: '房产科技 PropTech' }],
  total: 1,
}

const RESULTS = {
  total: 1,
  skip: 0,
  limit: 50,
  items: [
    {
      id: 301,
      title: '大模型推理成本下降的新路径',
      url: 'https://example.com/cost',
      excerpt: '量化与蒸馏成为生产环境最实用的两条路径。',
      source_name: 'AWS Blog',
      published_at: '2026-08-04T08:00:00+08:00',
      final_rank_score: 0.82,
    },
  ],
}

test.describe('F3 — 搜索页', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: DOMAINS },
      { method: 'GET', matcher: '/content/search', response: RESULTS },
    ])
  })

  test('输入关键词后展示结果', async ({ page }) => {
    await page.goto('/search')
    await page.waitForLoadState('networkidle')
    await expect(page.getByRole('heading', { name: '搜索文章' })).toBeVisible()
    await page.getByPlaceholder('输入关键词，至少 2 个字符').fill('大模型 成本')
    await page.getByRole('button', { name: '搜索' }).click()
    await expect(page.getByText('大模型推理成本下降的新路径')).toBeVisible()
    await expect(page.getByText('找到 1 条结果')).toBeVisible()
  })

  test('不足 2 个字符时显示提示', async ({ page }) => {
    await page.goto('/search')
    await page.waitForLoadState('networkidle')
    await page.getByPlaceholder('输入关键词，至少 2 个字符').fill('a')
    await expect(page.getByText('输入至少 2 个字符开始搜索')).toBeVisible()
  })

  test('空结果显示空态', async ({ page }) => {
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: DOMAINS },
      { method: 'GET', matcher: '/content/search', response: { total: 0, skip: 0, limit: 50, items: [] } },
    ])
    await page.goto('/search')
    await page.waitForLoadState('networkidle')
    await page.getByPlaceholder('输入关键词，至少 2 个字符').fill('不存在的内容')
    await page.getByRole('button', { name: '搜索' }).click()
    await expect(page.getByText('未找到相关内容')).toBeVisible()
  })
})
