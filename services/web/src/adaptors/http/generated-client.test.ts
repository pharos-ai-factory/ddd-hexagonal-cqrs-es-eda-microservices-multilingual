import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  MutationObserver,
  QueryClient,
  type FetchQueryOptions,
  type MutationObserverOptions,
} from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import * as api from '../generated/http';
import { defineFixture, defineFixtures, respond } from '../generated/http/index.fixtures';
import { operations, type OperationName } from '../generated/http/operations';

type Reply = { status: number; data: unknown; headers: Headers };
type FetchOptions = { fetch: RequestInit };
type Invocation = {
  invoke: (client: QueryClient, fetch: RequestInit) => Promise<Reply>;
  search?: Record<string, string>;
  body?: unknown;
  expectedVersion?: string;
};

const resourceId = '10000000-0000-4000-8000-000000000001';
const otherResourceId = '20000000-0000-4000-8000-000000000002';
const commandId = '30000000-0000-4000-8000-000000000003';
const correlationId = '40000000-0000-4000-8000-000000000004';
const search = { cursor: 'next/value+1', limit: 2 };
const origin = 'http://cafe.example';

function query<Result extends Reply, Failure>(
  getOptions: (options: FetchOptions) => FetchQueryOptions<Result, Failure>,
  expectedQuery?: typeof search,
): Invocation {
  return {
    invoke: (client, fetch) => client.fetchQuery(getOptions({ fetch })),
    ...(expectedQuery
      ? { search: { cursor: expectedQuery.cursor, limit: String(expectedQuery.limit) } }
      : {}),
  };
}

function mutation<Result extends Reply, Failure, Variables>(
  getOptions: (options: FetchOptions) => MutationObserverOptions<Result, Failure, Variables>,
  variables: Variables,
  body?: unknown,
  expectedVersion?: string,
): Invocation {
  return {
    invoke: (client, fetch) => new MutationObserver(client, getOptions({ fetch })).mutate(variables),
    ...(body === undefined ? {} : { body }),
    ...(expectedVersion === undefined ? {} : { expectedVersion }),
  };
}

type CommandVariables<Body> = {
  id: string;
  data: Body;
  headers: { 'Idempotency-Key': string; 'If-Match': string; 'X-Correlation-ID': string };
};

function command<Result extends Reply, Failure, Body>(
  getOptions: (options: FetchOptions) => MutationObserverOptions<Result, Failure, CommandVariables<Body>>,
  data: NoInfer<Body>,
  expectedVersion: string,
): Invocation {
  return mutation(
    getOptions,
    {
      id: resourceId,
      data,
      headers: {
        'Idempotency-Key': commandId,
        'If-Match': expectedVersion,
        'X-Correlation-ID': correlationId,
      },
    },
    data,
    expectedVersion,
  );
}

const credentials = { password: 'example-local-password' };
const orderLine = { lineId: otherResourceId, editionId: resourceId, offerCode: 'FLAT_WHITE', quantity: 2 };
const cases = {
  apiDiagnostics: query(api.getApiDiagnosticsQueryOptions),
  apiHealth: query(api.getApiHealthQueryOptions),
  session: query(api.getSessionQueryOptions),
  login: mutation(api.getLoginMutationOptions, { data: credentials }, credentials),
  logout: mutation(api.getLogoutMutationOptions, undefined),
  realtimeConnect: mutation(api.getRealtimeConnectMutationOptions, { data: {} }, {}),
  realtimeRefresh: mutation(api.getRealtimeRefreshMutationOptions, { data: {} }, {}),
  createDrink: command(api.getCreateDrinkMutationOptions, { name: 'Earl Grey' }, '0'),
  reviseDrink: command(api.getReviseDrinkMutationOptions, { name: 'Iced Earl Grey' }, '1'),
  publishDrink: command(api.getPublishDrinkMutationOptions, {}, '2'),
  createEdition: command(api.getCreateEditionMutationOptions, { currency: 'GBP' }, '0'),
  addOffer: command(
    api.getAddOfferMutationOptions,
    { code: 'FLAT_WHITE', drinkId: otherResourceId, drinkRevision: 1, minor: 350 },
    '1',
  ),
  changePrice: command(api.getChangePriceMutationOptions, { code: 'FLAT_WHITE', minor: 395 }, '2'),
  publishEdition: command(api.getPublishEditionMutationOptions, {}, '3'),
  createOrder: command(
    api.getCreateOrderMutationOptions,
    { customerId: otherResourceId, editionId: resourceId },
    '0',
  ),
  addLine: command(api.getAddLineMutationOptions, orderLine, '1'),
  changeQuantity: command(
    api.getChangeQuantityMutationOptions,
    { lineId: otherResourceId, quantity: 3 },
    '2',
  ),
  placeOrder: command(api.getPlaceOrderMutationOptions, {}, '3'),
  startPreparation: command(api.getStartPreparationMutationOptions, {}, '1'),
  completePreparation: command(api.getCompletePreparationMutationOptions, {}, '2'),
  collectOrder: command(api.getCollectOrderMutationOptions, { code: 'SEVEN7' }, '1'),
  redeemReward: command(api.getRedeemRewardMutationOptions, { orderId: otherResourceId }, '1'),
  listDrinks: query((options) => api.getListDrinksQueryOptions(search, options), search),
  getDrink: query((options) => api.getGetDrinkQueryOptions(resourceId, options)),
  listEditions: query((options) => api.getListEditionsQueryOptions(search, options), search),
  getEdition: query((options) => api.getGetEditionQueryOptions(resourceId, options)),
  listOrders: query((options) => api.getListOrdersQueryOptions(search, options), search),
  getOrder: query((options) => api.getGetOrderQueryOptions(resourceId, options)),
  listTickets: query((options) => api.getListTicketsQueryOptions(search, options), search),
  getTicket: query((options) => api.getGetTicketQueryOptions(resourceId, options)),
  listPickups: query((options) => api.getListPickupsQueryOptions(search, options), search),
  getPickup: query((options) => api.getGetPickupQueryOptions(resourceId, options)),
  listAccounts: query((options) => api.getListAccountsQueryOptions(search, options), search),
  getAccount: query((options) => api.getGetAccountQueryOptions(resourceId, options)),
  listRewards: query((options) => api.getListRewardsQueryOptions(search, options), search),
  getReward: query((options) => api.getGetRewardQueryOptions(resourceId, options)),
  listNotifications: query((options) => api.getListNotificationsQueryOptions(search, options), search),
  getNotification: query((options) => api.getGetNotificationQueryOptions(resourceId, options)),
} satisfies Record<OperationName, Invocation>;

type PublishedOperation = { operationId: OperationName; responses: Record<string, object> };
type PublishedPaths = Record<string, Partial<Record<'get' | 'post', PublishedOperation>>>;

function wireContracts() {
  const path = new URL('../../../../api/adaptors/openapi/generated/api.openapi.json', import.meta.url);
  const specification = JSON.parse(readFileSync(path, 'utf8')) as { paths: PublishedPaths };
  return new Map(
    Object.entries(specification.paths).flatMap(([path, methods]) =>
      (['get', 'post'] as const).flatMap((method) => {
        const operation = methods[method];
        if (!operation) return [];
        return [
          [
            operation.operationId,
            { method: method.toUpperCase(), path, statuses: Object.keys(operation.responses).map(Number) },
          ] as const,
        ];
      }),
    ),
  );
}

const page = defineFixture(
  'listDrinks',
  respond(200, { items: [], nextCursor: null }, { 'X-Fixture-Variant': 'paged' }),
  { query: search },
);
const conflict = {
  status: 409,
  body: { code: 'expected_version' },
  headers: { 'X-Current-Version': '1' },
};
const conflictingDrink = defineFixture('createDrink', ({ params, body }) => {
  assert.equal(params.id, resourceId);
  assert.deepEqual(body, { name: 'Earl Grey' });
  return respond(conflict.status, conflict.body, conflict.headers);
});

void test('generated TanStack bindings send each published operation through the HTTP boundary', async (t) => {
  const names = (Object.keys(cases) as OperationName[]).toSorted();
  const contracts = wireContracts();
  assert.deepEqual(names, Object.keys(operations).toSorted());
  assert.deepEqual(names, [...contracts.keys()].toSorted());
  assert.deepEqual(
    Object.keys(api)
      .filter(
        (name) => /^get\w+(Query|Mutation)Options$/.test(name) && !name.endsWith('InfiniteQueryOptions'),
      )
      .toSorted(),
    names
      .map((name) => {
        const kind = contracts.get(name)?.method === 'GET' ? 'Query' : 'Mutation';
        return `get${name[0]!.toUpperCase()}${name.slice(1)}${kind}Options`;
      })
      .toSorted(),
  );
  const fixtures = defineFixtures([...names.map((operation) => defineFixture(operation)), page], {
    seed: 17,
  });
  const conflictFixtures = fixtures.extend([conflictingDrink]);
  const server = setupServer(http.all('*', () => HttpResponse.error()));
  server.listen();
  t.after(() => server.close());

  for (const name of names) {
    await t.test(name, async (t) => {
      const invocation: Invocation = cases[name];
      const contract = contracts.get(name);
      assert.ok(contract);
      const metadata = operations[name];
      assert.equal(metadata.path, contract.path);
      assert.equal(metadata.method, contract.method);
      const path = contract.path.replace('{id}', resourceId);
      const responseTag = 'operation-' + name;
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      t.after(() => client.clear());

      const fetch = globalThis.fetch;
      let conflictResponse: Response | undefined;
      t.mock.method(globalThis, 'fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
        const response = await fetch(input instanceof Request ? input : new URL(input, origin), init);
        if (name === 'createDrink' && response.status === conflict.status)
          conflictResponse = response.clone();
        return response;
      });
      const requests: Request[] = [];
      let success: { status: number; body: unknown } | undefined;
      let reject = false;
      const expectedStatus =
        name === 'createDrink'
          ? conflict.status
          : contract.statuses.find((status) => status === 503 || status === 403);
      const failure = expectedStatus === 503 ? { code: 'unavailable' } : { code: 'denied' };
      server.use(
        http.all(origin + '/*', async ({ request }) => {
          requests.push(request.clone());
          const text = await request.text();
          const input = {
            method: request.method,
            url: request.url,
            body: text ? (JSON.parse(text) as unknown) : undefined,
          };
          const reply = (reject ? conflictFixtures : fixtures).reply(input);
          if (!reply) return new HttpResponse(null, { status: 404 });
          if (!reject) success = reply;
          const result =
            reject && name !== 'createDrink' && expectedStatus !== undefined
              ? { status: expectedStatus, body: failure }
              : reply;
          return new HttpResponse(JSON.stringify(result.body), {
            status: result.status,
            headers: { 'Content-Type': 'application/json', 'X-Response-Tag': responseTag, ...reply.headers },
          });
        }),
      );
      t.after(() => server.resetHandlers());

      const options = { headers: new Headers({ 'X-Request-Tag': name }) };
      const reply = await invocation.invoke(client, options);
      assert.ok(success);
      assert.ok(contract.statuses.includes(success.status));
      assert.equal(reply.status, success.status);
      assert.equal(reply.headers.get('X-Response-Tag'), responseTag);
      assert.deepEqual(reply.data, success.body);
      if (name === 'listDrinks') {
        assert.equal(reply.headers.get('X-Fixture-Variant'), 'paged');
        assert.deepEqual(reply.data, { items: [], nextCursor: null });
      }
      assert.equal(requests.length, 1);
      const [request] = requests;
      assert.ok(request);
      const url = new URL(request.url);
      assert.equal(url.pathname, path);
      assert.deepEqual(Object.fromEntries(url.searchParams), invocation.search ?? {});
      assert.equal(request.method, contract.method);
      assert.equal(request.headers.get('X-Request-Tag'), name);
      if (invocation.body !== undefined) {
        assert.equal(request.headers.get('Content-Type'), 'application/json');
        assert.deepEqual(await request.json(), invocation.body);
      } else {
        assert.equal(await request.text(), '');
      }
      const version = invocation.expectedVersion;
      assert.equal(request.headers.get('Idempotency-Key'), version === undefined ? null : commandId);
      assert.equal(request.headers.get('If-Match'), version ?? null);
      assert.equal(request.headers.get('X-Correlation-ID'), version === undefined ? null : correlationId);

      if (expectedStatus === undefined) return;
      assert.ok(contract.statuses.includes(expectedStatus));
      reject = true;
      const errorBody = name === 'createDrink' ? conflict.body : failure;
      await assert.rejects(invocation.invoke(client, options), (error: unknown) => {
        assert.ok(error instanceof Error);
        assert.ok('status' in error && 'info' in error);
        assert.equal(error.status, expectedStatus);
        assert.deepEqual(error.info, errorBody);
        return true;
      });
      assert.equal(requests.length, 2);
      if (name === 'createDrink') {
        const response = conflictResponse;
        assert.ok(response);
        assert.equal(response.status, conflict.status);
        assert.deepEqual(await response.json(), conflict.body);
        assert.equal(response.headers.get('X-Current-Version'), '1');
      }
    });
  }
});

void test('generated fixtures distinguish paged reads and preserve exact command rejections', () => {
  const normal = defineFixtures({ listDrinks: [] });
  const fixtures = normal.extend([page, conflictingDrink]);

  const paged = '/api/v1/menu/drinks?cursor=next%2Fvalue%2B1&limit=2';
  assert.equal(page.url(), paged);
  assert.equal(fixtures.reply({ method: 'GET', url: paged })?.key, page.key);
  assert.equal(
    fixtures.reply({ method: 'GET', url: '/api/v1/menu/drinks?limit=2&cursor=next%2Fvalue%2B1' })?.key,
    page.key,
  );
  assert.equal(
    fixtures.reply({ method: 'GET', url: '/api/v1/menu/drinks?limit=4' })?.key,
    'GET /api/v1/menu/drinks',
  );
  const request = {
    method: 'POST',
    url: conflictingDrink.url({ id: resourceId }),
    body: { name: 'Earl Grey' },
  };
  assert.equal(conflictingDrink.matches(request), true);
  assert.equal(conflictingDrink.matches({ ...request, method: 'GET' }), false);
  const reply = fixtures.reply(request);
  assert.deepEqual(reply && { status: reply.status, body: reply.body, headers: reply.headers }, conflict);
});
