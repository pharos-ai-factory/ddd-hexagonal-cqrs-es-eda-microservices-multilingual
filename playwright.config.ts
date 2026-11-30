import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './scripts/browser',
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: process.env.CAFE_BROWSER_COVERAGE_DIR
    ? [['list'], ['./scripts/browser/coverage-reporter.ts']]
    : 'list',
  use: {
    headless: true,
    actionTimeout: 20_000,
    navigationTimeout: 20_000,
    viewport: { width: 1440, height: 1080 },
    trace: 'retain-on-failure',
  },
});
