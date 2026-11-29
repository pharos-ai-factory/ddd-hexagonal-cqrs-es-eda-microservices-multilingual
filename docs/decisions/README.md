# Accepted architecture decisions

The guides describe the current working rules. Decisions preserve their rationale
and history; later decisions explicitly refine earlier choices. Start with
[the contributor guide](../../CONTRIBUTING.md) and
[the developer workflow](../developer-workflow.md) when implementing a change.

## Current rules from recent decisions

| Decision                                                                              | Rule to apply                                                                                                                          |
| ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| [0010 — Dependency injection](0010-dependency-injection-frameworks.md)                | Fx, Dependency Injector and Awilix live in composition; handlers receive plain constructor ports                                       |
| [0011 — Durable commands](0011-durable-commands-before-aggregate-mutations.md)        | Every runtime aggregate business mutation starts in a named command handler; event reactions durably enqueue commands                  |
| [0012 — Enforced boundaries and workflow](0012-enforcement-and-developer-workflow.md) | One direct store invocation, no application handler chaining, exhaustive subscriptions, lifecycle cleanup and historical compatibility |
| [0013 — Command modules](0013-command-module-layout.md)                               | One command DTO and its matching handler per business-action file under `application/commands/`                                        |
| [0014 — Queries and context navigation](0014-context-navigation-and-query-layout.md)  | Named query pairs, application read models/ports, owned boundary mappings, one reaction per file and checked context navigation        |
| [0015 — Persistence role names](0015-explicit-persistence-role-names.md)              | Named read/write repositories, aggregate-owned facts and central command execution with infrastructure-owned transactions              |
| [0016 — Owner messaging boundary](0016-owner-messaging-boundary.md)                   | Business HTTP lives in the API; owner processes expose health and diagnostics and receive business requests through RabbitMQ           |
| [0017 — Generated event boundaries](0017-generated-event-boundaries.md)               | Owner schema annotations generate plain DTOs and codec registrations; consumer manifests supply topology; adaptors own semantic checks |

0011 narrows earlier event-handling examples: event reactions that change a root
now persist an owner command first. Projection handlers can update read data
without a command. 0012 prohibits synchronous command-handler calls from all
application handlers, including handlers in the same context. 0013–0014 change
source organisation while preserving published interfaces and durable identities.
0015 refines persistence names and separates restoration from read repository modules.
0017 replaces the public event payload union with a technical envelope and records
the deliberate development wire-format transition; private formats retain their
compatibility checks.

[0018 — Static checks and formatting](0018-static-checks-and-formatting.md) extends
0012 with one edit/CI gate, complete typed test coverage and repository formatting.

[0019 — Durable domain publication](0019-durable-domain-event-publication.md) refines
0001, 0011, 0015 and 0017: aggregates stage private facts and independent private
subscribers atomically commit receipts with integration outbox entries before ACK.
Plain types use explicit `DomainEvent` and `IntegrationEvent` suffixes; historical
wire identities remain stable.

[0020 — Shared Operations adaptors](0020-operations-adaptor-layout.md) refines
0014–0017 and 0019 with persistence, messaging, realtime and operational HTTP
packages, generated request factories and checked delivery/persistence boundaries.

[0021 — Service and context adaptors](0021-service-and-context-adaptor-layout.md)
extends 0020 across every service and context with responsibility packages, business
resource filenames and owner-specific outbound delivery.

[0022 — Broker authority](0022-catalogue-scoped-broker-authority.md) refines 0004,
0007 and 0017 with a dedicated topology user and catalogue-generated owner/API
queue and topic permissions. See [the permission model](../broker-permissions.md).

[0023 — Direct command registration](0023-direct-command-registration.md) refines
0010, 0015 and 0016: declare command names/codecs and plain handler factories together;
shared registration helpers supply execution policy for each aggregate.

[0024 — Generated identifiers and direct queries](0024-generated-message-identifiers-and-direct-queries.md)
extends 0014, 0017, 0019 and 0023 with generated message/subscription identifiers
and explicit query-to-handler registration in every owner service.

[0026 — Explicit buses and realtime publication](0026-explicit-bus-ports-and-realtime-publication.md)
refines the application bus names, explicit context-owned browser publication and
separate command/subscriber transactions.

[0031 — Targeted realtime messages](0031-targeted-realtime-messages.md) adds typed
context/principal audiences, gateway-derived Centrifugo channels and typed frontend
message handlers without client-selected subscriptions.

[0032 — Private gRPC for owner queries](0032-private-grpc-queries.md) makes direct
mutual-TLS gRPC the development API's read transport and retains the published
RabbitMQ query path for compatibility.

## Foundations and public boundaries

[0025 — Repository documentation site](0025-repository-documentation-site.md)
adds Rspress over the existing Markdown sources, browser-rendered Mermaid SVGs
and documentation verification through the shared static gate.

| Decision                                                                                   | Scope and later refinement                                                                                               |
| ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ |
| [0001 — Consistency and delivery](0001-consistency-and-delivery.md)                        | Aggregate boundaries, atomic receipts/outbox and current-state persistence; reaction entry points refined by 0011        |
| [0002 — Polyglot services and browser](0002-polyglot-and-browser.md)                       | Three domain services and browser delivery; API business dispatch refined by 0007                                        |
| [0003 — Executable behaviour](0003-executable-behaviour.md)                                | Context-owned Gherkin scenarios, native bindings and separate live workflow evidence                                     |
| [0004 — Runtime authority and queries](0004-runtime-authority-and-queries.md)              | Separate context databases, restricted credentials, migrations and complete/explicitly paginated reads                   |
| [0005 — Typed expected errors](0005-typed-expected-errors.md)                              | Named business rejections retain stable codes/messages; corruption and infrastructure failure remain retryable           |
| [0006 — OpenAPI authority](0006-openapi-http-authority.md)                                 | Source specifications, route coverage and conformance; request transport refined by 0007–0009                            |
| [0007 — RabbitMQ API requests](0007-api-broker-requests.md)                                | HTTP-to-Protobuf anti-corruption mapping and API-to-owner RabbitMQ dispatch; direct owner HTTP exception retired by 0016 |
| [0008 — Contract ownership](0008-published-contract-ownership.md)                          | Context-first published sources; private facts/queued formats and bootstrap SQL stay with their owners                   |
| [0009 — Enforcement and command replies](0009-contract-enforcement-and-command-replies.md) | Owner request packages, required inputs, independent consumers, atomic reply bytes and frontend enforcement              |

A proposed change to an accepted rule needs a decision explaining the new behaviour,
trade-offs, compatibility and enforcement. Update the current guides and relevant
checks in the same change. Preserve dated assessments and executed verification
as historical evidence; link subsequent refinements rather than silently rewriting
their original rationale.

[0027 — Go durable command reactions](0027-go-durable-command-reactions.md) completes
the private command path with a receiving outbox, paired consumers, fenced relay
and Ordering's `RecordCollection` example with explicit realtime publication.

[0028 — Schema-generated command and query inputs](0028-schema-generated-command-and-query-inputs.md)
refines 0013–0014, 0017, 0024 and 0027: Protobuf defines payloads once, including
owner/visibility; generation supplies plain types and mechanical mappings, and
application handlers import those generated contracts.

[0029 — Schema-generated command and query responses](0029-schema-generated-command-and-query-responses.md)
adds authoritative response associations, plain reply/resource DTOs, checked encoders
and typed query bindings. Command executors assemble generated committed outcomes.

[0030 — Generated package layout](0030-generated-package-layout.md) refines
0017, 0028 and 0029: wholly generated packages use generated directories and
ordinary filenames; mixed packages retain filename markers. Generator cleanup
respects each output set and application imports stay limited to plain models.
