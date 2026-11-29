import { readFileSync } from 'node:fs';
import amqp from 'amqplib';

/** Scope the broker CA to the AMQP socket and keep peer verification enabled. */
export function brokerConnection(url: string) {
  const address = new URL(url);
  const caFiles = address.searchParams.getAll('cacertfile');
  const caFile = caFiles[0];
  if (caFiles.length && (address.protocol !== 'amqps:' || caFiles.length !== 1 || !caFile)) {
    throw new Error('Broker CA requires an AMQPS URL and exactly one certificate file');
  }
  return amqp.connect(
    url,
    caFile ? { ca: readFileSync(caFile), rejectUnauthorized: true } : { rejectUnauthorized: true },
  );
}
