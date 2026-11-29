# Private gRPC queries — 29 November 2026

The checks used the working-tree change on `b6b40bd039a135676ff5d52cd923aa2a019156fc`.

- `pnpm generate:contracts` regenerated the private query method bindings for
  Go, Python and TypeScript. The published RabbitMQ schemas and broker permission
  catalogue had no generated diff.
- `pnpm check --changed`, `pnpm verify` and `git diff --check` passed. The
  deterministic suite covered generated drift, historical wire compatibility,
  175 script tests and 54 fast Gherkin scenarios. The API transport test checked
  request correlation, deadlines, pagination, typed missing-resource errors,
  command routing and failure without broker fallback.
- `pnpm test:integration` passed in disposable Compose on `builder-m3`. The
  fixture exercised all 16 private query RPCs over mutual TLS and verified
  missing resources, invalid input, missing request metadata, command exclusion
  and refusal without a client certificate. The live API validated all 31
  OpenAPI business operations across the six contexts. PostgreSQL and RabbitMQ
  recovery, 12 infrastructure Gherkin scenarios, both browser journeys and the
  independent session revocation test also passed. Compose removed the test
  containers, network and volumes.

The [transport decision](../decisions/0032-private-grpc-queries.md) documents
default enrolment, compatibility and rollback.
