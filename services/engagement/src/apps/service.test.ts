import assert from 'node:assert/strict';
import { test } from 'node:test';
import amqp from 'amqplib';
import { Pool } from 'pg';
import { PostgresContextDatabase } from '../adaptors/persistence/postgres-database.js';

void test('invalid query TLS material closes both owner pools before starting broker workers', async (t) => {
  const settings = {
    APP_ENV: 'development',
    LOYALTY_DATABASE_URL: 'postgresql://127.0.0.1:1/cafe_loyalty',
    COMMUNICATION_DATABASE_URL: 'postgresql://127.0.0.1:1/cafe_communication',
    DELIVERY_URL: 'https://provider.invalid',
    DELIVERY_KEY: 'test-value',
    API_KEY: 'test-api-key-'.repeat(3),
    LOYALTY_BROKER_URL: 'amqps://broker.invalid/reference',
    COMMUNICATION_BROKER_URL: 'amqps://broker.invalid/reference',
    REALTIME_GATEWAY_URL: 'https://realtime.invalid',
    LOYALTY_REALTIME_KEY: 'test-value',
    COMMUNICATION_REALTIME_KEY: 'test-value',
    QUERY_GRPC_LISTEN_ADDR: '127.0.0.1:0',
    QUERY_GRPC_CA: 'invalid test PEM',
    QUERY_GRPC_CERT: 'invalid test PEM',
    QUERY_GRPC_KEY: 'invalid test PEM',
  };
  const previous = new Map<string, string | undefined>();
  for (const [name, value] of Object.entries(settings)) {
    previous.set(name, process.env[name]);
    previous.set(name + '_FILE', process.env[name + '_FILE']);
    process.env[name] = value;
    delete process.env[name + '_FILE'];
  }
  t.after(() => {
    for (const [name, value] of previous) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  });

  const owners: string[] = [];
  t.mock.method(PostgresContextDatabase.prototype, 'verify', async function (this: PostgresContextDatabase) {
    owners.push(this.owner);
  });
  const end = t.mock.method(Pool.prototype, 'end');
  const connect = t.mock.method(amqp, 'connect', async () => {
    throw new Error('Unexpected worker startup');
  });

  await assert.rejects(import('./service.js'), /PEM|certificate/i);
  assert.deepEqual(owners, ['loyalty', 'communication']);
  assert.equal(end.mock.callCount(), 2);
  assert.equal(connect.mock.callCount(), 0);
});
