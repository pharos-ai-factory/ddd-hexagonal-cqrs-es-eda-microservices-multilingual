import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  InfiniteQueryObserver,
  QueryClient,
  QueryClientProvider,
  type InfiniteData,
  type InfiniteQueryObserverOptions,
  type QueryKey,
} from '@tanstack/react-query';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import * as api from '../generated/http';
import { operations } from '../generated/http/operations';
import type { ListOperation } from './operation-client';

type Reply = { data: unknown; status: number; headers: Headers };
type Params = { limit?: number; cursor?: string };
type Cursor = string | undefined;
type Pages<Result> = InfiniteData<Result, Cursor>;
type ReadResult<Result> = { queryKey: QueryKey; data: Pages<Result> | undefined };
type CacheUpdate<Result> = (previous: Pages<Result> | undefined) => Pages<Result> | undefined;
type PageOptions<Result> = {
  query: {
    initialPageParam: Cursor;
    getNextPageParam: (page: Result) => Cursor;
  };
};

const params: Params = { limit: 2 };
const next = 'next/page+2';

function nextCursor(page: Reply): Cursor {
  const result = page.data;
  if (!result || typeof result !== 'object' || !('nextCursor' in result)) return undefined;
  return typeof result.nextCursor === 'string' ? result.nextCursor : undefined;
}

function paginatedBinding<Result extends Reply, Failure>(
  getOptions: (
    params: Params,
    options: PageOptions<Result>,
  ) => InfiniteQueryObserverOptions<Result, Failure, Pages<Result>, QueryKey, Cursor>,
  useList: (params: Params, options: PageOptions<Result>) => ReadResult<Result>,
  useGetCached: () => (params?: Params) => Pages<Result> | undefined,
  useSetCached: () => (params: Params, update: CacheUpdate<Result>) => void,
): (client: QueryClient) => Promise<void> {
  return async (client) => {
    const options = { query: { initialPageParam: undefined, getNextPageParam: nextCursor } };
    const main = getOptions(params, options);
    const observer = new InfiniteQueryObserver(client, main);
    const first = await observer.refetch();
    assert.equal(first.error, null);
    assert.equal(observer.getCurrentResult().hasNextPage, true);
    assert.deepEqual(
      first.data?.pages.map(({ data }) => data),
      [{ items: [], nextCursor: next }],
    );

    const complete = await observer.fetchNextPage();
    assert.equal(complete.error, null);
    assert.equal(complete.hasNextPage, false);
    assert.deepEqual(complete.data?.pageParams, [undefined, next]);
    assert.deepEqual(
      complete.data?.pages.map(({ data }) => data),
      [
        { items: [], nextCursor: next },
        { items: [], nextCursor: null },
      ],
    );

    const sibling = getOptions({ ...params, limit: 4 }, options);
    client.setQueryData(sibling.queryKey, complete.data);
    let update: ReturnType<typeof useSetCached> | undefined;
    function Results() {
      const result = useList(params, options);
      const cached = useGetCached();
      update = useSetCached();
      assert.deepEqual(result.queryKey, main.queryKey);
      assert.deepEqual(result.data, cached(params));
      return createElement('output', null, result.data?.pages.length);
    }

    const render = () =>
      renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(Results)));
    assert.equal(render(), '<output>2</output>');
    assert.ok(update);
    update(params, (previous) => {
      assert.deepEqual(previous, complete.data);
      return first.data;
    });
    assert.equal(render(), '<output>1</output>');
    assert.deepEqual(client.getQueryData(sibling.queryKey), complete.data);
  };
}

const cases = {
  listDrinks: paginatedBinding(
    api.getListDrinksInfiniteQueryOptions,
    api.useListDrinksInfinite,
    api.useGetListDrinksInfiniteQueryData,
    api.useSetListDrinksInfiniteQueryData,
  ),
  listEditions: paginatedBinding(
    api.getListEditionsInfiniteQueryOptions,
    api.useListEditionsInfinite,
    api.useGetListEditionsInfiniteQueryData,
    api.useSetListEditionsInfiniteQueryData,
  ),
  listOrders: paginatedBinding(
    api.getListOrdersInfiniteQueryOptions,
    api.useListOrdersInfinite,
    api.useGetListOrdersInfiniteQueryData,
    api.useSetListOrdersInfiniteQueryData,
  ),
  listTickets: paginatedBinding(
    api.getListTicketsInfiniteQueryOptions,
    api.useListTicketsInfinite,
    api.useGetListTicketsInfiniteQueryData,
    api.useSetListTicketsInfiniteQueryData,
  ),
  listPickups: paginatedBinding(
    api.getListPickupsInfiniteQueryOptions,
    api.useListPickupsInfinite,
    api.useGetListPickupsInfiniteQueryData,
    api.useSetListPickupsInfiniteQueryData,
  ),
  listAccounts: paginatedBinding(
    api.getListAccountsInfiniteQueryOptions,
    api.useListAccountsInfinite,
    api.useGetListAccountsInfiniteQueryData,
    api.useSetListAccountsInfiniteQueryData,
  ),
  listRewards: paginatedBinding(
    api.getListRewardsInfiniteQueryOptions,
    api.useListRewardsInfinite,
    api.useGetListRewardsInfiniteQueryData,
    api.useSetListRewardsInfiniteQueryData,
  ),
  listNotifications: paginatedBinding(
    api.getListNotificationsInfiniteQueryOptions,
    api.useListNotificationsInfinite,
    api.useGetListNotificationsInfiniteQueryData,
    api.useSetListNotificationsInfiniteQueryData,
  ),
} satisfies Record<ListOperation, (client: QueryClient) => Promise<void>>;

void test('generated paginated hooks advance the cursor and isolate cache updates by query key', async (t) => {
  for (const name of Object.keys(cases) as ListOperation[]) {
    await t.test(name, async (t) => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      t.after(() => client.clear());

      const urls: string[] = [];
      t.mock.method(globalThis, 'fetch', async (url: string, init?: RequestInit) => {
        assert.equal(init?.method, 'GET');
        assert.ok(init?.signal instanceof AbortSignal);
        urls.push(url);
        return Response.json({ items: [], nextCursor: urls.length === 1 ? next : null });
      });

      await cases[name](client);
      const path = operations[name].path;
      assert.deepEqual(urls, [path + '?limit=2', path + '?limit=2&cursor=next%2Fpage%2B2']);
    });
  }
});

void test('a failed next page preserves the first page and retries with the same cursor', async (t) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  t.after(() => client.clear());
  const options = api.getListDrinksInfiniteQueryOptions(params, {
    query: { initialPageParam: undefined, getNextPageParam: nextCursor },
  });
  const observer = new InfiniteQueryObserver(client, options);
  const urls: string[] = [];
  const unavailable = { code: 'unavailable', message: 'Try again later' };
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    urls.push(url);
    if (urls.length === 2) return Response.json(unavailable, { status: 503 });
    return Response.json({ items: [], nextCursor: urls.length === 1 ? next : null });
  });

  const first = await observer.refetch();
  assert.equal(first.error, null);
  const failed = await observer.fetchNextPage();
  assert.ok(failed.error instanceof Error);
  assert.equal(failed.error.status, 503);
  assert.deepEqual(failed.error.info, unavailable);
  assert.deepEqual(failed.data, first.data);
  assert.deepEqual(failed.data?.pageParams, [undefined]);
  assert.equal(failed.hasNextPage, true);
  assert.equal(failed.isFetchNextPageError, true);

  const recovered = await observer.fetchNextPage();
  assert.equal(recovered.error, null);
  assert.deepEqual(recovered.data?.pageParams, [undefined, next]);
  assert.equal(recovered.hasNextPage, false);
  assert.deepEqual(urls, [
    '/api/v1/menu/drinks?limit=2',
    '/api/v1/menu/drinks?limit=2&cursor=next%2Fpage%2B2',
    '/api/v1/menu/drinks?limit=2&cursor=next%2Fpage%2B2',
  ]);
});

void test(
  'cancelling an infinite query aborts its Fetch request and restores the cached page',
  { timeout: 5000 },
  async (t) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    t.after(() => client.clear());
    const options = api.getListDrinksInfiniteQueryOptions(params, {
      query: { initialPageParam: undefined, getNextPageParam: nextCursor },
    });
    const observer = new InfiniteQueryObserver(client, options);
    const previous: Pages<api.ListDrinksInfiniteQueryResult> = {
      pages: [{ status: 200, data: { items: [], nextCursor: next }, headers: new Headers() }],
      pageParams: [undefined],
    };
    client.setQueryData(options.queryKey, previous);

    const started = Promise.withResolvers<AbortSignal>();
    let abortObserved = false;
    t.mock.method(globalThis, 'fetch', (_url: string, init?: RequestInit) => {
      const signal = init?.signal;
      assert.ok(signal);
      return new Promise<Response>((_resolve, reject) => {
        signal.addEventListener(
          'abort',
          () => {
            abortObserved = true;
            reject(new DOMException('Fetch was aborted', 'AbortError'));
          },
          { once: true },
        );
        started.resolve(signal);
      });
    });

    const pending = observer.refetch();
    const signal = await started.promise;
    assert.equal(signal.aborted, false);
    await client.cancelQueries({ queryKey: options.queryKey, exact: true });
    const cancelled = await pending;
    assert.equal(signal.aborted, true);
    assert.equal(abortObserved, true);
    assert.equal(cancelled.error, null);
    assert.equal(cancelled.fetchStatus, 'idle');
    assert.deepEqual(cancelled.data, previous);
  },
);
