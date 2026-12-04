/**
 * The page that owns browser attachment streams: it registers exact sources
 * with `public/attachment-stream-worker.js`, answers the worker's bearer
 * requests and follows each transfer. Use it through `attachmentTransport.ts`.
 */
import { clearToken } from './auth';
import { API_PREFIX, pinnedToken, pinTarget, schemeFetch, type Fenced } from './api/client';
import { isStaleTarget, onTargetGenerationChange } from './native/target';
import {
  AttachmentTransportError,
  type AttachmentDownload,
  type AttachmentIdentity,
  type AttachmentMedia,
  type AttachmentSource,
  type AttachmentTransport,
  type AttachmentTransportErrorCode,
  type DownloadOptions,
  type DownloadSnapshot,
  type MediaSnapshot,
} from './attachmentTransportTypes';

const TAG = 'happyranch-attachment-stream';
const PROTOCOL = 1;
const WORKER_URL = '/attachment-stream-worker.js';
const ADDRESS_PREFIX = '/attachment-stream/';
const READY_MS = 10_000;
const REPLY_MS = 10_000;
const YIELD_MS = 5000;
/** The worker drops an unused Download after 30 s; a little longer here. */
const UNUSED_MS = 35_000;
/** How often an open transfer is confirmed with the worker. */
const CHECK_MS = 15_000;
const BUSY_DELAYS_MS = [1000, 1000, 2000, 3000, 5000, 8000];

function failure(code: AttachmentTransportErrorCode, status: number | null = null): AttachmentTransportError {
  return new AttachmentTransportError(code, status);
}

function codeOf(error: unknown): AttachmentTransportErrorCode {
  return error instanceof AttachmentTransportError ? error.code : 'network';
}

// ------------------------------------------------------------------ source

function sourcePath(source: AttachmentSource): string {
  const org = `${API_PREFIX}/orgs/${encodeURIComponent(source.org)}`;
  if (source.kind === 'thread') {
    return `${org}/threads/${encodeURIComponent(source.threadId)}/attachments/${encodeURIComponent(source.attachmentId)}?agent=founder`;
  }
  const generation = source.generation === null ? '' : `?generation=${source.generation}`;
  return `${org}/artifacts/${encodeURIComponent(source.name)}${generation}`;
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const aborted = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', aborted);
      resolve();
    }, ms);
    if (signal?.aborted) aborted();
    else signal?.addEventListener('abort', aborted, { once: true });
  });
}

const STATUS_CODES: Record<number, AttachmentTransportErrorCode> = {
  200: 'range_ignored', 401: 'unauthorized', 403: 'access_denied', 404: 'not_found', 429: 'busy',
};

/** Identity reads in flight; `retireAll` ends them too. */
const identifying = new Set<AbortController>();

async function identify(source: AttachmentSource, signal?: AbortSignal): Promise<AttachmentIdentity> {
  listen();
  const reading = new AbortController();
  const follow = (): void => reading.abort(signal?.reason);
  if (signal?.aborted) follow();
  else signal?.addEventListener('abort', follow, { once: true });
  identifying.add(reading);
  try {
    return await readIdentity(source, reading.signal);
  } catch (error) {
    if (reading.signal.reason instanceof AttachmentTransportError) throw reading.signal.reason;
    if (error instanceof AttachmentTransportError || signal?.aborted) throw error;
    throw failure('network');
  } finally {
    identifying.delete(reading);
    signal?.removeEventListener('abort', follow);
  }
}

/** Size, type and ETag come from a one-byte 206; an empty file answers 416 with `*\/0`. */
async function readIdentity(source: AttachmentSource, signal: AbortSignal): Promise<AttachmentIdentity> {
  const path = sourcePath(source);
  let pinned = await pinTarget(true);
  let refreshed = false;
  for (let busy = 0; ;) {
    signal.throwIfAborted();
    const token = await pinnedToken(true);
    signal.throwIfAborted();
    const fenced: Fenced = await schemeFetch(path, {
      method: 'GET',
      headers: { Authorization: `Bearer ${token}`, Range: 'bytes=0-0' },
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    }, pinned);
    pinned = fenced.captured;
    const { res } = fenced;
    // Never read a body here: a server that ignores Range would send it all.
    void res.body?.cancel().catch(() => undefined);
    signal.throwIfAborted();
    const range = /^bytes (?:0-0|\*)\/(\d{1,15})$/.exec(res.headers.get('Content-Range') ?? '');
    const empty = res.status === 416 && range?.[1] === '0';
    if (res.status === 206 || empty) {
      const etag = res.headers.get('ETag') ?? '';
      if (!range || !/^"sha256-[0-9a-f]{64}"$/.test(etag)) throw failure('bad_range', res.status);
      return {
        size: Number(range[1]),
        etag,
        contentType: res.headers.get('Content-Type') ?? 'application/octet-stream',
      };
    }
    if (res.status === 401 && !refreshed) {
      refreshed = true;
      clearToken();
      continue;
    }
    const delay = res.status === 429 ? BUSY_DELAYS_MS[busy] : undefined;
    if (delay === undefined) throw failure(STATUS_CODES[res.status] ?? 'server_error', res.status);
    busy += 1;
    await wait(delay, signal);
  }
}

// ------------------------------------------------------------------ worker

interface WorkerMessage {
  tag?: unknown;
  kind?: unknown;
  key?: unknown;
  refresh?: unknown;
  state?: unknown;
  reason?: unknown;
  bytes?: unknown;
}

function timed<T>(operation: Promise<T>, ms: number, code: AttachmentTransportErrorCode): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(failure(code)), ms);
    operation.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error: unknown) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

function askWorker<T>(worker: ServiceWorker, message: Record<string, unknown>): Promise<T> {
  const { port1, port2 } = new MessageChannel();
  const reply = new Promise<T>((resolve) => {
    port1.onmessage = (event: MessageEvent<T>) => resolve(event.data);
  });
  worker.postMessage({ tag: TAG, ...message }, [port2]);
  return timed(reply, REPLY_MS, 'worker_unreachable').finally(() => port1.close());
}

function activated(registration: ServiceWorkerRegistration): Promise<ServiceWorker> {
  return new Promise((resolve, reject) => {
    const worker = registration.active ?? registration.waiting ?? registration.installing;
    if (!worker) return reject(failure('worker_failed'));
    const check = (): void => {
      if (worker.state === 'activated') resolve(worker);
      else if (worker.state === 'redundant') reject(failure('worker_failed'));
      else return;
      worker.removeEventListener('statechange', check);
    };
    worker.addEventListener('statechange', check);
    check();
  });
}

function controllerBecomes(expected: (worker: ServiceWorker) => boolean): Promise<ServiceWorker> {
  const container = navigator.serviceWorker;
  return new Promise((resolve) => {
    const check = (): void => {
      if (!container.controller || !expected(container.controller)) return;
      container.removeEventListener('controllerchange', check);
      resolve(container.controller);
    };
    container.addEventListener('controllerchange', check);
    check();
  });
}

/**
 * A new worker version waits until this asks the old one to step aside, which
 * it does only with nothing registered and nothing open in ANY tab. A busy old
 * worker keeps serving; the version check then decides whether we can use it.
 */
async function adoptUpdate(registration: ServiceWorkerRegistration, current: ServiceWorker): Promise<ServiceWorker> {
  const next = registration.waiting;
  if (!next) return current;
  const asked = Date.now();
  const { idle } = await askWorker<{ idle: boolean }>(current, { kind: 'yield' });
  // It accepts registrations again after 10 s; a throttled page may be too late.
  if (!idle || Date.now() - asked > YIELD_MS) return current;
  next.postMessage({ tag: TAG, kind: 'activate' });
  return timed(controllerBecomes((worker) => worker === next), READY_MS, 'worker_updating');
}

async function connect(): Promise<ServiceWorker> {
  // Only the loopback web app. A desktop shell supplies its own transport.
  if (location.protocol !== 'http:' && location.protocol !== 'https:') throw failure('native_adapter_missing');
  if (!globalThis.isSecureContext) throw failure('insecure_origin');
  if (!('serviceWorker' in navigator)) throw failure('worker_unsupported');
  listen();
  let registration: ServiceWorkerRegistration;
  try {
    registration = await navigator.serviceWorker.register(WORKER_URL, { scope: '/', updateViaCache: 'none' });
  } catch {
    throw failure('worker_failed');
  }
  let worker = await timed(activated(registration), READY_MS, 'worker_failed');
  worker = await adoptUpdate(registration, worker);
  if (navigator.serviceWorker.controller !== worker) {
    // A hard reload leaves the page uncontrolled until the worker claims it.
    worker.postMessage({ tag: TAG, kind: 'claim' });
    worker = await timed(controllerBecomes((candidate) => candidate === worker), READY_MS, 'worker_not_controlling');
  }
  const hello = await askWorker<{ protocol: number }>(worker, { kind: 'hello' });
  if (hello.protocol !== PROTOCOL) throw failure('worker_version');
  return worker;
}

let connecting: Promise<ServiceWorker> | null = null;

function connected(): Promise<ServiceWorker> {
  connecting ??= connect().finally(() => {
    connecting = null;
  });
  return connecting;
}

async function register(worker: ServiceWorker, message: Record<string, unknown>): Promise<void> {
  const answer = await askWorker<{ ok?: true; error?: AttachmentTransportErrorCode }>(
    worker, { kind: 'register', protocol: PROTOCOL, ...message });
  if (!answer.ok) throw failure(answer.error ?? 'invalid_registration');
}

/** Safe for a key the worker never got; needed for one whose register reply was lost. */
function forget(worker: ServiceWorker | null, key: string): void {
  worker?.postMessage({ tag: TAG, kind: 'retire', key });
}

/** 256 random bits: the address is local dispatch, not a credential, and not guessable. */
function newKey(): string {
  return [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, '0')).join('');
}

// ------------------------------------------------------------------ owned registrations

/**
 * Work enters `owned` in the call that starts it, before its first await, and
 * leaves it once. Every await in a preparation is followed by a check that it
 * is still there, so a retirement during preparation is never lost.
 */
interface Owned {
  /** Empty until the target is pinned; nothing is registered before that. */
  target: string;
  /** Media may be registered again after the browser stopped an idle worker. */
  registration(): Record<string, unknown> | null;
  onState(state: string, bytes: number, reason: AttachmentTransportErrorCode | null): void;
  retire(): void;
}

const owned = new Map<string, Owned>();
let listening = false;

function listen(): void {
  if (listening) return;
  listening = true;
  if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message', onWorkerMessage);
  // Leaving the page (also into the back/forward cache) ends its authority.
  addEventListener('pagehide', retireAll);
  onTargetGenerationChange(retireAll);
}

function onWorkerMessage(event: MessageEvent<WorkerMessage | null>): void {
  const { data } = event;
  if (data?.tag !== TAG || !(event.source instanceof ServiceWorker)) return;
  if (data.kind === 'ping') {
    event.source.postMessage({ tag: TAG, kind: 'alive' });
    return;
  }
  const key = typeof data.key === 'string' ? data.key : '';
  const entry = owned.get(key);
  if (data.kind === 'bearer') {
    void answerBearer(event.ports[0], key, data.refresh === true);
  } else if (data.kind === 'reregister') {
    event.ports[0]?.postMessage({ registration: isLive(key) ? entry?.registration() ?? null : null });
  } else if (data.kind === 'state') {
    entry?.onState(String(data.state), typeof data.bytes === 'number' ? data.bytes : 0,
      typeof data.reason === 'string' ? data.reason as AttachmentTransportErrorCode : null);
  }
}

function isLive(key: string): boolean {
  const entry = owned.get(key);
  return entry !== undefined && !isStaleTarget(entry.target);
}

async function answerBearer(port: MessagePort | undefined, key: string, refresh: boolean): Promise<void> {
  let answer: Record<string, string> = { error: 'retired' };
  if (isLive(key)) {
    try {
      if (refresh) clearToken();
      answer = { token: await pinnedToken(true) };
    } catch {
      answer = { error: 'unauthorized' };
    }
    if (!isLive(key)) answer = { error: 'retired' };
  }
  port?.postMessage(answer);
}

function retireAll(): void {
  for (const reading of [...identifying]) reading.abort(failure('retired'));
  for (const entry of [...owned.values()]) entry.retire();
}

/** A value with stable snapshots, for `useSyncExternalStore`. */
class Store<T extends object> {
  private readonly listeners = new Set<() => void>();

  constructor(private value: T) {}

  readonly snapshot = (): T => this.value;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  set(change: Partial<T>): void {
    this.value = { ...this.value, ...change };
    for (const listener of [...this.listeners]) listener();
  }
}

// ------------------------------------------------------------------ media

async function registerMedia(source: AttachmentSource, identity: AttachmentIdentity): Promise<AttachmentMedia> {
  listen();
  const key = newKey();
  const registration = {
    protocol: PROTOCOL, key, mode: 'media', path: sourcePath(source),
    etag: identity.etag, size: identity.size, contentType: identity.contentType,
  };
  const store = new Store<MediaSnapshot>({ state: 'ready', error: null });
  let worker: ServiceWorker | null = null;
  const retire = (): void => {
    if (!owned.delete(key)) return;
    store.set({ state: 'retired', error: null });
    // After a stop and an update the registration may live in the new version.
    if (worker) forget(navigator.serviceWorker.controller ?? worker, key);
  };
  const entry: Owned = {
    target: '',
    registration: () => registration,
    onState: (state, _bytes, reason) => {
      if (state === 'ready') store.set({ state: 'ready', error: null });
      if (state === 'error') store.set({ state: 'error', error: reason });
    },
    retire,
  };
  owned.set(key, entry);
  const stillOwned = (): void => {
    if (!isLive(key)) throw failure('retired');
  };
  try {
    entry.target = await pinTarget(true);
    stillOwned();
    const next = await connected();
    stillOwned();
    worker = next;
    await register(worker, registration);
    stillOwned();
  } catch (error) {
    retire();
    forget(worker, key);
    throw error;
  }
  return { url: ADDRESS_PREFIX + key, identity, snapshot: store.snapshot, subscribe: store.subscribe, retire };
}

// ------------------------------------------------------------------ Download

const FINAL = new Set<string>(['delivered', 'saved', 'failed', 'interrupted', 'cancelled', 'unknown']);

function startDownload(source: AttachmentSource, options: DownloadOptions): AttachmentDownload {
  listen();
  const key = newKey();
  const store = new Store<DownloadSnapshot>({
    state: 'preparing', bytes: 0, size: options.identity?.size ?? null, error: null,
  });
  const preparing = new AbortController();
  let worker: ServiceWorker | null = null;
  let frame: HTMLIFrameElement | null = null;
  let consumed = false;
  let cancelling = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let resolveDone: (snapshot: DownloadSnapshot) => void = () => undefined;
  const done = new Promise<DownloadSnapshot>((resolve) => {
    resolveDone = resolve;
  });

  const ended = (): boolean => FINAL.has(store.snapshot().state);
  const started = (): boolean => store.snapshot().state === 'started';

  const finish = (state: DownloadSnapshot['state'], error: AttachmentTransportErrorCode | null): void => {
    if (ended()) return;
    owned.delete(key);
    clearTimeout(timer);
    preparing.abort();
    frame?.remove();
    frame = null;
    store.set({ state, error });
    resolveDone(store.snapshot());
  };
  const tellWorker = (kind: string): Promise<{ known: boolean }> => (
    worker ? askWorker<{ known: boolean }>(worker, { kind, key }) : Promise.resolve({ known: false })
  );
  /** Ended by this page: before the hand-over it failed, afterwards it was interrupted. */
  const stop = (error: AttachmentTransportErrorCode): void => {
    if (ended()) return;
    forget(worker, key);
    finish(started() ? 'interrupted' : 'failed', error);
  };

  /** A final state the worker sent just before it forgot the key may still be on its way. */
  const settle = async (state: DownloadSnapshot['state'], error: AttachmentTransportErrorCode): Promise<void> => {
    await Promise.race([done, wait(1000)]);
    finish(state, error);
  };
  /**
   * A worker that was stopped forgets the key, and the browser's body broke
   * off. Asking is also an event that helps keep a working worker alive.
   */
  const watch = async (missed = 0): Promise<void> => {
    let silent = missed;
    try {
      const { known } = await tellWorker('status');
      silent = 0;
      if (!known) await settle(started() ? 'interrupted' : 'failed', 'worker_stopped');
    } catch {
      silent += 1;
      if (silent > 2) finish('unknown', 'worker_unreachable');
    }
    if (!ended()) timer = setTimeout(() => void watch(silent), CHECK_MS);
  };

  const entry: Owned = {
    target: '',
    registration: () => null,
    onState: (state, bytes, reason) => {
      if (ended()) return;
      if (state === 'consumed') {
        consumed = true;
        clearTimeout(timer);
        timer = setTimeout(() => void watch(), CHECK_MS);
      } else if (state === 'started' || state === 'progress') {
        store.set({ state: 'started', bytes });
      } else if (state === 'delivered') {
        store.set({ bytes });
        finish('delivered', null);
      } else if (state === 'failed' || state === 'interrupted') {
        store.set({ bytes });
        if (cancelling) finish('cancelled', null);
        else finish(state, reason ?? 'network');
      }
    },
    retire: () => stop('retired'),
  };

  const run = async (): Promise<void> => {
    entry.target = await pinTarget(true);
    if (ended()) return;
    await connected();
    if (ended()) return;
    const identity = options.identity ?? await identify(source, preparing.signal);
    if (ended()) return;
    store.set({ size: identity.size });
    const next = await connected();
    if (ended()) return;
    worker = next;
    try {
      await register(worker, {
        key, mode: 'download', path: sourcePath(source), etag: identity.etag, size: identity.size, filename: options.filename,
      });
    } finally {
      // Whatever ended it meanwhile; `stop` does the same when this throws.
      if (ended()) forget(worker, key);
    }
    if (ended()) return;
    timer = setTimeout(() => stop('expired'), UNUSED_MS);
    frame = navigate(ADDRESS_PREFIX + key, () => {
      // A download never renders. A loaded page is a refusal or, with no
      // worker in between, the server's own answer.
      setTimeout(() => {
        if (!consumed) stop('not_intercepted');
      }, 1000);
    });
  };
  owned.set(key, entry);
  run().catch((error: unknown) => stop(codeOf(error)));

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    done,
    cancel: async () => {
      if (ended() || cancelling) return done;
      cancelling = true;
      if (!frame) { // Nothing was handed to the browser yet.
        forget(worker, key);
        finish('cancelled', null);
        return done;
      }
      try {
        const { known } = await tellWorker('retire');
        if (known || !started()) finish('cancelled', null);
        else await settle('unknown', 'worker_stopped');
      } catch {
        finish('unknown', 'worker_unreachable');
      }
      return done;
    },
  };
}

/**
 * Navigate a hidden frame, not the app: if the address is ever answered by
 * something else the app stays where it is. Without `allow-scripts` nothing
 * that answers can run.
 */
function navigate(url: string, onRendered: () => void): HTMLIFrameElement {
  const frame = document.createElement('iframe');
  frame.hidden = true;
  frame.title = '';
  frame.setAttribute('aria-hidden', 'true');
  frame.setAttribute('sandbox', 'allow-downloads allow-same-origin');
  frame.referrerPolicy = 'same-origin';
  frame.addEventListener('load', onRendered);
  frame.src = url;
  document.body.append(frame);
  return frame;
}

export const browserAttachmentTransport: AttachmentTransport = {
  availability: async () => {
    try {
      await connected();
      return { available: true };
    } catch (error) {
      return { available: false, reason: codeOf(error) };
    }
  },
  identify,
  registerMedia,
  startDownload,
  retireAll,
};
