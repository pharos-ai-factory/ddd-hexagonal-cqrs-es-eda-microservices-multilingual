import { X509Certificate } from 'node:crypto';
import { Server, ServerCredentials, status } from '@grpc/grpc-js';
import type { handleUnaryCall, ServiceDefinition, UntypedServiceImplementation } from '@grpc/grpc-js';
import bindings from '../generated/query-grpc.json' with { type: 'json' };
import { type RabbitMQRequestRegistry } from './rabbitmq-request-registry.js';
import { identifier, validateQuery, wireType } from './request-envelope.js';
import { record } from './request-values.js';

type Method = { path: string; input: string; output: string; query: string; response: string };
const methods: Record<string, Method[]> = bindings;

/** Expose only generated unary query methods to the authenticated API workload. */
export async function listenQueries(
  address: string,
  ca: Buffer,
  cert: Buffer,
  key: Buffer,
  registries: RabbitMQRequestRegistry[],
): Promise<() => Promise<void>> {
  const server = new Server({ 'grpc.max_receive_message_length': 65536 });
  const inFlight = new Set<Promise<void>>();
  const credentials = ServerCredentials.createSsl(ca, [{ cert_chain: cert, private_key: key }], true);
  for (const registry of registries) {
    const definition: Record<string, ServiceDefinition[string]> = {};
    const handlers: UntypedServiceImplementation = {};
    for (const method of methods[registry.owner] ?? []) {
      const name = method.path.slice(method.path.lastIndexOf('/') + 1);
      const input = wireType(method.input);
      const output = wireType(method.output);
      definition[name] = {
        path: method.path,
        requestStream: false,
        responseStream: false,
        requestDeserialize: (bytes) => bytes,
        responseSerialize: (bytes: Buffer) => bytes,
        requestSerialize: (value: Buffer) => value,
        responseDeserialize: (bytes) => bytes,
      };
      const read: handleUnaryCall<Buffer, Buffer> = (call, reply) => {
        const peer = call.getAuthContext()?.sslPeerCertificate;
        if (
          !peer ||
          !new X509Certificate(peer.raw).checkHost('cafe-api', { subject: 'never', wildcards: false })
        ) {
          reply({ code: status.PERMISSION_DENIED, details: 'unrecognised query caller' });
          return;
        }
        const ids = call.metadata.get('x-request-id');
        let requestId: string;
        let body: Record<string, unknown>;
        try {
          if (ids.length !== 1) throw new Error('Expected one request identity');
          requestId = identifier(ids[0]);
          body = input.toObject(input.decode(call.request), { longs: Number, oneofs: true });
          validateQuery(body, Boolean(input.fields.id));
        } catch {
          reply({ code: status.INVALID_ARGUMENT, details: 'invalid_request' });
          return;
        }
        const work = registry
          .dispatch({
            id: requestId,
            owner: registry.owner,
            name: method.query,
            kind: 'query',
            body,
          })
          .then((result) => {
            const error = result.error as { code: string; message?: string } | undefined;
            if (error) {
              if (error.code === 'not_found') reply({ code: status.NOT_FOUND, details: error.message ?? '' });
              else reply({ code: status.UNAVAILABLE, details: 'temporarily_unavailable' });
              return;
            }
            if (!result[method.response]) {
              reply({ code: status.INTERNAL, details: 'invalid query response binding' });
              return;
            }
            reply(
              null,
              Buffer.from(output.encode(output.fromObject(record(result[method.response]))).finish()),
            );
          })
          .catch(() => reply({ code: status.UNAVAILABLE, details: 'temporarily_unavailable' }))
          .finally(() => {
            inFlight.delete(work);
          });
        inFlight.add(work);
      };
      handlers[name] = read;
    }
    server.addService(definition, handlers);
  }
  try {
    await new Promise<void>((resolve, reject) =>
      server.bindAsync(address, credentials, (error) => {
        if (error) reject(error);
        else resolve();
      }),
    );
  } catch (error) {
    server.forceShutdown();
    throw error;
  }
  return async () => {
    await new Promise<void>((resolve) => {
      const timer = setTimeout(() => server.forceShutdown(), 12000);
      server.tryShutdown(() => {
        clearTimeout(timer);
        resolve();
      });
    });
    await Promise.allSettled(inFlight);
  };
}
