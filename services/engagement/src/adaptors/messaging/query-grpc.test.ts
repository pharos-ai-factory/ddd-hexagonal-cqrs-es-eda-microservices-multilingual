import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { test, type TestContext } from 'node:test';
import { setImmediate, setTimeout } from 'node:timers/promises';
import { connect as connectTLS, type ConnectionOptions } from 'node:tls';
import { fileURLToPath } from 'node:url';
import { Client, credentials, Metadata, Server, status } from '@grpc/grpc-js';
import bindings from '../generated/query-grpc.json' with { type: 'json' };
import { LoyaltyQuery } from '../generated/request-names.js';
import { getNotification } from '../../contexts/communication/adaptors/messaging/notification-query-mapping.js';
import { registerGetNotification } from '../../contexts/communication/adaptors/messaging/generated/response-payloads.js';
import { getAccount, listAccounts } from '../../contexts/loyalty/adaptors/messaging/account-query-mapping.js';
import {
  registerGetAccount,
  registerListAccounts,
} from '../../contexts/loyalty/adaptors/messaging/generated/response-payloads.js';
import type { GetAccountResponse } from '../../contracts/requests/generated/loyalty-responses.js';
import { listenQueries } from './query-grpc.js';
import { RabbitMQRequestRegistry } from './rabbitmq-request-registry.js';
import { wireType } from './request-envelope.js';

const id = '00000000-0000-4000-8000-000000000001';
const requestId = '00000000-0000-4000-8000-000000000002';
const testTimeout = { timeout: 20_000 };
const account = { exists: true, version: 7, state: { id, stampBalance: 1, collections: 4, grantsEarned: 1 } };
const binding = (name: string) => {
  const method = [...bindings.loyalty, ...bindings.communication].find((item) => item.query === name);
  assert.ok(method, 'Expected generated gRPC method ' + name);
  return method;
};
const accountMethod = binding('getAccount');
const listMethod = binding('listAccounts');
const notificationMethod = binding('getNotification');
const scripts = fileURLToPath(new URL('../../../../../scripts/', import.meta.url));
const pem = JSON.parse(
  execFileSync(
    'python3',
    [
      '-I',
      '-B',
      '-c',
      [
        'import json, sys',
        'from pathlib import Path',
        'from tempfile import TemporaryDirectory',
        'sys.path.insert(0, sys.argv[1])',
        'from query_tls import issue, issue_leaf',
        'with TemporaryDirectory() as directory:',
        '    target = Path(directory)',
        '    values = issue(target)',
        '    values["OTHER_CERT"], values["OTHER_KEY"] = issue_leaf(',
        '        target, target / "ca.key", target / "ca.pem", "another-client", "client", "DNS:another-client")',
        '    print(json.dumps(values))',
      ].join('\n'),
      scripts,
    ],
    { encoding: 'utf8', timeout: 15_000, killSignal: 'SIGKILL' },
  ),
) as Record<string, string>;
const ca = Buffer.from(pem.QUERY_GRPC_CA!);
const cert = Buffer.from(pem.ENGAGEMENT_QUERY_GRPC_CERT!);
const key = Buffer.from(pem.ENGAGEMENT_QUERY_GRPC_KEY!);
const apiCredential = {
  key: Buffer.from(pem.API_QUERY_GRPC_KEY!),
  cert: Buffer.from(pem.API_QUERY_GRPC_CERT!),
};

async function bounded<T>(work: Promise<T>, message: string): Promise<T> {
  const timer = new AbortController();
  try {
    return await Promise.race([
      work,
      setTimeout(5000, undefined, { signal: timer.signal }).then(() => {
        throw new Error(message);
      }),
    ]);
  } finally {
    timer.abort();
  }
}

async function fixture(t: TestContext, registries: RabbitMQRequestRegistry[]) {
  let port = 0;
  const servers = new Set<Server>();
  const clients: Client[] = [];
  // eslint-disable-next-line @typescript-eslint/unbound-method -- The spy supplies the server receiver.
  const bindAsync = Server.prototype.bindAsync;
  // The default Node test isolation keeps this spy within the test file's process.
  t.mock.method(
    Server.prototype,
    'bindAsync',
    function (this: Server, ...[address, ssl, callback]: Parameters<Server['bindAsync']>) {
      servers.add(this);
      bindAsync.call(this, address, ssl, (error, boundPort) => {
        if (!error) port = boundPort;
        callback(error, boundPort);
      });
    },
  );
  const listener = bounded(
    listenQueries('127.0.0.1:0', ca, cert, key, registries),
    'Query listener did not bind',
  );
  let shutdown: Promise<void> | undefined;
  const stop = () =>
    (shutdown ??= listener.then(
      (close) => close(),
      () => {},
    ));
  t.after(async () => {
    for (const client of clients) client.close();
    try {
      await bounded(stop(), 'Query listener teardown timed out');
    } finally {
      for (const server of servers) server.forceShutdown();
    }
  });
  await listener;
  assert.ok(port > 0, 'Expected the actual bound port from gRPC');
  const address = '127.0.0.1:' + port;
  function dial(who: 'api' | 'other' = 'api') {
    const options = { 'grpc.ssl_target_name_override': 'engagement', 'grpc.default_authority': 'engagement' };
    const tls = {
      api: credentials.createSsl(ca, apiCredential.key, apiCredential.cert),
      other: credentials.createSsl(ca, Buffer.from(pem.OTHER_KEY!), Buffer.from(pem.OTHER_CERT!)),
    };
    const client = new Client(address, tls[who], options);
    clients.push(client);
    return client;
  }
  return { address, dial, port, stop };
}

async function handshake(port: number, identity?: Pick<ConnectionOptions, 'cert' | 'key'>) {
  const socket = connectTLS({
    host: '127.0.0.1',
    port,
    servername: 'engagement',
    ca,
    ALPNProtocols: ['h2'],
    // TLS 1.2 reports a missing client certificate before the client emits secureConnect.
    minVersion: 'TLSv1.2',
    maxVersion: 'TLSv1.2',
    ...identity,
  });
  try {
    await bounded(once(socket, 'secureConnect'), 'Expected the TLS handshake to settle');
    assert.equal(socket.authorized, true);
  } finally {
    socket.destroy();
  }
}

function invoke(client: Client, path: string, body: Buffer, ids = [requestId]): Promise<Buffer> {
  const metadata = new Metadata();
  for (const value of ids) metadata.add('x-request-id', value);
  return new Promise((resolve, reject) => {
    client.makeUnaryRequest<Buffer, Buffer>(
      path,
      (value) => value,
      (value) => value,
      body,
      metadata,
      { deadline: Date.now() + 5000 },
      (error, response) => {
        if (error) reject(error);
        else if (response) resolve(response);
        else reject(new Error('Missing gRPC response'));
      },
    );
  });
}

function request(method: ReturnType<typeof binding>, body: object) {
  const input = wireType(method.input);
  return Buffer.from(input.encode(input.fromObject(body)).finish());
}

function response(method: ReturnType<typeof binding>, body: Buffer): unknown {
  const output = wireType(method.output);
  return output.toObject(output.decode(body), { longs: Number });
}

void test('authenticated queries dispatch via both generated owner registries', testTimeout, async (t) => {
  const loyalty = new RabbitMQRequestRegistry('loyalty');
  const communication = new RabbitMQRequestRegistry('communication');
  let calls = 0;
  registerGetAccount(loyalty, getAccount, {
    async execute(query) {
      assert.deepEqual(query, { id });
      calls++;
      return { account };
    },
  });
  registerListAccounts(loyalty, listAccounts, {
    async execute(query) {
      assert.deepEqual(query, { page: { limit: 2, after: id } });
      calls++;
      return { accounts: { items: [account], paged: true, nextId: id } };
    },
  });
  registerGetNotification(communication, getNotification, {
    async execute(query) {
      assert.deepEqual(query, { id });
      calls++;
      return { error: { code: 'not_found', message: 'notification not found' } };
    },
  });
  const { address, dial, port } = await fixture(t, [loyalty, communication]);
  const client = dial();
  const item = request(accountMethod, { id });
  assert.deepEqual(response(accountMethod, await invoke(client, accountMethod.path, item)), account);
  assert.deepEqual(
    response(
      listMethod,
      await invoke(client, listMethod.path, request(listMethod, { page: { limit: 2, after: id } })),
    ),
    { items: [account], paged: true, nextId: id },
  );
  await assert.rejects(invoke(client, notificationMethod.path, request(notificationMethod, { id })), {
    code: status.NOT_FOUND,
    details: 'notification not found',
  });
  for (const ids of [[], [requestId, requestId], ['invalid-request-id']]) {
    await assert.rejects(invoke(client, accountMethod.path, item, ids), { code: status.INVALID_ARGUMENT });
  }
  for (const body of [request(accountMethod, {}), Buffer.from([0xff])]) {
    await assert.rejects(invoke(client, accountMethod.path, body), { code: status.INVALID_ARGUMENT });
  }
  await assert.rejects(invoke(client, listMethod.path, request(listMethod, { page: { limit: 101 } })), {
    code: status.INVALID_ARGUMENT,
  });
  await assert.rejects(invoke(client, accountMethod.path.replace('GetAccount', 'RedeemReward'), item), {
    code: status.UNIMPLEMENTED,
  });
  await assert.rejects(invoke(dial('other'), accountMethod.path, item), { code: status.PERMISSION_DENIED });
  await handshake(port, apiCredential);
  await assert.rejects(handshake(port), { message: /alert handshake failure/i });
  assert.equal(calls, 3);
  await bounded(
    listenQueries(address, ca, cert, key, [loyalty]).then(
      async (closeDuplicate) => {
        await bounded(closeDuplicate(), 'Duplicate listener did not close');
        assert.fail('A second query listener bound to the occupied address');
      },
      (error: unknown) => {
        assert.ok(error instanceof Error);
        assert.match(error.message, /bind|already in use/i);
      },
    ),
    'Duplicate query listener bind did not settle',
  );
});

void test(
  'owner failures remain retryable and missing response bindings fail closed',
  testTimeout,
  async (t) => {
    const loyalty = new RabbitMQRequestRegistry('loyalty');
    registerGetAccount(loyalty, getAccount, {
      async execute() {
        throw new Error('private storage detail');
      },
    });
    loyalty.query(LoyaltyQuery.LIST_ACCOUNTS, listAccounts, { execute: async () => ({}) }, () => ({}));
    const { dial } = await fixture(t, [loyalty]);
    const client = dial();
    await assert.rejects(invoke(client, accountMethod.path, request(accountMethod, { id })), {
      code: status.UNAVAILABLE,
      details: 'temporarily_unavailable',
    });
    await assert.rejects(invoke(client, listMethod.path, request(listMethod, {})), { code: status.INTERNAL });
    const unregistered = binding('getReward');
    await assert.rejects(invoke(client, unregistered.path, request(unregistered, { id })), {
      code: status.UNAVAILABLE,
      details: 'temporarily_unavailable',
    });
  },
);

void test('shutdown drains an in-flight owner query', testTimeout, async (t) => {
  const loyalty = new RabbitMQRequestRegistry('loyalty');
  let start!: () => void;
  let finish!: (result: GetAccountResponse) => void;
  const started = new Promise<void>((resolve) => {
    start = resolve;
  });
  const result = new Promise<GetAccountResponse>((resolve) => {
    finish = resolve;
  });
  registerGetAccount(loyalty, getAccount, {
    async execute() {
      start();
      return result;
    },
  });
  const { dial, stop } = await fixture(t, [loyalty]);
  const query = invoke(dial(), accountMethod.path, request(accountMethod, { id }));
  await Promise.race([started, query.then(() => assert.fail('Query completed before its handler'))]);
  const shutdown = stop();
  let stopped = false;
  void shutdown.then(() => {
    stopped = true;
  });
  try {
    await setImmediate();
    assert.equal(stopped, false);
  } finally {
    finish({ account });
  }
  assert.deepEqual(response(accountMethod, await query), account);
  await bounded(shutdown, 'Query listener did not drain');
});
