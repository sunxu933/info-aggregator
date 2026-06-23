import { expect, test, type Page, type Route } from '@playwright/test'

/**
 * F4 — Domains list renders cards
 * Route: /domains
 *
 * The /domains page (frontend/app/domains/page.tsx) is a Client Component that:
 *   - uses TanStack useQuery with queryKey ['domains']
 *   - performs a raw fetch to GET http://localhost:8000/api/v1/domains/ (trailing slash)
 *   - does NOT check response.ok
 *   - maps domains.items[] into a grid of Cards wrapped in <Link href="/domains/{id}">
 *
 * Each card renders:
 *   - CardTitle: domain.name
 *   - Badge: "活跃" when status==='active', else "暂停" (secondary)
 *   - CardDescription: domain.description || '暂无描述'
 *   - "关键词数量: {keywords.length}"
 *   - "创建时间: {toLocaleDateString('zh-CN')}"
 *
 * Empty state (items.length===0): a card with "暂无领域" and a dead "创建第一个领域" button.
 *
 * These specs stub the backend via page.route() so they run without a live backend.
 */

const API_BASE_URL =
  process.env.E2E_API_BASE_URL || 'http://localhost:8000/api/v1'

const DOMAINS_URL = `${API_BASE_URL}/domains/`

interface DomainItem {
  id: number
  name: string
  status: string
  description: string | null
  keywords: string[]
  created_at: string
}

interface DomainsResponse {
  items: DomainItem[]
  total: number
}

/**
 * Fulfill the GET /domains/ endpoint with a given JSON payload.
 * Keeps stubbing immutable: returns a fresh function each call.
 */
function stubDomains(body: DomainsResponse, status = 200) {
  return async (route: Route): Promise<void> => {
    await route.fulfill({
      status,
      contentType: 'application/json',
      headers: { 'access-control-allow-origin': '*' },
      body: JSON.stringify(body),
    })
  }
}

const SAMPLE_DOMAINS: DomainItem[] = [
  {
    id: 1,
    name: 'PropTech',
    status: 'active',
    description: '地产科技领域资讯',
    keywords: ['proptech', 'realestate', 'smart-building'],
    created_at: '2025-01-15T08:30:00Z',
  },
  {
    id: 2,
    name: 'FinTech',
    status: 'paused',
    description: '金融科技动态',
    keywords: ['fintech', 'payments'],
    created_at: '2025-02-20T10:00:00Z',
  },
  {
    id: 3,
    name: 'Empty Keywords',
    status: 'active',
    description: null,
    keywords: [],
    created_at: '2025-03-01T12:00:00Z',
  },
]

test.describe('F4 — Domains list (/domains)', () => {
  test('renders loading state then domain cards from API', async ({
    page,
  }: {
    page: Page
  }) => {
    await page.route(DOMAINS_URL, stubDomains({ items: SAMPLE_DOMAINS, total: 3 }))

    await page.goto('/domains')

    // Loading state is rendered first (isLoading from useQuery).
    await expect(page.getByText('加载中...')).toBeVisible()

    // Page header renders.
    await expect(page.getByRole('heading', { name: '领域管理' })).toBeVisible()
    await expect(page.getByText('管理和配置资讯领域')).toBeVisible()

    // The "创建新领域" button exists (dead — no onClick).
    await expect(
      page.getByRole('button', { name: '创建新领域' }),
    ).toBeVisible()

    // Loading text disappears once data resolves.
    await expect(page.getByText('加载中...')).toBeHidden()

    // Each domain renders a card whose title is a link to /domains/{id}.
    for (const domain of SAMPLE_DOMAINS) {
      const cardLink = page.getByRole('link', { name: domain.name })
      await expect(cardLink).toBeVisible()
      await expect(cardLink).toHaveAttribute('href', `/domains/${domain.id}`)
    }

    // Active domain shows the "活跃" badge.
    const propTechCard = page.locator('a', { hasText: 'PropTech' }).first()
    await expect(propTechCard).toContainText('活跃')

    // Non-active domain shows the "暂停" badge.
    const finTechCard = page.locator('a', { hasText: 'FinTech' }).first()
    await expect(finTechCard).toContainText('暂停')

    // description is rendered (or falls back to '暂无描述').
    await expect(propTechCard).toContainText('地产科技领域资讯')
    const emptyDescCard = page.locator('a', { hasText: 'Empty Keywords' }).first()
    await expect(emptyDescCard).toContainText('暂无描述')

    // Keyword count is computed from the array length.
    await expect(propTechCard).toContainText('关键词数量:')
    await expect(propTechCard).toContainText('3')
    await expect(emptyDescCard).toContainText('0')

    // created_at rendered via toLocaleDateString('zh-CN'). Asserts the year appears.
    await expect(propTechCard).toContainText('创建时间:')
    await expect(propTechCard).toContainText('2025')
  })

  test('shows empty state when API returns no domains', async ({
    page,
  }: {
    page: Page
  }) => {
    await page.route(DOMAINS_URL, stubDomains({ items: [], total: 0 }))

    await page.goto('/domains')

    await expect(page.getByRole('heading', { name: '领域管理' })).toBeVisible()

    // Empty state card with the "暂无领域" message and dead "创建第一个领域" button.
    await expect(page.getByText('暂无领域')).toBeVisible()
    await expect(
      page.getByRole('button', { name: '创建第一个领域' }),
    ).toBeVisible()

    // No domain cards rendered (no anchors pointing at /domains/{id}).
    await expect(
      page.locator('a[href^="/domains/"]'),
    ).toHaveCount(0)
  })

  test('renders gracefully when API returns malformed/empty body', async ({
    page,
  }: {
    page: Page
  }) => {
    // page.tsx does NOT check response.ok and does not guard domains.items access
    // beyond optional chaining (domains?.items?.map). When the payload is `{}`,
    // domains is {} and domains?.items?.map is undefined — nothing renders, no crash.
    await page.route(DOMAINS_URL, stubDomains({} as DomainsResponse))

    await page.goto('/domains')

    await expect(page.getByRole('heading', { name: '领域管理' })).toBeVisible()

    // No domain cards rendered.
    await expect(page.locator('a[href^="/domains/"]')).toHaveCount(0)

    // The "暂无领域" empty-state block is NOT shown either, because
    // domains?.items?.length is undefined (not strictly === 0).
    await expect(page.getByText('暂无领域')).toBeHidden()
  })
})
