import { defineConfig, devices } from '@playwright/test'

/**
 * Playwright configuration for the Info Aggregator frontend.
 *
 * E2E 用独立端口 3010: 看门狗常驻托管 :3000 (生产 next start), 之前的
 * reuseExistingServer:true 会让 e2e 静默跑在生产服务器上 —— 页面来自可能
 * 过期的 .next-prod 构建而非 dev 代码, 测试结论被污染。3010 上起自己的
 * dev server, 与运维拓扑完全隔离。
 *
 * The backend API base URL consumed by lib/api.ts is
 * NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1' — E2E specs stub
 * that origin via tests/e2e/helpers.ts::mockApi.
 */
export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: [['list'], ['html']],
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  use: {
    baseURL: 'http://localhost:3010',
    trace: 'on-first-retry',
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'npm run dev -- -p 3010',
    url: 'http://localhost:3010',
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
