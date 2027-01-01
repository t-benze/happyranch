/**
 * Shared HTTP client for the daemon API.
 *
 * Every ``lib/api/*`` module composes this. Feature folders never call
 * ``fetch`` directly — see ``web/ARCHITECTURE.md``.
 */
import { BootstrapError, BootstrapStaleError, clearToken, getToken } from '../auth';
import {
  clearNativeRecovery,
  parseNativeRecovery,
  reportNativeRecovery,
  type NativeRecoveryState,
} from '../nativeRecovery';
import { clearTransientNativeNotice, reportNativeNotice } from '../native/notices';
import {
  captureTarget,
  isNativeTarget,
  isStaleTarget,
  refreshAppStatus,
  targetCustodyHeld,
  targetHeaders,
} from '../native/target';

export const API_PREFIX = '/api/v1';

// A 401 can be consumed by the client before any query observer sees
// it. Views holding private edits must be able to retire their previous
// proof immediately. This signal carries no request or response data.
const unauthorized = new EventTarget();
let unauthorizedVersion = 0;
export const unauthorizedResponseVersion = (): number => unauthorizedVersion;
export function subscribeUnauthorizedResponse(listener: () => void): () => void {
  unauthorized.addEventListener('change', listener);
  return () => unauthorized.removeEventListener('change', listener);
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH';
  body?: unknown;
  params?: Record<string, string | number | boolean | undefined | null>;
  signal?: AbortSignal;
  redirect?: RequestRedirect;
  /** Additional request headers for endpoint-specific concurrency controls. */
  headers?: HeadersInit;
  /**
   * When set, overrides the default master daemon bearer with a scoped token.
   * Used by loopback-only, scoped-token-gated routes (e.g. register-binary).
   * Sends ``Authorization: Bearer <token>`` instead of the cached bearer.
   * A function is prepared only AFTER the target generation is pinned (R3-2),
   * so a token awaited across a target switch never carries the operation to
   * the new target. Either form is sent once, including on 401.
   */
  auth?: { token: string | (() => Promise<string>) };
  /**
   * Opt-in single send. `false`: on a master-bearer 401 the cached bearer is
   * still cleared and re-acquired, but the request is NOT re-sent; the 401 is
   * thrown so the caller's next explicit action uses the fresh bearer. Unset
   * keeps the default one re-send.
   */
  replayOnUnauthorized?: boolean;
  /**
   * Pin a non-GET to a generation captured earlier for a multi-request logical
   * operation (THR-413 P8 upload/send custody). A changed generation is Not
   * sent (`NotSentError`); it is never repinned to the replacement target.
   * Unset keeps the per-request pin.
   */
  pinnedTarget?: string;
  /**
   * Pin a GET to one generation for its whole life, including the bearer
   * re-send after a 401 (THR-441 receipt lookups). A changed generation is a
   * `StaleTargetError`; unlike an ordinary read it is never repinned to the
   * replacement target. Ignored for non-GET requests.
   */
  pinnedRead?: string;
  /** Original operation GET: keep the pin and allow only the bearer retry. */
  originalOperation?: boolean;
  /**
   * Raw binary body (THR-413 P8 upload chunks). Sent verbatim as
   * `application/octet-stream`; mutually exclusive with `body`.
   */
  rawBody?: Blob;
}

export class ApiError extends Error {
  public override readonly name = 'ApiError';

  constructor(
    public readonly status: number,
    public readonly code: string | null,
    public readonly detail: unknown,
  ) {
    super(`API ${status}${code ? ` (${code})` : ''}`);
  }
}

/**
 * A native (desktop) recovery answer: exact `{"detail":{"code":C}}` with 503
 * for no_target/target_starting/target_unreachable/incompatible/busy or 409
 * for target_changed. It is still an `ApiError` (same status/code/detail) so
 * existing per-feature error handling is unchanged; it is never an auth
 * failure and never clears the bearer. See `lib/nativeRecovery.ts`.
 */
export class NativeRecoveryError extends ApiError {
  constructor(public readonly recovery: NativeRecoveryState, detail: unknown) {
    super(recovery.code === 'target_changed' ? 409 : 503, recovery.code, detail);
  }
}

/**
 * If `status`/`body` is exactly a native recovery answer, record it in the
 * app-wide recovery store and return the typed error; otherwise null.
 */
export function nativeRecoveryErrorFor(status: number, body: unknown): NativeRecoveryError | null {
  const recovery = parseNativeRecovery(status, body);
  if (!recovery) return null;
  if (recovery.code === 'busy') {
    // W-1: host busy is transient and never page-blocking.
    reportNativeNotice('busy');
  } else if (!(recovery.code === 'target_changed' && isNativeTarget())) {
    // Desktop 409 is handled by re-reading app.status (schemeFetch), not by
    // a page state; browser mode keeps the S1b behavior.
    reportNativeRecovery(recovery);
  }
  return new NativeRecoveryError(recovery, (body as { detail: unknown }).detail);
}

// ---------------------------------------------------------------------------
// Native bridge v2 request fence (THR-387 S5-W1; spec §12)
// ---------------------------------------------------------------------------

/**
 * A response (or failure) for a request captured under an older target
 * generation. It is dropped: no cache write, toast or draft update. It is a
 * `NativeRecoveryError` (409 target_changed) so latched read owners retry it
 * like an explicit Retry; it is never recorded as a page recovery state.
 */
export class StaleTargetError extends NativeRecoveryError {
  constructor() {
    super({ code: 'target_changed' }, { code: 'target_changed' });
  }
}

/**
 * A change refused by native before it was forwarded (409 target_changed, or
 * no generation known yet). It was not sent and is never retried
 * automatically; the caller's draft is untouched.
 */
export class NotSentError extends NativeRecoveryError {
  constructor() {
    super({ code: 'target_changed' }, { code: 'target_changed' });
  }
}

/**
 * A forwarded change interrupted by a target switch (499 cancelled, a stream
 * error, or a response that arrived after the switch). Its outcome is
 * unknown; it is never retried automatically.
 */
export class ResultUnknownError extends ApiError {
  constructor() {
    super(499, 'cancelled', { code: 'cancelled' });
  }
}

/**
 * Native's exact pre-forward `403 {"detail":{"code":"remote_read_only"}}`
 * (THR-387 S8-2b): a configuration change on a remote Host was refused before
 * any byte reached the Host. It keeps this status/code even when native's
 * `app.stateChanged` (the commit to that remote target) lands before the
 * response headers or during its body: the change was provably not sent, so
 * it is never a Result unknown. No notice or recovery is published; the
 * caller shows the read-only refusal and keeps its draft. Never retried.
 */
export class RemoteReadOnlyError extends ApiError {
  constructor() {
    super(403, 'remote_read_only', { code: 'remote_read_only' });
  }
}

/** Native per-view cap / lock contention (429 too_many_requests); not host busy. */
export class ThrottledError extends ApiError {
  constructor() {
    super(429, 'too_many_requests', { code: 'too_many_requests' });
  }
}

/** Backoff for transient native answers on reads (GET only). */
export const TRANSIENT_RETRY_DELAYS_MS: readonly number[] = [500, 1000, 2000];

/** Exactly `{"detail":{"code":C}}` (incompatible may add side); else null. */
function nativeCodeOf(body: unknown): string | null {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return null;
  const keys = Object.keys(body);
  if (keys.length !== 1 || keys[0] !== 'detail') return null;
  const detail = (body as { detail: unknown }).detail;
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) return null;
  const code = (detail as { code?: unknown }).code;
  if (typeof code !== 'string') return null;
  const extra = Object.keys(detail).filter((k) => k !== 'code');
  if (extra.length === 0 || (code === 'incompatible' && extra.length === 1 && extra[0] === 'side')) return code;
  return null;
}

const PRE_FORWARD_503 = new Set(['no_target', 'target_starting', 'target_unreachable', 'incompatible', 'busy']);

/** Native answered without forwarding (spec §12 error table). */
function isPreForwardRefusal(status: number, code: string | null): boolean {
  return (
    (status === 409 && code === 'target_changed') ||
    (status === 429 && code === 'too_many_requests') ||
    (status === 503 && code !== null && PRE_FORWARD_503.has(code))
  );
}

/** Exactly native's pre-forward remote read-only refusal (S8-2b), by status and body. */
function isRemoteReadOnlyRefusal(status: number, code: string | null): boolean {
  return status === 403 && code === 'remote_read_only';
}

/** A change's body text that is exactly native's remote read-only refusal. */
function remoteReadOnlyText(status: number, text: string): boolean {
  if (status !== 403) return false;
  try {
    return isRemoteReadOnlyRefusal(status, nativeCodeOf(JSON.parse(text)));
  } catch {
    return false;
  }
}

async function peekNativeCode(res: Response): Promise<string | null> {
  if (res.status !== 403 && res.status !== 409 && res.status !== 429 && res.status !== 499 && res.status !== 503) return null;
  try {
    return nativeCodeOf(JSON.parse(await res.clone().text()));
  } catch {
    return null;
  }
}

function sleep(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'));
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

/** Outcome for a request whose captured generation is no longer current. */
export function staleOutcome(read: boolean): Error {
  if (read) return new StaleTargetError();
  reportNativeNotice('result_unknown');
  return new ResultUnknownError();
}

function notSent(): NotSentError {
  reportNativeNotice('not_sent');
  return new NotSentError();
}

/**
 * Pin the target generation for one logical operation (F1). Call it before
 * any preparatory await (bearer bootstrap, multipart preparation) and keep
 * the result across the bearer re-send. Browser: always `browser`.
 * Desktop with no known generation: a change is not sent; a read fails as a
 * 409 recovery answer.
 */
export async function pinTarget(read: boolean): Promise<string> {
  try {
    return await captureTarget();
  } catch {
    if (!read) throw notSent();
    reportNativeRecovery({ code: 'target_changed' });
    throw new NativeRecoveryError({ code: 'target_changed' }, { code: 'target_changed' });
  }
}

/**
 * Re-validate a pinned generation immediately before a (re)send. Unchanged:
 * the same pin. Changed: a change is never sent to the new target (Not sent;
 * this send never left the page); a read re-pins once to the new generation
 * (GETs may refetch under the new generation, spec §12).
 */
export async function repinBeforeSend(pinned: string, read: boolean): Promise<string> {
  if (!isStaleTarget(pinned)) return pinned;
  if (!read) throw notSent();
  return pinTarget(true);
}

/** A strict pin (`pinnedRead`): a changed generation is stale, never repinned. */
function strictPin(pinned: string, read: boolean): string {
  if (isStaleTarget(pinned)) throw staleOutcome(read);
  return pinned;
}

/**
 * The bearer for an operation pinned under the current generation. A failed
 * bootstrap whose error body arrived after a target switch (R2-3) published
 * nothing; it is stale for a read and Not sent for a change (nothing left the
 * page for the operation itself).
 */
export async function pinnedToken(read: boolean): Promise<string> {
  return pinnedTokenFrom(getToken, read);
}

async function pinnedTokenFrom(prepare: () => Promise<string>, read: boolean): Promise<string> {
  try {
    return await prepare();
  } catch (error) {
    if (error instanceof BootstrapStaleError) throw read ? new StaleTargetError() : notSent();
    throw error;
  }
}

/**
 * A failed read whose cause is transient native load (503 busy, 429
 * too_many_requests, including the bearer bootstrap). The query client
 * refetches these once the condition clears (F3); mutations never retry.
 */
export function isTransientNativeFailure(error: unknown): boolean {
  if (error instanceof ThrottledError) return true;
  if (error instanceof NativeRecoveryError) return error.recovery.code === 'busy';
  if (error instanceof BootstrapError) {
    const code = nativeCodeOf(error.detail);
    return (error.status === 503 && code === 'busy') || (error.status === 429 && code === 'too_many_requests');
  }
  return false;
}

/** A successful forwarded response clears recovery and busy/throttled (W-2a). */
export function noteForwardedSuccess(captured: string): void {
  if (isStaleTarget(captured)) return;
  clearNativeRecovery();
  clearTransientNativeNotice();
}

type ReadPolicy = 'ordinary' | 'pinned' | 'original';

export interface Fenced {
  res: Response;
  /** Generation captured at request start (`browser` without a bridge). */
  captured: string;
}

/**
 * Send one scheme API request under the captured target generation.
 *
 * - Captures the generation at start and sends `X-HappyRanch-Target` (desktop
 *   only; never for GET /auth/bootstrap, which does not use this helper).
 * - Stale (generation changed): GET -> StaleTargetError; others ->
 *   ResultUnknownError. Nothing is retried.
 * - 429 too_many_requests / 503 busy: ordinary and pinned GETs show a
 *   notice and retry with backoff. Changes show a notice and fail at once.
 *   Original checks fail locally without announcing a retry or PUT outcome.
 * - Desktop 409 target_changed: re-read app.status. Ordinary and pinned GETs
 *   refetch once on the same generation. Original checks keep the refreshed
 *   page state and fail locally without a refetch.
 *   Changes throw NotSentError and are never retried.
 * - 499 cancelled on a non-GET -> ResultUnknownError.
 * - Exact 403 remote_read_only on a non-GET -> RemoteReadOnlyError, even when
 *   the generation changed before its headers or body (S8-2b; never unknown).
 * Everything else is returned for the caller's existing error handling.
 */
export async function schemeFetch(url: string, init: RequestInit, pinned?: string, policy: ReadPolicy = 'ordinary'): Promise<Fenced> {
  const read = (init.method ?? 'GET').toUpperCase() === 'GET';
  const retryRead = read && policy !== 'original';
  const captured = pinned === undefined
    ? await pinTarget(read)
    : policy === 'ordinary' ? await repinBeforeSend(pinned, read) : strictPin(pinned, read);
  // F2 editor custody: while an editor still shows an older target's data,
  // no change is sent to the current target (the draft stays, Not sent).
  if (!read && targetCustodyHeld()) throw notSent();
  const headers = new Headers(init.headers);
  for (const [k, v] of Object.entries(targetHeaders(captured))) headers.set(k, v);
  let refetched = false;
  for (let attempt = 0; ; attempt += 1) {
    let res: Response;
    try {
      res = await fetch(url, { ...init, headers });
    } catch (error) {
      if (isStaleTarget(captured)) throw staleOutcome(read);
      // F5: a native change whose transfer failed may already have been
      // forwarded (upstream bytes can precede page delivery): unknown, never
      // replayed. A caller's own abort keeps its error.
      if (!read && isNativeTarget() && !init.signal?.aborted) throw staleOutcome(read);
      throw error;
    }
    if (isStaleTarget(captured)) {
      // S8-2b: native may commit the remote target (app.stateChanged) before
      // its pre-forward 403 remote_read_only reaches the page. Only that exact
      // status and body proves nothing was sent; anything else stays unknown.
      if (!read && res.status === 403 && isRemoteReadOnlyRefusal(res.status, await peekNativeCode(res))) {
        throw new RemoteReadOnlyError();
      }
      throw staleOutcome(read);
    }
    if (res.ok) {
      noteForwardedSuccess(captured);
      return { res, captured };
    }
    if (res.status === 401) {
      unauthorizedVersion++;
      unauthorized.dispatchEvent(new Event('change'));
    }
    const code = await peekNativeCode(res);
    // F4: the error body may finish after a switch; never publish a notice
    // or recovery for the new target from an old body. A change the body
    // proves native refused before forwarding is Not sent, else unknown.
    if (isStaleTarget(captured)) {
      if (!read && isPreForwardRefusal(res.status, code)) throw notSent();
      if (!read && isRemoteReadOnlyRefusal(res.status, code)) throw new RemoteReadOnlyError();
      throw staleOutcome(read);
    }
    const transient = (res.status === 429 && code === 'too_many_requests') || (res.status === 503 && code === 'busy');
    if (transient) {
      if (!read || retryRead) reportNativeNotice(res.status === 429 ? 'throttled' : 'busy');
      if (retryRead && attempt < TRANSIENT_RETRY_DELAYS_MS.length) {
        try {
          await sleep(TRANSIENT_RETRY_DELAYS_MS[attempt] as number, init.signal);
        } catch (error) {
          if (isStaleTarget(captured)) throw staleOutcome(read);
          throw error;
        }
        if (isStaleTarget(captured)) throw staleOutcome(read);
        continue;
      }
      if (res.status === 429) throw new ThrottledError();
      throw new NativeRecoveryError({ code: 'busy' }, { code: 'busy' });
    }
    if (res.status === 409 && code === 'target_changed' && isNativeTarget()) {
      await refreshAppStatus();
      if (!read) throw notSent();
      if (isStaleTarget(captured)) throw new StaleTargetError();
      if (retryRead) {
        if (!refetched) {
          refetched = true;
          continue;
        }
        reportNativeRecovery({ code: 'target_changed' });
      }
      throw new NativeRecoveryError({ code: 'target_changed' }, { code: 'target_changed' });
    }
    if (res.status === 499 && code === 'cancelled') throw staleOutcome(read);
    return { res, captured };
  }
}

/**
 * Read a fenced response body. A body read that fails, or that completes
 * after a generation change, is stale (GET) or of unknown outcome (others).
 */
export async function fencedText(fenced: Fenced, read: boolean): Promise<string> {
  let text: string;
  try {
    text = await fenced.res.text();
  } catch (error) {
    if (isStaleTarget(fenced.captured)) throw staleOutcome(read);
    if (!read && isNativeTarget()) throw staleOutcome(read);
    throw error;
  }
  if (isStaleTarget(fenced.captured)) {
    // S8-2b: an exact remote read-only refusal body is still Not sent.
    if (!read && remoteReadOnlyText(fenced.res.status, text)) throw new RemoteReadOnlyError();
    throw staleOutcome(read);
  }
  return text;
}

function buildUrl(path: string, params?: RequestOptions['params']): string {
  const base = `${API_PREFIX}${path.startsWith('/') ? path : `/${path}`}`;
  if (!params) return base;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null) continue;
    qs.set(k, String(v));
  }
  const tail = qs.toString();
  return tail ? `${base}?${tail}` : base;
}

function parseError(status: number, body: unknown): ApiError {
  // FastAPI's structured errors look like {"detail": {"code": "...", ...}}.
  // Some endpoints use a plain string detail. Both shapes flow through here.
  let code: string | null = null;
  let detail: unknown = body;
  if (
    body &&
    typeof body === 'object' &&
    'detail' in body &&
    (body as { detail: unknown }).detail !== undefined
  ) {
    detail = (body as { detail: unknown }).detail;
    if (
      detail &&
      typeof detail === 'object' &&
      'code' in detail &&
      typeof (detail as { code?: unknown }).code === 'string'
    ) {
      code = (detail as { code: string }).code;
    }
  }
  return new ApiError(status, code, detail);
}

async function doFetch(
  url: string,
  init: RequestInit,
  token: string,
  pinned: string,
  policy: ReadPolicy,
): Promise<Fenced> {
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${token}`);
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  headers.set('Accept', 'application/json');
  return schemeFetch(url, { ...init, headers, credentials: 'same-origin' }, pinned, policy);
}

export async function request<T = unknown>(
  path: string,
  opts: RequestOptions = {},
): Promise<T> {
  const url = buildUrl(path, opts.params);
  const init: RequestInit = {
    method: opts.method ?? 'GET',
    signal: opts.signal,
    redirect: opts.redirect,
    headers: opts.headers,
  };
  if (opts.rawBody !== undefined) {
    const headers = new Headers(opts.headers);
    headers.set('Content-Type', 'application/octet-stream');
    init.headers = headers;
    init.body = opts.rawBody;
  } else if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body);
  }

  const read = (init.method ?? 'GET') === 'GET';
  // F1: one generation for the whole logical operation, pinned before the
  // bearer bootstrap and kept across the 401 re-send.
  const pinnedRead = read ? opts.pinnedRead : undefined;
  const policy: ReadPolicy = read && opts.originalOperation ? 'original' : pinnedRead !== undefined ? 'pinned' : 'ordinary';
  const pinned = pinnedRead !== undefined
    ? strictPin(pinnedRead, read)
    : opts.pinnedTarget !== undefined && !read
      ? await repinBeforeSend(opts.pinnedTarget, read)
      : await pinTarget(read);
  let token: string;
  if (opts.auth) {
    // Scoped-token path: use the caller-supplied token (prepared under the pin).
    const supplied = opts.auth.token;
    token = typeof supplied === 'string' ? supplied : await pinnedTokenFrom(supplied, read);
  } else {
    token = await pinnedToken(read);
  }
  let fenced = await doFetch(url, init, token, pinned, policy);

  if (fenced.res.status === 401 && !opts.auth) {
    // Master-bearer retry (scoped tokens are single-use, so skip).
    clearToken();
    token = await pinnedToken(read);
    if (opts.replayOnUnauthorized !== false) {
      // A change is never re-sent to a different target (repinBeforeSend).
      fenced = await doFetch(url, init, token, fenced.captured, policy);
    }
  }
  const res = fenced.res;

  if (res.status === 204) {
    return undefined as T;
  }

  let body: unknown = null;
  const text = await fencedText(fenced, read);
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }

  if (!res.ok) {
    throw nativeRecoveryErrorFor(res.status, body) ?? parseError(res.status, body);
  }
  return body as T;
}
