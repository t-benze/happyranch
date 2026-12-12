// Focused Node 24 checks for the THR-404 Tasks-page list retry policy
// (`useTaskListStream` retry/retryDelay); no Vitest or Product E2E selection.
// Run from the repository root:
//   node --experimental-transform-types --test web/scripts/task-list-retry.test.mjs
// (transform-types is needed because ApiError uses TS parameter properties.)
import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, resolve as resolvePath } from 'node:path';
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { QueryClient } from '@tanstack/react-query';

const SRC = resolvePath(dirname(fileURLToPath(import.meta.url)), '..', 'src');

// The web source uses extensionless relative imports and the `@/` alias.
registerHooks({
  resolve(specifier, context, nextResolve) {
    let base = null;
    if (specifier.startsWith('@/')) base = resolvePath(SRC, specifier.slice(2));
    else if ((specifier.startsWith('./') || specifier.startsWith('../')) && context.parentURL?.endsWith('.ts')) {
      base = resolvePath(dirname(fileURLToPath(context.parentURL)), specifier);
    }
    if (base && !/\.[cm]?[jt]s$/.test(base)) {
      for (const candidate of [`${base}.ts`, `${base}/index.ts`]) {
        if (existsSync(candidate)) return nextResolve(pathToFileURL(candidate).href, context);
      }
    }
    return nextResolve(specifier, context);
  },
});

// Browser globals the API client touches.
class MemoryStorage {
  #m = new Map();
  getItem(k) { return this.#m.has(k) ? this.#m.get(k) : null; }
  setItem(k, v) { this.#m.set(k, String(v)); }
  removeItem(k) { this.#m.delete(k); }
  clear() { this.#m.clear(); }
}
globalThis.sessionStorage = new MemoryStorage();
globalThis.window = globalThis;
globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
Object.defineProperty(globalThis, 'location', { configurable: true, value: { protocol: 'http:' } });

const { ApiError } = await import('../src/lib/api/client.ts');
const tasks = await import('../src/lib/api/tasks.ts');
const { retryTransientTaskList, TASK_LIST_RETRY_DELAY_MS } = await import(
  '../src/design-system/providers/_task-list-retry.ts'
);

const TRANSIENT = [
  'census_database_busy',
  'census_database_deadline',
  'census_read_deadline',
  'task_thread_origin_unavailable',
];

test('retries once for each transient reason as string detail or structured code', () => {
  for (const reason of TRANSIENT) {
    assert.equal(retryTransientTaskList(0, new ApiError(503, null, reason)), true, `${reason} detail`);
    assert.equal(retryTransientTaskList(0, new ApiError(503, reason, { code: reason })), true, `${reason} code`);
    // Second failure: no further retry.
    assert.equal(retryTransientTaskList(1, new ApiError(503, null, reason)), false, `${reason} second`);
    assert.equal(retryTransientTaskList(1, new ApiError(503, reason, { code: reason })), false, `${reason} second code`);
  }
  assert.equal(TASK_LIST_RETRY_DELAY_MS, 300);
});

test('does not retry other 503s, 4xx/5xx, client-retried codes or non-ApiErrors', () => {
  const refused = [
    new ApiError(503, null, 'attribute_storage_unavailable'),
    new ApiError(503, null, 'task_roots_scan_limit'),
    new ApiError(503, 'busy', { code: 'busy' }),
    new ApiError(503, null, { message: 'census_database_busy' }),
    new ApiError(503, null, 'census_database_busy '),
    new ApiError(503, null, null),
    new ApiError(429, 'too_many_requests', { code: 'too_many_requests' }),
    new ApiError(400, null, 'census_database_busy'),
    new ApiError(404, 'census_database_busy', { code: 'census_database_busy' }),
    new ApiError(409, null, 'census_read_deadline'),
    new ApiError(500, null, 'census_database_busy'),
    new Error('census_database_busy'),
    new TypeError('Failed to fetch'),
  ];
  for (const error of refused) assert.equal(retryTransientTaskList(0, error), false, String(error.message));
});

// End-to-end through the real roots API client: a daemon string-detail 503
// reaches the predicate as ApiError(code=null, detail=reason).
let calls = 0;
let queue = [];
globalThis.fetch = async () => {
  calls += 1;
  const next = queue.shift();
  if (!next) throw new Error('unexpected fetch');
  return new Response(JSON.stringify(next.body), {
    status: next.status, headers: { 'Content-Type': 'application/json' },
  });
};
beforeEach(() => {
  calls = 0;
  queue = [];
  sessionStorage.setItem('happyranch.token', 'tok-1');
});

function fetchRoots() {
  // gcTime Infinity: the default 5-minute GC timer would keep node --test alive.
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  return qc.fetchInfiniteQuery({
    queryKey: ['tasks-list-ordinary', 'org', { status: 'pending' }],
    initialPageParam: undefined,
    queryFn: () => tasks.listTaskRoots('org', { status: 'pending', limit: 50 }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    retry: retryTransientTaskList,
    retryDelay: TASK_LIST_RETRY_DELAY_MS,
  });
}
const OK = { status: 200, body: { tasks: [], next_cursor: null } };

test('one transient census 503 is absorbed by exactly one retry', async () => {
  queue = [{ status: 503, body: { detail: 'census_database_busy' } }, OK];
  const data = await fetchRoots();
  assert.deepEqual(data.pages, [{ tasks: [], next_cursor: null }]);
  assert.equal(calls, 2);
});

test('two transient 503s surface the second error without a third request', async () => {
  queue = [
    { status: 503, body: { detail: 'census_read_deadline' } },
    { status: 503, body: { detail: 'census_read_deadline' } },
    OK,
  ];
  await assert.rejects(fetchRoots(), (e) => e instanceof ApiError && e.status === 503 && e.detail === 'census_read_deadline');
  assert.equal(calls, 2);
});

test('a non-transient 503 surfaces immediately', async () => {
  queue = [{ status: 503, body: { detail: 'attribute_storage_unavailable' } }, OK];
  await assert.rejects(fetchRoots(), (e) => e instanceof ApiError && e.detail === 'attribute_storage_unavailable');
  assert.equal(calls, 1);
});
