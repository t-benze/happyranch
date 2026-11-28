/**
 * Pure model for Settings → Secrets (org secrets v1, Slice C).
 *
 * No React, DOM or `@/` imports, so `web/scripts/org-secrets.test.mjs` can
 * check the production rules with plain `node --test`:
 * - `secretsAccess`: what the pane may show and offer (remote, pending
 *   target status, locked key, concealment support, a held owner).
 * - `classifyMutationError`: an error code → confirmed no-save (with the
 *   copy kind and field) or UNKNOWN. Anything not positively recognised is
 *   unknown: a mutation is never treated as "not saved" by guesswork.
 * - `matchesDirectReply` / `matchesReceipt` (O-MATCH): only a reply for the
 *   attempt's own org, target, operation id, action and name proves success.
 * - `ownerDraft`: the owner-registry draft snapshot. It never carries the
 *   value; value edits are only counted, so every edit is a new revision and
 *   earlier discard consent goes stale.
 *
 * The daemon's error `message` is never used for copy.
 */

export type SecretAction = 'create' | 'replace' | 'delete';

/** The one mutation a form has sent (kept until its result is known). */
export interface SecretAttempt {
  org: string;
  /** Target generation the attempt was sent under ('browser' in a browser). */
  target: string;
  action: SecretAction;
  name: string;
  operationId: string;
}

// ---------------------------------------------------------------- access

export interface SecretsAccessInput {
  /** Remote Host name when the active target is remote, else null. */
  remoteHost: string | null;
  /** Target generation; null while native target status is still unknown. */
  targetGeneration: string | null;
  /** Last successful metadata read's key state, or null when none. */
  keyState: 'available' | 'locked' | null;
  /** True while the metadata read failed (rows, if any, are stale). */
  readFailed: boolean;
  /** The renderer can conceal a multi-line value (`-webkit-text-security`). */
  concealSupported: boolean;
  /** A form or confirmation is open, pending or held unknown. */
  ownerBusy: boolean;
}

export interface SecretsAccess {
  /**
   * `remote`: named unavailability, no reads and no actions.
   * `pending`: target not known yet; no reads and no actions.
   * `local`: this computer's daemon.
   */
  mode: 'remote' | 'pending' | 'local';
  /** Send `GET /secrets` (local only). */
  read: boolean;
  canCreate: boolean;
  canReplace: boolean;
  canDelete: boolean;
  /** Why New/Replace are disabled, when they are shown but unavailable. */
  writeBlockedBy: 'locked' | 'conceal' | null;
}

export function secretsAccess(input: SecretsAccessInput): SecretsAccess {
  const none = { canCreate: false, canReplace: false, canDelete: false, writeBlockedBy: null } as const;
  if (input.remoteHost !== null) return { mode: 'remote', read: false, ...none };
  if (input.targetGeneration === null) return { mode: 'pending', read: false, ...none };
  const current = input.keyState !== null && !input.readFailed;
  const idle = current && !input.ownerBusy;
  const writeBlockedBy = input.keyState === 'locked' ? 'locked' : !input.concealSupported ? 'conceal' : null;
  const canWrite = idle && writeBlockedBy === null;
  return {
    mode: 'local',
    read: true,
    canCreate: canWrite,
    canReplace: canWrite,
    // Delete never reads the key: it stays available while locked.
    canDelete: idle,
    writeBlockedBy: current ? writeBlockedBy : null,
  };
}

/**
 * The computer the selected org is on, for the heading chip and screen-reader
 * context: the selected remote Host's label when remote, else the caller's
 * localized "This computer" (handoff §3 / OS19).
 */
export function contextComputer(remoteHost: string | null, thisComputer: string): string {
  return remoteHost ?? thisComputer;
}

// ---------------------------------------------------------------- errors

/** Copy for a confirmed no-save outcome. */
export type SecretFailureKind =
  | 'invalidName'
  | 'reserved'
  | 'invalidValue'
  | 'emptyValue'
  | 'tooLarge'
  | 'limit'
  | 'exists'
  | 'notFound'
  | 'locked'
  | 'generic';

export type SecretErrorClass =
  | { kind: 'unknown' }
  | { kind: 'failed'; failure: SecretFailureKind; field: 'name' | 'value' | null; code: string };

/**
 * Exact (status, code) pairs that prove the daemon refused before writing.
 * `store_unavailable` on a mutation, `operation_reused`, any 5xx, transport
 * loss and anything unlisted are UNKNOWN (the write may have committed).
 */
const CONFIRMED: Record<string, { status: number; failure: SecretFailureKind; field: 'name' | 'value' | null }> = {
  invalid_request: { status: 422, failure: 'generic', field: null },
  invalid_operation_id: { status: 422, failure: 'generic', field: null },
  invalid_name: { status: 422, failure: 'invalidName', field: 'name' },
  reserved_name: { status: 422, failure: 'reserved', field: 'name' },
  invalid_value: { status: 422, failure: 'invalidValue', field: 'value' },
  empty_value: { status: 422, failure: 'emptyValue', field: 'value' },
  value_too_large: { status: 413, failure: 'tooLarge', field: 'value' },
  environment_budget_exceeded: { status: 413, failure: 'limit', field: 'value' },
  secret_exists: { status: 409, failure: 'exists', field: 'name' },
  secret_not_found: { status: 404, failure: 'notFound', field: null },
  key_locked: { status: 423, failure: 'locked', field: null },
  unauthorized: { status: 401, failure: 'generic', field: null },
  not_found: { status: 404, failure: 'generic', field: null },
  org_unavailable: { status: 409, failure: 'generic', field: null },
  // Native's pre-forward refusal: nothing reached the Host.
  remote_read_only: { status: 403, failure: 'generic', field: null },
};

export function classifyMutationError(error: unknown): SecretErrorClass {
  if (!error || typeof error !== 'object') return { kind: 'unknown' };
  const { status, code } = error as { status?: unknown; code?: unknown };
  if (typeof status !== 'number' || typeof code !== 'string') return { kind: 'unknown' };
  const known = Object.prototype.hasOwnProperty.call(CONFIRMED, code) ? CONFIRMED[code] : undefined;
  if (!known || known.status !== status) return { kind: 'unknown' };
  return { kind: 'failed', failure: known.failure, field: known.field, code };
}

// ---------------------------------------------------------------- O-MATCH

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

function sameKeys(value: Record<string, unknown>, keys: readonly string[]): boolean {
  const own = Object.keys(value).sort();
  const want = [...keys].sort();
  return own.length === want.length && own.every((key, i) => key === want[i]);
}

/** Same org and target as the attempt (a reply from another context never counts). */
export function sameContext(attempt: SecretAttempt, org: string, target: string | null): boolean {
  return attempt.org === org && attempt.target === target;
}

/** O-MATCH (a): the direct 201/200 reply of the attempt's own request. */
export function matchesDirectReply(attempt: SecretAttempt, reply: unknown): boolean {
  if (!isRecord(reply)) return false;
  if (reply.operation_id !== attempt.operationId || reply.name !== attempt.name) return false;
  if (typeof reply.revision !== 'number' || !Number.isInteger(reply.revision)) return false;
  if (attempt.action === 'delete') return sameKeys(reply, ['name', 'deleted', 'revision', 'operation_id']) && reply.deleted === true;
  return sameKeys(reply, ['name', 'updated_at', 'revision', 'operation_id']) && typeof reply.updated_at === 'string';
}

/** O-MATCH (b): a committed receipt for exactly this attempt. */
export function matchesReceipt(attempt: SecretAttempt, receipt: unknown): boolean {
  if (!isRecord(receipt) || receipt.outcome !== 'committed') return false;
  if (receipt.operation_id !== attempt.operationId || receipt.action !== attempt.action || receipt.name !== attempt.name) return false;
  if (typeof receipt.revision !== 'number' || !Number.isInteger(receipt.revision)) return false;
  const base = ['operation_id', 'outcome', 'name', 'revision', 'action'];
  if (attempt.action === 'delete') return sameKeys(receipt, [...base, 'deleted']) && receipt.deleted === true;
  return sameKeys(receipt, [...base, 'updated_at']) && typeof receipt.updated_at === 'string';
}

// ---------------------------------------------------------------- drafts

export type SecretFormMode = 'new' | 'replace';

/**
 * Owner-registry draft snapshot. The value itself is never included (the
 * registry stringifies drafts into its revision key): only how many times it
 * was edited, so any edit to name or value makes a new revision.
 */
export function ownerDraft(form: { mode: SecretFormMode; name: string; valueEdits: number } | null): unknown {
  return form ? { mode: form.mode, name: form.name, valueEdits: form.valueEdits } : null;
}

/** Unsent edits exist (the discard prompt applies). */
export function formDirty(form: { mode: SecretFormMode; name: string; value: string } | null): boolean {
  if (!form) return false;
  return form.mode === 'new' ? form.name !== '' || form.value !== '' : form.value !== '';
}

/** Client-side check: required fields only. The daemon owns syntax and limits. */
export function requiredErrors(form: { mode: SecretFormMode; name: string; value: string }): { name: boolean; value: boolean } {
  return { name: form.mode === 'new' && form.name === '', value: form.value === '' };
}
