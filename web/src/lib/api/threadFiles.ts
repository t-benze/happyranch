/**
 * THR-413 P8: typed wrappers for the P4 thread-file upload routes
 * (`runtime/daemon/routes/thread_files.py`). Wire types and route paths come
 * from the generated `threadFiles.generated.ts`; never hand-edit that file.
 *
 * Every call carries `X-HappyRanch-File-Proof` = unpadded base64url of the
 * UTF-8 Control JSON (≤4096 decoded bytes) — a header, never a query param.
 * Control bodies repeat the identical proof. Calls are sent once
 * (`replayOnUnauthorized: false`): an uncertain effect is reconciled with
 * Status on the ORIGINAL operation ID, never by blind re-send.
 *
 * `target` (optional, last argument) pins the call to the native target
 * generation that owns the whole upload/send operation: a call made after a
 * target switch is Not sent (`NotSentError`) instead of being repinned to the
 * replacement target. Browser mode always pins `browser`.
 */
import { request } from './client';
import { namingDeliveryPath } from './identities';
import {
  threadFileRoutes,
  type ThreadFileBegin,
  type ThreadFileCapabilities,
  type ThreadFileComposeDestination,
  type ThreadFileControl,
  type ThreadFileEndCheck,
  type ThreadFileFounderProof,
  type ThreadFileStatus,
  type ThreadFileThreadDestination,
} from './threadFiles.generated';

export type {
  ThreadFileCapabilities, ThreadFileCapacity, ThreadFileCapacityError, ThreadFileStatus, ThreadFileError,
  ThreadFileContentRefusal, ThreadFileComposeDestination, ThreadFileThreadDestination,
} from './threadFiles.generated';

/** Exact decimal maximum (U08). Mirrors the generated Capabilities literal. */
export const THREAD_FILE_MAX_BYTES: ThreadFileCapabilities['max_file_bytes'] = 1000000000;
/** Total refs per message, including existing refs (U09). */
export const THREAD_FILE_MAX_FILES: ThreadFileCapabilities['max_files'] = 5;
export const THREAD_FILE_CHUNK_BYTES: ThreadFileCapabilities['chunk_bytes'] = 2097152;

/** The web app is the founder surface: its actor proof is `{kind:"founder"}`. */
export const FOUNDER_PROOF: ThreadFileFounderProof = { kind: 'founder' };
export const founderControl = (): ThreadFileControl => ({ version: 1, proof: FOUNDER_PROOF });

/** Unpadded base64url of the UTF-8 Control JSON. Throws when over 4096 bytes. */
export function encodeFileProof(control: ThreadFileControl): string {
  const bytes = new TextEncoder().encode(JSON.stringify(control));
  if (bytes.byteLength > 4096) throw new Error('invalid_file_proof');
  let binary = '';
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function routePath(
  route: { path: string },
  slug: string,
  operationId?: string,
  index?: number,
): string {
  // `request()` adds the `/api/v1` prefix itself.
  return route.path
    .replace(/^\/api\/v1/, '')
    .replace('{slug}', encodeURIComponent(slug))
    .replace('{operation_id}', encodeURIComponent(operationId ?? ''))
    .replace('{index}', String(index ?? 0));
}

const proofHeaders = (control: ThreadFileControl): Record<string, string> => ({
  'X-HappyRanch-File-Proof': encodeFileProof(control),
});

export function getThreadFileCapabilities(
  slug: string, control: ThreadFileControl = founderControl(), signal?: AbortSignal,
): Promise<ThreadFileCapabilities> {
  return request(routePath(threadFileRoutes.thread_file_capabilities, slug), {
    signal, headers: proofHeaders(control), replayOnUnauthorized: false,
  });
}

export interface BeginThreadFileInput {
  destination: ThreadFileComposeDestination | ThreadFileThreadDestination;
  display_name: string;
  content_type: string | null;
  size_bytes: number | null;
}

export interface NamingFileReceiver {
  generation: string;
  comparison: string;
  pinnedTarget: string;
}

function uploadPath(route: { path: string }, slug: string, operationId: string,
                    naming?: NamingFileReceiver, index?: number): string {
  const path = routePath(route, slug, operationId, index);
  return naming ? `${namingDeliveryPath(slug)}/${naming.generation}${path.slice(path.indexOf('/thread-file-operations/'))}` : path;
}

function uploadOptions(control: ThreadFileControl, target?: string, naming?: NamingFileReceiver) {
  return {
    headers: {
      ...proofHeaders(control),
      ...(naming ? { 'X-HappyRanch-Naming-Comparison': naming.comparison } : {}),
    },
    pinnedTarget: naming?.pinnedTarget ?? target,
    redirect: naming ? 'error' as const : undefined,
  };
}

export function beginThreadFile(
  slug: string, operationId: string, input: BeginThreadFileInput,
  control: ThreadFileControl = founderControl(), signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> {
  const body: ThreadFileBegin = { ...control, ...input };
  return request(uploadPath(threadFileRoutes.begin_thread_file, slug, operationId, naming), {
    method: 'PUT', body, signal, replayOnUnauthorized: false, ...uploadOptions(control, target, naming),
  });
}

function putChunk(
  route: { path: string }, slug: string, operationId: string, index: number, chunk: Blob,
  control: ThreadFileControl, signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> {
  return request(uploadPath(route, slug, operationId, naming, index), {
    method: 'PUT', rawBody: chunk, signal, replayOnUnauthorized: false, ...uploadOptions(control, target, naming),
  });
}

export const checkThreadFileChunk = (
  slug: string, operationId: string, index: number, chunk: Blob,
  control: ThreadFileControl = founderControl(), signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> =>
  putChunk(threadFileRoutes.check_thread_file, slug, operationId, index, chunk, control, signal, target, naming);

export const storeThreadFileChunk = (
  slug: string, operationId: string, index: number, chunk: Blob,
  control: ThreadFileControl = founderControl(), signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> =>
  putChunk(threadFileRoutes.store_thread_file, slug, operationId, index, chunk, control, signal, target, naming);

export function checkedThreadFile(
  slug: string, operationId: string, endCheck: { byte_count: number; sha256: string },
  control: ThreadFileControl = founderControl(), signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> {
  const body: ThreadFileEndCheck = { ...control, ...endCheck };
  return request(uploadPath(threadFileRoutes.checked_thread_file, slug, operationId, naming), {
    method: 'POST', body, signal, replayOnUnauthorized: false, ...uploadOptions(control, target, naming),
  });
}

function controlPost(
  route: { path: string }, slug: string, operationId: string,
  control: ThreadFileControl, signal?: AbortSignal, target?: string, naming?: NamingFileReceiver,
  receiptGeneration?: string,
): Promise<ThreadFileStatus> {
  const path = receiptGeneration
    ? `${namingDeliveryPath(slug)}/${receiptGeneration}/thread-file-operations/${encodeURIComponent(operationId)}/${route.path.split('/').at(-1)}`
    : uploadPath(route, slug, operationId, naming);
  return request(path, {
    method: 'POST', body: control, signal, replayOnUnauthorized: false, ...uploadOptions(control, target, naming),
    ...(receiptGeneration ? { redirect: 'error' } : {}),
  });
}

export const finalizeThreadFile = (
  slug: string, operationId: string, control: ThreadFileControl = founderControl(), signal?: AbortSignal,
  target?: string, naming?: NamingFileReceiver,
): Promise<ThreadFileStatus> => controlPost(threadFileRoutes.finalize_thread_file, slug, operationId, control, signal, target, naming);

/** Read-only stored Status (no mutation). Use for every "Check status". */
export const getThreadFileStatus = (
  slug: string, operationId: string, control: ThreadFileControl = founderControl(), signal?: AbortSignal,
  target?: string, namingGeneration?: string,
): Promise<ThreadFileStatus> => controlPost(threadFileRoutes.status_thread_file, slug, operationId, control, signal, target, undefined, namingGeneration);

/** 200 terminal Status, or 202 `cancelling` while an owned worker drains. */
export const cancelThreadFile = (
  slug: string, operationId: string, control: ThreadFileControl = founderControl(), signal?: AbortSignal,
  target?: string, namingGeneration?: string,
): Promise<ThreadFileStatus> => controlPost(threadFileRoutes.cancel_thread_file, slug, operationId, control, signal, target, undefined, namingGeneration);
