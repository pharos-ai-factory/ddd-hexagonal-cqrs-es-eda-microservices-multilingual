import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mock, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import amqp from 'amqplib';
import { Pool } from 'pg';
import { brokerConnection } from '../adaptors/messaging/rabbitmq-connection.js';
import { PostgresContextDatabase } from '../adaptors/persistence/postgres-database.js';

const probe = '--engagement-startup-probe';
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

async function checkStartup() {
  const owners: string[] = [];
  mock.method(PostgresContextDatabase.prototype, 'verify', async function (this: PostgresContextDatabase) {
    owners.push(this.owner);
  });
  const end = mock.method(Pool.prototype, 'end');
  const intercepted = new Error('Broker connection intercepted');
  const connect = mock.method(amqp, 'connect', async () => {
    throw intercepted;
  });

  // The production factory used by broker workers must reach the observed import.
  await assert.rejects(brokerConnection(settings.LOYALTY_BROKER_URL), intercepted);
  assert.equal(connect.mock.callCount(), 1);
  connect.mock.resetCalls();

  await assert.rejects(import('./service.js'), /PEM|certificate/i);
  assert.deepEqual(owners, ['loyalty', 'communication']);
  assert.equal(end.mock.callCount(), 2);
  assert.equal(connect.mock.callCount(), 0);
}

if (process.argv[2] === probe) {
  await checkStartup();
} else {
  void test(
    'invalid query TLS material closes both owner pools before starting broker workers',
    { timeout: 20_000 },
    () => {
      // The entry point owns the environment and listeners. A bounded child isolates both.
      const env: NodeJS.ProcessEnv = { ...process.env, ...settings };
      for (const name of Object.keys(settings)) delete env[name + '_FILE'];
      execFileSync(
        process.execPath,
        [
          '--enable-source-maps',
          '--import',
          import.meta.resolve('tsx'),
          fileURLToPath(import.meta.url),
          probe,
        ],
        { env, timeout: 10_000, killSignal: 'SIGKILL' },
      );
    },
  );
}
