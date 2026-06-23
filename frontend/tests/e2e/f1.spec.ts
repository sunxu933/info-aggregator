import { test, expect, type Page } from '@playwright/test'

/**
 * F1 — Home page renders and navigates
 * Route: /
 *
 * The home page (frontend/app/page.tsx) is a pure Server Component that renders
 * an <h1>Info Aggregator</h1> and a subtitle. It performs no API calls and has
 * no data-testid attributes, so assertions target the visible text content and
 * the document metadata set by the root layout (frontend/app/layout.tsx).
 *
 * Navigation is verified by following a programmatic goto into /dashboard
 * (which DOES fetch analytics/overview). That fetch is intercepted via
 * page.route() so the spec runs without a live backend.
 */

const API_BASE = 'http://localhost:8000/api/v1'

/**
 * Intercept the backend API calls that downstream pages issue against the
 * hardcoded http://localhost:8000/api/v1 base. The home page itself issues no
 * requests; this guard exists so any navigation target (e.g. /dashboard) renders
 * deterministically without a live backend or network.
 */
async function mockBackendApi(page: Page) {
  await page.route(`${API_BASE}/**`, async (route) => {
    const url = route.request().url()

    if (url.includes('/analytics/overview')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          total_domains: 3,
          total_sources: 12,
          today_articles: 7,
        }),
      })
      return
    }

    // Any other API path: return an empty 200 envelope so pages that read
    // .items degrade gracefully rather than erroring.
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ items: [], total: 0 }),
    })
  })
}

test.describe('F1 — Home page renders and navigates', () => {
  test('renders the home heading and subtitle', async ({ page }) => {
    await mockBackendApi(page)
    await page.goto('/')

    // Primary heading and subtitle text from frontend/app/page.tsx.
    await expect(page.getByRole('heading', { name: 'Info Aggregator', exact: true })).toBeVisible()
    await expect(page.getByText('Information aggregation platform')).toBeVisible()
  })

  test('exposes the expected document language and metadata title', async ({ page }) => {
    await mockBackendApi(page)
    await page.goto('/')

    // Layout sets <html lang="zh-CN"> and the metadata.title.
    await expect(page).toHaveURL('/')
    expect(await page.evaluate(() => document.documentElement.lang)).toBe('zh-CN')
    await expect(page).toHaveTitle('Info Aggregator - 智能信息聚合平台')
  })

  test('does not issue any API requests on initial home render', async ({ page }) => {
    const apiRequests: string[] = []
    page.on('request', (request) => {
      if (request.url().includes(API_BASE)) {
        apiRequests.push(request.url())
      }
    })

    await mockBackendApi(page)
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Info Aggregator' })).toBeVisible()

    // Home is a server component with no data fetching.
    expect(apiRequests).toEqual([])
  })

  test('navigates to /dashboard and renders mocked overview stats', async ({ page }) => {
    await mockBackendApi(page)
    await page.goto('/')

    // Home is the starting point; from here we navigate to the dashboard.
    await page.goto('/dashboard')

    // Dashboard heading + subtitle (frontend/app/dashboard/page.tsx).
    await expect(page.getByRole('heading', { name: '仪表板' })).toBeVisible()
    await expect(page.getByText('系统概览和运行状态')).toBeVisible()

    // Stats driven by the mocked /analytics/overview payload.
    await expect(page.getByText('总领域数')).toBeVisible()
    await expect(page.getByText('活跃信源')).toBeVisible()
    await expect(page.getByText('今日文章')).toBeVisible()
    // '运行状态' appears in CardTitle (a heading), subtitle text, and
    // description — use the heading role to avoid strict-mode violation.
    await expect(page.getByRole('heading', { name: '运行状态' })).toBeVisible()

    // The mocked total_sources (12) should render as a stat value.
    await expect(page.locator('text=12')).toBeVisible()
  })

  test('falls back to default stat values when the overview API errors', async ({ page }) => {
    // Edge case: overview endpoint fails -> queryFn swallows and returns null,
    // so the dashboard falls back to total_domains=1 and 0 for the rest.
    await page.route(`${API_BASE}/analytics/overview`, (route) =>
      route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' }),
    )
    await page.route(`${API_BASE}/**`, (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: [], total: 0 }),
      }),
    )

    await page.goto('/dashboard')
    await expect(page.getByRole('heading', { name: '仪表板' })).toBeVisible()
    // total_domains defaults to 1 when overview is null.
    await expect(page.locator('text=总领域数')).toBeVisible()
    // Hardcoded "运行状态" value is always "正常".
    await expect(page.getByText('正常')).toBeVisible()
  })
})
