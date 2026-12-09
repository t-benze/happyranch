/*
 * Attachment stream worker (THR-413 P7). Contract: docs/agent-guides/browser-attachment-delivery.md
 *
 * Lets the browser's own download manager and media elements read one
 * attachment that only the owning page can authorize. It answers nothing but
 * same-origin /attachment-stream/<key>; every other request, including the app
 * itself, goes to the network untouched. It never opens CacheStorage or
 * IndexedDB: registrations live in this process's memory and die with it.
 * The bearer is asked from the live owning page for each daemon request and is
 * never stored, put in a URL or logged.
 *
 * Page side: web/src/lib/attachmentTransportBrowser.ts (same PROTOCOL number).
 */
'use strict';

const TAG = 'happyranch-attachment-stream';
const PROTOCOL = 1;
const PREFIX = '/attachment-stream/';
const KEY = /^[0-9a-f]{64}$/;
const ETAG = /^"sha256-[0-9a-f]{64}"$/;
const SOURCE = /^\/api\/v1\/orgs\/[^/?#]+\/(?:threads\/[^/?#]+\/attachments\/[^/?#]+\?agent=founder|artifacts\/[^/?#]+(?:\?generation=[1-9][0-9]*)?)$/;

const MAX_SLICE = 2 * 1024 * 1024;
/** The first slice of a response is small, so a seek or metadata read stays cheap. */
const FIRST_SLICE = 256 * 1024;
const UNUSED_DOWNLOAD_MS = 30_000;
const BEARER_MS = 30_000;
/** A first read hashes the whole file before its headers; slow disks need minutes. */
const HEADERS_MS = 180_000;
const BODY_IDLE_MS = 60_000;
/** 429 from the daemon's four shared read slots. Bounded: about 20 s in all. */
const BUSY_DELAYS_MS = [1000, 1000, 2000, 3000, 5000, 8000];
/** Browsers stop a worker after about 30 s without an event, even mid-response. */
const PING_MS = 15_000;
const HOLD_MS = 60_000;
/** Open responses per media registration; the engine should need one or two. */
const MAX_MEDIA_RESPONSES = 3;

/** key -> { key, mode, owner, path, etag, size, contentType, filename, expires } */
const registrations = new Map();
/** Open responses: { reg, abort, stream, chunks, position, end, sent, ended } */
const responses = new Set();
/** While handing over to a new worker version, no new registration is accepted. */
let yieldingUntil = 0;
let pingTimer = null;
let releaseHold = null;

class Refusal extends Error {
  constructor(reason) {
    super(reason);
    this.reason = reason;
  }
}

self.addEventListener('install', () => {
  // A first install activates by itself. An update waits until the page asks
  // the old worker to yield ('yield'), so it never interrupts a transfer.
});
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

// ------------------------------------------------------------- page messages

self.addEventListener('message', (event) => {
  const data = event.data;
  if (!data || data.tag !== TAG) return;
  const owner = event.source && event.source.type === 'window' ? event.source.id : null;
  if (!owner) return;
  const reply = (value) => event.ports[0]?.postMessage(value);
  switch (data.kind) {
    case 'hello':
      reply({ protocol: PROTOCOL });
      return;
    case 'claim':
      event.waitUntil(self.clients.claim());
      return;
    case 'yield':
      event.waitUntil(yieldToUpdate().then(reply));
      return;
    case 'activate':
      event.waitUntil(self.skipWaiting());
      return;
    case 'register':
      reply(register(data, owner));
      return;
    case 'status': {
      const open = [...responses].find((r) => r.reg.key === data.key && r.reg.owner === owner);
      reply({ known: Boolean(open) || registrations.get(data.key)?.owner === owner });
      return;
    }
    case 'retire':
      reply({ known: retire((reg) => reg.owner === owner && reg.key === data.key) });
      return;
    case 'alive':
      // The answer to 'ping'. A message from a page is an event that renews
      // the worker's lifetime; hold it until the next one while bytes flow.
      event.waitUntil(hold());
      return;
  }
});

function register(data, owner) {
  if (data.protocol !== PROTOCOL) return { error: 'worker_version' };
  if (Date.now() < yieldingUntil) return { error: 'worker_updating' };
  const reg = {
    key: data.key,
    mode: data.mode,
    owner,
    path: data.path,
    etag: data.etag,
    size: data.size,
    contentType: typeof data.contentType === 'string' ? data.contentType : 'application/octet-stream',
    filename: typeof data.filename === 'string' ? data.filename : 'attachment',
    expires: data.mode === 'download' ? Date.now() + UNUSED_DOWNLOAD_MS : Infinity,
    failed: false,
    tail: Promise.resolve(),
  };
  const valid = KEY.test(reg.key)
    && (reg.mode === 'download' || reg.mode === 'media')
    && typeof reg.path === 'string' && SOURCE.test(reg.path)
    && sameSource(reg.path)
    && typeof reg.etag === 'string' && ETAG.test(reg.etag)
    && Number.isSafeInteger(reg.size) && reg.size >= 0
    && !registrations.has(reg.key);
  if (!valid) return { error: 'invalid_registration' };
  registrations.set(reg.key, reg);
  if (reg.mode === 'download') {
    setTimeout(() => {
      if (registrations.get(reg.key) !== reg) return;
      registrations.delete(reg.key);
      void tell(reg, { state: 'failed', reason: 'expired' });
    }, UNUSED_DOWNLOAD_MS);
  }
  return { ok: true };
}

/** No dot segments: the path fetched is exactly the path registered. */
function sameSource(path) {
  const url = new URL(path, self.location.origin);
  return url.origin === self.location.origin && url.pathname + url.search === path;
}

/** A page that went away without a word (a crash) must not block an update. */
async function yieldToUpdate() {
  const owners = new Set([...registrations.values(), ...[...responses].map((r) => r.reg)].map((reg) => reg.owner));
  for (const id of owners) if (!await self.clients.get(id)) retire((reg) => reg.owner === id);
  const idle = registrations.size === 0 && responses.size === 0;
  if (idle) yieldingUntil = Date.now() + 10_000;
  return { idle };
}

function retire(matches) {
  let known = false;
  for (const reg of [...registrations.values()]) {
    if (!matches(reg)) continue;
    registrations.delete(reg.key);
    known = true;
  }
  for (const response of [...responses]) {
    if (!matches(response.reg)) continue;
    end(response, 'retired');
    known = true;
  }
  return known;
}

// ------------------------------------------------------------- virtual address

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith(PREFIX)) return;
  event.respondWith(serve(event, url.pathname.slice(PREFIX.length)).catch((error) => refuse(error)));
});

async function serve(event, key) {
  const { request } = event;
  if (request.method !== 'GET' && request.method !== 'HEAD') throw new Refusal('bad_request');
  // Browsers usually add Fetch Metadata after the worker, so a Download also
  // requires a same-origin referrer below.
  if (request.headers.get('Sec-Fetch-Site') === 'cross-site') throw new Refusal('cross_site');
  let reg = registrations.get(key);
  if (!reg && KEY.test(key) && event.clientId && request.mode !== 'navigate') {
    reg = await askOwnerToRegister(key, event.clientId);
  }
  if (!reg) throw new Refusal('not_registered');
  return reg.mode === 'download' ? serveDownload(event, reg) : serveMedia(event, reg);
}

/** No `await` before the delete: the first matching request consumes the key. */
async function serveDownload(event, reg) {
  const { request } = event;
  if (Date.now() > reg.expires) {
    registrations.delete(reg.key);
    throw new Refusal('not_registered');
  }
  if (request.method !== 'GET' || request.mode !== 'navigate') throw new Refusal('bad_request');
  if (!request.referrer || new URL(request.referrer).origin !== self.location.origin) throw new Refusal('cross_site');
  registrations.delete(reg.key);
  const response = open(reg, 0, reg.size - 1);
  // Firefox stops a worker without this, or any other event, after 60 s.
  event.waitUntil(response.closed);
  void tell(reg, { state: 'consumed' });
  try {
    await load(response);
  } catch (error) {
    end(response, reasonOf(error));
    throw error;
  }
  response.started = true;
  void tell(reg, { state: 'started', bytes: 0 });
  return new Response(body(response), {
    status: 200,
    headers: {
      ...SAFE_HEADERS,
      'Content-Type': 'application/octet-stream',
      'Content-Length': String(reg.size),
      'Content-Disposition': disposition(reg.filename),
    },
  });
}

async function serveMedia(event, reg) {
  const { request } = event;
  // A navigation would render authored bytes in this origin.
  if (request.mode === 'navigate' || event.clientId !== reg.owner) throw new Refusal('wrong_client');
  const headers = {
    ...SAFE_HEADERS,
    'Accept-Ranges': 'bytes',
    'Content-Type': reg.contentType,
    ETag: reg.etag,
  };
  const ifRange = request.headers.get('If-Range');
  const wanted = request.method === 'GET' && (!ifRange || ifRange === reg.etag) ? request.headers.get('Range') : null;
  const range = wanted ? byteRange(wanted, reg.size) : { start: 0, end: reg.size - 1 };
  if (!range) {
    return new Response(null, { status: 416, headers: { ...headers, 'Content-Range': `bytes */${reg.size}` } });
  }
  const earlier = [...responses].filter((r) => r.reg === reg);
  if (earlier.length >= MAX_MEDIA_RESPONSES) end(earlier[0], 'superseded');
  const response = open(reg, range.start, request.method === 'HEAD' ? Math.min(0, reg.size - 1) : range.end);
  try {
    await load(response);
  } catch (error) {
    const reason = reasonOf(error);
    end(response, reason);
    throw error;
  }
  if (reg.failed) {
    reg.failed = false;
    void tell(reg, { state: 'ready' });
  }
  headers['Content-Length'] = String(range.end - range.start + 1);
  if (wanted) headers['Content-Range'] = `bytes ${range.start}-${range.end}/${reg.size}`;
  if (request.method === 'HEAD') {
    finish(response);
    return new Response(null, { status: 200, headers });
  }
  return new Response(body(response), { status: wanted ? 206 : 200, headers });
}

const SAFE_HEADERS = {
  'Cache-Control': 'private, no-store',
  'X-Content-Type-Options': 'nosniff',
  'Content-Security-Policy': "sandbox; default-src 'none'",
  'Referrer-Policy': 'no-referrer',
};

const REFUSAL_STATUS = {
  bad_request: 405, cross_site: 403, wrong_client: 403, not_registered: 410, retired: 410,
  access_denied: 403, not_found: 404, busy: 503,
};

/** Never file bytes and never the app page: a short plain answer. */
function refuse(error) {
  const reason = reasonOf(error);
  return new Response(`attachment stream refused: ${reason}\n`, {
    status: REFUSAL_STATUS[reason] ?? 502,
    headers: { ...SAFE_HEADERS, 'Content-Type': 'text/plain; charset=utf-8' },
  });
}

function reasonOf(error) {
  return error instanceof Refusal ? error.reason : 'network';
}

/** One `start-end`, `start-` or `-suffix`, as the daemon accepts; else null. */
function byteRange(value, size) {
  const match = /^bytes=(\d{0,15})-(\d{0,15})$/.exec(value);
  if (!match || (!match[1] && !match[2])) return null;
  if (!match[1]) {
    const suffix = Number(match[2]);
    return suffix > 0 && size > 0 ? { start: Math.max(0, size - suffix), end: size - 1 } : null;
  }
  const start = Number(match[1]);
  const last = match[2] ? Math.min(Number(match[2]), size - 1) : size - 1;
  return start < size && start <= last ? { start, end: last } : null;
}

function disposition(name) {
  const clean = name.toWellFormed?.() ?? name;
  const fallback = clean.replace(/[^\x20-\x7e]|["\\%]/g, '_');
  let encoded;
  try {
    encoded = encodeURIComponent(clean).replace(/['()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
  } catch {
    encoded = encodeURIComponent(fallback);
  }
  return `attachment; filename="${fallback}"; filename*=UTF-8''${encoded}`;
}

// ------------------------------------------------------------- bounded reads

function open(reg, start, last) {
  const response = {
    reg, position: start, end: last, next: FIRST_SLICE, chunks: [], sent: 0,
    abort: new AbortController(), stream: null, started: false, ended: false, close: null, closed: null,
  };
  response.closed = new Promise((resolve) => { response.close = resolve; });
  responses.add(response);
  startPinging();
  return response;
}

/**
 * A pull-driven body. A slice is read completely and checked BEFORE any of it
 * is passed on, then the daemon request is already over: a paused or buffered
 * player, or a paused browser download, holds no daemon read slot and at most
 * one slice (2 MiB) here.
 */
function body(response) {
  return new ReadableStream({
    start(controller) {
      response.stream = controller;
      if (response.ended) controller.error(new TypeError('attachment stream ended'));
    },
    async pull(controller) {
      try {
        if (!response.chunks.length && response.position <= response.end) await load(response);
      } catch (error) {
        end(response, reasonOf(error));
        return;
      }
      if (response.ended) return;
      const chunk = response.chunks.shift();
      if (chunk) {
        response.sent += chunk.byteLength;
        controller.enqueue(chunk);
        if (!response.chunks.length && response.reg.mode === 'download') {
          void tell(response.reg, { state: 'progress', bytes: response.sent });
        }
      }
      if (!response.chunks.length && response.position > response.end) {
        finish(response);
        controller.close();
      }
    },
    cancel() {
      end(response, 'browser_cancelled');
    },
  }, { highWaterMark: 0 });
}

/** Read the next slice. One slice at a time per registration. */
async function load(response) {
  const { reg } = response;
  const turn = reg.tail;
  let release;
  reg.tail = new Promise((resolve) => { release = resolve; });
  try {
    await turn;
    if (response.ended) throw new Refusal('retired');
    const last = Math.min(response.position + response.next - 1, response.end);
    const chunks = await readSlice(response, response.position, last);
    if (response.ended) throw new Refusal('retired');
    response.chunks = chunks;
    response.position = last + 1;
    response.next = Math.min(response.next * 2, MAX_SLICE);
  } finally {
    release();
  }
}

async function readSlice(response, start, last) {
  const { reg } = response;
  let refreshed = false;
  for (let busy = 0; ;) {
    const res = await request(response, start, last, refreshed);
    if (res.status === 206 || (reg.size === 0 && res.status === 200)) return checkedBody(response, res, start, last);
    void res.body?.cancel().catch(() => undefined);
    if (res.status === 401 && !refreshed) {
      refreshed = true;
      continue;
    }
    if (res.status === 429 && busy < BUSY_DELAYS_MS.length) {
      const asked = Number(res.headers.get('Retry-After')) * 1000;
      await sleep(Math.min(Math.max(BUSY_DELAYS_MS[busy], asked || 0), 10_000), response.abort.signal);
      busy += 1;
      continue;
    }
    if (res.status === 200) throw new Refusal(res.headers.get('ETag') === reg.etag ? 'range_ignored' : 'source_changed');
    throw new Refusal({ 401: 'unauthorized', 403: 'access_denied', 404: 'not_found', 416: 'source_changed', 429: 'busy' }[res.status] ?? 'server_error');
  }
}

async function request(response, start, last, refresh) {
  const { reg } = response;
  const token = await bearer(reg, refresh);
  if (response.ended) throw new Refusal('retired');
  const headers = { Authorization: `Bearer ${token}`, 'If-Range': reg.etag };
  if (reg.size > 0) headers.Range = `bytes=${start}-${last}`;
  return within(response, HEADERS_MS, fetch(reg.path, {
    headers, cache: 'no-store', credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer',
    signal: response.abort.signal,
  }));
}

async function checkedBody(response, res, start, last) {
  const { reg } = response;
  const expected = reg.size === 0 ? 0 : last - start + 1;
  const length = res.headers.get('Content-Length');
  const problem = res.headers.get('ETag') !== reg.etag ? 'source_changed'
    : reg.size > 0 && res.headers.get('Content-Range') !== `bytes ${start}-${last}/${reg.size}` ? 'bad_range'
      : length !== null && length !== String(expected) ? 'bad_length' : null;
  if (problem) {
    void res.body?.cancel().catch(() => undefined);
    throw new Refusal(problem);
  }
  const chunks = [];
  let count = 0;
  const reader = res.body?.getReader();
  while (reader) {
    let part;
    try {
      part = await within(response, BODY_IDLE_MS, reader.read());
    } catch (error) {
      void reader.cancel().catch(() => undefined);
      // The daemon closes the connection when access or the source is lost.
      throw error instanceof Refusal ? error : new Refusal('closed_early');
    }
    if (part.done) break;
    count += part.value.byteLength;
    if (count > expected) {
      void reader.cancel().catch(() => undefined);
      throw new Refusal('bad_length');
    }
    chunks.push(part.value);
  }
  if (count !== expected) throw new Refusal('closed_early');
  return chunks;
}

/** Settle with the operation, its timeout, or the response being ended. */
function within(response, ms, operation) {
  return new Promise((resolve, reject) => {
    const { signal } = response.abort;
    const stop = (reason) => {
      settle();
      reject(new Refusal(reason));
    };
    const onAbort = () => stop('retired');
    const timer = setTimeout(() => {
      stop('timeout');
      response.abort.abort();
    }, ms);
    const settle = () => {
      clearTimeout(timer);
      signal.removeEventListener('abort', onAbort);
    };
    if (signal.aborted) {
      stop('retired');
      operation.catch(() => undefined);
      return;
    }
    signal.addEventListener('abort', onAbort);
    operation.then((value) => { settle(); resolve(value); }, (error) => { settle(); reject(error); });
  });
}

function sleep(ms, signal) {
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(new Refusal('retired'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    if (signal.aborted) onAbort();
    else signal.addEventListener('abort', onAbort, { once: true });
  });
}

// ------------------------------------------------------------- endings

/** Every byte was verified and taken by the browser. Not proof of a saved file. */
function finish(response) {
  if (response.ended) return;
  response.ended = true;
  responses.delete(response);
  response.close();
  if (response.reg.mode === 'download') void tell(response.reg, { state: 'delivered', bytes: response.sent });
}

/** Stop without finishing: the body errors, so the browser cannot complete a short file. */
function end(response, reason) {
  if (response.ended) return;
  response.ended = true;
  responses.delete(response);
  response.close();
  response.chunks = [];
  response.abort.abort();
  try {
    response.stream?.error(new TypeError(`attachment stream ended: ${reason}`));
  } catch {
    // Already cancelled by the browser.
  }
  const { reg } = response;
  if (reg.mode === 'download') {
    void tell(reg, { state: response.started ? 'interrupted' : 'failed', reason, bytes: response.sent });
  } else if (!['browser_cancelled', 'retired', 'superseded'].includes(reason)) {
    reg.failed = true;
    void tell(reg, { state: 'error', reason });
  }
}

// ------------------------------------------------------------- owning page

async function tell(reg, message) {
  const owner = await self.clients.get(reg.owner);
  owner?.postMessage({ tag: TAG, kind: 'state', key: reg.key, ...message });
}

function ask(client, message) {
  return new Promise((resolve, reject) => {
    const { port1, port2 } = new MessageChannel();
    const timer = setTimeout(() => {
      port1.close();
      reject(new Refusal('owner_unresponsive'));
    }, BEARER_MS);
    port1.onmessage = (event) => {
      clearTimeout(timer);
      port1.close();
      resolve(event.data ?? {});
    };
    client.postMessage({ tag: TAG, ...message }, [port2]);
  });
}

async function bearer(reg, refresh) {
  const owner = await self.clients.get(reg.owner);
  if (!owner) throw new Refusal('retired');
  const answer = await ask(owner, { kind: 'bearer', key: reg.key, refresh });
  if (answer.error === 'retired') {
    // Its retire message can overtake the answer that registered it again.
    retire((other) => other === reg);
    throw new Refusal('retired');
  }
  if (typeof answer.token !== 'string' || !answer.token) throw new Refusal('unauthorized');
  return answer.token;
}

/**
 * The browser stops an idle worker (a paused video is idle), which forgets
 * every registration. The requesting page may register its own live media
 * again; it never does so for a one-use Download key.
 */
async function askOwnerToRegister(key, clientId) {
  const client = await self.clients.get(clientId);
  if (!client) return undefined;
  const answer = await ask(client, { kind: 'reregister', key }).catch(() => ({}));
  if (registrations.has(key)) return registrations.get(key);
  if (answer.registration?.mode === 'media' && answer.registration.key === key) {
    register(answer.registration, clientId);
  }
  return registrations.get(key);
}

function startPinging() {
  if (pingTimer !== null) return;
  pingTimer = setInterval(() => void ping(), PING_MS);
}

async function ping() {
  if (!responses.size) {
    clearInterval(pingTimer);
    pingTimer = null;
    releaseHold?.();
    return;
  }
  for (const id of new Set([...responses].map((r) => r.reg.owner))) {
    const owner = await self.clients.get(id);
    if (owner) owner.postMessage({ tag: TAG, kind: 'ping' });
    else retire((reg) => reg.owner === id);
  }
}

function hold() {
  releaseHold?.();
  if (!responses.size) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, HOLD_MS);
    releaseHold = () => {
      clearTimeout(timer);
      resolve();
    };
  });
}
