# Betterleaks secrets scanning — 30 November 2026

- Betterleaks v1.10.1 passed on the working branch at `e82e14b` and on
  `origin/main` at `d6d3039` with 14 commit-specific exceptions for reviewed
  synthetic fixtures. A disposable clone also passed with the changes staged
  and again after committing them and checking out the commit in detached mode.
- Disposable Git repositories verified that the scanner exits with status 1
  for synthetic credentials in staged changes, earlier commits after deletion,
  and merge-only changes. The output identified the rule and path and redacted
  the value. The scanner also flagged the staged fixture with an inline allow
  comment.
- `pnpm check --changed`, `git diff --check` and `pnpm verify` passed. The
  deterministic suite covered all five applications and 54 fast Gherkin scenarios.
- `pnpm test:integration` passed in disposable Colima Compose. It covered all
  16 private gRPC query methods, 31 live OpenAPI operations, 12 infrastructure
  Gherkin scenarios, both browser journeys and session revocation. Compose
  removed the test containers, network and volumes.
