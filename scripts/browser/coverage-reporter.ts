import type { Reporter, TestCase, TestResult } from '@playwright/test/reporter';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { CoverageReport, type V8CoverageEntry } from 'monocart-coverage-reports';
import { coverageAttachment, isAppChunk } from './coverage-fixture';

const isWebSource = (path: string) => path.startsWith('services/web/src/');

/** Remap Chromium's executed bundle ranges to the TypeScript sources for Sonar. */
export default class BrowserCoverageReporter implements Reporter {
  private readonly attachments: Array<{ body?: Buffer; path?: string }> = [];

  onTestEnd(_: TestCase, result: TestResult) {
    this.attachments.push(...result.attachments.filter(({ name }) => name === coverageAttachment));
  }

  async onEnd() {
    const outputDir = process.env.CAFE_BROWSER_COVERAGE_DIR;
    if (!outputDir) throw new Error('Set CAFE_BROWSER_COVERAGE_DIR to collect browser coverage');

    const report = new CoverageReport({
      outputDir: resolve(outputDir),
      cleanCache: true,
      reports: [['lcovonly', { file: 'browser.lcov' }]],
      entryFilter: ({ url }) => isAppChunk(url),
      sourcePath: (source, info) => {
        const url: unknown = info.url;
        const prefix = 'webpack://_N_E/./src/';
        return typeof url === 'string' && url.startsWith(prefix)
          ? 'services/web/src/' + url.slice(prefix.length)
          : source;
      },
      sourceFilter: isWebSource,
      outputFilter: ({ sourcePath }) => isWebSource(sourcePath),
    });

    for (const { body, path } of this.attachments) {
      const json = body?.toString('utf8') ?? (path && (await readFile(path, 'utf8')));
      if (json) await report.add(JSON.parse(json) as V8CoverageEntry[]);
    }
    await report.generate();
    const lcov = await readFile(join(outputDir, 'browser.lcov'), 'utf8');
    if (!/^SF:services\/web\/src\//m.test(lcov)) {
      throw new Error('Browser coverage could not map the tested Web build to its TypeScript sources');
    }
  }
}
