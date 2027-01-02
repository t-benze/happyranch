import type { AuthorRetire, RetirementReceipt, SetupCommand, SetupReceipt } from './api/workflowSequential';
import { ThrottledError } from './api/client';

export type Destination = { kind: 'node'; key: string } | { kind: 'auto' | 'complete' };
export interface WorkflowDocument {
  format: 'org-workflow@1';
  name: string;
  nodes: Array<{ key: string; name: string; responsibilities: string; paths: Array<{ label: string; to: Destination }> }>;
}
export interface AuthorSave {
  format: 'org-workflow-save@1'; operation_key: string; submitted_revision: string;
  identity: string | null; base_version: number; document: WorkflowDocument;
}
export interface AuthorReceipt {
  format: 'org-workflow-receipt@1'; org_slug: string; principal: 'founder'; action: 'save';
  operation_key: string; submitted_revision: string; request_digest: string; target: string | null;
  base_version: number; identity: string; version: number; source_digest: string; definition_digest: string;
  definition_id: string; settings_id: string; generation: number;
}
interface Draft {
  revision: string; base: number; highWater: string; document?: WorkflowDocument;
}
interface Claim {
  owner: string; key: string; digest: string;
}
interface SaveClaim extends Claim {
  action: 'save'; revision: string; base: number; target: string | null; source: string;
}
interface SetupClaim extends Claim { action: 'setup'; command: SetupCommand }
/**
 * An unresolved Delete/Remove (org-workflow-retire@1), stored before its one send. `name` is display
 * only (recovery without a live row). `discards` is the local draft revision the confirmation
 * discarded (null: none); a confirmed receipt never deletes a draft revision other than that one.
 */
export interface RetireClaim extends Claim { action: 'retire'; command: AuthorRetire; definition: string; name?: string; discards?: string | null }
interface Entry { draft?: Draft; pending?: SaveClaim | SetupClaim | RetireClaim }
const setupSettlementLimit = 32;
/** Definition IDs this browser confirmed retired (newest first): their detail URL lands on the list. */
const retiredLimit = 32;
interface Journal {
  confirmedRetirements?: string[];
  // Keep the latest proof readable by tabs using the original format.
  settledSetup?: Claim;
  earlierSetupSettlements?: Claim[];
  format: 1; org: string; principal: 'founder'; aliases: Record<string, string>; entries: Record<string, Entry>;
}

const id = () => crypto.randomUUID().replaceAll('-', '');
/** The only shipped preset the server lets the founder remove from an organization. */
const CODING = 'release/happyranch/coding';
const digestPattern = /^[a-f0-9]{64}$/;
const definitionPattern = /^seq-definition-[a-f0-9]{64}$/;
const revisionPattern = /^[a-f0-9]{32}$/;
function check(ok: unknown, code = 'workflow_draft_invalid'): asserts ok {
  if (!ok) throw new Error(code);
}

// Only closed command keys (ASCII) and integer numbers occur on the wire.
function canonical<T>(input: T): T {
  if (Array.isArray(input)) return input.map(canonical) as T;
  if (input && typeof input === 'object') {
    return Object.fromEntries(Object.entries(input).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)
      .map(([k, v]) => [k, canonical(v)])) as T;
  }
  check(input === null || typeof input === 'boolean' || Number.isSafeInteger(input)
    || (typeof input === 'string' && !/[\uD800-\uDFFF]/u.test(input)));
  return input;
}
async function hash(input: unknown): Promise<string> {
  const data = new TextEncoder().encode(JSON.stringify(canonical(input)));
  const digest = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
}

function custom(org: string, identity: string): boolean {
  return identity.startsWith('org/' + org + '/') && revisionPattern.test(identity.split('/').slice(2).join('/'));
}
function validate(journal: Journal, org: string) {
  check(journal.format === 1 && journal.org === org && journal.principal === 'founder');
  const earlier = journal.earlierSetupSettlements;
  if (earlier !== undefined) {
    check(journal.settledSetup && Array.isArray(earlier) && earlier.length < setupSettlementLimit);
  }
  if (journal.settledSetup !== undefined) {
    for (const { owner, key, digest } of [journal.settledSetup, ...(earlier ?? [])]) {
      check(typeof owner === 'string' && revisionPattern.test(owner) && typeof key === 'string' && key
        && typeof digest === 'string' && digestPattern.test(digest));
    }
  }
  const retired = journal.confirmedRetirements;
  if (retired !== undefined) {
    check(Array.isArray(retired) && retired.length <= retiredLimit && retired.every(d => typeof d === 'string' && definitionPattern.test(d)));
  }
  for (const [alias, identity] of Object.entries(journal.aliases)) {
    check(revisionPattern.test(alias) && custom(org, identity) && journal.entries[identity] && !journal.entries[alias]);
  }
  for (const [key, { draft, pending }] of Object.entries(journal.entries)) {
    const creating = revisionPattern.test(key);
    check(creating || custom(org, key) || key.startsWith('release/'));
    if (draft) {
      check(revisionPattern.test(draft.revision) && Number.isSafeInteger(draft.base)
        && (creating ? draft.base === 0 : draft.base > 0) && /^[a-f0-9]{16}$/.test(draft.highWater));
      if (draft.document) check(draft.document.format === 'org-workflow@1' && Array.isArray(draft.document.nodes));
    }
    if (pending) {
      check(revisionPattern.test(pending.owner) && digestPattern.test(pending.digest));
      if (pending.action === 'save') {
        check(draft?.document && draft.base === pending.base && pending.target === (creating ? null : key)
          && revisionPattern.test(pending.key) && revisionPattern.test(pending.revision) && digestPattern.test(pending.source));
      } else if (pending.action === 'retire') {
        const c = pending.command;
        check((custom(org, key) || key === CODING) && c?.format === 'org-workflow-retire@1' && c.identity === key
          && c.operation_key === pending.key && revisionPattern.test(pending.key) && revisionPattern.test(c.submitted_revision)
          && Number.isSafeInteger(c.base_version) && c.base_version > 0 && digestPattern.test(c.definition_digest)
          && definitionPattern.test(pending.definition) && (pending.name === undefined || typeof pending.name === 'string')
          && (pending.discards === undefined || pending.discards === null || revisionPattern.test(pending.discards)));
      } else {
        check(pending.action === 'setup' && pending.command.definition.identity === key
          && pending.command.operation_key === pending.key);
      }
    }
  }
}

/** The draft revision (or its absence) and the create aliases a Delete confirmation of `identity` covers. */
export interface RetireCoverage { discards: string | null; unsaved: boolean; aliases: string[] }
function coverageOf(journal: Journal, identity: string): RetireCoverage {
  check(journal.entries[identity]?.pending?.action !== 'setup', 'workflow_setup_pending');
  available(journal, identity);
  const draft = journal.entries[identity]?.draft;
  return { discards: draft?.revision ?? null, unsaved: !!draft?.document,
    aliases: Object.keys(journal.aliases).filter(alias => journal.aliases[alias] === identity).sort() };
}

function available(journal: Journal, key: string) {
  check(!journal.entries[key]?.pending && !journal.aliases[key], 'workflow_draft_locked');
  // A newly discovered identity might be the result of an unresolved create.
  if (custom(journal.org, key) && !journal.entries[key]?.draft) {
    check(!Object.values(journal.entries).some(e => e.pending?.action === 'save' && e.pending.target === null),
      'workflow_draft_locked');
  }
}

/**
 * Errors the journal raised while refusing a save claim, before any request could be
 * sent. Every other failure of `save` (the request, its reply, or recording the
 * receipt) leaves the outcome uncertain.
 */
const beforeSend = new WeakSet<object>();
export const refusedBeforeSend = (error: unknown): boolean => typeof error === 'object' && error !== null && beforeSend.has(error);

/**
 * The unresolved save claim ONE mounted editor is bound to: the claim it sent, or the journal's
 * pending claim it adopted when it opened (for example after a reload). Check save status looks
 * up and settles ONLY that original operation, even if the journal later holds a different
 * (newer) claim, so it can never query, clear or report another revision. The outcome is proven
 * by a verified receipt, never inferred from the claim's absence. Page memory only.
 *
 * A binding lives exactly as long as its editor: each fresh open makes a new one (adopting the
 * journal's CURRENT claim), and an earlier editor's binding is never inherited. An attempt keeps
 * the binding it started with, so a live attempt is never rebound.
 */
export class EditorBinding {
  /** @internal */ claim?: SaveClaim;
  private readonly slots = new Set<string>();
  /** @internal */ constructor(private readonly storageKey: string) {}
  /** Also answers for `key` (a create draft's identity once its first save confirmed). */
  cover(key: string) {
    const slot = this.storageKey + ' ' + key;
    this.slots.add(slot);
    bindings.set(slot, this);
  }
  /** While the editor is mounted, its slots resolve to this binding. */
  attach() { for (const slot of this.slots) bindings.set(slot, this); }
  detach() { for (const slot of this.slots) if (bindings.get(slot) === this) bindings.delete(slot); }
}
const bindings = new Map<string, EditorBinding>();
function sameSave(pending: Entry['pending'], claim: SaveClaim): boolean {
  return pending?.action === 'save' && JSON.stringify(canonical(pending)) === JSON.stringify(canonical(claim));
}

function forget(storageKey: string, claim: SaveClaim) {
  for (const [slot, binding] of bindings) {
    if (slot.startsWith(storageKey + ' ') && sameSave(binding.claim, claim)) delete binding.claim;
  }
}

/** One short, origin-local critical section per change. Never wait for HTTP here. */
export class WorkflowDrafts {
  private readonly storageKey: string;
  constructor(private readonly org: string) {
    check(/^[a-z0-9-]{1,40}$/.test(org));
    this.storageKey = 'workflow-drafts:1:founder:' + org;
  }

  private async access<T>(write: boolean | ((result: T) => boolean), action: (journal: Journal) => Promise<T> | T): Promise<T> {
    check(navigator.locks, 'workflow_storage_unavailable');
    return navigator.locks.request(this.storageKey, async () => {
      const raw = localStorage.getItem(this.storageKey);
      let journal: Journal = { format: 1, org: this.org, principal: 'founder', aliases: {}, entries: {} };
      if (raw !== null) {
        try {
          const record = JSON.parse(raw);
          check(await hash(record.journal) === record.digest);
          validate(record.journal, this.org);
          journal = record.journal;
        } catch {
          // Quarantine unreadable ownership evidence. A reload cannot prove rollback.
          throw new Error('workflow_local_changes_lost');
        }
      }
      const result = await action(journal);
      if (typeof write === 'function' ? write(result) : write) {
        validate(journal, this.org);
        const encoded = JSON.stringify({ journal, digest: await hash(journal) });
        localStorage.setItem(this.storageKey, encoded);
        check(localStorage.getItem(this.storageKey) === encoded, 'workflow_storage_unverified');
      }
      return result;
    });
  }

  subscribe(refresh: () => void) {
    const listener = (event: StorageEvent) => {
      if (event.key === null || event.key === this.storageKey) refresh();
    };
    window.addEventListener('storage', listener);
    return () => window.removeEventListener('storage', listener);
  }

  read() { return this.access(false, j => j); }

  /** A fresh binding for a newly opened editor of `key`, replacing any earlier editor's. */
  bind(key: string) {
    const binding = new EditorBinding(this.storageKey);
    binding.cover(key);
    return binding;
  }

  /** The mounted editor's binding for `key`, or a transient one when no editor is mounted. */
  private binding(key: string) {
    return bindings.get(this.storageKey + ' ' + key) ?? new EditorBinding(this.storageKey);
  }

  /**
   * Journal custody for `key`: whether any claim is pending there, its operation key, and the
   * original save claim the mounted editor is bound to. With no bound claim yet, binds to the journal's
   * pending save claim (adopting it as this editor's original). Never rebinds a bound claim.
   */
  async custody(key: string): Promise<{ pending: boolean; pendingKey?: string; bound?: string }> {
    const binding = this.binding(key);
    const journal = await this.read();
    const pending = journal.entries[journal.aliases[key] ?? key]?.pending;
    if (pending?.action === 'save' && !binding.claim) binding.claim = pending;
    return { pending: !!pending, pendingKey: pending?.key, bound: binding.claim?.key };
  }

  open(document: WorkflowDocument, highWater: string, identity?: string, version = 0) {
    const copy = canonical(document);
    return this.access(true, j => {
      const key = identity ?? id();
      check(!identity || custom(this.org, identity));
      // A Delete of this workflow from this browser is unresolved: nothing opens until it is checked.
      check(j.entries[j.aliases[key] ?? key]?.pending?.action !== 'retire', 'workflow_retire_pending');
      const draft = j.entries[key]?.draft;
      if (draft?.document || draft?.base === version) return { key, draft };
      available(j, key);
      check(!draft || version >= draft.base, 'workflow_draft_stale');
      const next: Draft = { revision: id(), base: version, highWater, ...(identity ? {} : { document: copy }) };
      j.entries[key] = { draft: next };
      return { key, draft: next };
    });
  }

  edit(key: string, parent: string, document: WorkflowDocument, highWater: string) {
    const copy = canonical(document);
    return this.access(true, j => {
      const entry = j.entries[j.aliases[key] ?? key];
      // An unresolved Delete covers this draft: no edit lands until it is checked (it could be discarded).
      check(entry?.pending?.action !== 'retire', 'workflow_retire_pending');
      const draft = entry?.draft;
      check(draft && draft.revision === parent && highWater >= draft.highWater, 'workflow_draft_stale');
      Object.assign(draft, { revision: id(), document: copy, highWater });
      return draft;
    });
  }

  /**
   * Founder-confirmed discard of unsaved local edits. Refused while a save is
   * unresolved: the pending claim and its submitted document stay intact.
   */
  discard(key: string, revision: string) {
    return this.access(true, j => {
      // A confirmed create key is an alias: the draft lives under its identity.
      const target = j.aliases[key] ?? key;
      const entry = j.entries[target];
      check(!entry?.pending, 'workflow_draft_locked');
      const draft = entry?.draft;
      if (!draft) return;
      check(draft.revision === revision, 'workflow_draft_stale');
      if (!draft.base) {
        delete j.entries[target];
      } else {
        draft.revision = id();
        delete draft.document;
      }
    });
  }

  async save(key: string, revision: string, send: (body: AuthorSave) => Promise<AuthorReceipt>) {
    // The editor that pressed Save, captured now: a later editor's binding is never this attempt's.
    const binding = this.binding(key);
    const { pending, body, target } = await this.access(true, async j => {
      // Always save under the journal's verified alias: once a first save confirmed (in any
      // tab), the draft and its CAS base live under the identity, as edit() already follows.
      const target = j.aliases[key] ?? key;
      available(j, target);
      const entry = j.entries[target], draft = entry?.draft;
      check(draft?.document && draft.revision === revision, 'workflow_draft_stale');
      const body: AuthorSave = canonical({ format: 'org-workflow-save@1', operation_key: id(),
        identity: draft.base ? target : null, base_version: draft.base, submitted_revision: revision, document: draft.document });
      check(new TextEncoder().encode(JSON.stringify(body)).length <= 131072, 'request_too_large');
      const pending: SaveClaim = { action: 'save', key: body.operation_key, owner: id(), target: body.identity,
        base: draft.base, revision, digest: await hash(body), source: await hash(body.document) };
      entry.pending = pending;
      return { pending, body, target };
    }).catch((error: unknown) => {
      if (typeof error === 'object' && error !== null) beforeSend.add(error);
      throw error;
    });
    binding.claim = pending;
    let receipt: AuthorReceipt;
    try {
      receipt = await send(body);
    } catch (error) {
      const { status, code } = (error ?? {}) as { status?: number; code?: string };
      if ((status === 422 && (code === 'invalid_document' || code === 'invalid_request'))
        || (status === 413 && code === 'request_too_large')
        || (status === 409 && ['base_version_stale', 'preset_read_only', 'retired', 'org_secret_content_refused'].includes(code ?? ''))) {
        await this.release(target, pending);
      }
      throw error;
    }
    return this.resolve(target, pending, receipt);
  }

  /**
   * Check save status: reads the ORIGINAL operation the mounted editor is bound to (see
   * `EditorBinding`), binding to the journal's pending claim only when nothing is bound yet.
   * A newer claim in the journal is never queried or cleared here. Never resends.
   */
  async recover(key: string, lookup: (operation: string) => Promise<AuthorReceipt>) {
    const binding = this.binding(key);
    const journal = await this.read();
    const target = journal.aliases[key] ?? key;
    const pending = journal.entries[target]?.pending;
    if (pending?.action === 'save' && !binding.claim) binding.claim = pending;
    const claim = binding.claim;
    check(claim, 'workflow_original_required');
    return this.resolve(target, claim, await lookup(claim.key));
  }

  private async release(key: string, claim: SaveClaim | SetupClaim | RetireClaim) {
    const released = await this.access<boolean>(matched => matched, j => {
      const entry = j.entries[key];
      if (entry?.pending?.action !== claim.action) return false;
      if (claim.action === 'save') {
        if (!sameSave(entry.pending, claim)) return false;
      } else if (entry.pending.owner !== claim.owner || entry.pending.key !== claim.key || entry.pending.digest !== claim.digest) return false;
      // Absence alone could mean storage loss. Publish positive evidence
      // atomically with the matching release, never on a late reply.
      if (entry.pending.action === 'setup') {
        if (j.settledSetup) {
          const earlier = j.earlierSetupSettlements ?? [];
          j.earlierSetupSettlements = [j.settledSetup, ...earlier].slice(0, setupSettlementLimit - 1);
        }
        j.settledSetup = { owner: claim.owner, key: claim.key, digest: claim.digest };
      }
      delete entry.pending;
      if (!entry.draft) delete j.entries[key];
      return true;
    });
    if (released && claim.action === 'save') forget(this.storageKey, claim);
    return released;
  }

  private async resolve(key: string, claim: SaveClaim, r: AuthorReceipt) {
    const settingsKey = 'author-save/' + await hash([this.org, claim.key]);
    const fields = ['format', 'org_slug', 'principal', 'action', 'operation_key', 'submitted_revision',
      'request_digest', 'target', 'base_version', 'identity', 'version', 'source_digest', 'definition_digest',
      'definition_id', 'settings_id', 'generation'] satisfies (keyof AuthorReceipt)[];
    check(Object.keys(r).length === fields.length && fields.every(field => Object.hasOwn(r, field))
      && r.format === 'org-workflow-receipt@1' && r.org_slug === this.org && r.principal === 'founder'
      && r.action === 'save' && r.operation_key === claim.key && r.request_digest === claim.digest
      && r.target === claim.target && r.base_version === claim.base && r.submitted_revision === claim.revision
      && r.source_digest === claim.source && r.version === claim.base + 1 && custom(this.org, r.identity)
      && (!claim.target || r.identity === claim.target) && digestPattern.test(r.definition_digest)
      && r.definition_id === 'seq-definition-' + await hash([r.definition_digest])
      && r.settings_id === 'seq-settings-' + await hash([this.org, 'founder', settingsKey])
      && Number.isSafeInteger(r.version) && Number.isSafeInteger(r.generation) && r.generation >= r.version && (claim.target || r.generation === 1),
    'workflow_receipt_mismatch');
    const { dirty } = await this.access<{ changed: boolean; dirty: boolean }>(result => result.changed, async j => {
      const entry = j.entries[key];
      if (!entry?.draft?.document || !sameSave(entry.pending, claim)) {
        // The receipt proves the original Save. A late reply may read the current draft
        // but must never rewrite a successor's journal, even with identical bytes.
        const current = j.entries[r.identity]?.draft;
        return { changed: false, dirty: !!current?.document || current?.base !== r.version };
      }
      const draft = entry.draft;
      if (!claim.target) {
        check(!j.entries[r.identity] && !j.aliases[key], 'workflow_draft_conflict');
        j.aliases[key] = r.identity;
        j.entries[r.identity] = entry;
        delete j.entries[key];
      }
      draft.base = r.version;
      if (draft.revision === claim.revision && await hash(draft.document) === claim.source) delete draft.document;
      delete entry.pending;
      return { changed: true, dirty: !!draft.document };
    });
    forget(this.storageKey, claim);
    return { receipt: r, dirty };
  }

  /** The unresolved Delete/Remove of `identity` held in this browser's journal, if any. */
  async pendingRetire(identity: string): Promise<RetireClaim | undefined> {
    const pending = (await this.read()).entries[identity]?.pending;
    return pending?.action === 'retire' ? pending : undefined;
  }

  /**
   * What a Delete confirmation of `identity` covers, read before it is offered: the exact local
   * draft revision it would discard (null: none) and every create draft key aliased to it. Throws
   * `workflow_setup_pending` for Setup, or `workflow_draft_locked` while a save or unresolved first
   * save that might become it is pending. The caller must hold the editor lock of every alias.
   */
  async retireCoverage(identity: string): Promise<RetireCoverage> {
    return this.access(false, j => coverageOf(j, identity));
  }

  /** Throws `workflow_retire_pending` while an unresolved Delete covers `key` (an identity or a create alias). */
  static refuseRetirePending(journal: Pick<Journal, 'aliases' | 'entries'>, key: string) {
    check(journal.entries[journal.aliases[key] ?? key]?.pending?.action !== 'retire', 'workflow_retire_pending');
  }

  /**
   * Delete (org workflow) or Remove from organization (Coding): ONE send. The operation key,
   * CAS base and request digest are stored in the journal before the request can leave; without
   * verified storage, or while anything for this workflow (or an unresolved first save) is
   * pending, nothing is sent. An unresolved Delete of it (`workflow_retire_pending`) or a recorded
   * verified retirement of `definition_id` (`workflow_retire_confirmed`) refuses before any key is
   * minted. A definite refusal releases the claim. Any other failure keeps it,
   * and only `recoverRetire` (the original operation) can settle it.
   */
  async retire(target: { identity: string; version: number; definition_digest: string; definition_id: string; name?: string },
    covered: RetireCoverage,
    send: (body: AuthorRetire) => Promise<RetirementReceipt>,
    classifyRefusal: (error: unknown) => string | undefined,
  ): Promise<{ claim: RetireClaim; receipt?: RetirementReceipt; refusal?: string; error?: unknown }> {
    const claim = await this.access(true, async j => {
      const key = target.identity;
      check(custom(this.org, key) || key === CODING);
      // The one place a retire operation key is minted. At most one key per definition: an unresolved
      // Delete of it from any tab (only its original operation may settle it), or a verified receipt
      // this browser recorded, refuses before anything is sent and before a key exists.
      WorkflowDrafts.refuseRetirePending(j, key);
      check(!j.confirmedRetirements?.includes(target.definition_id), 'workflow_retire_confirmed');
      // Revalidated in the same critical section that writes the claim: if the draft revision or the
      // aliases changed since the confirmation was offered (for example a first save in another tab
      // resolved into this workflow), nothing is sent and a fresh confirmation is required.
      const now = coverageOf(j, key);
      check(now.discards === covered.discards && now.aliases.join('\n') === covered.aliases.join('\n'), 'workflow_retire_changed');
      const command: AuthorRetire = canonical({ format: 'org-workflow-retire@1', operation_key: id(), submitted_revision: id(),
        identity: key, base_version: target.version, definition_digest: target.definition_digest });
      // The confirmation discards exactly this draft revision (the dialog said so); nothing newer.
      const pending: RetireClaim = { action: 'retire', key: command.operation_key, owner: id(), digest: await hash(command),
        command, definition: target.definition_id, name: target.name ?? '', discards: covered.discards };
      (j.entries[key] ??= {}).pending = pending;
      return pending;
    }).catch((error: unknown) => {
      if (typeof error === 'object' && error !== null) beforeSend.add(error);
      throw error;
    });
    let receipt: RetirementReceipt;
    try {
      receipt = await send(claim.command);
    } catch (error) {
      // Only the PUT can prove a refusal. Publish it to the UI only after verified readback.
      const refusal = classifyRefusal(error);
      if (refusal) {
        try {
          if (await this.release(target.identity, claim)) return { claim, refusal };
        } catch (storageError) { return { claim, error: storageError }; }
      }
      return { claim, error };
    }
    // A reply that can't be verified or recorded leaves the outcome uncertain, bound to this claim.
    try { return { claim, receipt: await this.settleRetire(claim, receipt) }; } catch (error) { return { claim, error }; }
  }

  /** Check status: looks up ONLY `claim`'s original operation, never resends. A miss proves nothing. */
  async recoverRetire(claim: RetireClaim, lookup: (operation: string) => Promise<unknown>) {
    return this.settleRetire(claim, await lookup(claim.key) as RetirementReceipt);
  }

  private async settleRetire(claim: RetireClaim, r: RetirementReceipt) {
    const c = claim.command;
    const fields = ['format', 'org_slug', 'principal', 'action', 'operation_key', 'submitted_revision',
      'request_digest', 'target', 'base_version', 'identity', 'version', 'source_digest', 'definition_digest',
      'definition_id', 'settings_id', 'generation'] satisfies (keyof RetirementReceipt)[];
    check(!!r && typeof r === 'object' && Object.keys(r).length === fields.length && fields.every(field => Object.hasOwn(r, field))
      && r.format === 'org-workflow-receipt@1' && r.org_slug === this.org && r.principal === 'founder' && r.action === 'retire'
      && r.operation_key === claim.key && r.request_digest === claim.digest && r.submitted_revision === c.submitted_revision
      && r.target === c.identity && r.identity === c.identity && r.base_version === c.base_version && r.version === c.base_version
      && r.definition_digest === c.definition_digest && r.definition_id === claim.definition
      && r.definition_id === 'seq-definition-' + await hash([r.definition_digest]) && digestPattern.test(r.source_digest)
      && r.settings_id === null && r.generation === null, 'workflow_receipt_mismatch');
    await this.access(true, j => {
      // Positive, persisted evidence (a reload can't infer it from a 404): the detail URL lands on the list.
      j.confirmedRetirements = [claim.definition, ...(j.confirmedRetirements ?? []).filter(d => d !== claim.definition)].slice(0, retiredLimit);
      const entry = j.entries[c.identity];
      // Another tab may already have recorded this settlement; the verified receipt proves it either way.
      if (entry?.pending?.owner !== claim.owner || entry.pending.key !== claim.key || entry.pending.digest !== claim.digest) return;
      delete entry.pending;
      // Only the draft revision the confirmation discarded goes (and any create alias with it). A
      // different revision (written by a tab that didn't honour the claim) is kept, never deleted.
      if (entry.draft && entry.draft.revision !== claim.discards) return;
      delete j.entries[c.identity];
      for (const [alias, identity] of Object.entries(j.aliases)) if (identity === c.identity) delete j.aliases[alias];
    });
    return r;
  }

  /**
   * The Setup API validates the entire receipt before resolving this promise. `operation`
   * receives the stored claim (send) or the claim the lookup is bound to. A lookup releases
   * only the journal claim of the `original` owner the caller froze; a claim with the same
   * key but another owner is never adopted or released here.
   */
  async setup(command: SetupCommand, operation: (claim: Claim) => Promise<SetupReceipt>, lookup = false,
    original?: Pick<Claim, 'owner' | 'digest'>) {
    const key = command.definition.identity;
    const claim = await this.access(!lookup, async j => {
      const digest = await hash(command);
      if (lookup) {
        const pending = j.entries[key]?.pending;
        // A different tab may already have settled the original, or a different owner holds
        // its key. Its GET can still resolve our in-memory fence, but owns no durable release.
        if (!pending || pending.key !== command.operation_key || original && (pending.owner !== original.owner || original.digest !== digest)) return {
          action: 'setup' as const, command, key: command.operation_key, digest, owner: '',
        };
        check(pending.action === 'setup' && pending.digest === digest, 'workflow_original_required');
        return pending;
      }
      // A Delete of this exact definition confirmed with a verified receipt (any tab) is known
      // retirement: refuse a fresh claim under the lock, so nothing is sent. Lookups are unaffected.
      const retired = j.confirmedRetirements ?? [], pinned = command.definition.definition_digest;
      check(!retired.length || typeof pinned !== 'string' || !retired.includes('seq-definition-' + await hash([pinned])),
        'sequential_definition_retired');
      available(j, key);
      check(!Object.values(j.entries).some(e => e.pending?.action === 'setup'), 'workflow_draft_locked');
      const pending: SetupClaim = { action: 'setup', command, key: command.operation_key, digest, owner: id() };
      (j.entries[key] ??= {}).pending = pending;
      return pending;
    });
    try {
      const saved = await operation(claim);
      check(saved.org_slug === this.org && saved.operation_key === claim.key && await hash(saved.command) === claim.digest,
        'workflow_receipt_mismatch');
      if (claim.owner) await this.release(key, claim);
      return saved;
    } catch (error) {
      const code = (error as { code?: string } | null)?.code;
      if (!lookup && code && ['sequential_settings_request_invalid', 'sequential_settings_generation_stale',
        'sequential_settings_operation_conflict', 'sequential_definition_not_found', 'sequential_definition_conflict',
        'sequential_settings_format_retired', 'sequential_settings_limits_invalid', 'sequential_settings_definition_required',
        'sequential_authority_denied', 'sequential_definition_retired'].includes(code)) await this.release(key, claim);
      // The desktop shell's pre-forward 429 too_many_requests (the client's ThrottledError) proves
      // this PUT never left the app: settle the claim as not sent. Its lookup keeps every miss uncertain.
      else if (!lookup && error instanceof ThrottledError) await this.release(key, claim);
      throw error;
    }
  }
}
