import { LoyaltyDomainEvent, LoyaltySubscription } from '../generated/message-names.js';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { getEventListeners } from 'node:events';
import { setTimeout } from 'node:timers/promises';
import { brokerConnection } from './rabbitmq-connection.js';
import { consume } from './rabbitmq-consumer.js';
import { consumeQueue } from './rabbitmq-deliveries.js';
import { confirmed } from './rabbitmq-publisher.js';
import { encode } from './event-codec.js';

void test(
  'failed RabbitMQ queue setup releases the previous abort listener',
  { timeout: 5000 },
  async (t) => {
    const controller = new AbortController();
    await new Promise<void>((resolve) => {
      let failures = 0;
      const worker = consumeQueue(
        process.env.BROKER_ADMIN_URL!,
        'ref.unregistered-fixture.' + randomUUID(),
        controller.signal,
        (stage) => {
          if (stage === 'reconnect' && ++failures === 2) resolve();
        },
        async () => assert.fail('The unregistered queue should have no deliveries'),
      );
      t.after(async () => {
        controller.abort();
        await worker;
      });
    });
    // The active connection and retry delay each listen for shutdown.
    assert.equal(getEventListeners(controller.signal, 'abort').length, 2);
  },
);

void test('RabbitMQ deliveries recover from a channel-only close', { timeout: 10000 }, async (t) => {
  const url = process.env.BROKER_ADMIN_URL!;
  const publisher = await brokerConnection(url);
  const controller = new AbortController();
  let worker: Promise<void> | undefined;
  let deleteQueue: (() => Promise<unknown>) | undefined;
  t.after(async () => {
    controller.abort();
    try {
      await worker;
      await deleteQueue?.();
    } finally {
      await publisher.close();
    }
  });

  const sender = await publisher.createConfirmChannel();
  const queue = 'ref.channel-recovery-fixture.' + randomUUID();
  await sender.assertQueue(queue, { durable: false });
  deleteQueue = () => sender.deleteQueue(queue);
  await confirmed(sender, '', queue, Buffer.from('first'), {});

  const received: string[] = [];
  await new Promise<void>((resolve, reject) => {
    worker = consumeQueue(
      url,
      queue,
      controller.signal,
      (_stage, error) => reject(error),
      async (message, channel) => {
        received.push(message.content.toString());
        channel.ack(message);
        if (received.length === 1) {
          await channel.close();
          await confirmed(sender, '', queue, Buffer.from('second'), {});
        } else {
          resolve();
        }
      },
    );
  });
  assert.deepEqual(received, ['first', 'second']);
});

for (const { counter, malformed } of [
  { counter: 2147483647, malformed: true },
  ...[2147483647, -2147483648, 'invalid', 1.5, true, null].map((counter) => ({ counter, malformed: false })),
]) {
  void test(`invalid retry counter ${String(counter)} with ${malformed ? 'malformed' : 'valid'} bytes reaches quarantine`, async () => {
    const connection = await brokerConnection(process.env.BROKER_ADMIN_URL!);
    const channel = await connection.createConfirmChannel();
    // Runtime workers are stopped; retain the generated queue topology and owner credential.
    const consumer = LoyaltySubscription.ISSUE_REWARD,
      queue = 'ref.' + consumer;
    const controller = new AbortController();
    let worker: Promise<void> | undefined;
    const id = randomUUID();
    const { event, body: encoded } = encode(
      'loyalty',
      'account',
      id,
      1,
      { id: randomUUID(), target: id, name: 'test', correlation: id, input: {} },
      {
        name: LoyaltyDomainEvent.REWARD_EARNED,
        payload: { accountId: id, grantId: randomUUID(), benefit: 'coffee', validDays: 7 },
      },
    );
    const body = malformed ? Buffer.from([0]) : encoded;
    let routed = 0,
      handled = 0;
    try {
      await confirmed(channel, 'ref.loyalty.delivery', queue, body, {
        messageId: event.id,
        contentType: 'application/x-protobuf',
        type: event.name,
        appId: event.context,
        correlationId: event.correlationId,
        headers: {
          'contract-version': 1,
          'ref-attempt':
            typeof counter === 'number' && Number.isInteger(counter)
              ? { '!': 'int32', value: counter }
              : counter,
        },
      });
      worker = consume(
        process.env.LOYALTY_BROKER_URL!,
        {
          owner: 'loyalty',
          consumer,
          event: LoyaltyDomainEvent.REWARD_EARNED,
          target: () => {
            routed++;
            return id;
          },
          handle: async () => {
            handled++;
            return { aggregateId: id, version: 1, status: 'issued' };
          },
        },
        controller.signal,
      );
      const deadline = Date.now() + 5000;
      let quarantined = false;
      while (Date.now() < deadline) {
        const message = await channel.get(queue + '.dead', { noAck: false });
        if (message) {
          assert.equal(message.properties.messageId, event.id);
          assert.deepEqual(message.content, body);
          assert.ok(Number.isInteger(message.properties.headers?.['ref-attempt']));
          channel.ack(message);
          quarantined = true;
          break;
        }
        await setTimeout(50);
      }
      assert.ok(quarantined, 'Retry metadata overflow caused redelivery instead of quarantine');
      assert.equal(routed, 0, 'Invalid retry metadata reached routing');
      assert.equal(handled, 0, 'Invalid retry metadata reached a handler');
    } finally {
      controller.abort();
      await worker;
      for (const suffix of ['', '.retry', '.dead']) await channel.purgeQueue(queue + suffix);
      await connection.close();
    }
  });
}
