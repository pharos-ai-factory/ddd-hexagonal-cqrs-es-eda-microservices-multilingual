import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { CoverageReport, type V8CoverageEntry } from 'monocart-coverage-reports';

const containerDist = '/repo/services/engagement/dist/';
const sourcePrefix = 'services/engagement/src/';

type ProcessCoverage = { result: V8CoverageEntry[] };

async function main() {
  const [, , rawDir, distDir, outputDir] = process.argv;
  if (!rawDir || !distDir || !outputDir) {
    throw new Error(
      'Usage: engagement-coverage.ts <raw-directory> <copied-dist-directory> <report-directory>',
    );
  }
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
    const { result } = JSON.parse(await readFile(join(rawDir, dump), 'utf8')) as ProcessCoverage;
    const entries: V8CoverageEntry[] = [];
    for (const entry of result) {
      if (!entry.url.startsWith('file:')) continue;
      const path = fileURLToPath(entry.url);
      if (!path.startsWith(containerDist) || !path.endsWith('.js')) continue;
      const source = await readFile(join(distDir, path.slice(containerDist.length)), 'utf8');
      entries.push({ ...entry, source });
    }
    if (entries.length > 0) await report.add(entries);
  }

  await report.generate();
  const lcov = await readFile(join(outputDir, 'engagement-live.lcov'), 'utf8');
  if (!/^SF:services\/engagement\/src\//m.test(lcov)) {
    throw new Error('Engagement coverage could not map the tested service build to TypeScript');
  }
}

void main().catch((error: unknown) => {
  console.error(error);
  process.exitCode = 1;
});
