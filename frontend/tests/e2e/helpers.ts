import type { Page, Route } from '@playwright/test'

/**
 * Base URL the frontend axios client (lib/api.ts) targets.
 *
 * lib/api.ts uses: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'
 * E2E specs run with no NEXT_PUBLIC_API_URL set, so the fallback applies.
 */
export const API_BASE_URL =
  process.env.E2E_API_BASE_URL || 'http://localhost:8000/api/v1'

/**
 * 预置登录态：应用从 localStorage 恢复缓存的用户资料（lib/auth-context.tsx，
 * 2026-11-06 cookie 会话迁移后前端不再持有任何 token），路由守卫 RequireAuth
 * 凭此放行。挂载时的 /auth/me 会话校验对网络失败保留缓存态（仅 401 清除），
 * e2e 里该请求未 mock 会 599 abort —— 缓存态保持，测试照常进行。
 * 所有需要认证的页面测试先调用本函数。
 */
export async function seedAuth(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem(
      'user',
      JSON.stringify({
        id: 'e2e-user',
        username: 'tester',
        email: 'tester@example.com',
        role: 'admin',
      }),
    )
  })
}

/**
 * A single API stub mapping. `matcher` is the path segment appended to
 * API_BASE_URL (include the leading slash, e.g. '/articles/'). `response` can
 * be a JSON-serializable body, or a fuller shape:
 *   { status?: number; body?: unknown; headers?: Record<string, string> }
 *
 * The optional `handler` receives the intercepted request and the matched
 * mapping, allowing dynamic responses (pagination, echo, etc.).
 */
export interface ApiMapping {
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH'
  matcher: string
  response:
    | unknown
    | {
        status?: number
        body?: unknown
        headers?: Record<string, string>
      }
  handler?: (request: Route, mapping: ApiMapping) => Promise<void>
}

/**
 * Stub the backend API for a Playwright page.
 *
 * Registers `page.route` handlers for each mapping. Any API call that does not
 * match a provided mapping falls through to the real network (so specs fail
 * loudly on unmocked calls rather than silently 404ing). Pass `blockUnmatched:
 * true` to instead abort unmatched API requests.
 *
 * @example
 *   await mockApi(page, [
 *     { method: 'GET', matcher: '/domains/', response: { items: [], total: 0 } },
 *     {
 *       method: 'POST',
 *       matcher: '/feedback/',
 *       response: { status: 201, body: { id: 1 } },
 *     },
 *   ])
 */
export async function mockApi(
  page: Page,
  mappings: ApiMapping[],
  options: { blockUnmatched?: boolean } = {},
): Promise<void> {
  const { blockUnmatched = true } = options

  await page.route(`${API_BASE_URL}/**`, async (route) => {
    const request = route.request()
    const method = request.method().toUpperCase() as ApiMapping['method']
    const url = new URL(request.url())
    const path = url.pathname + url.search

    const match = mappings.find((m) => {
      if (m.method.toUpperCase() !== method) return false
      // matcher is a suffix of the full path after /api/v1
      const matcherPath = m.matcher.includes('?')
        ? m.matcher
        : m.matcher
      if (matcherPath.includes('?')) {
        const [p, q] = matcherPath.split('?')
        return path === p || path.startsWith(p) ? queryMatches(q, url) : false
      }
      // exact or suffix match on path (before query string), ignoring
      // trailing slashes so '/domains/' also matches '/api/v1/domains/'
      const requestPath = url.pathname.replace(/\/$/, '')
      const expected = `${basePath(API_BASE_URL)}${m.matcher}`.replace(/\/$/, '')
      return requestPath === expected || requestPath.endsWith(m.matcher.replace(/\/$/, ''))
    })

    if (!match) {
      if (blockUnmatched) {
        await route.fulfill({
          status: 599,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: `E2E mock miss: ${method} ${path}`,
          }),
        })
      } else {
        await route.continue()
      }
      return
    }

    if (match.handler) {
      await match.handler(route, match)
      return
    }

    const status =
      typeof match.response === 'object' &&
      match.response !== null &&
      'status' in match.response &&
      typeof (match.response as { status?: number }).status === 'number'
        ? (match.response as { status: number }).status
        : 200
    const body =
      typeof match.response === 'object' &&
      match.response !== null &&
      'body' in match.response
        ? (match.response as { body?: unknown }).body
        : match.response
    const headers =
      typeof match.response === 'object' &&
      match.response !== null &&
      'headers' in match.response
        ? (match.response as { headers?: Record<string, string> }).headers
        : { 'content-type': 'application/json' }

    await route.fulfill({
      status,
      headers,
      contentType: 'application/json',
      body: JSON.stringify(body ?? {}),
    })
  })
}

function basePath(baseUrl: string): string {
  try {
    return new URL(baseUrl).pathname
  } catch {
    return ''
  }
}

function queryMatches(queryString: string | undefined, url: URL): boolean {
  if (!queryString) return true
  const expected = new URLSearchParams(queryString)
  for (const [key, value] of expected.entries()) {
    if (url.searchParams.get(key) !== value) return false
  }
  return true
}
