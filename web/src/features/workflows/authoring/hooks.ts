/**
 * Founder workflow authoring reads and the draft/save custody state machine.
 *
 * Saves go only through `saveAuthorWorkflow` /
 * `recoverAuthorWorkflow` (`@/hooks/workflowAuthoring`), which own the operation key, CAS base and receipt
 * readback inside the verified local journal (`lib/workflowDrafts`). This hook
 * never resends an unresolved save: while the journal holds a pending claim the
 * only action is Check save status, which reads the ORIGINAL operation and can
 * confirm only the submitted revision. Later edits stay a separate dirty draft.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '@/lib/api';
import { authorDetailQuery, readAuthorWorkflows, recoverAuthorWorkflow, recoverRetireAuthorWorkflow, retireAuthorWorkflow, saveAuthorWorkflow, useAuthorWorkflow, useAuthorWorkflows, type AuthorDetail, type AuthorSummary } from '@/hooks/workflowAuthoring';
import { WorkflowDrafts, refusedBeforeSend, type AuthorReceipt, type EditorBinding, type RetireClaim, type RetireCoverage, type WorkflowDocument } from '@/lib/workflowDrafts';
import { fromDocument, mapServerIssues, toDocument, type EditorState, type Issue, type ServerIssue } from './model';

export { useAuthorWorkflow, useAuthorWorkflows };

export const errorCode = (error: unknown): string =>
  error instanceof ApiError ? (error.code ?? `http_${error.status}`) : error instanceof Error ? error.message : 'unknown_error';

/** Server refusals meaning authoring storage isn't set up on this org yet (an operator step, not a transient read failure). */
const SETUP_UNAVAILABLE_CODES = new Set(['migration_required']);
export const isSetupUnavailable = (error: unknown): boolean =>
  error instanceof ApiError && SETUP_UNAVAILABLE_CODES.has(error.code ?? '');

// ---------------------------------------------------------------------------

export type SavePhase =
  /** No save is unresolved; Save workflow is available. */
  | { kind: 'idle' }
  | { kind: 'saving' }
  /** The journal holds an unresolved claim (this tab's lost reply, a reload, or another tab). */
  | { kind: 'uncertain'; lookup?: 'checking' | 'absent' | 'error'; detail?: string }
  /** A definite refusal released the claim; the draft is kept for a fresh validated save. */
  | { kind: 'refused'; code: string }
  /** Nothing was sent (local journal unavailable or refused the claim). */
  | { kind: 'notSent'; code: string };

export type DraftNotice = 'restored' | 'earlierSaved' | null;

export interface DraftLoad {
  key: string;
  state: EditorState;
  revision: string;
  pending: boolean;
  restored: boolean;
  /** A create draft whose first save already confirmed; it now edits that identity. */
  aliased?: boolean;
  /** This open's original-operation binding (fresh per open; released when the editor unmounts). */
  binding: EditorBinding;
}

/** Opens (or reopens) the journal draft for an existing identity. */
export async function openExisting(slug: string, detail: Extract<AuthorDetail, { origin: 'org' }>): Promise<DraftLoad> {
  const drafts = new WorkflowDrafts(slug);
  const { key, draft } = await drafts.open(detail.document, detail.high_water, detail.identity, detail.version);
  // A fresh binding: this editor adopts the journal's CURRENT pending claim (if any) as its
  // original operation, never a claim an earlier editor on this page was bound to.
  const binding = drafts.bind(key);
  const { pending } = await drafts.custody(key);
  const doc = draft.document as WorkflowDocument | undefined;
  return { key, binding, revision: draft.revision, pending, restored: !!doc,
    state: fromDocument(doc ?? detail.document, draft.highWater) };
}

/** Creates a fresh new-workflow draft. The key is kept in the URL so a reload reopens it. */
export async function createDraft(slug: string, state: EditorState): Promise<string> {
  const { key } = await new WorkflowDrafts(slug).open(toDocument(state), state.highWater);
  return key;
}

/**
 * Reopens a create draft by its key. Once its first save bound an identity the key is
 * an alias: follow it. Later unsaved edits (or an unresolved save) held under that
 * identity reopen in the editor, keyed by the identity so the next save uses its CAS
 * base. Only a clean identity entry reports `saved`.
 */
export async function openCreate(slug: string, key: string): Promise<DraftLoad | { saved: string } | null> {
  const drafts = new WorkflowDrafts(slug);
  const journal = await drafts.read();
  // An unresolved Delete of the aliased workflow: nothing opens (or is edited) until it is checked.
  WorkflowDrafts.refuseRetirePending(journal, key);
  const identity = journal.aliases[key];
  const entry = journal.entries[identity ?? key];
  if (identity && !entry?.draft?.document) return { saved: identity };
  if (!entry?.draft?.document) return null;
  // A fresh binding, adopting the journal's current pending claim (if any) as the original operation.
  const binding = drafts.bind(identity ?? key);
  if (entry.pending) await drafts.custody(identity ?? key);
  return { key: identity ?? key, binding, revision: entry.draft.revision, pending: !!entry.pending, restored: !!identity, aliased: !!identity,
    state: fromDocument(entry.draft.document, entry.draft.highWater) };
}

/** An unresolved first save of a new workflow, reachable only through its original draft key. */
export interface PendingCreate { key: string; name: string }

/** Unresolved claims and confirmed retirements in this browser's journal. */
export interface PendingSaves {
  /** False until the journal was read once (or found unreadable). */
  ready: boolean;
  identities: ReadonlySet<string>; creates: readonly PendingCreate[]; retires: ReadonlySet<string>;
  /** The unresolved Delete claims themselves: recovery needs no live row (a committed Delete hides it). */
  retireClaims: readonly RetireClaim[];
  /** Definition IDs whose Delete this browser confirmed with a verified receipt (persisted). */
  retiredDefinitions: ReadonlySet<string>;
}
const noPending = (ready: boolean): PendingSaves => ({ ready, identities: new Set(), creates: [], retires: new Set(), retireClaims: [], retiredDefinitions: new Set() });
/** Same-tab journal changes the storage event never reports (it fires only in other tabs). */
const retireEvents = new EventTarget();

/** Only a verified release by this document's PUT can end another flow's binding. */
class RetireRefused extends Event {
  constructor(readonly slug: string, readonly released: RetireClaim, readonly code: string) {
    super('settled');
  }

  matches(slug: string, claim: RetireClaim) {
    return this.slug === slug && this.released.command.identity === claim.command.identity
      && this.released.owner === claim.owner && this.released.key === claim.key && this.released.digest === claim.digest;
  }
}

/**
 * Unresolved saves held in this browser's journal (shown on the list as recovery paths).
 * `identities` are existing workflows; `creates` are first saves whose identity is not
 * known yet, so they are listed by their original draft key and never matched to a row.
 */
export function usePendingSaves(slug: string, { includeSending = false } = {}): PendingSaves {
  const drafts = useMemo(() => new WorkflowDrafts(slug), [slug]);
  const [pending, setPending] = useState<PendingSaves>(() => noPending(false));
  useEffect(() => {
    let live = true;
    const read = () => drafts.read().then(j => {
      if (!live) return;
      const saves = Object.entries(j.entries).filter(([, e]) => e.pending?.action === 'save');
      const retires = Object.entries(j.entries).flatMap(([, e]) => e.pending?.action === 'retire' ? [e.pending] : []);
      setPending({
        ready: true,
        identities: new Set(saves.filter(([, e]) => e.pending?.action === 'save' && e.pending.target !== null).map(([k]) => k)),
        creates: saves.filter(([, e]) => e.pending?.action === 'save' && e.pending.target === null)
          .map(([key, e]) => ({ key, name: e.draft?.document?.name.trim() ?? '' })),
        retires: new Set(retires.map(c => c.command.identity)),
        retireClaims: retires,
        retiredDefinitions: new Set(j.confirmedRetirements ?? []),
      });
    }, () => { if (live) setPending(noPending(true)); });
    void read();
    const off = drafts.subscribe(() => { void read(); });
    const local = () => { void read(); };
    retireEvents.addEventListener('settled', local);
    if (includeSending) retireEvents.addEventListener('pending', local);
    return () => {
      live = false;
      off();
      retireEvents.removeEventListener('settled', local);
      retireEvents.removeEventListener('pending', local);
    };
  }, [drafts, includeSending]);
  return pending;
}

// ---- one editor per workflow per browser (round-6 rule 6) ------------------

const lockName = (slug: string, id: string) => `workflow-editor:1:founder:${slug}:${id}`;

/**
 * Exclusive Web Locks held for one editor route's lifetime: the workflow identity, or a
 * /new/:draftKey draft, plus any create draft key whose first save produced that identity
 * (both name the same journal entry). Another tab that cannot get a lock shows the workflow
 * read-only; there is no take-over. `end()` releases after the editor's queued journal writes
 * finish, so the next editor never starts on a revision that is still being written.
 */
export class EditorHold {
  private release!: () => void;
  private readonly done = new Promise<void>(r => { this.release = r; });
  private readonly drains: Array<() => Promise<unknown>> = [];
  private ended = false;
  private readonly held = new Set<string>();
  constructor(private readonly slug: string) {}

  /** Takes the lock for `id` until `end()`. False while another editor (in any tab) holds it. */
  async add(id: string): Promise<boolean> {
    // Already ours (the route reopens after a detail refetch): never ask again, or it would refuse itself.
    if (this.held.has(id)) return !this.ended;
    for (let attempt = 0; ; attempt += 1) {
      if (this.ended) return false;
      const got = await new Promise<boolean>((granted, failed) => {
        navigator.locks.request(lockName(this.slug, id), { ifAvailable: true }, async lock => {
          granted(!!lock);
          if (lock) await this.done;
        }).catch(failed);
      });
      if (got) { this.held.add(id); return true; }
      if (attempt >= 2) return false;
      // An editor this tab just closed may still be finishing its last journal write.
      await new Promise(r => setTimeout(r, 150));
    }
  }

  drain(settled: () => Promise<unknown>) { this.drains.push(settled); }

  end() {
    if (this.ended) return;
    this.ended = true;
    void Promise.allSettled(this.drains.map(d => d())).then(() => this.release());
  }
}

export type EditorLockState = 'waiting' | 'held' | 'busy' | 'unavailable';

/**
 * Takes the editor lock for `id` while the calling route is mounted. Without Web Locks the
 * editor refuses to open (storage-failure copy); it never edits unlocked.
 */
export function useEditorLock(slug: string, id: string | null): { state: EditorLockState; hold: EditorHold | null } {
  const [lock, setLock] = useState<{ id: string; state: EditorLockState; hold: EditorHold | null } | null>(null);
  useEffect(() => {
    if (!id) return;
    if (!navigator.locks) { setLock({ id, state: 'unavailable', hold: null }); return; }
    let live = true;
    const hold = new EditorHold(slug);
    hold.add(id).then(ok => {
      if (!ok) hold.end();
      if (live) setLock({ id, state: ok ? 'held' : 'busy', hold: ok ? hold : null });
    }, () => { hold.end(); if (live) setLock({ id, state: 'unavailable', hold: null }); });
    return () => { live = false; hold.end(); };
  }, [slug, id]);
  return lock && lock.id === id ? lock : { state: 'waiting', hold: null };
}

/** Adds every create draft key aliased to `identity` to the hold. False if another editor holds one. */
export async function holdAliases(slug: string, hold: EditorHold, identity: string): Promise<boolean> {
  const { aliases } = await new WorkflowDrafts(slug).read();
  for (const [draftKey, target] of Object.entries(aliases)) {
    if (target === identity && !(await hold.add(draftKey))) return false;
  }
  return true;
}

/** Where a confirmed save (or Delete) lands, and what the landing page says about it. */
export interface SavedFlash { saved?: string; savedNewer?: true; savedUnlisted?: true; retired?: string; retiredPreset?: true }

/**
 * Resolves a confirmed receipt by identity. The receipt's definition ID names exactly
 * the confirmed revision, so its detail carries the confirmed name. If a newer version
 * already superseded it (that ID reads 404), land on the identity's current version and
 * say so. If neither read resolves, return to the list with that status.
 */
export async function landingFor(qc: QueryClient, slug: string, receipt: Pick<AuthorReceipt, 'identity' | 'definition_id'>, flash = true)
  : Promise<{ to: string; state?: SavedFlash }> {
  const detail = (id: string) => `/orgs/${slug}/workflows/w/${encodeURIComponent(id)}`;
  try {
    const d = await qc.fetchQuery({ ...authorDetailQuery(slug, receipt.definition_id), staleTime: 0, retry: false });
    if (d.origin === 'org' && d.identity === receipt.identity) {
      return { to: detail(d.definition_id), state: flash ? { saved: d.document.name.trim() } : undefined };
    }
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) return { to: `/orgs/${slug}/workflows`, state: flash ? { savedUnlisted: true } : undefined };
  }
  try {
    const list = await readAuthorWorkflows(slug);
    const row = list.find(w => w.identity === receipt.identity);
    if (row) return { to: detail(row.definition_id), state: flash ? { savedNewer: true } : undefined };
  } catch { /* fall through to the list */ }
  return { to: `/orgs/${slug}/workflows`, state: flash ? { savedUnlisted: true } : undefined };
}

/**
 * `dirty` is true when anything newer than the confirmed revision exists in this
 * editor: a later journal revision, or a local edit whose write failed or has not
 * landed yet.
 */
export interface SavedResult { receipt: AuthorReceipt; dirty: boolean; generation: number }

/**
 * First-creation grant (EM ruling, THR-424 round 3). The authoring list route is
 * Founder-only on the server, so a FRESH successful list read made while this page
 * is mounted is itself the create grant, including an empty or preset-only org.
 * Item `actions` never grant or veto create. Cached success from an earlier page,
 * a read still in flight, and a failed read all allow nothing. `fresh()` re-checks
 * the query state at the moment a draft would be allocated.
 */
export function useCreateAdmission(slug: string) {
  const { q, queryKey, partial, restart } = useAuthorWorkflows(slug);
  const qc = useQueryClient();
  const allowed = q.isSuccess && q.fetchStatus === 'idle';
  const fresh = () => {
    const s = qc.getQueryState(queryKey);
    return !!s && s.status === 'success' && s.fetchStatus === 'idle' && !s.isInvalidated;
  };
  return { q, allowed, fresh, partial, restart };
}

/**
 * Draft custody for one editor. `initial` comes from openExisting/openCreate.
 * Edits persist through a serialized chain so the saved revision always equals
 * what the editor shows at the moment Save is pressed.
 */
export function useDraftCustody(slug: string, initial: DraftLoad, onSaved: (result: SavedResult) => void, initialNotice: DraftNotice = null) {
  const drafts = useMemo(() => new WorkflowDrafts(slug), [slug]);
  const [state, setState] = useState(initial.state);
  const [key, setKey] = useState(initial.key);
  const [phase, setPhase] = useState<SavePhase>(initial.pending ? { kind: 'uncertain' } : { kind: 'idle' });
  const [notice, setNotice] = useState<DraftNotice>(initialNotice ?? (initial.restored ? 'restored' : null));
  const [serverIssues, setServerIssues] = useState<Issue[]>([]);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(initial.restored);
  const qc = useQueryClient();
  const revision = useRef(initial.revision);
  const keyRef = useRef(initial.key);
  const chain = useRef<Promise<void>>(Promise.resolve());
  const latest = useRef(initial.state);
  const live = useRef(true);
  const busy = useRef(false);
  const persistError = useRef<string | null>(null);
  // Local edit generation, tracked apart from the journal: a failed or pending write
  // leaves `stored` behind `edited`, so a later receipt can never mark this editor clean.
  const edited = useRef(0);
  const stored = useRef(0);
  const unstored = useCallback(() => stored.current !== edited.current || persistError.current !== null, []);
  // An unedited existing-identity draft holds no document yet; Save stores it first.
  const docStored = useRef(initial.restored || !initial.key.startsWith('org/'));
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  // The original-operation binding answers for this editor's keys only while it is mounted.
  const binding = initial.binding;
  useEffect(() => { binding.attach(); return () => binding.detach(); }, [binding]);

  const persist = useCallback((next: EditorState) => {
    latest.current = next;
    const generation = edited.current;
    chain.current = chain.current.then(async () => {
      if (latest.current !== next) return; // a newer edit supersedes this write
      try {
        const draft = await drafts.edit(keyRef.current, revision.current, toDocument(next), next.highWater);
        revision.current = draft.revision;
        stored.current = generation;
        persistError.current = null;
        docStored.current = true;
        if (live.current) setStorageError(null);
      } catch (error) {
        persistError.current = errorCode(error);
        if (live.current) setStorageError(errorCode(error));
        throw error;
      }
    }).catch(() => { /* surfaced through storageError; a send requires a clean flush */ });
  }, [drafts]);

  const change = useCallback((next: EditorState) => {
    setState(next);
    setDirty(true);
    edited.current += 1;
    setNotice(n => (n === 'restored' ? n : null));
    persist(next);
  }, [persist]);

  // Each save or check is one attempt; only the attempt still current may settle, so a
  // verified receipt arriving by two routes (the reply and a lookup) settles once.
  const attempt = useRef(0);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const refreshRef = useRef<() => Promise<void>>(async () => undefined);

  /** `at` is the local edit generation when the save or check began. */
  const settle = useCallback((result: { receipt: AuthorReceipt; dirty: boolean }, at: number, n: number) => {
    void qc.invalidateQueries({ queryKey: ['workflow-authoring', slug] });
    // Fence: a reply that lands after this editor unmounted (Cancel, navigation) never navigates.
    if (!live.current || n !== attempt.current) return;
    attempt.current += 1;
    // Settled by a lookup while the reply is still out: that late reply can no longer settle.
    busy.current = false;
    if (result.receipt.identity !== keyRef.current) {
      keyRef.current = result.receipt.identity;
      binding.cover(result.receipt.identity);
      setKey(result.receipt.identity);
    }
    setPhase({ kind: 'idle' });
    setServerIssues([]);
    // The journal only knows what it stored. A local edit it never stored keeps this editor dirty.
    // Any edit since the request began is newer than the confirmed revision, even if stored.
    const dirty = result.dirty || unstored() || edited.current !== at;
    if (dirty) {
      setNotice('earlierSaved');
      // The receipt removed the journal's copy when its revision matched: the next Save stores this editor's state first.
      if (!result.dirty) docStored.current = false;
    } else { setDirty(false); docStored.current = false; }
    onSaved({ receipt: result.receipt, dirty, generation: at });
    // A different claim still pending in the journal keeps Save locked (bound as the next original).
    void refreshRef.current();
  }, [qc, slug, onSaved, unstored, binding]);

  /**
   * Re-reads journal custody (storage events from another tab, or after a failure). When the
   * claim this page sent is no longer pending, another tab settled it: look up that ORIGINAL
   * operation (never a resend) and settle only on its verified receipt. A claim this page never
   * sent (seen on open, owned by another tab) just unlocks Save; the CAS base still guards it.
   */
  const refresh = useCallback(async () => {
    let custody: Awaited<ReturnType<WorkflowDrafts['custody']>>;
    try {
      custody = await drafts.custody(keyRef.current);
    } catch (error) {
      if (live.current) setStorageError(errorCode(error));
      return;
    }
    if (!live.current) return;
    // An edit whose write failed is still only on this page, whatever the journal says now.
    setStorageError(persistError.current);
    const p = phaseRef.current;
    const { pending, pendingKey, bound } = custody;
    // Unresolved while the journal still holds this editor's original claim (or a claim it can't bind).
    if (pending && (!bound || pendingKey === bound)) {
      if (!busy.current) setPhase(q => (q.kind === 'uncertain' ? q : { kind: 'uncertain' }));
      return;
    }
    if (p.kind !== 'saving' && !(p.kind === 'uncertain' && p.lookup !== 'checking')) return;
    // The original claim left the journal (or a different claim replaced it): look up only that original.
    if (bound) {
      const n = attempt.current, at = edited.current;
      recoverAuthorWorkflow(slug, keyRef.current).then(result => settle(result, at, n), () => { /* Check save status stays offered */ });
    } else if (p.kind === 'uncertain' && !busy.current) {
      setPhase({ kind: 'idle' });
    }
  }, [drafts, settle, slug]);
  refreshRef.current = refresh;
  useEffect(() => drafts.subscribe(() => { void refresh(); }), [drafts, refresh]);

  const save = useCallback(async () => {
    if (busy.current || phase.kind === 'uncertain' || phase.kind === 'saving') return;
    busy.current = true;
    const n = ++attempt.current;
    setPhase({ kind: 'saving' });
    setServerIssues([]);
    const submitted = latest.current;
    const at = edited.current;
    // Only failures proven to happen before the request could leave say "nothing was sent":
    // this editor's own flush checks, or a journal refusal of the claim itself.
    let sent = false;
    try {
      if (!docStored.current || unstored()) persist(submitted);
      await chain.current;
      if (persistError.current) throw new Error(persistError.current);
      if (latest.current !== submitted) throw new Error('workflow_draft_stale');
      // From here the request may leave at any moment: an outcome we cannot verify is uncertain.
      sent = true;
      const result = await saveAuthorWorkflow(slug, keyRef.current, revision.current);
      busy.current = false;
      settle(result, at, n);
    } catch (error) {
      busy.current = false;
      if (!live.current || n !== attempt.current) return;
      const code = errorCode(error);
      if (error instanceof ApiError && error.status === 422 && code === 'invalid_document') {
        const detail = error.detail as { issues?: ServerIssue[]; detail?: { issues?: ServerIssue[] } } | null;
        setServerIssues(mapServerIssues(submitted, detail?.issues ?? detail?.detail?.issues ?? []));
        setPhase({ kind: 'refused', code });
        return;
      }
      if (error instanceof ApiError && [409, 413, 422].includes(error.status)
        && ['base_version_stale', 'preset_read_only', 'retired', 'org_secret_content_refused', 'request_too_large', 'invalid_request'].includes(code)) {
        setPhase({ kind: 'refused', code });
        return;
      }
      // Anything else: custody decides. A surviving claim means the request may
      // have been applied, so only Check save status is offered. Without a readable
      // journal, only a proven pre-send failure says nothing was sent; anything after
      // the claim is uncertain, and Check save status rereads the original once
      // storage works again (it never resends).
      const proven = !sent || refusedBeforeSend(error);
      setPhase(proven ? { kind: 'notSent', code } : { kind: 'uncertain' });
      // A pending claim (this one, or another tab's) turns this into Check save status.
      void refresh();
    }
  }, [persist, phase.kind, refresh, settle, slug, unstored]);

  const check = useCallback(async () => {
    if (phase.kind !== 'uncertain' || phase.lookup === 'checking') return;
    busy.current = true;
    const n = ++attempt.current;
    setPhase({ kind: 'uncertain', lookup: 'checking' });
    const at = edited.current;
    try {
      const result = await recoverAuthorWorkflow(slug, keyRef.current);
      busy.current = false;
      settle(result, at, n);
    } catch (error) {
      busy.current = false;
      if (!live.current || n !== attempt.current) return;
      const code = errorCode(error);
      // No pending claim and none sent from this page: nothing is unresolved here.
      if (code === 'workflow_original_required') { setPhase({ kind: 'idle' }); return; }
      // A miss, an error or a mismatched receipt never unlocks or authorizes a resend.
      setPhase({ kind: 'uncertain', lookup: error instanceof ApiError && error.status === 404 ? 'absent' : 'error', detail: code });
    }
  }, [phase, settle, slug]);

  /** True while an edit shown here is not verified in the journal (a failed or still-pending write). */
  const localOnly = useCallback(async () => { await chain.current; return unstored(); }, [unstored]);
  const localOnlyNow = unstored;
  /** Local edit generation: compare before and after an async step to detect edits made meanwhile. */
  const generation = useCallback(() => edited.current, []);

  const discard = useCallback(async () => {
    await chain.current;
    await drafts.discard(keyRef.current, revision.current);
  }, [drafts]);

  /** Settles once every queued journal write has finished (the editor lock is held until then). */
  const drained = useCallback(() => chain.current, []);

  return { state, key, phase, notice, serverIssues, setServerIssues, storageError, dirty, change, save, check, discard, setNotice, localOnly, localOnlyNow, generation, drained };
}

// ---- Delete / Remove from organization (org-workflow-retire@1) -------------

/**
 * Definition IDs this page confirmed retired: their detail and edit URLs land on the list, and a list
 * read that was already in flight can't bring the row back. A fresh document uses the journal's
 * persisted `confirmedRetirements` instead (see `usePendingSaves`).
 */
const retiredHere = new Set<string>();
// The sender and an original-key lookup can both verify one receipt, even
// across list mounts. Keep the effect guard for this document like retiredHere.
const settledRetires = new Set<string>();
export const retireOperation = (slug: string, c: RetireClaim): string =>
  JSON.stringify([slug, c.command.identity, c.definition, c.owner, c.key, c.digest]);
export const retireSettled = (slug: string, c: RetireClaim): boolean => settledRetires.has(retireOperation(slug, c));
export const wasRetired = (slug: string, definitionId: string): boolean => retiredHere.has(slug + ' ' + definitionId);
/** Rows this page confirmed deleted are never rendered again, whatever a late list read returns. */
export const withoutRetired = (slug: string, rows: readonly AuthorSummary[]): AuthorSummary[] => rows.filter(r => !wasRetired(slug, r.definition_id));

export type RetirePhase =
  | { kind: 'closed' }
  /** Taking the editor lock and reading this browser's journal before anything can be sent. */
  | { kind: 'opening' }
  | { kind: 'confirm'; unsaved: boolean }
  | { kind: 'sending' }
  /** Another tab of this browser has this workflow's editor open (rule 6): nothing can be sent here. */
  | { kind: 'busy' }
  /** The original request may or may not have applied; only Check status (that request) is offered. */
  | { kind: 'uncertain'; lookup?: 'checking' | 'absent' | 'error'; detail?: string }
  | { kind: 'refused'; code: string }
  | { kind: 'notSent'; code: string };

/**
 * One Delete/Remove flow for one listed workflow. Opening takes the workflow's exclusive editor
 * lock (rule 6: never from a tab where another tab edits it) and holds it until the dialog closes.
 * Confirm sends once; the journal stores the claim first. An uncertain outcome binds THIS flow to
 * that original claim (or the journal's, after a reload) and Check status reads only it.
 */
export type RetireTarget = Pick<AuthorSummary, 'identity' | 'version' | 'definition_digest' | 'definition_id' | 'origin'>;

/** The workflow an unresolved Delete claim names, for recovery without a live list row or detail. */
export const retireTargetOf = (c: RetireClaim): RetireTarget => ({ identity: c.command.identity, version: c.command.base_version,
  definition_digest: c.command.definition_digest, definition_id: c.definition, origin: c.command.identity.startsWith('release/') ? 'release' : 'org' });

/** A list owns feedback for its rows and journal panel, even when pagination replaces either. */
export const ListRetireNotice = createContext<((flash: SavedFlash) => void) | null>(null);

/**
 * `adopted`: an unresolved claim read from the journal with no live row (the server already hides a
 * committed Delete). The flow is bound to it from the start, so it only ever offers Check status.
 */
export function useRetire(slug: string, w: RetireTarget, name: string, adopted?: RetireClaim) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const notifyList = useContext(ListRetireNotice);
  const [phase, setPhase] = useState<RetirePhase>({ kind: 'closed' });
  const hold = useRef<EditorHold | null>(null);
  // What the open confirmation covers (draft revision or none, and the locked create aliases).
  // Confirm sends only if the journal still matches it exactly when the claim is written.
  const coverage = useRef<RetireCoverage | null>(null);
  // The ORIGINAL claim this flow sent or adopted. Once bound it stays bound until a verified receipt
  // or a definite refusal, even if the journal no longer holds it (another tab settled it).
  const claim = useRef<RetireClaim | null>(adopted ?? null);
  const live = useRef(true);
  const busy = useRef(false);
  const opener = useRef<HTMLElement | null>(null);
  // Mirrors `claim` for rendering: an unresolved claim this flow sent or adopted.
  const [bound, setBound] = useState(!!adopted);
  const bind = useCallback((next: RetireClaim | null) => { claim.current = next; if (live.current) setBound(next !== null); }, []);
  useEffect(() => { live.current = true; return () => { live.current = false; hold.current?.end(); }; }, []);
  const release = useCallback(() => { hold.current?.end(); hold.current = null; coverage.current = null; }, []);

  // The journal reread can still be pending when the old banner is clicked.
  const refusal = useRef<RetireRefused | null>(null);
  useEffect(() => {
    const settled = (event: Event) => {
      if (!(event instanceof RetireRefused) || event.slug !== slug || event.released.command.identity !== w.identity) return;
      refusal.current = event;
      if (!claim.current || !event.matches(slug, claim.current)) return;
      bind(null);
      busy.current = false;
      setPhase(current => current.kind === 'uncertain' ? { kind: 'refused', code: event.code } : current);
    };
    retireEvents.addEventListener('settled', settled);
    return () => retireEvents.removeEventListener('settled', settled);
  }, [slug, w.identity, bind]);

  const done = useCallback((original?: RetireClaim) => {
    // Each channel closes its own binding. Only the first verified receipt
    // can restart reads, otherwise a duplicate would evict a newer dialog.
    release();
    bind(null);
    if (live.current) setPhase({ kind: 'closed' });
    if (original) {
      const operation = retireOperation(slug, original);
      if (settledRetires.has(operation)) return;
      settledRetires.add(operation);
    }
    retiredHere.add(slug + ' ' + w.definition_id);
    qc.removeQueries({ queryKey: authorDetailQuery(slug, w.definition_id).queryKey });
    // Restart even a first read that has only delivered preview rows. A
    // cache write here would count as a fresh success without exhausting the cursor.
    void qc.cancelQueries({ queryKey: ['workflow-authoring', slug, 'list'] });
    void qc.invalidateQueries({ queryKey: ['workflow-authoring', slug] });
    retireEvents.dispatchEvent(new Event('settled'));
    const state: SavedFlash = w.origin === 'release' ? { retired: name, retiredPreset: true } : { retired: name };
    if (notifyList && original) notifyList(state);
    else if (live.current) navigate(`/orgs/${slug}/workflows`, { state });
  }, [qc, slug, w.definition_id, w.origin, name, navigate, notifyList, bind, release]);

  const open = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    // Bound to an original claim: only Check status (that request) is offered. Never the confirmation,
    // never a second send. Checking sends nothing, so no editor lock is taken for it.
    if (claim.current) { busy.current = false; setPhase({ kind: 'uncertain' }); return; }
    setPhase({ kind: 'opening' });
    try {
      if (!navigator.locks) { setPhase({ kind: 'notSent', code: 'workflow_storage_unavailable' }); return; }
      const h = new EditorHold(slug);
      hold.current?.end();
      hold.current = h;
      const ok = await h.add(w.identity).then(got => got && holdAliases(slug, h, w.identity));
      if (!live.current) { h.end(); return; }
      if (!ok) { release(); setPhase({ kind: 'busy' }); return; }
      const drafts = new WorkflowDrafts(slug);
      // Re-read the journal after the lock wait: another tab may have sent, or settled, a Delete of
      // this workflow meanwhile. Never a confirmation then: Check status for a pending original, or
      // the list for a verified one (the same landing as this flow's own receipt).
      const journal = await drafts.read();
      if (!live.current) { h.end(); return; }
      const pending = journal.entries[w.identity]?.pending;
      if (pending?.action === 'retire') { bind(pending); setPhase({ kind: 'uncertain' }); return; }
      if (journal.confirmedRetirements?.includes(w.definition_id)) { done(); return; }
      // Before offering the confirmation: the first-save veto (an unresolved first save might become
      // this workflow) and the editor lock of every create alias it covers, so no other editor can
      // change what it would discard. Confirm revalidates both when it writes the claim.
      const covered = await drafts.retireCoverage(w.identity);
      for (const alias of covered.aliases) {
        if (!(await h.add(alias))) { release(); if (live.current) setPhase({ kind: 'busy' }); return; }
      }
      if (!live.current) { h.end(); return; }
      // A stale tab can outlive the journal's 32 recent redirects. Require a fresh active head
      // under the editor lock, outside the journal lock. Never join a cached or in-flight read.
      const current = await authorDetailQuery(slug, w.definition_id).queryFn({}).catch(() => null);
      if (!live.current) { h.end(); return; }
      if (!current || current.identity !== w.identity || current.definition_id !== w.definition_id
        || current.version !== w.version || current.definition_digest !== w.definition_digest
        || !Array.isArray(current.actions) || !current.actions.includes('retire')) {
        release();
        setPhase({ kind: 'notSent', code: 'workflow_retire_unavailable' });
        return;
      }
      coverage.current = covered;
      setPhase({ kind: 'confirm', unsaved: covered.unsaved });
    } catch (error) {
      release();
      if (live.current) setPhase({ kind: 'notSent', code: errorCode(error) });
    } finally { busy.current = false; }
  }, [slug, w.identity, w.definition_id, w.version, w.definition_digest, bind, release, done]);

  /**
   * Check status from an unconfirmed banner or recovery row: a check-only path, never the confirmation.
   * It binds the claim the page displayed synchronously, before anything awaits, so a peer tab that
   * settles it meanwhile can't turn this into a fresh Delete. An existing binding is kept. No editor
   * lock is taken (checking sends nothing) and no key is minted; if the journal claim later vanishes
   * or changes, Check status still reads only this bound original operation.
   */
  const inspect = useCallback((displayed?: RetireClaim) => {
    if (busy.current) return;
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!claim.current && displayed) {
      if (refusal.current?.matches(slug, displayed)) { setPhase({ kind: 'refused', code: refusal.current.code }); return; }
      bind(displayed);
    }
    setPhase(claim.current ? { kind: 'uncertain' } : { kind: 'uncertain', lookup: 'error', detail: 'workflow_original_required' });
  }, [bind, slug]);

  const confirm = useCallback(async () => {
    // Never a second send while this flow is bound to an unresolved original.
    const covered = coverage.current;
    if (busy.current || !hold.current || !covered || claim.current) return;
    busy.current = true;
    setPhase({ kind: 'sending' });
    try {
      const result = await retireAuthorWorkflow(slug, { ...w, name }, covered,
        () => retireEvents.dispatchEvent(new Event('pending')));
      if (result.receipt) { done(result.claim); return; }
      if (result.refusal) {
        // The verified release must refresh same-tab readers even if Back unmounted this dialog.
        retireEvents.dispatchEvent(new RetireRefused(slug, result.claim, result.refusal));
        if (live.current) setPhase({ kind: 'refused', code: result.refusal });
        return;
      }
      bind(result.claim);
      if (live.current) setPhase({ kind: 'uncertain' });
    } catch (error) {
      // Thrown only before the request could leave: the journal refused or couldn't store the claim.
      // Browser storage itself failed (quota, denied access): reported as unavailable storage.
      // `workflow_retire_changed`: what the confirmation covered changed; only a fresh one may send.
      if (refusedBeforeSend(error)) release();
      // The one-key rule (`WorkflowDrafts.retire`): this definition already has a Delete. A verified one
      // lands on the list; a pending one offers only Check status for that original operation.
      if (refusedBeforeSend(error) && errorCode(error) === 'workflow_retire_confirmed') { done(); return; }
      const original = refusedBeforeSend(error) && errorCode(error) === 'workflow_retire_pending'
        ? await new WorkflowDrafts(slug).pendingRetire(w.identity).catch(() => undefined) : undefined;
      if (original) { bind(original); if (live.current) setPhase({ kind: 'uncertain' }); return; }
      if (live.current) setPhase(refusedBeforeSend(error) ? { kind: 'notSent', code: error instanceof DOMException ? 'workflow_storage_unavailable' : errorCode(error) } : { kind: 'uncertain' });
    } finally { busy.current = false; }
  }, [slug, w, name, done, bind, release]);

  const check = useCallback(async () => {
    if (busy.current) return;
    const original = claim.current ?? await new WorkflowDrafts(slug).pendingRetire(w.identity).catch(() => undefined) ?? null;
    if (!original) { setPhase({ kind: 'uncertain', lookup: 'error', detail: 'workflow_original_required' }); return; }
    bind(original);
    busy.current = true;
    setPhase({ kind: 'uncertain', lookup: 'checking' });
    try {
      await recoverRetireAuthorWorkflow(slug, original);
    } catch (error) {
      // A miss or a mismatched receipt never proves anything: Check status stays the only action.
      if (live.current && claim.current === original) {
        setPhase({ kind: 'uncertain', lookup: error instanceof ApiError && error.status === 404 ? 'absent' : 'error', detail: errorCode(error) });
      }
      return;
    } finally {
      // A refusal can end this check while its GET is still in flight. Leave any newer flow alone.
      if (claim.current === original) busy.current = false;
    }
    if (claim.current === original) done(original);
  }, [slug, w.identity, done, bind]);

  /** Closing is refused while a request or check is in flight. */
  const close = useCallback(() => {
    if (busy.current) return;
    release();
    setPhase({ kind: 'closed' });
    if ((phase.kind === 'notSent' && phase.code === 'workflow_retire_unavailable')
      || (phase.kind === 'refused' && phase.code === 'retired')) {
      // A preview can still be on its first fetch. Invalidation alone
      // would join that obsolete chain, leaving its actions on screen.
      if (notifyList) void qc.cancelQueries({ queryKey: ['workflow-authoring', slug, 'list'] });
      void qc.invalidateQueries({ queryKey: ['workflow-authoring', slug] });
    }
  }, [release, phase, qc, slug, notifyList]);

  // An unresolved claim this flow sent or adopted: the page shows it after the dialog closes
  // (storage events only arrive from other tabs).
  const unresolved = bound;
  return { phase, open, inspect, confirm, check, close, opener, unresolved };
}
export type RetireFlow = ReturnType<typeof useRetire>;
