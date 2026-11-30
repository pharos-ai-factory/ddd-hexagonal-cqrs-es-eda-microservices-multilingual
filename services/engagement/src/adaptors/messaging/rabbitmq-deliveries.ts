import type { ConfirmChannel, ConsumeMessage } from 'amqplib';

import { pause } from '../../foundation/abortable-delay.js';
import { brokerConnection } from './rabbitmq-connection.js';

type Stage = 'connection' | 'channel' | 'delivery' | 'reconnect';

/** Run one RabbitMQ delivery queue with a confirm channel and drain it before reconnecting. */
export async function consumeQueue(
  url: string,
  queue: string,
  signal: AbortSignal,
  report: (stage: Stage, error: unknown) => void,
  handle: (message: ConsumeMessage, channel: ConfirmChannel) => Promise<void>,
) {
  while (!signal.aborted) {
    const inFlight = new Set<Promise<void>>();
    let connection: Awaited<ReturnType<typeof brokerConnection>> | undefined;
    let closeOnAbort: (() => void) | undefined;
    try {
      const current = await brokerConnection(url);
      connection = current;
      current.on('error', (error) => report('connection', error));
      const closed = new Promise<void>((resolve) => current.once('close', resolve));
      const close = () => {
        void current.close().catch(() => {});
      };
      closeOnAbort = close;
      signal.addEventListener('abort', close, { once: true });
      if (signal.aborted) {
        close();
        return;
      }

      const channel = await current.createConfirmChannel();
      channel.on('error', (error) => report('channel', error));
      const channelClosed = new Promise<void>((resolve) => channel.once('close', resolve));
      await channel.prefetch(1);
      await channel.consume(
        queue,
        (message) => {
          if (!message) {
            close();
            return;
          }
          const work = Promise.resolve()
            .then(() => handle(message, channel))
            .catch((error) => {
              report('delivery', error);
              close();
            });
          inFlight.add(work);
          void work.finally(() => inFlight.delete(work));
        },
        { noAck: false },
      );
      await Promise.race([closed, channelClosed]);
    } catch (error) {
      if (!signal.aborted) {
        report('reconnect', error);
        await pause(signal, 1000);
      }
    } finally {
      if (closeOnAbort) signal.removeEventListener('abort', closeOnAbort);
      await Promise.allSettled(inFlight);
      await connection?.close().catch(() => {});
    }
  }
}
