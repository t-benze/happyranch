/** P5 send receipts only. Transfer orchestration and composer UI live elsewhere. */
import { request } from './client';
import { namingDeliveryPath } from './identities';
import type {
  ThreadFileControl, ThreadFileError, ThreadFileContentRefusal,
} from './threadFiles.generated';

export interface FileCommit {
  version: 1;
  send_id: string;
  operation_ids: string[];
}

export interface ThreadMessageOperationStatus {
  version: 1;
  send_id: string;
  state: 'not_started' | 'checking' | 'committing' | 'committed' | 'failed' | 'held';
  thread_id: string | null;
  message_seq: number | null;
  error: ThreadFileError | ThreadFileContentRefusal | null;
}

export function getThreadMessageOperationStatus(
  slug: string, sendId: string, control: ThreadFileControl, signal?: AbortSignal, target?: string,
  namingGeneration?: string,
): Promise<ThreadMessageOperationStatus> {
  const proof = new TextEncoder().encode(JSON.stringify(control));
  if (proof.byteLength > 4096) throw new Error('invalid_file_proof');
  const encoded = btoa(String.fromCharCode(...proof))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const base = namingGeneration ? `${namingDeliveryPath(slug)}/${namingGeneration}` : `/orgs/${encodeURIComponent(slug)}`;
  return request(`${base}/thread-message-operations/${encodeURIComponent(sendId)}/status`, {
    method: 'POST', body: control, signal, replayOnUnauthorized: false, pinnedTarget: target,
    redirect: namingGeneration ? 'error' : undefined,
    headers: { 'X-HappyRanch-File-Proof': encoded },
  });
}
