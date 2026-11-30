# SonarQube security remediation, 29 November 2026

The baseline was the SonarQube Cloud analysis of `main` at `b6b40bd` from
27 November. It contained 38 source findings and 61 dependency findings, of
which three dependency findings had withdrawn advisories.

## Dependency changes

| Group      | Original active findings | Evidence                                                                                                                                                                                       |
| ---------- | ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Go         | 10                       | Both modules resolve kin-openapi `v0.150.0` and x/text `v0.41.0`. Native tests and module checksum verification passed.                                                                        |
| Operations | 5                        | Pika `1.5.0`, Pydantic `2.14.2` and pydantic-core `2.50.2` resolve under frozen uv `0.12.19`. All 77 Operations tests and the 22 focused Preparation tests passed.                             |
| npm        | 43                       | The frozen pnpm graph contains the patched releases or replacements. The SonarQube CLI reported only the three withdrawn npm findings. pnpm audit returned zero advisories across 781 entries. |

The npm changes retain the Next.js static export, Mermaid diagrams and
Markdown downloads. The production documentation build, Chromium rendering
in light and dark mode, ESLint URI validation and HTTP generation checks passed.

On the combined changes the CLI reported only the three withdrawn advisories
and reported missing lockfile diagnostics for both Go modules. Go module
resolution, checksum verification and the upstream fixed versions cover
those dependencies. The connection did not permit a new Vortex source scan.

## Source findings reviewed

The tooling changes restrict operation-specific command inputs and confine
checkout paths where the tools expect them. The build changes prevent
lifecycle scripts during installation of pnpm, install Operations dependencies
from wheels and run Nginx as an unprivileged user. The Go API applies matching
cookie attributes on login and logout. Approved HTTP loopback addresses and
the Docker host alias retain local browser and integration compatibility.

Twelve plaintext AMQP findings describe the documented development transport.
The Compose listener binds to host loopback. Container traffic crosses the
project's local Docker network in plaintext. [RabbitMQ authority](../broker-permissions.md)
records that trust boundary. The Go and Playwright wrappers forward arguments
from their developer callers. The documentation check resolves Git from the
developer's PATH. These behaviours may remain visible to SonarQube. No
SonarQube finding status was changed.

Claude Opus 5.5 reviewed the source and dependency patches. Its findings led
to compatibility and error-handling changes, including lockfile regeneration
with the pinned uv, IPv6 loopback coverage, and preservation of generated
descriptors when conversion fails.

## Combined verification

- `pnpm verify` passed for all five applications, including contract drift
  and compatibility checks and 54 fast Gherkin scenarios.
- `pnpm test:integration` passed in an isolated disposable Docker project.
  It covered 31 live OpenAPI operations, 12 infrastructure Gherkin scenarios,
  realtime publisher permissions, provider and RabbitMQ recovery, two browser
  recovery tests and the browser session revocation test. The test runner
  removed the disposable project resources.
- The integration run caught two compatibility regressions. The Operations
  image now exposes its source to direct Python invocations as well as uvicorn.
  The cookie policy recognises the explicitly approved Docker host alias used
  by the revocation fixture. Both lanes passed on rerun.
- The combined patch passed the SonarQube CLI secret scan.

## Private query transport coverage, 30 November 2026

Both Go test suites passed using the profiles consumed by SonarQube. The
API tests check certificate trust and workload identity on the actual
client connection path. Storefront tests verify client admission, input
validation, and listener shutdown. The focused race checks and 100 runs of
the Storefront mutual TLS case passed.

All 71 tests in the Node coverage run passed. The Engagement tests exercise
both generated owner registries over mutual TLS, request identity and
response mapping, and draining active calls. An invalid TLS configuration
closes both owner pools before starting broker workers.

## Main branch scanner workflow, 30 November 2026

The [SonarQube workflow](../../.github/workflows/sonarqube.yaml) scans pushes to
`main` and pull requests from this repository. Select **Actions → SonarQube →
Run workflow** and choose `main` to refresh its results on demand. The job
uses GitHub OIDC and the Go version from both service modules for dependency
resolution. Check the analysed commit in the SonarQube branch summary.

Local workflow validation passed with `actionlint` 1.7.12 and
`pnpm check --changed`.

A read-only job runs the test suites and uploads four reports. The scan job
imports Go test profiles for API and Storefront, Coverage.py XML for Operations
and the Python tooling, and Node LCOV for Engagement and Web. Only the scan
job can request a SonarQube token.

SonarQube published the first coverage results for main commit `1897aaa`.
Overall coverage was 38.8% and new-code coverage was 27.0%. The scanner had
included test and fixture files in source coverage. The repository's
SonarQube properties now classify them as tests. The coverage job installs
Python wheels from the locked coverage group and runs Operations directly
from the checkout.

The Python coverage job exercises the private query catalogue against the
pinned Protobuf compiler and checks that regeneration matches all four
committed language bindings. The Operations tests cover caller identity,
request metadata, generated request and reply mapping, and TLS-only server
registration. The disposable integration lane verifies actual TLS handshakes
and all 16 owner queries.

## Overall code coverage and findings, 30 November 2026

The baseline at `e3abbd9` had 54.1% overall coverage. The Sonar way gate
passed on new code, with 85.9% new-code coverage. The expanded workflow
imports Go unit, integration and application counters, combined Operations
and tooling branch coverage, and Engagement and Chromium LCOV reports.
Each integration collection uses a disposable Compose project.

The Go contract tests exercise owner selection, cursor scope and gateway
request and response handling. The Web tests exercise all 38 published
operations, including HTTP method and path, command headers and conflicts,
query pagination, cancellation and cache recovery. The Engagement lifecycle
checks use real RabbitMQ TLS connections and cover reconnection after channel
closure and clean shutdown. Claude Opus 5.5 reviewed the change groups.

The duplication baseline contained 230 blocks. Generated sources accounted
for 194. The Engagement consumer and request registry now share their
transport lifecycle within the same service. Separate business contexts
retain their own code and persistence responsibilities.

SonarQube flags CVE-2026-77299 in the Go module graph through
`jsonschema/v6.test`. For both API and Storefront, `go mod why -m` resolves
that upstream test path, and `go list -deps -test ./...` confirms that
`regexp2` is absent from the production and repository test package graphs.
