# Development RabbitMQ TLS, 30 November 2026

The development broker accepts AMQP over TLS on port 5671 inside Compose.
Host clients use the existing configurable loopback port. The launcher issues
a dedicated project CA with a server certificate covering both broker addresses.
The catalogue credentials continue to authenticate and authorise each client.
See the [broker certificate guide](../development-secrets.md#rabbitmq-server-certificates).

## Executed checks

- `pnpm check --changed` and `pnpm verify` passed, including the certificate
  and URL tests, generated contract and compatibility checks, native tests and
  54 fast Gherkin scenarios.
- A disposable RabbitMQ 4.1.2 instance accepted verified connections from the
  Go Storefront adaptor, Python Operations adaptor and Node AMQP client.
  The TLS probe rejected an incorrect hostname and an untrusted certificate.
- `pnpm test:integration` passed on macOS with Colima and Docker Compose 5.8.0.
  The [transport probe](../../tests/infrastructure/broker_transport.py)
  verified the listener and all seven owner/API identities before the
  isolated publisher, consumer and recovery fixtures. The run also verified
  31 live OpenAPI operations, 12 infrastructure Gherkin scenarios and all
  three browser tests. Both disposable projects were removed.
