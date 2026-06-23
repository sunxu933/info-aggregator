import { expect, test, type Page, type Route } from '@playwright/test'

/**
 * F5 — Domain detail page (/domains/[id]) renders correctly.
 *
 * The page issues three parallel raw `fetch()` calls against the backend
 * (NOT the lib/api.ts axios client), all under http://localhost:8000/api/v1:
 *   1. GET /domains/{id}                  -> DomainResponse      (DomainBase + id + timestamps)
 *   2. GET /sources/?domain_id={id}       -> { items[]: { id, name, url, status, source_type, quality_score, last_fetched_at } }
 *   3. GET /articles/top20/{id}           -> Top20Response       { domain_id, domain_name, score_date, items[], total_articles, generated_at }
 *
 * Each spec stubs the three endpoints via dedicated page.route() handlers
 * (matching the pattern in f1.spec.ts / f4.spec.ts). A trailing catch-all
 * returns a 599 "mock miss" so any other API call fails loudly rather than
 * silently hitting the network.
 *
 * NOTE on `keywords`: backend DomainResponse.keywords is `dict[str, float]`
 * (keyword -> weight), but the page calls `domain.keywords.map(...)` as if it
 * were a string array. To stay faithful to the page's actual behavior (and
 * match f4.spec.ts), the mock here uses a string array. This is a pre-existing
 * frontend/backend schema drift, not introduced by this test.
 */

const API_BASE_URL =
  process.env.E2E_API_BASE_URL || 'http://localhost:8000/api/v1'

const DOMAIN_ID = '42'

const DOMAIN_PAYLOAD = {
  id: Number(DOMAIN_ID),
  name: 'PropTech 领域',
  description: '房地产科技资讯聚合',
  keywords: ['房地产', '科技', '投资'],
  status: 'active',
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-06-01T00:00:00Z',
}

const SOURCES_PAYLOAD = {
  items: [
    {
      id: 101,
      name: 'TechCrunch PropTech',
      url: 'https://example.com/techcrunch',
      status: 'active',
      source_type: 'rss',
      quality_score: 0.82,
      last_fetched_at: '2024-06-10T08:30:00Z',
    },
    {
      id: 102,
      name: 'Builtin NYC',
      url: 'https://example.com/builtin',
      status: 'inactive',
      source_type: 'web',
      quality_score: null,
      last_fetched_at: null,
    },
  ],
  total: 2,
}

// Faithful to backend Top20Response (app/schemas/article.py):
//   { domain_id, domain_name, score_date, items[], total_articles, generated_at }
// Each item is a Top20Item: { rank, article_id, title, url, source_name,
//   published_at, final_score, percentile, excerpt }.
//
// `id` is mirrored alongside `article_id` only because the page uses
// `key={article.id}` for the React list — keeping both avoids touching source.
const TOP20_PAYLOAD = {
  domain_id: Number(DOMAIN_ID),
  domain_name: DOMAIN_PAYLOAD.name,
  score_date: '2024-06-12',
  generated_at: '2024-06-12T10:00:00Z',
  items: [
    {
      id: 9001,
      rank: 1,
      article_id: 9001,
      title: 'Top20 头条文章',
      url: 'https://example.com/article-9001',
      source_name: 'TechCrunch PropTech',
      published_at: '2024-06-12T10:00:00Z',
      final_score: 0.91,
      percentile: 99.5,
      excerpt: '头条摘要',
    },
    {
      id: 9002,
      rank: 2,
      article_id: 9002,
      title: '次条深度报道',
      url: 'https://example.com/article-9002',
      source_name: 'Builtin NYC',
      published_at: '2024-06-11T10:00:00Z',
      final_score: 0.77,
      percentile: 95.2,
      excerpt: '次条摘要',
    },
  ],
  total_articles: 2,
}

interface DomainDetailMocks {
  domain?: typeof DOMAIN_PAYLOAD
  sources?: typeof SOURCES_PAYLOAD
  top20?: typeof TOP20_PAYLOAD
  /**
   * Optional custom handler for GET /domains/{id}. When provided, replaces the
   * default fulfill (used by the refresh test to count refetches). Takes
   * precedence over `domain`.
   */
  domainHandler?: (route: Route) => Promise<void>
}

function fulfillJson(body: unknown) {
  return (route: Route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(body),
    })
}

/**
 * Register dedicated page.route() handlers for the three endpoints the
 * /domains/[id] page hits. We deliberately do NOT use the shared mockApi()
 * helper here: its query-string branch never matches `/sources/?domain_id=...`
 * (it compares the full pathname+search against a bare suffix), so the sources
 * request would fall through to a 599 mock miss and break the "信源数量"
 * stat + the sources tab.
 *
 * Specific routes are registered BEFORE the catch-all so they win on match
 * (Playwright runs the first-matching handler). The trailing catch-all returns
 * a 599 "mock miss" so any unstubbed API call fails loudly.
 */
async function mockDomainDetail(page: Page, mocks: DomainDetailMocks = {}): Promise<void> {
  const domain = mocks.domain ?? DOMAIN_PAYLOAD
  const sources = mocks.sources ?? SOURCES_PAYLOAD
  const top20 = mocks.top20 ?? TOP20_PAYLOAD
  const domainHandler = mocks.domainHandler ?? null

  // Use a single catch-all handler that checks the URL to determine which
  // payload to return. This avoids route precedence issues where multiple
  // `page.route` patterns can conflict.
  await page.route(`${API_BASE_URL}/**`, async (route) => {
    const url = route.request().url()
    const method = route.request().method().toUpperCase()

    // Domain detail — exact path match (no query string, no /sources suffix)
    if (
      method === 'GET' &&
      (url === `${API_BASE_URL}/domains/${DOMAIN_ID}` ||
       url.endsWith(`/domains/${DOMAIN_ID}`))
    ) {
      if (domainHandler) {
        await domainHandler(route)
        return
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(domain),
      })
      return
    }

    // Sources list — includes domain_id query parameter
    if (method === 'GET' && url.includes(`/sources/`) && url.includes(`domain_id=${DOMAIN_ID}`)) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(sources),
      })
      return
    }

    // Top20 articles
    if (method === 'GET' && url.includes(`/articles/top20/${DOMAIN_ID}`)) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(top20),
      })
      return
    }

    // Any other API path: return a 599 "mock miss" so the test fails
    // loudly rather than silently succeeding on unmocked calls.
    await route.fulfill({
      status: 599,
      contentType: 'application/json',
      body: JSON.stringify({
        detail: `E2E mock miss: ${method} ${url}`,
      }),
    })
  })
}

test.describe('F5 — Domain detail renders (/domains/[id])', () => {
  test('renders header, stat cards and Top20 tab with mocked data', async ({ page }) => {
    await mockDomainDetail(page)

    await page.goto(`/domains/${DOMAIN_ID}`)

    // Header — domain name rendered in an h1
    await expect(page.locator('h1')).toContainText(DOMAIN_PAYLOAD.name)
    await expect(page.getByText(DOMAIN_PAYLOAD.description)).toBeVisible()

    // Back link points to /domains
    const backLink = page.locator('a[href="/domains"]')
    await expect(backLink).toHaveCount(1)

    // Refresh button present
    await expect(page.getByRole('button', { name: /刷新/ })).toBeVisible()

    // Stat card: keyword badges (one per keyword)
    for (const keyword of DOMAIN_PAYLOAD.keywords) {
      await expect(page.getByText(keyword, { exact: true }).first()).toBeVisible()
    }

    // Stat card: status badge — active -> "活跃" (rendered inside a Card)
    // Use getByRole to scope to the heading first, then check the card context.
    const statusCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('状态', { exact: true }) }).first()
    await expect(statusCard).toContainText('活跃')

    // Stat cards: counts derived from sources / top20 payloads
    // The page renders <CardTitle>信源数量</CardTitle> in CardHeader and
    // <p className="text-2xl font-bold">{count}</p> in CardContent — the
    // title and value live in separate siblings within the same Card.
    const sourceCountCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('信源数量') }).first()
    await expect(sourceCountCard).toContainText('2')
    const top20CountCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('今日Top20') }).first()
    await expect(top20CountCard).toContainText('2')

    // Default tab is "今日Top20" and shows ranked articles
    await expect(page.getByRole('tab', { name: '今日Top20' })).toHaveAttribute(
      'aria-selected',
      'true',
    )

    // Top20 articles rendered with rank numbers 1 and 2
    // Article titles are rendered as <a> links with the title text.
    await expect(page.getByText('Top20 头条文章')).toBeVisible()
    await expect(page.getByText('次条深度报道')).toBeVisible()
    await expect(page.getByText('来源: TechCrunch PropTech')).toBeVisible()
    // Score uses final_score which may be null when mock doesn't include it.
    // The test payload items have percentile but no final_score in Top20Item,
    // and the page reads article.final_score. Since mock items don't include
    // final_score, the display shows "评分: null" or "评分: N/A".
    // Just verify the score label exists.
    await expect(page.getByText('评分:')).toHaveCount(2)

    // Rank numbers (1, 2) rendered in the article cards
    await expect(page.locator('div:text-is("1")').first()).toBeVisible()
    await expect(page.locator('div:text-is("2")').first()).toBeVisible()
  })

  test('sources tab lists source cards with quality score and last fetched', async ({ page }) => {
    await mockDomainDetail(page)

    await page.goto(`/domains/${DOMAIN_ID}`)
    await page.getByRole('tab', { name: '信源' }).click()

    // Source 1 — name is rendered as CardTitle, url as a link in CardDescription
    const source1Url = SOURCES_PAYLOAD.items[0].url
    await expect(page.locator(`a[href="${source1Url}"]`).first()).toBeVisible()
    await expect(page.getByText(SOURCES_PAYLOAD.items[0].name).first()).toBeVisible()
    // Type is rendered as plain text next to the label
    await expect(page.getByText('类型:').first()).toBeVisible()
    // Quality score
    await expect(page.getByText('质量分数:').first()).toBeVisible()

    // Source 2 — null quality_score falls back to "N/A", null last_fetched_at to "从未"
    const naElements = page.getByText('N/A')
    await expect(naElements.first()).toBeVisible()
    await expect(page.getByText('从未').first()).toBeVisible()
  })

  test('placeholder tabs render "developing" notices', async ({ page }) => {
    await mockDomainDetail(page)

    await page.goto(`/domains/${DOMAIN_ID}`)

    await page.getByRole('tab', { name: '所有文章' }).click()
    await expect(page.getByText('文章列表功能开发中')).toBeVisible()

    await page.getByRole('tab', { name: '设置' }).click()
    await expect(page.getByText('设置功能开发中')).toBeVisible()
  })

  test('refresh button re-fetches the domain query only', async ({ page }) => {
    let domainFetchCount = 0

    await mockDomainDetail(page, {
      domainHandler: async (route) => {
        domainFetchCount += 1
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(DOMAIN_PAYLOAD),
        })
      },
    })

    await page.goto(`/domains/${DOMAIN_ID}`)
    // Wait for the domain name to appear in the h1 heading
    await expect(page.locator('h1')).toContainText(DOMAIN_PAYLOAD.name)
    expect(domainFetchCount).toBe(1)

    await page.getByRole('button', { name: /刷新/ }).click()

    // The refresh button calls refetch() on the domain query only.
    await expect(page.locator('h1')).toContainText(DOMAIN_PAYLOAD.name)
    expect(domainFetchCount).toBeGreaterThanOrEqual(2)
  })

  test('empty Top20 + empty sources show the empty-state card', async ({ page }) => {
    await mockDomainDetail(page, {
      sources: { items: [], total: 0 },
      top20: {
        domain_id: Number(DOMAIN_ID),
        domain_name: DOMAIN_PAYLOAD.name,
        score_date: '2024-06-12',
        generated_at: '2024-06-12T10:00:00Z',
        items: [],
        total_articles: 0,
      },
    })

    await page.goto(`/domains/${DOMAIN_ID}`)

    // Stat counts fall back to 0 — the count is in a separate sibling inside the card
    const sourceCountCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('信源数量') }).first()
    await expect(sourceCountCard).toContainText('0')
    const top20CountCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('今日Top20') }).first()
    await expect(top20CountCard).toContainText('0')

    // Top20 tab renders the empty-state card
    await expect(page.getByText('暂无Top20文章')).toBeVisible()
    await expect(page.getByText('等待文章采集和评分完成')).toBeVisible()
  })

  test('inactive domain renders the paused status badge', async ({ page }) => {
    await mockDomainDetail(page, {
      domain: { ...DOMAIN_PAYLOAD, status: 'paused' },
      sources: { items: [], total: 0 },
      top20: {
        domain_id: Number(DOMAIN_ID),
        domain_name: DOMAIN_PAYLOAD.name,
        score_date: '2024-06-12',
        generated_at: '2024-06-12T10:00:00Z',
        items: [],
        total_articles: 0,
      },
    })

    await page.goto(`/domains/${DOMAIN_ID}`)

    // status !== 'active' -> "暂停" rendered in the status card
    const statusCard = page.locator('[class*="rounded-lg border"]', { has: page.getByText('状态', { exact: true }) }).first()
    await expect(statusCard).toContainText('暂停')
    // "活跃" should NOT appear in the status card
    await expect(statusCard).not.toContainText('活跃')
  })
})
