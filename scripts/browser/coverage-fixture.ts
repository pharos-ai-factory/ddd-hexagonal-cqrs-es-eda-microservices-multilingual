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

async function stopCoverage(page: Page): Promise<ScriptCoverage> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error('Browser coverage stop timed out')), 5_000);
    });
    return await Promise.race([page.coverage.stopJSCoverage(), timeout]);
  } finally {
    clearTimeout(timer);
  }
}

export const test = base.extend<Fixtures>({
  coverPage: [
    async ({ page, context }, use, testInfo) => {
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
        let skipped = context.pages().filter((page) => !pages.includes(page)).length;
        for (const coveredPage of pages) {
          if (coveredPage.isClosed()) {
            skipped++;
            continue;
          }
          try {
            const entries = await stopCoverage(coveredPage);
            coverage.push(...entries.filter(({ url }) => isAppChunk(url)));
          } catch (error) {
            skipped++;
            console.warn('Browser coverage could not stop on one page', error);
          }
        }
        if (skipped > 0) console.warn(`Browser coverage skipped ${skipped} page(s) in ${testInfo.title}`);
        await testInfo.attach(coverageAttachment, {
          body: JSON.stringify(coverage),
          contentType: 'application/json',
        });
      }
    },
    { auto: true, timeout: 30_000 },
  ],
  newCafePage: async ({ context, coverPage }, use) => {
    await use(async () => coverPage(await context.newPage()));
  },
});

export { expect } from '@playwright/test';
