import { readdir, readFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { CoverageReport, type V8CoverageEntry } from 'monocart-coverage-reports';

const containerDist = '/repo/services/engagement/dist/';
const sourcePrefix = 'services/engagement/src/';

type InlineMap = { version: number; sources: string[] };
type ProcessCoverage = {
  result: V8CoverageEntry[];
  'source-map-cache'?: Record<string, { lineLengths: number[]; data?: InlineMap }>;
};

function checkedSourceMap(source: string, url: string, dump: ProcessCoverage): InlineMap {
  const encoded = /\/\/# sourceMappingURL=data:application\/json;base64,([\w+/=]+)\s*$/.exec(source)?.[1];
  const cached = dump['source-map-cache']?.[url];
  if (!encoded || !cached?.data) throw new Error('Missing inline source map for ' + url);

  const map = JSON.parse(Buffer.from(encoded, 'base64').toString('utf8')) as InlineMap;
  // V8 records the map with its source URLs resolved against the actual container module.
  const mapped = { ...map, sources: map.sources.map((path) => new URL(path, url).href) };
  if (
    map.version !== 3 ||
    !isDeepStrictEqual(cached.data, mapped) ||
    !isDeepStrictEqual(
      cached.lineLengths,
      source.split('\n').map((line) => line.length),
    )
  ) {
    throw new Error('Copied build disagrees with the executed script ' + url);
  }
  return map;
}

async function main() {
  const [, , rawDir, distDir, outputDir] = process.argv;
  if (!rawDir || !distDir || !outputDir) {
    throw new Error(
      'Usage: engagement-coverage.ts <raw-directory> <copied-dist-directory> <report-directory>',
    );
  }
  const reportPath = join(outputDir, 'engagement-live.lcov');
  await rm(reportPath, { force: true });
  const report = new CoverageReport({
    outputDir,
    cleanCache: true,
    reports: [['lcovonly', { file: 'engagement-live.lcov' }]],
    sourcePath: (source) => (source.startsWith('src/') ? 'services/engagement/' + source : source),
    sourceFilter: (source: string) => source.startsWith(sourcePrefix),
    outputFilter: ({ sourcePath }) => sourcePath.startsWith(sourcePrefix),
  });
  const dumps = (await readdir(rawDir)).filter((name) => /^coverage-\d+-\d+-\d+\.json$/.test(name));
  for (const dump of dumps) {
    const profile = JSON.parse(await readFile(join(rawDir, dump), 'utf8')) as ProcessCoverage;
    const entries: V8CoverageEntry[] = [];
    for (const entry of profile.result) {
      if (!entry.url.startsWith('file:')) continue;
      const path = fileURLToPath(entry.url);
      if (!path.startsWith(containerDist) || !path.endsWith('.js')) continue;
      const source = await readFile(join(distDir, path.slice(containerDist.length)), 'utf8');
      entries.push({ ...entry, source, sourceMap: checkedSourceMap(source, entry.url, profile) });
    }
    if (entries.length > 0) await report.add(entries);
  }

  await report.generate();
  const lcov = await readFile(reportPath, 'utf8');
  if (!/^SF:services\/engagement\/src\//m.test(lcov) || !/^DA:\d+,[1-9]\d*\b/m.test(lcov)) {
    throw new Error('Engagement coverage could not map the tested service build to TypeScript');
  }
}

void main().catch((error: unknown) => {
  console.error(error);
  process.exitCode = 1;
});
