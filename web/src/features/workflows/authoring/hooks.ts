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
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '@/lib/api';
import { recoverAuthorWorkflow, saveAuthorWorkflow, useAuthorWorkflow, useAuthorWorkflows, type AuthorDetail } from '@/hooks/workflowAuthoring';
import { WorkflowDrafts, type AuthorReceipt, type WorkflowDocument } from '@/lib/workflowDrafts';
import { fromDocument, mapServerIssues, toDocument, type EditorState, type Issue, type ServerIssue } from './model';

export { useAuthorWorkflow, useAuthorWorkflows };

export const errorCode = (error: unknown): string =>
  error instanceof ApiError ? (error.code ?? `http_${error.status}`) : error instanceof Error ? error.message : 'unknown_error';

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
}

/** Opens (or reopens) the journal draft for an existing identity. */
export async function openExisting(slug: string, detail: Extract<AuthorDetail, { origin: 'org' }>): Promise<DraftLoad> {
  const drafts = new WorkflowDrafts(slug);
  const { key, draft } = await drafts.open(detail.document, detail.high_water, detail.identity, detail.version);
  const journal = await drafts.read();
  const doc = draft.document as WorkflowDocument | undefined;
  return { key, revision: draft.revision, pending: !!journal.entries[key]?.pending, restored: !!doc,
    state: fromDocument(doc ?? detail.document, draft.highWater) };
}

/** Creates a fresh new-workflow draft. The key is kept in the URL so a reload reopens it. */
export async function createDraft(slug: string, state: EditorState): Promise<string> {
  const { key } = await new WorkflowDrafts(slug).open(toDocument(state), state.highWater);
  return key;
}

/** Reopens a create draft by its key; `saved` when its first save already bound an identity. */
export async function openCreate(slug: string, key: string): Promise<DraftLoad | { saved: string } | null> {
  const journal = await new WorkflowDrafts(slug).read();
  if (journal.aliases[key]) return { saved: journal.aliases[key] };
  const entry = journal.entries[key];
  if (!entry?.draft?.document) return null;
  return { key, revision: entry.draft.revision, pending: !!entry.pending, restored: false,
    state: fromDocument(entry.draft.document, entry.draft.highWater) };
}

export interface SavedResult { receipt: AuthorReceipt; dirty: boolean }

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
  // An unedited existing-identity draft holds no document yet; Save stores it first.
  const docStored = useRef(initial.restored || !initial.key.startsWith('org/'));
  useEffect(() => () => { live.current = false; }, []);

  const persist = useCallback((next: EditorState) => {
    latest.current = next;
    chain.current = chain.current.then(async () => {
      if (latest.current !== next) return; // a newer edit supersedes this write
      try {
        const draft = await drafts.edit(keyRef.current, revision.current, toDocument(next), next.highWater);
        revision.current = draft.revision;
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
    setNotice(n => (n === 'restored' ? n : null));
    persist(next);
  }, [persist]);

  /** Re-reads journal custody (storage events from another tab, or after a failure). */
  const refresh = useCallback(async () => {
    try {
      const journal = await drafts.read();
      const current = journal.aliases[keyRef.current] ?? keyRef.current;
      const entry = journal.entries[current];
      if (!live.current || busy.current) return;
      setPhase(p => (entry?.pending ? (p.kind === 'uncertain' ? p : { kind: 'uncertain' }) : p.kind === 'uncertain' ? { kind: 'idle' } : p));
      setStorageError(null);
    } catch (error) {
      if (live.current) setStorageError(errorCode(error));
    }
  }, [drafts]);
  useEffect(() => drafts.subscribe(() => { void refresh(); }), [drafts, refresh]);

  const settle = useCallback((result: SavedResult | null) => {
    void qc.invalidateQueries({ queryKey: ['workflow-authoring', slug] });
    if (!result) { void refresh(); return; }
    if (result.receipt.identity !== keyRef.current) { keyRef.current = result.receipt.identity; setKey(result.receipt.identity); }
    setPhase({ kind: 'idle' });
    setServerIssues([]);
    if (result.dirty) setNotice('earlierSaved');
    else { setDirty(false); docStored.current = false; }
    onSaved(result);
  }, [qc, slug, onSaved, refresh]);

  const save = useCallback(async () => {
    if (busy.current || phase.kind === 'uncertain' || phase.kind === 'saving') return;
    busy.current = true;
    setPhase({ kind: 'saving' });
    setServerIssues([]);
    const submitted = latest.current;
    let sent = false;
    try {
      if (!docStored.current) persist(submitted);
      await chain.current;
      if (persistError.current) throw new Error(persistError.current);
      if (latest.current !== submitted) throw new Error('workflow_draft_stale');
      // The journal refuses the claim (and nothing is sent) without verified storage.
      const result = await saveAuthorWorkflow(slug, keyRef.current, revision.current);
      sent = true;
      busy.current = false;
      settle(result);
    } catch (error) {
      busy.current = false;
      if (!live.current) return;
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
      // have been applied, so only Check save status is offered.
      try {
        const journal = await drafts.read();
        const pending = journal.entries[journal.aliases[keyRef.current] ?? keyRef.current]?.pending;
        setPhase(pending ? { kind: 'uncertain' } : { kind: 'notSent', code });
      } catch (readError) {
        setStorageError(errorCode(readError));
        setPhase(sent ? { kind: 'uncertain' } : { kind: 'notSent', code });
      }
    }
  }, [drafts, persist, phase.kind, settle, slug]);

  const check = useCallback(async () => {
    if (phase.kind !== 'uncertain' || phase.lookup === 'checking') return;
    busy.current = true;
    setPhase({ kind: 'uncertain', lookup: 'checking' });
    try {
      const result = await recoverAuthorWorkflow(slug, keyRef.current);
      busy.current = false;
      settle(result);
    } catch (error) {
      busy.current = false;
      if (!live.current) return;
      const code = errorCode(error);
      if (code === 'workflow_original_required') { void refresh(); setPhase({ kind: 'idle' }); return; }
      // A miss, an error or a mismatched receipt never unlocks or authorizes a resend.
      setPhase({ kind: 'uncertain', lookup: error instanceof ApiError && error.status === 404 ? 'absent' : 'error', detail: code });
    }
  }, [phase, refresh, settle, slug]);

  const discard = useCallback(async () => {
    await chain.current;
    await drafts.discard(keyRef.current, revision.current);
  }, [drafts]);

  return { state, key, phase, notice, serverIssues, setServerIssues, storageError, dirty, change, save, check, discard, setNotice };
}
