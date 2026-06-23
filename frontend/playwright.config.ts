import { defineConfig, devices } from '@playwright/test'

/**
 * Playwright configuration for the Info Aggregator frontend.
 *
 * Base URL matches `next dev` default (http://localhost:3000).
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
    baseURL: 'http://localhost:3000',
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
    command: 'npm run dev',
    url: 'http://localhost:3000',
    reuseExistingServer: true,
    timeout: 120_000,
  },
})
