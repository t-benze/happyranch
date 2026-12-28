import { clearToken } from '../auth';
import {
  API_PREFIX,
  ApiError,
  fencedText,
  nativeRecoveryErrorFor,
  pinnedToken,
  pinTarget,
  schemeFetch,
  staleOutcome,
  type Fenced,
} from './client';
import { isStaleTarget } from '../native/target';
import { MAX_UPLOAD_FILE_BYTES, prepareMultipartUpload } from './multipart';
import type { ArtifactLifecycle } from './types';
import { NamingDeliveryError } from './identities';

/**
 * The agent identity attributed to browser-driven artifact writes (upload +
 * delete) for audit. Founder is the only actor behind the web artifacts UI; both
 * write paths reuse this single source so the audit attribution stays
 * consistent.
 */
export const ARTIFACT_WRITE_AGENT = 'founder';

export interface ArtifactInfo {
  name: string;
  size_bytes: number;
  generation?: number;
  modified_at: string;
}


export interface UploadArtifactArgs {
  file: File;
  name?: string;
  agent: string;
  /**
   * Optional Shared Artifacts origin metadata (docs/agent-guides/contracts/
   * shared-artifacts.md). Omit all of them for the founder provisional
   * `pending-attribution` upload (pre-ID compose); the server binds it on
   * attach. When a real thread exists, send `threadId` + `purpose` +
   * `retention`. Only supplied fields are sent.
   */
  threadId?: string;
  purpose?: string;
  retention?: 'default' | 'reference';
  naming?: { generation: string; comparison: string; pinnedTarget: string };
}

export interface ListArtifactsResponse {
  artifacts: ArtifactLifecycle[];
}

/** Read a fenced download body; a read finishing after a switch is stale. */
async function fencedBlob(fenced: Fenced): Promise<Blob> {
  let blob: Blob;
  try {
    blob = await fenced.res.blob();
  } catch (error) {
    if (isStaleTarget(fenced.captured)) throw staleOutcome(true);
    throw error;
  }
  if (isStaleTarget(fenced.captured)) throw staleOutcome(true);
  return blob;
}

function parseArtifactError(status: number, body: unknown): ApiError {
  const recovery = nativeRecoveryErrorFor(status, body);
  if (recovery) return recovery;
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

async function uploadWithToken(
  slug: string,
  args: UploadArtifactArgs,
  token: string,
  pinned: string,
): Promise<Fenced> {
  const params = new URLSearchParams({ agent: args.agent });
  if (args.name) params.set('name', args.name);
  if (args.threadId) params.set('thread_id', args.threadId);
  if (args.purpose) params.set('purpose', args.purpose);
  if (args.retention) params.set('retention', args.retention);
  const form = new FormData();
  form.set('file', args.file, args.name ?? args.file.name);
  const upload = await prepareMultipartUpload(
    form,
    new ApiError(413, 'artifact_too_large', {
      code: 'artifact_too_large',
      max_bytes: MAX_UPLOAD_FILE_BYTES,
      size_bytes: args.file.size,
    }),
  );
  const path = args.naming
    ? `/naming-delivery/v1/${args.naming.generation}/threads/shared-attachment`
    : '/artifacts';
  return schemeFetch(`${API_PREFIX}/orgs/${slug}${path}?${params.toString()}`, {
    method: 'POST',
    redirect: args.naming ? 'error' : undefined,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
      ...(args.naming ? { 'X-HappyRanch-Naming-Comparison': args.naming.comparison } : {}),
      ...upload.headers,
    },
    body: upload.body,
    credentials: 'same-origin',
  }, pinned);
}

export async function uploadArtifact(
  slug: string,
  args: UploadArtifactArgs,
): Promise<ArtifactInfo> {
  // F1: one generation per logical operation, pinned before any preparatory
  // await and kept across the 401 re-send (a change never moves targets).
  const pinned = args.naming?.pinnedTarget ?? await pinTarget(false);
  let token = await pinnedToken(false);
  let fenced = await uploadWithToken(slug, args, token, pinned);
  if (!args.naming && fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(false);
    fenced = await uploadWithToken(slug, args, token, fenced.captured);
  }

  let body: unknown = null;
  const text = await fencedText(fenced, false);
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!fenced.res.ok) throw parseArtifactError(fenced.res.status, body);
  const uploaded = body as ArtifactInfo | null;
  if (args.naming && (!uploaded || typeof uploaded.name !== 'string'
      || !Number.isSafeInteger(uploaded.generation))) throw new NamingDeliveryError('notSent');
  return uploaded as ArtifactInfo;
}

async function listWithToken(slug: string, token: string, pinned: string, prefix?: string): Promise<Fenced> {
  const query = prefix ? `?${new URLSearchParams({ prefix }).toString()}` : '';
  return schemeFetch(`${API_PREFIX}/orgs/${slug}/artifacts${query}`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
    },
    credentials: 'same-origin',
  }, pinned);
}

/**
 * GET /api/v1/orgs/{slug}/artifacts[?prefix=]. A read: it never renews. (The
 * server may persist a post-activation legacy discovery deadline once; that is
 * its documented discovery, not a renewal.)
 */
export async function listArtifacts(slug: string, prefix?: string): Promise<ListArtifactsResponse> {
  const pinned = await pinTarget(true);
  let token = await pinnedToken(true);
  let fenced = await listWithToken(slug, token, pinned, prefix);
  if (fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(true);
    fenced = await listWithToken(slug, token, fenced.captured, prefix);
  }

  let body: unknown = null;
  const text = await fencedText(fenced, true);
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!fenced.res.ok) throw parseArtifactError(fenced.res.status, body);
  return body as ListArtifactsResponse;
}

/**
 * The lifecycle entry for exactly `name`, or `null` when the list has none.
 * Uses the list route's prefix filter and keeps only the exact name (a prefix
 * also matches longer sibling names). Read-only: never renews.
 */
export async function getArtifactLifecycle(slug: string, name: string): Promise<ArtifactLifecycle | null> {
  const { artifacts } = await listArtifacts(slug, name);
  return artifacts.find((entry) => entry.name === name) ?? null;
}

/** Body of POST …/artifacts/{name}/renew and …/restore (`ArtifactGrantBody`). */
export interface ArtifactGrantArgs {
  continuingUse: string;
  /** UTC ISO instant inside the server's bounded grant for `retention`. */
  expiresAt: string;
  retention: 'default' | 'reference';
  /** Required (nonblank) for `reference`. */
  reason?: string;
}

async function grantWithToken(
  slug: string,
  name: string,
  action: 'renew' | 'restore',
  args: ArtifactGrantArgs,
  token: string,
  pinned: string,
): Promise<Fenced> {
  const body: Record<string, string> = {
    agent: ARTIFACT_WRITE_AGENT,
    continuing_use: args.continuingUse,
    expires_at: args.expiresAt,
    retention: args.retention,
  };
  if (args.reason !== undefined) body.reason = args.reason;
  return schemeFetch(`${API_PREFIX}/orgs/${slug}/artifacts/${encodeURIComponent(name)}/${action}`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
    credentials: 'same-origin',
  }, pinned);
}

async function grantArtifact(
  slug: string,
  name: string,
  action: 'renew' | 'restore',
  args: ArtifactGrantArgs,
): Promise<ArtifactLifecycle> {
  const pinned = await pinTarget(false);
  let token = await pinnedToken(false);
  let fenced = await grantWithToken(slug, name, action, args, token, pinned);
  if (fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(false);
    fenced = await grantWithToken(slug, name, action, args, token, fenced.captured);
  }
  let body: unknown = null;
  const text = await fencedText(fenced, false);
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!fenced.res.ok) throw parseArtifactError(fenced.res.status, body);
  return body as ArtifactLifecycle;
}

/**
 * Explicit renewal: POST /api/v1/orgs/{slug}/artifacts/{name}/renew, attributed
 * to {@link ARTIFACT_WRITE_AGENT}. Only a deliberate user action calls this;
 * viewing, listing or downloading never does.
 */
export function renewArtifact(slug: string, name: string, args: ArtifactGrantArgs): Promise<ArtifactLifecycle> {
  return grantArtifact(slug, name, 'renew', args);
}

/**
 * Explicit restore of a recoverable (expired, not yet deleted) file with a new
 * bounded grant: POST /api/v1/orgs/{slug}/artifacts/{name}/restore. The server
 * refuses renew for a recoverable file; restore is its renewal path.
 */
export function restoreArtifact(slug: string, name: string, args: ArtifactGrantArgs): Promise<ArtifactLifecycle> {
  return grantArtifact(slug, name, 'restore', args);
}

export function artifactDownloadPath(slug: string, artifactName: string): string {
  return `${API_PREFIX}/orgs/${slug}/artifacts/${encodeURIComponent(artifactName)}`;
}

async function downloadWithToken(
  path: string,
  token: string,
  pinned: string,
  signal?: AbortSignal,
): Promise<Fenced> {
  return schemeFetch(path, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
    },
    credentials: 'same-origin',
    // Always ask the daemon: browsers may keep a header-less 410 indefinitely,
    // so a Retry after an explicit Restore would otherwise replay the refusal.
    cache: 'no-cache',
    ...(signal ? { signal } : {}),
  }, pinned);
}

/** Options for {@link fetchArtifactBlob} / {@link fetchThreadAttachmentBlob}. */
export interface FetchBlobOptions {
  /**
   * Read at most this many bytes of the body, then stop (the rest is never
   * read). `truncated` reports whether the body had more. Omit to read it all.
   */
  maxBytes?: number;
  /** Abort the request/read (e.g. the viewer closed). */
  signal?: AbortSignal;
  /**
   * Called once the final response is known to grant access (2xx status,
   * target still current), before the body is read. Lets the viewer leave its
   * "checking access" state without waiting for the whole body.
   */
  onAccessGranted?: () => void;
}

export interface FetchedBlob {
  blob: Blob;
  /** True when {@link FetchBlobOptions.maxBytes} stopped the read early. */
  truncated: boolean;
  /** Raw length of a full 200 for a bounded preview, when verifiable. */
  fullLength?: number;
}

/** Read at most `maxBytes` of a fenced body; a read finishing after a switch is stale. */
async function fencedBoundedBlob(fenced: Fenced, maxBytes: number): Promise<FetchedBlob> {
  const body = fenced.res.body;
  if (!body) {
    const blob = await fencedBlob(fenced);
    return blob.size > maxBytes
      ? { blob: blob.slice(0, maxBytes, blob.type), truncated: true }
      : { blob, truncated: false };
  }
  const reader = body.getReader();
  const chunks: BlobPart[] = [];
  let total = 0;
  let truncated = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (isStaleTarget(fenced.captured)) throw staleOutcome(true);
      if (done) break;
      const room = maxBytes - total;
      if (value.byteLength > room) {
        if (room > 0) chunks.push(value.slice(0, room));
        total = maxBytes;
        truncated = true;
        break;
      }
      chunks.push(value);
      total += value.byteLength;
    }
  } catch (error) {
    if (isStaleTarget(fenced.captured)) throw staleOutcome(true);
    throw error;
  } finally {
    if (truncated) void reader.cancel().catch(() => undefined);
    else reader.releaseLock();
  }
  const type = fenced.res.headers.get('content-type') ?? '';
  const { status, headers } = fenced.res;
  const length = headers.get('content-length');
  const fullLength = status === 200 && !headers.has('content-range')
    && !headers.has('content-encoding') && length !== null && /^\d+$/.test(length)
    && Number.isSafeInteger(Number(length)) ? Number(length) : undefined;
  return { blob: new Blob(chunks, { type }), truncated, fullLength };
}

/**
 * The single authenticated byte fetch behind both Download and the thread
 * attachment viewer (THR-413): bearer token, one re-send after a 401 with a
 * fresh token under the same pinned target, stale-target fencing, and
 * {@link parseArtifactError} for refusals. Returns the bytes as a Blob; it
 * never creates an object URL or touches the DOM.
 */
async function fetchDownloadBlob(path: string, options: FetchBlobOptions = {}): Promise<FetchedBlob> {
  const { maxBytes, signal, onAccessGranted } = options;
  const pinned = await pinTarget(true);
  let token = await pinnedToken(true);
  let fenced = await downloadWithToken(path, token, pinned, signal);
  if (fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(true);
    fenced = await downloadWithToken(path, token, fenced.captured, signal);
  }

  if (!fenced.res.ok) {
    let body: unknown = null;
    const text = await fencedText(fenced, true);
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = text;
      }
    }
    throw parseArtifactError(fenced.res.status, body);
  }

  if (isStaleTarget(fenced.captured)) throw staleOutcome(true);
  onAccessGranted?.();
  if (maxBytes !== undefined) return fencedBoundedBlob(fenced, maxBytes);
  return { blob: await fencedBlob(fenced), truncated: false };
}

/** Hand already-fetched bytes to the browser as a download under `filename`. */
export function saveBlob(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob);
  try {
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = filename;
    a.click();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

function artifactPath(slug: string, name: string): string {
  return `${API_PREFIX}/orgs/${slug}/artifacts/${encodeURIComponent(name)}`;
}

function threadAttachmentPath(slug: string, threadId: string, attachmentId: string): string {
  const params = new URLSearchParams({ agent: ARTIFACT_WRITE_AGENT });
  return `${API_PREFIX}/orgs/${slug}/threads/${threadId}/attachments/${attachmentId}?${params.toString()}`;
}

/** Fetch an artifact's bytes through the authenticated download route. */
export function fetchArtifactBlob(slug: string, name: string, options?: FetchBlobOptions): Promise<FetchedBlob> {
  return fetchDownloadBlob(artifactPath(slug, name), options);
}

/**
 * Fetch a thread-scoped attachment's bytes through the participation-gated
 * route GET /api/v1/orgs/{slug}/threads/{threadId}/attachments/{attachmentId}.
 */
export function fetchThreadAttachmentBlob(
  slug: string,
  threadId: string,
  attachmentId: string,
  options?: FetchBlobOptions,
): Promise<FetchedBlob> {
  return fetchDownloadBlob(threadAttachmentPath(slug, threadId, attachmentId), options);
}

/**
 * Download an artifact by fetching it with the bearer token (so the daemon
 * authenticates the request) and then triggering a programmatic browser
 * download via an object URL.  Errors are surfaced as ApiError so the UI can
 * show an inline message instead of the browser-native “Needs authorisation”
 * text.
 */
export async function downloadArtifact(slug: string, name: string): Promise<void> {
  const { blob } = await fetchArtifactBlob(slug, name);
  saveBlob(blob, name);
}

/**
 * Download a thread-scoped attachment via the participation-gated route
 * GET /api/v1/orgs/{slug}/threads/{threadId}/attachments/{attachmentId}.
 * Uses the identical bearer-token + retry-on-401 flow as downloadArtifact.
 */
export async function downloadThreadAttachment(
  slug: string,
  threadId: string,
  attachmentId: string,
  displayName: string,
): Promise<void> {
  const { blob } = await fetchThreadAttachmentBlob(slug, threadId, attachmentId);
  saveBlob(blob, displayName);
}

async function deleteWithToken(slug: string, name: string, token: string, pinned: string): Promise<Fenced> {
  const params = new URLSearchParams({ agent: ARTIFACT_WRITE_AGENT });
  return schemeFetch(
    `${API_PREFIX}/orgs/${slug}/artifacts/${encodeURIComponent(name)}?${params.toString()}`,
    {
      method: 'DELETE',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
      },
      credentials: 'same-origin',
    },
    pinned,
  );
}

export async function deleteArtifact(slug: string, name: string): Promise<void> {
  const pinned = await pinTarget(false);
  let token = await pinnedToken(false);
  let fenced = await deleteWithToken(slug, name, token, pinned);
  if (fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(false);
    fenced = await deleteWithToken(slug, name, token, fenced.captured);
  }

  if (!fenced.res.ok) {
    let body: unknown = null;
    const text = await fencedText(fenced, false);
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = text;
      }
    }
    throw parseArtifactError(fenced.res.status, body);
  }
}
