# Changelog

- Organise adaptor boundaries across all five services and six contexts; split Engagement delivery, API revocation and context command codecs; move Storefront infrastructure into its adaptor tree.

Notable changes to this development reference are recorded here, newest first.

## Unreleased

- Scan Git history for secrets with Betterleaks in pull request and `main` CI.
  Run `pnpm check:secrets --staged` to check staged changes locally.

- Serve all 16 owner queries over private mutual-TLS gRPC in the development stack.
  Retain the published RabbitMQ query endpoints and durable command/event delivery.

- Add typed context/principal delivery targets to café realtime messages. Derive
  Centrifugo channels in the gateway, authorise principal outcome delivery, and
  expose typed Go, Python, TypeScript and React publisher/consumer APIs. Relays omit
  channels; the deprecated gateway field is accepted only when it matches the
  server-derived audience.

- Isolate API replies per broker connection across all three owner runtimes,
  retain reply routes in immutable command storage and scope temporary queue
  authority. Qualify overlapping API instances and reconnects against RabbitMQ.
- Carry the authenticated API subject into command metadata and handler context;
  include present actors in idempotency fingerprints and reject actor spoofing.
- Give UID-mapped Docker Go tools a writable Staticcheck cache under `/cache`.

- Move wholly generated Go models, event identifiers, response encoders and query
  registrations beneath generated folders with ordinary filenames. Update imports,
  generators, cleanup scopes, boundary checks and source-linked recipes.

- Generate command/query response DTOs, resource views, checked encoders and typed query bindings from Protobuf across Go, Python and TypeScript; update the recipes and scaffolds.

- Generate plain public/private command and query inputs from annotated Protobuf
  schemas across Go, Python and TypeScript; remove handwritten payload copies,
  preserve presence and update owner mappings, permissions and educational recipes.

- Implement Go's durable command bus, owner-private codec, receiving outbox, fenced
  relay and paired consumers. Ordering records Collection's handover through
  `RecordCollection` and explicitly publishes its updated browser view. Add
  compatibility fixtures, recovery tests, decision 0027 and complete creation recipes.

- Name command, query, domain-event, integration-event and realtime bus ports across
  Go, Python and TypeScript. Make browser publication explicit in command and event
  handlers, with durable subscription receipts and typed application rejection messages.
  Add owner migrations, late-delivery and transaction tests, decision 0026 and
  source-linked creation recipes covering the full command-to-browser workflow.

- Add an educational learning path covering strategic and tactical DDD, hexagonal
  architecture, CQRS, EDA, reliable delivery, event sourcing, service boundaries
  and testing, with café examples, diagrams, exercises and a glossary. Add 31
  linked concept pages tracing the implementation in Go, Python and TypeScript.

- Add a local Rspress 2.0.23 documentation site over the existing Markdown sources,
  with search, SVG Mermaid diagrams, context/decision navigation, Markdown exports
  and documentation checks in the shared verification gate.

- Generate context-specific command, query, event and subscription identifiers;
  register queries directly with their handlers across Go, Python and TypeScript.

- Register commands directly with plain handler factories across Go, Python and
  TypeScript. Shared composition helpers supply executors, projection preparation
  and notification receipt preparation. Update scaffolds, navigation and checks.

- Organise shared Operations adaptors by persistence, messaging, realtime and
  operational HTTP responsibilities. Split codecs, database leases and network
  relays; generate owner request factories and document the navigation in decision 0020.
- Correct Preparation completion to stage a private DrinksReady domain event before
  its independent integration publication; add regression and layout-boundary tests.

- Queue explicit domain events on aggregates and commit selected private events
  with the root. Publish all six integration events through independent durable
  domain-event subscribers with atomic receipt/outbox commits and ACK after commit.
- Name domain types and generated plain integration DTOs explicitly while retaining
  historical Protobuf identities and queued bytes. Add private schemas, subscription
  validation, rollback/recovery tests and decision 0019.

- Generate published event DTOs, typed conversions, publication factories and
  registrations from context-owned Protobuf annotations across Go, Python and
  TypeScript. Adding an event no longer requires a shared codec edit.
- Derive event topology from consumer-owned subscription manifests. Keep semantic
  validation and private codecs in context adaptors; check subscription completeness
  before workers start.
- Replace the public event payload union with a technical envelope carrying payload
  bytes. Record the intentional wire-format redesign and fresh development delivery
  state requirement in decision 0017, with generator, boundary and live recovery tests.

- Add `pnpm check` as the shared static gate for local verification and CI, with
  service selection, changed-file selection and continuous edit watching.
- Retain strict Python Mypy, extend Ruff to repository tooling, strengthen
  TypeScript checks across source and tests, and add typed ESLint plus pinned Go
  Staticcheck/errcheck alongside vet.
- Enforce and normalise handwritten formatting with gofmt, Ruff and Prettier.
  Run static checks before focused tests and during development watch; configure
  editor diagnostics and formatting on save. Document the workflow in decision 0018.

- Group Storefront's Fx composition, context modules and lifecycle hooks under
  `apps/storefront/di`, with a small executable entry point.

- Initialise the pinned Go Protobuf compiler in standalone generation tests as
  well as contract generation. Fix deterministic CI on fresh checkouts, with
  regression coverage for missing, outdated and unusable compiler installations.

- Retire direct business HTTP routes in all three owner services. Wire command
  executors and query handlers directly to RabbitMQ; retain health and diagnostics.
  Keep context-owned OpenAPI fragments at the public API boundary. Add native,
  architectural and live checks against owner HTTP bypasses; record the exact
  development endpoint retirements in decision 0016.

- Name read and write repositories explicitly across all three languages. Keep
  feature commands focused on loading an aggregate, invoking behaviour and saving.
  Central command executors provide fresh repositories and own transaction,
  deduplication, receipt and reply handling. Owner adaptors map aggregate facts
  into the atomic outbox. Update scaffolds, guidance and architectural checks.
- Cover rejected staged saves, repository identity/lifetime and immutable
  projection preflight. Preserve local transaction scope, replay, provider recovery
  and the existing public and stored contracts.

- Consolidate agent/contributor guidance around decisions 0010–0014, with a
  decision index, concrete extension recipes and a rule-to-check command table.
  Align transaction diagrams, query terminology, generated-file guidance and
  browser editing instructions with the current implementation.

- Add 16 named query/handler pairs across all six contexts, with application read
  models and named reader ports. Move restoration and private command decoding
  into owning context adaptors; validate Go read state before selecting views.
- Split event reactions and domain modules by business responsibility. Mirror
  Python context tests and discover the full owner tree in focused test runs.
- Group browser features by business task and retain shared recovery infrastructure.
- Add checked context READMEs, `pnpm context` navigation and query/reaction scaffolds.
  Extend architectural regression checks for query pairing and adaptor ownership.

- Organise all 21 command/handler pairs under their context's `application/commands/`,
  with one business action per file, direct imports and matching scaffold output.
  Enforce the layout and retain mutation checks across nested Go application packages.

- Enforce durable application hand-offs and one aggregate-store invocation per command.
- Close resources on partial composition/startup failure and drain request workers.
- Check historical interface compatibility and exhaustive typed subscriptions.
- Add focused tests, readiness, prerequisite checks, Compose Watch, test debugger profiles,
  role-based scaffolding, formatting and read-only workflow inspection.
- Update the command/event walkthrough and per-language extension guide.

- Adopt Awilix, Python Dependency Injector and Go Fx with explicit context
  bindings, framework-free application constructors and owned resource cleanup.
  Record comparisons and trade-offs in decisions 0010 and 0011.
- Route event-triggered aggregate changes through named commands: atomically
  persist receiving evidence and exact private Protobuf command bytes, then use
  durable RabbitMQ command queues with confirmed publication, bounded retries,
  dead letters, replay and fenced outbox recovery.
- Name and document command handlers, event handlers, projection handlers and
  infrastructure classes explicitly. Preserve published wire and receipt identities.
- Add compiler/AST mutation-boundary regressions, DI graph tests and real
  hand-off rollback, duplicate, lease, retry and replay checks in Python/TypeScript.
  Generate topology and replay destinations from owner subscription declarations.

- Dispatch through native context request/reply envelopes, allowing independent
  payload names and field numbers. Generate API mappings from compiler descriptors
  so legal Protobuf formatting preserves required inputs.
- Enforce required HTTP headers and query objects in frontend callers, including
  shared operation helpers. Add real-compiler schema evolution regressions.
- Make the isolated session-revocation fixture reachable through Docker Desktop
  on macOS while retaining Linux host networking.
- Recover abandoned command reply claims before their thirty-second expiry using
  eight-second leases; test real lease expiry in Go, Python and TypeScript.

- Close the frontend OpenAPI enforcement gap with generated operation, input and
  response types used by real feature calls; incompatible schema mutation checks
  and architecture rules enforce the operation client.
- Add explicit required-input annotations and native optional-field/zero-value
  regression checks; construct application commands and query DTOs through typed
  owner mappings and generated API ACL conversions.
- Publish context-owned request/reply packages and scope domain-service bindings
  to their owned contexts, preserving historical request bytes.
- Separate command/query queues and consumers; atomically persist exact command
  replies with receiving outcomes and recover confirmed publication through
  fenced reply dispatch, bounded expiry and stable command receipts.
- Check every generated contract in isolation, including new and removed files,
  through `pnpm check:contracts` and the verification gate.

- Group published contracts first by context, then by `messaging`, `realtime`
  and `http_api`; keep only published commands, queries and integration events
  in messaging. Move private message formats into owner adaptors and PostgreSQL
  bootstrap SQL into development infrastructure, preserving existing bytes.

- Translate API business requests into typed Protobuf commands/queries over
  RabbitMQ, with owner-side application adaptors, restricted request/reply
  credentials and recovery of committed outcomes after reply loss.

- Split published Protobuf payloads by context and message type,
  and browser snapshots by context, preserving published message and field
  identities; regenerate service-local bindings with complete import resolution.
- Group HTTP contract paths and schemas by bounded context, service-specific
  endpoints by service and generic components under shared; add a developer
  navigation guide and preserve distinct owner schemas during bundling.
- Centralise Go API technical errors as typed JSON responses with reusable
  status/code descriptors; preserve session, realtime and owner outcome contracts.
- Organise Go API HTTP handlers into session, realtime, operational and backend
  packages with adjacent tests, a small composition function and internal shared
  transport helpers.
- Define authoritative OpenAPI contracts for every Go HTTP surface, require
  complete route registration, restrict API forwarding to declared operations
  and validate wire schemas in deterministic and live integration checks.
- Add service-local domain and application error types while retaining stable
  recorded rejection codes and retryable infrastructure failures.
- Split the operator workflow into focused panels, validate Engagement snapshots
  at the persistence boundary and simplify command parsing and transaction flow.
- Restrict Centrifugo operations through per-context publisher credentials and a
  separate disconnection credential; remove topology administration from broker
  runtime users.
- Add optional keyset pagination in all three languages and reusable browser
  traversal; unpaginated queries return complete results. Exercise more than
  100 roots and subscription-before-reconciliation recovery.
- Add authenticated workflow diagnostics and redacted worker failure records.
- Add context-owned migration manifests, lifecycle indexes and independent
  checksum/owner verification while retaining current-state persistence.
- Serve statically exported Next.js assets from the ingress and separate durable
  session Valkey from disposable realtime history.
- Mount runtime secrets as protected files and support individual developer
  credential files; atomically repair generated configuration permissions.
- Reject missing/null persisted Go fields before they can become zero prices,
  including nested offers and immutable projections.
- Validate saved receipt identity, version, status and rejection details before
  returning outcomes or acknowledging consumed events.
- Check stored and proposed root identities against their storage keys in all
  three runtimes; corrupt authority rolls back without consuming the attempt.
- Expire in-flight connect grants and retain durable revocation work past their
  validity window; revalidate established connections through the refresh proxy.
- Add PostgreSQL regression tests for missing/null order prices, mismatched root
  identities and malformed command/consumer receipts, including explicit valid
  controls and identical retry after administrative repair.
- Add an isolated Valkey/Centrifugo regression that delays an authenticated
  connection until the real Go session worker has completed logout disconnection.
- Await response handling and session-storage clearance in the browser command
  recovery test; hiding a busy retry button does not establish completion.
- Collect independent integration failures so one failing regression does not
  prevent the other infrastructure lanes from executing.
- Wait for committed consumer projections in the browser journey before adding
  an offer or starting an order; browser publication can precede broker delivery.

## 2026-09-27 — Initial implementation

### Added

- Six café bounded contexts across Go Storefront, Python Operations and
  TypeScript Engagement services, with a separate Go API and Next.js operator
  frontend.
- Domain-driven models, hexagonal ports and adaptors, CQRS and current-state
  persistence with separate PostgreSQL databases and credentials per context.
- Atomic aggregate transitions, recorded command outcomes and transactional
  outboxes for private domain events and published integration events.
- RabbitMQ publisher confirms, manual acknowledgements, consumer receipts,
  bounded retries, dead-letter handling and explicit replay.
- Versioned Protobuf event contracts and separate browser projection contracts,
  with generated bindings and Python type declarations.
- Server-authorised Centrifugo subscriptions, atomic realtime publications,
  independent browser windows, history recovery and durable session revocation.
- Persisted browser command identities that survive uncertain responses and
  reauthentication.
- Explicit Python command, event, outcome and snapshot types, immutable domain
  facts, typed aggregate ports and strict Mypy checks for source and tests.
- Executable Gherkin specifications across all six contexts, deterministic
  verification, and real PostgreSQL, RabbitMQ, Valkey and Chromium checks.
- Isolated development Compose environments, a local notification provider
  simulator, and CI verification of the five applications.
- Architecture decisions, modelling guides, contract documentation, contributor
  guidance, upstream attribution and an executed verification record.

### Verification

- `pnpm verify` and `pnpm test:integration` passed with no required checks skipped.
- All 63 executable Gherkin scenarios passed across the fast and infrastructure
  lanes; both Chromium scenarios passed.
- Contract regeneration passed, including the generated Python type declarations.
