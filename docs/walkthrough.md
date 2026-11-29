# A guided tour of the café

Run `pnpm dev:up` and `pnpm demo` from the repository root. Keep the printed
customer, order, reward and correlation IDs. Open http://127.0.0.1:28000 to use the Next.js operator interface.
Commands and recovery queries go through the separate Go API.

## 1. Start with the invariant

Run `pnpm context menu`, then read
[MenuEdition](../services/storefront/contexts/menu/domain/menu_edition.go) and
[its tests](../services/storefront/contexts/menu/domain/menu_edition_test.go) before
opening the database adaptor.

A Drink owns its name and publication revisions. A MenuEdition owns the complete
set of offers it will publish. Each offer freezes a published Drink revision and
price. The edition can reject an empty menu, a duplicate code or mixed currencies
without consulting another aggregate.

Changing a Drink later must not silently rewrite an existing menu. Adding a new
menu requires a new edition identity. This removes a mutable cross-aggregate
dependency from ordering.

Now read `services/storefront/contexts/ordering/domain/order.go`. An OrderLine retains its identity
when its quantity changes. The Order controls that change because quantities
across all lines must total no more than five, and placement freezes the entire
order. Two edits to different lines still compete for one Order version.

In `services/engagement/src/contexts/loyalty/domain`, the account atomically spends three stamps and earns
a grant. A Reward can be issued later and redeemed independently. The grant is
the immediate invariant; the issued voucher is a subsequent workflow result.

## 2. Follow one command inward

Use `POST /api/v1/ordering/orders/{id}/place` as the example:

1. The Go API authenticates the HTTP request and translates its OpenAPI input
   into an owner Protobuf command, retaining command identity and expected version.
2. The API publishes the request through RabbitMQ. Ordering's messaging adaptor
   translates it into the plain `PlaceOrderCommand` application value.
3. `services/storefront/contexts/ordering/application/commands/place_order.go` loads through
   the Order port, restores the root, calls `Place`, and selects outgoing facts.
4. `services/storefront/contexts/ordering/domain/order.go` enforces the invariant.
5. The PostgreSQL adaptor commits state, receipt, outcome, private domain events
   and reply intent. Confirmed reply publication completes the API's HTTP response.
6. Separate declared domain subscribers publish the integration event and an order
   browser refresh through `IntegrationEventBusPort` and `RealtimeBusPort`. Each
   commits its own receipt and outgoing bytes; downstream work can remain pending.
   Follow the [complete creation recipe](education/end-to-end-recipe.md).

The application never receives `pgx.Tx`, an AMQP delivery or a generated Protobuf
message. Its callback cannot obtain another aggregate repository from the port.
The PostgreSQL tests separately prove that a second aggregate write is rejected.

Repeat PlaceOrder with the exact command key and original expected version. The
stored outcome returns. Use a new key with that stale version and the command is
rejected. The demo performs the first of these checks.

## 3. Follow a query back to its read model

Use `GET /api/v1/ordering/orders/{id}` and run `pnpm context ordering`.
The Go API calls Ordering's `GetOrder` RPC on Storefront over private gRPC.
The [owner gRPC adaptor](../services/storefront/adaptors/messaging/querygrpc/server.go)
dispatches to the same owner query registration used by the RabbitMQ compatibility
path. The registration parses the input into `GetOrderQuery`. The
[query handler](../services/storefront/contexts/ordering/application/queries/get_order.go)
reads through `OrderReadRepository` and returns the generated plain
`GetOrderResponse` with a `LoadedOrder` on success.

The [PostgreSQL read repository](../services/storefront/contexts/ordering/adaptors/persistence/postgres/order_read_repository.go)
validates the stored Order before selecting view fields. It preserves the root
revision; a missing row remains absent. The wire reply and HTTP response map that
view to their published shapes. The query acquires no aggregate mutation capability.

Use `ListOrdersQuery` for complete or explicitly paginated reads. The browser
traverses every page during reconciliation and applies per-root revision guards.
An older response cannot replace a newer realtime state message.

## 4. Follow the event across the process boundary

`Order.Place` queues an `OrderPlacedDomainEvent`. Saving commits the root and an
immutable `ordering.order-placed.domain` outbox entry. The private relay publishes
those bytes with mandatory routing and waits for broker confirmation.

The `ordering.publish-order-placed` subscription invokes
[OrderPlacedDomainEventHandler](../services/storefront/contexts/ordering/application/eventhandlers/publish_order_placed.go).
It maps the fact to `OrderPlacedIntegrationEvent`; the publication port commits
that subscription's receipt, the `ordering.order-placed` outbox bytes and dispatch
together. The consumer then ACKs its private queue delivery. A relay subsequently
publishes the integration event. Other private subscribers have independent queues
and receipts.

Python Preparation consumes the event under its own credentials. Its application
entry point is `services/operations/src/operations/contexts/preparation/application/event_handlers/order_placed.py`. Its integration-event handler maps the fact into an AcceptOrder command and
commits the receiving receipt plus exact command bytes before acknowledging the
event. The command relay publishes those bytes to its dedicated RabbitMQ queue.
The command consumer creates one PreparationTicket, commits its outcome/receipts,
and then acknowledges the command.

`PreparationTicket.complete` queues `DrinksReadyDomainEvent`. The ticket commit
stages `preparation.drinks-ready.domain`; its publication subscriber maps it to
`DrinksReadyIntegrationEvent` and stages `preparation.drinks-ready`. Collection durably requests
OpenPickup, whose command handler creates a Pickup. The operator supplies its
code to collect the order. OrderCollected reaches Loyalty, which durably requests
CreditCollection. Each arrow is a separate transaction and can be temporarily pending.

## 5. Observe a private domain event

Run:

```sh
pnpm test:integration
```

The lane starts an isolated project with `loyalty.issue-reward` paused. It
collects three orders and observes the account's earned grant while no Reward
exists. It then enables that consumer and observes Reward issuance and
notification delivery.

Both aggregates live inside Loyalty and the same Engagement service. The private
RewardEarned reaction enqueues IssueReward through the full PostgreSQL/RabbitMQ path. This is the
concrete demonstration of eventual consistency inside a bounded context.

The same lane stops Operations while Storefront places its first order. The
command succeeds, and preparation converges after Operations restarts.

## 6. Explore the failure evidence

| Test file                                                                         | Question it answers                                                                                                  |
| --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `services/storefront/adaptors/persistence/postgres/command_integration_test.go`   | Can state escape without its receipt/outbox? What if the database connection is terminated before commit?            |
| `services/storefront/adaptors/persistence/postgres/ownership_integration_test.go` | Can one transaction write a second root, a runtime role rewrite history, or an expired relay complete another lease? |
| `services/storefront/adaptors/persistence/postgres/receipt_integration_test.go`   | Can concurrent conflicting copies of one event change two targets?                                                   |
| `services/storefront/adaptors/messaging/amqp/recovery_integration_test.go`        | What happens after commit but before ACK, on unroutable publication, or after retry exhaustion?                      |
| `services/operations/tests/persistence_integration.py`                            | Can a Python transaction leak state on encoder failure or complete an expired realtime lease?                        |
| `services/engagement/src/adaptors/persistence/postgres-database.integration.ts`   | Does TypeScript preserve receipts, concurrency and atomic browser intent?                                            |
| `scripts/browser/cafe.spec.ts`                                                    | Do independent windows recover without polling and revalidate revoked sessions?                                      |
| `scripts/journey.py`                                                              | Does the full business workflow converge, including a lost provider response?                                        |

The provider simulator accepts one notification and deliberately loses the
response. Communication retries the same notification identity and records the
returned acceptance receipt. The accepted-message count remains four.

For an exhausted consumer, repair the cause and replay one original message:

```sh
pnpm events:replay loyalty.issue-reward.command
```

`replayed=false` means the queue contained no message. Replay preserves the event
identity and bytes. Do not delete receipts to make a replay appear new.

## 7. Inspect without changing authority

Start with `pnpm workflow:inspect <command-or-correlation-uuid>` to read acceptance,
dispatch and completion evidence without consuming messages. Use the HTTP query
routes in `contracts/shared/http_api/README.md` for business views. The demo's `Client` in
`scripts/journey.py` loads credentials without embedding them in source.

For an administrative database inspection, this command reads the Loyalty
outbox from the development container:

```sh
docker compose --env-file .local/dev.env -f devops/compose.yaml exec postgres \
  psql -U postgres -d cafe_loyalty \
  -c 'SELECT event_name, aggregate_id, aggregate_version, correlation_id FROM cafe.outbox_events ORDER BY created_at;'
```

This is an operator action. Runtime contexts do not use the administrator account.
Command receipts connect incoming causation to outgoing command causation;
dispatch rows show delivery progress without changing the source event.

## Exercises

- Add a second order line, then try to raise the combined quantity above five.
  Check that neither the snapshot nor its version changes on rejection.
- Publish a renamed Drink revision. Verify that the old edition keeps the old
  name and price while a new edition can use the revision.
- Redeem a Reward twice with different command identities. The second transition
  must be rejected while the account remains independently usable.
- Introduce a cancellation requirement. First decide which invariant is local
  and which steps may remain pending; only then design the messages.
- Compare Go Order placement, Python preparation completion and TypeScript
  account credit. Identify the same command, domain fact, output port and atomic
  transaction roles despite their different language constructs.

Cancellation remains a modelling exercise. The multilingual workflow is implemented.

For extension steps and focused tooling, follow [the developer workflow](developer-workflow.md).
