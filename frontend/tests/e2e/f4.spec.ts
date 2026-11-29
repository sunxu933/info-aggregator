import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F4 — 设置中心 (/settings)
 * 单页 + 左侧分区导航：概览 / 领域管理 / 信源管理 / 采集与任务 / 系统监控。
 */

const DOMAINS = {
  items: [
    { id: 1, name: '房产科技 PropTech', description: '聚焦地产科技', status: 'active', keywords: { BIM: 1 } },
    { id: 2, name: 'AI企业应用', description: '企业级 AI', status: 'active', keywords: { 大模型: 1 } },
  ],
  total: 2,
}

const OVERVIEW = {
  stats: {
    total_domains: 2,
    total_sources: 12,
    articles_last_24h: 7,
    total_articles: 30,
  },
}

const SOURCES = {
  items: [
    {
      id: 51,
      name: '量子位',
      url: 'https://qbitai.com',
      domain_id: 2,
      source_type: 'news',
      fetch_strategy: 'web_scrape',
      status: 'active',
      is_active: true,
      last_fetch_at: '2026-08-06T08:00:00+08:00',
    },
  ],
  total: 1,
}

const TASK_STATS = {
  total_tasks: 10,
  pending_tasks: 2,
  running_tasks: 1,
  completed_tasks: 6,
  failed_tasks: 1,
  avg_duration_seconds: 30,
}

// /monitor/status 与 /monitor/metrics 是两个接口: 告警列表/overall 只在
// status 返回, 指标明细只在 metrics 返回 (监控面板 2026-11-29 起分开读)。
const MONITOR_SUMMARY = {
  overall_status: 'healthy',
  checked_at: '2026-08-06T09:00:00+08:00',
  alert_count: 0,
  active_alerts: [],
}

const MONITOR_METRICS = {
  checked_at: '2026-08-06T09:00:00+08:00',
  overall_status: 'healthy',
  metrics: {
    infrastructure: {
      postgres: { status: 'healthy', alarm: false, latency_ms: 10 },
      redis: { status: 'healthy', alarm: false, latency_ms: 10 },
      workers: { status: 'healthy', alarm: false },
      beat: { status: 'healthy', alarm: false },
    },
    queues: { status: 'healthy', alarm: false, total: 0 },
  },
}

async function mockSettings(page: Page) {
  await mockApi(page, [
    { method: 'GET', matcher: '/domains/', response: DOMAINS },
    { method: 'GET', matcher: '/analytics/overview', response: OVERVIEW },
    { method: 'GET', matcher: '/sources/', response: SOURCES },
    { method: 'GET', matcher: '/tasks/stats', response: TASK_STATS },
    { method: 'GET', matcher: '/monitor/status', response: MONITOR_SUMMARY },
    { method: 'GET', matcher: '/monitor/metrics', response: MONITOR_METRICS },
  ])
}

test.describe('F4 — 设置中心', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockSettings(page)
  })

  test('概览分区渲染统计卡片', async ({ page }) => {
    await page.goto('/settings?tab=overview')
    await expect(page.getByRole('heading', { name: '概览' })).toBeVisible()
    await expect(page.getByText('总领域数')).toBeVisible()
    await expect(page.getByText('信源总数')).toBeVisible()
  })

  test('左侧分区导航切换各分区', async ({ page }) => {
    await page.goto('/settings?tab=overview')
    const settingsNav = page.locator('aside nav')
    await settingsNav.getByRole('link', { name: '领域管理' }).click()
    await expect(page).toHaveURL(/tab=domains/)
    await expect(page.getByRole('heading', { name: '领域管理' })).toBeVisible()
    await expect(page.getByText('房产科技 PropTech')).toBeVisible()

    await settingsNav.getByRole('link', { name: '信源管理' }).click()
    await expect(page.getByRole('heading', { name: '信源管理' })).toBeVisible()
    await expect(page.getByText('量子位')).toBeVisible()

    await settingsNav.getByRole('link', { name: '采集与任务' }).click()
    await expect(page.getByRole('heading', { name: '采集与任务' })).toBeVisible()
    await expect(page.getByText('立即采集')).toBeVisible()

    await settingsNav.getByRole('link', { name: '系统监控' }).click()
    await expect(page.getByRole('heading', { name: '系统监控' })).toBeVisible()
  })

  test('任务分区渲染统计卡片', async ({ page }) => {
    await page.goto('/settings?tab=tasks')
    await expect(page.getByText('任务总数')).toBeVisible()
    await expect(page.getByText('已完成')).toBeVisible()
  })
})
