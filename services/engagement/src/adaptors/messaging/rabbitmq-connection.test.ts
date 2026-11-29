import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import amqp from 'amqplib';
import { brokerConnection } from './rabbitmq-connection.js';

void test('AMQPS scopes its CA to the socket and always verifies the peer', async (context) => {
  const directory = mkdtempSync(join(tmpdir(), 'cafe-broker-ca-'));
  const caFile = join(directory, 'broker CA.pem');
  writeFileSync(caFile, 'test CA bytes');
  context.after(() => rmSync(directory, { recursive: true }));
  const connect = context.mock.method(amqp, 'connect', async () => {
    throw new Error('socket test');
  });
  const address = new URL('amqps://rabbitmq/reference');
  address.searchParams.set('cacertfile', caFile);
  await assert.rejects(brokerConnection(address.href), /socket test/);
  assert.deepEqual(connect.mock.calls[0]?.arguments[1], {
    ca: Buffer.from('test CA bytes'),
    rejectUnauthorized: true,
  });
  await assert.rejects(brokerConnection('amqps://rabbitmq/reference'), /socket test/);
  assert.deepEqual(connect.mock.calls[1]?.arguments[1], { rejectUnauthorized: true });
  assert.throws(
    () => brokerConnection('amqp://rabbitmq/reference?cacertfile=ca.pem'),
    /Broker CA requires an AMQPS URL/,
  );
});
