import { test as base, type Page } from '@playwright/test';

type ScriptCoverage = Awaited<ReturnType<Page['coverage']['stopJSCoverage']>>;
type Fixtures = {
  coverPage: (page: Page) => Promise<Page>;
  newCafePage: () => Promise<Page>;
};

export const coverageAttachment = 'browser-script-coverage';

export function isAppChunk(url: string): boolean {
  const entry = URL.parse(url);
  return (
    entry?.protocol === 'http:' &&
    entry.hostname === '127.0.0.1' &&
    entry.pathname.startsWith('/_next/static/chunks/') &&
    entry.pathname.endsWith('.js')
  );
}

export const test = base.extend<Fixtures>({
  coverPage: [
    async ({ page }, use, testInfo) => {
      if (!process.env.CAFE_BROWSER_COVERAGE_DIR) {
        await use((page) => Promise.resolve(page));
        return;
      }

      const pages: Page[] = [];
      async function startCoverage(nextPage: Page) {
        await nextPage.coverage.startJSCoverage({ resetOnNavigation: false });
        pages.push(nextPage);
        return nextPage;
      }

      await startCoverage(page);
      try {
        await use(startCoverage);
      } finally {
        const coverage: ScriptCoverage = [];
        for (const coveredPage of pages) {
          if (coveredPage.isClosed()) continue;
          const entries = await coveredPage.coverage.stopJSCoverage();
          coverage.push(...entries.filter(({ url }) => isAppChunk(url)));
        }
        await testInfo.attach(coverageAttachment, {
          body: JSON.stringify(coverage),
          contentType: 'application/json',
        });
      }
    },
    { auto: true },
  ],
  newCafePage: async ({ context, coverPage }, use) => {
    await use(async () => coverPage(await context.newPage()));
  },
});

export { expect } from '@playwright/test';
