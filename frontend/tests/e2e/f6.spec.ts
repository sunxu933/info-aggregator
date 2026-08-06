import { test, expect } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F6 — 兼容重定向
 * /dashboard → /settings?tab=overview；/domains → /settings?tab=domains；
 * /monitor → /settings?tab=monitor。
 */

const EMPTY_DOMAINS = { items: [], total: 0 }
const OVERVIEW = { stats: { total_domains: 0, total_sources: 0, articles_last_24h: 0, total_articles: 0 } }

test.describe('F6 — 兼容重定向', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: EMPTY_DOMAINS },
      { method: 'GET', matcher: '/analytics/overview', response: OVERVIEW },
    ])
  })

  test('/dashboard 重定向到设置-概览', async ({ page }) => {
    await page.goto('/dashboard')
    await expect(page).toHaveURL(/\/settings\?tab=overview/)
    await expect(page.getByRole('heading', { name: '概览' })).toBeVisible()
  })

  test('/domains 重定向到设置-领域管理', async ({ page }) => {
    await page.goto('/domains')
    await expect(page).toHaveURL(/\/settings\?tab=domains/)
    await expect(page.getByRole('heading', { name: '领域管理' })).toBeVisible()
  })

  test('/monitor 重定向到设置-系统监控', async ({ page }) => {
    await page.goto('/monitor')
    await expect(page).toHaveURL(/\/settings\?tab=monitor/)
  })
})
