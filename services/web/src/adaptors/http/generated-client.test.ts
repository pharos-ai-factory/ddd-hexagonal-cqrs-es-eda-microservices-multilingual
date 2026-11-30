import assert from 'node:assert/strict';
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

void test('generated TanStack bindings send each published operation through the HTTP boundary', async (t) => {
  const names = Object.keys(cases) as OperationName[];
  const fixtures = defineFixtures(
    names.map((operation) => defineFixture(operation)),
    { seed: 17 },
  );
  const server = setupServer(http.all('*', () => HttpResponse.error()));
  server.listen();
  t.after(() => server.close());

  for (const name of names) {
    await t.test(name, async (t) => {
      const invocation: Invocation = cases[name];
      const metadata = operations[name];
      const path = metadata.path.replace('{id}', resourceId);
      const responseTag = 'operation-' + name;
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      t.after(() => client.clear());

      const fetch = globalThis.fetch;
      t.mock.method(globalThis, 'fetch', (input: string, init?: RequestInit) =>
        fetch(new URL(input, origin), init),
      );
      const requests: Request[] = [];
      let responseBody: unknown;
      let rejected = false;
      const busy = { code: 'unavailable', message: 'Try again later' };
      server.use(
        http.all(origin + '/*', async ({ request }) => {
          requests.push(request.clone());
          const text = await request.text();
          const body: unknown = text ? JSON.parse(text) : undefined;
          const reply = fixtures.reply({ method: request.method, url: request.url, body });
          if (!reply) return new HttpResponse(null, { status: 404 });
          responseBody = reply.body;
          const status = rejected ? (metadata.tag === 'realtime' ? 403 : 503) : reply.status;
          return new HttpResponse(JSON.stringify(rejected ? busy : reply.body), {
            status,
            headers: { 'Content-Type': 'application/json', 'X-Response-Tag': responseTag },
          });
        }),
      );
      t.after(() => server.resetHandlers());

      const options = { headers: new Headers({ 'X-Request-Tag': name }) };
      const reply = await invocation.invoke(client, options);
      assert.equal(reply.status, 200);
      assert.equal(reply.headers.get('X-Response-Tag'), responseTag);
      assert.deepEqual(reply.data, responseBody);
      assert.equal(requests.length, 1);
      const [request] = requests;
      assert.ok(request);
      const url = new URL(request.url);
      assert.equal(url.pathname, path);
      assert.deepEqual(Object.fromEntries(url.searchParams), invocation.search ?? {});
      assert.equal(request.method, metadata.method);
      assert.equal(request.headers.get('X-Request-Tag'), name);
      if (invocation.body !== undefined) {
        assert.equal(request.headers.get('Content-Type'), 'application/json');
        assert.deepEqual(await request.json(), invocation.body);
      } else {
        assert.equal(await request.text(), '');
      }
      if (invocation.expectedVersion !== undefined) {
        assert.equal(request.headers.get('Idempotency-Key'), commandId);
        assert.equal(request.headers.get('If-Match'), invocation.expectedVersion);
        assert.equal(request.headers.get('X-Correlation-ID'), correlationId);
      }

      rejected = true;
      const expectedStatus = metadata.tag === 'realtime' ? 403 : 503;
      await assert.rejects(invocation.invoke(client, options), { status: expectedStatus, info: busy });
      assert.equal(requests.length, 2);
    });
  }
});

void test('generated fixtures distinguish paged reads and preserve exact command rejections', () => {
  const page = defineFixture('listDrinks', [], { query: { limit: 2, cursor: 'next/value+1' } });
  const conflictingDrink = defineFixture('createDrink', ({ params, body }) => {
    assert.equal(params.id, resourceId);
    assert.deepEqual(body, { name: 'Earl Grey' });
    return respond(409, { code: 'expected_version' }, { 'X-Current-Version': '1' });
  });
  const normal = defineFixtures({ listDrinks: [] });
  const fixtures = normal.extend([page, conflictingDrink]);

  assert.equal(page.url(), '/api/v1/menu/drinks?limit=2&cursor=next%2Fvalue%2B1');
  assert.equal(fixtures.reply({ method: 'GET', url: page.url() })?.key, page.key);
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
  assert.deepEqual(reply && { status: reply.status, body: reply.body, headers: reply.headers }, {
    status: 409,
    body: { code: 'expected_version' },
    headers: { 'X-Current-Version': '1' },
  });
});
