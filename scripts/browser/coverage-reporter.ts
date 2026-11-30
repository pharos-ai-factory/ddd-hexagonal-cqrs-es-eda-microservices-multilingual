import type { FullResult, Reporter, TestCase, TestResult } from '@playwright/test/reporter';
import { readFile, rm } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { CoverageReport, type V8CoverageEntry } from 'monocart-coverage-reports';
import { coverageAttachment, isAppChunk } from './coverage-fixture';

const isWebSource = (path: string) => path.startsWith('services/web/src/');
const filename = 'browser.lcov';

/** Remap Chromium's executed bundle ranges to the TypeScript sources for Sonar. */
export default class BrowserCoverageReporter implements Reporter {
  private readonly attachments: Array<{ body?: Buffer; path?: string }> = [];

  onTestEnd(_: TestCase, result: TestResult) {
    if (result.status === 'passed') {
      this.attachments.push(...result.attachments.filter(({ name }) => name === coverageAttachment));
    }
  }

  async onEnd(result: FullResult) {
    try {
      const outputSetting = process.env.CAFE_BROWSER_COVERAGE_DIR;
      const mapDir = process.env.CAFE_BROWSER_COVERAGE_MAP_DIR;
      if (!outputSetting || !mapDir)
        throw new Error('Set browser coverage output and source map directories');
      const outputDir = resolve(outputSetting);
      const reportPath = join(outputDir, filename);
      await rm(reportPath, { force: true });
      if (result.status !== 'passed') return;

      const report = new CoverageReport({
        outputDir,
        cleanCache: true,
        reports: [['lcovonly', { file: filename }]],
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
        if (!json) continue;
        const entries = (JSON.parse(json) as V8CoverageEntry[]).filter(({ url }) => isAppChunk(url));
        const mapped: V8CoverageEntry[] = [];
        for (const entry of entries) {
          const pathname = new URL(entry.url).pathname;
          // Next also serves prebuilt runtime and fallback scripts without source maps.
          const reference = /\/\/# sourceMappingURL=([^\s]+)\s*$/.exec(entry.source ?? '')?.[1];
          if (!reference) continue;
          if (reference !== pathname.split('/').at(-1) + '.map') {
            throw new Error('Browser chunk declares an unexpected source map ' + pathname);
          }
          const mapPath = join(mapDir, pathname + '.map');
          const map = JSON.parse(await readFile(mapPath, 'utf8')) as { version?: number; file?: string };
          if (map.version !== 3 || map.file !== pathname.slice('/_next/'.length)) {
            throw new Error('Browser source map disagrees with chunk ' + pathname);
          }
          mapped.push({ ...entry, sourceMap: map });
        }
        if (mapped.length > 0) await report.add(mapped);
      }
      await report.generate();
      const lcov = await readFile(reportPath, 'utf8');
      if (!/^SF:services\/web\/src\//m.test(lcov) || !/^DA:\d+,[1-9]\d*\b/m.test(lcov)) {
        throw new Error('Browser coverage could not map executed Web code to its TypeScript sources');
      }
      return { status: 'passed' as const };
    } catch (error) {
      console.error(error);
      return { status: 'failed' as const };
    }
  }
}
