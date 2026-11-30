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
}

export interface ListArtifactsResponse {
  artifacts: ArtifactInfo[];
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
  return schemeFetch(`${API_PREFIX}/orgs/${slug}/artifacts?${params.toString()}`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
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
  const pinned = await pinTarget(false);
  let token = await pinnedToken(false);
  let fenced = await uploadWithToken(slug, args, token, pinned);
  if (fenced.res.status === 401) {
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
  return body as ArtifactInfo;
}

async function listWithToken(slug: string, token: string, pinned: string): Promise<Fenced> {
  return schemeFetch(`${API_PREFIX}/orgs/${slug}/artifacts`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
    },
    credentials: 'same-origin',
  }, pinned);
}

export async function listArtifacts(slug: string): Promise<ListArtifactsResponse> {
  const pinned = await pinTarget(true);
  let token = await pinnedToken(true);
  let fenced = await listWithToken(slug, token, pinned);
  if (fenced.res.status === 401) {
    clearToken();
    token = await pinnedToken(true);
    fenced = await listWithToken(slug, token, fenced.captured);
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
  return { blob: new Blob(chunks, { type }), truncated };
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
