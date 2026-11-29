# 0032 — Private gRPC for owner queries

Status: accepted, 29 November 2026. Refines decisions 0008, 0016 and 0024.

The API calls each owner over private gRPC for synchronous reads. Storefront,
Operations and Engagement each run one listener with two context-owned query
services. The six services expose 16 unary methods. The pattern follows the
Pharos Platform [transport decision](https://github.com/pharos-ai-factory/pharos-platform/pull/1311)
and the [Beto](https://github.com/pharos-ai-factory/pharos-platform/pull/1314) and
[Metallo](https://github.com/pharos-ai-factory/pharos-platform/pull/1313) migrations.

Each context declares its methods under `contracts/<context>/grpc/v1/`. The
compiler checks that every published owner query appears once with its declared
input and success response. Both transports dispatch through the same owner
registry, generated response binding and named read repository. The API uses
its existing HTTP mappings for typed results, missing resources and pagination.
It sends a canonical request ID in gRPC metadata and carries the HTTP request
deadline. These operator reads use the API workload's authority. Browser
authentication stays at the API.

The private listeners require mutual TLS and authorise the `cafe-api` certificate
DNS identity. The API verifies the owner workload name and reuses one
round-robin channel per workload. Owners return `NotFound` for a missing root
and `InvalidArgument` for an invalid query. Transport or storage failures reach
HTTP as 503. An enrolled query failure stays on its selected transport.

Durable commands, reply recovery and events use RabbitMQ. The published
RabbitMQ query contracts, topology and owner consumers remain available to
existing callers. Development Compose defaults to gRPC. To route both
contexts in a workload back through RabbitMQ, set the appropriate
`QUERY_GRPC_STOREFRONT_ADDR`, `QUERY_GRPC_OPERATIONS_ADDR` or
`QUERY_GRPC_ENGAGEMENT_ADDR` entry to an empty value in `.local/dev.env`
and run `pnpm dev:up`. For a mixed-version update, start the gRPC listeners
before enrolling callers. Restore the broker routes before removing listeners.

The [development secrets guide](../development-secrets.md) covers certificate
provisioning. [Verification](../../TESTING.md#real-infrastructure-evidence)
covers the private endpoints and live API behaviour.
