/**
 * Create / edit a founder workflow (THR-424 v4 two-pane editor).
 *
 * Left: a numbered outline listing every permitted route. Right: the selected
 * node's Node name, Assignee responsibilities and Next paths. Save workflow
 * applies directly (no preview or review). An unresolved save locks Save until
 * Check save status reports what happened to that original request only.
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, matchPath, useBlocker, useNavigate, useParams } from 'react-router-dom';
import { ApiError } from '@/lib/api';
import { ArrowDown, ArrowRight, ArrowUp, Plus, Trash2, TriangleAlert, X } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import type { Destination } from '@/lib/workflowDrafts';
/** Plain join: tailwind-merge would read the custom `text-body-sm`/`text-overline` sizes as colours and drop them. */
const cn = (...parts: Array<string | false | null | undefined>): string => parts.filter(Boolean).join(' ');
import { Breadcrumbs } from './Breadcrumbs';
import { createDraft, errorCode, holdAliases, wasRetired, landingFor, openCreate, openExisting, useAuthorWorkflow, useCreateAdmission, useDraftCustody, useEditorLock, usePendingSaves, type DraftLoad, type EditorHold, type SavedResult } from './hooks';
import {
  MAX_NODES, MAX_PATHS, addNode, addPath, blankState, fieldId, isReturn, moveNode, removeNode, removePath, resolve,
  updateNode, updatePath, validate, type EditorState, type Issue,
} from './model';
import { Banner, CantProceedRow, DestinationText, NodeNumber, Tag, editorNames, nodeLabelOf, useWorkflowName } from './parts';
import { PendingCreates, detailPath } from './WorkflowList';
import { WorkflowOpenElsewhere } from './WorkflowDetail';

const inputCls = 'border-border-strong bg-surface-raised text-text-primary w-full rounded-sm border px-2.5 py-2 text-sm focus:border-accent-default focus:outline-none focus-visible:ring-2 focus-visible:ring-ring aria-[invalid=true]:border-danger';

// ---- route wrappers --------------------------------------------------------

export function WorkflowEditRoute(): JSX.Element {
  const { slug = '', definitionId = '' } = useParams();
  const { t } = useTranslation();
  const q = useAuthorWorkflow(slug, definitionId);
  const name = useWorkflowName();
  const [load, setLoad] = useState<DraftLoad | { error: string } | { busy: true } | null>(null);
  const detail = q.data;
  // The hold this route last opened a draft for: a detail refetch never reopens (a reopen would
  // rebind the mounted editor's original operation), only a new hold (a new identity) does.
  const openedFor = useRef<EditorHold | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  // Rule 6: one editor per workflow identity per browser, held for this route's lifetime.
  const lock = useEditorLock(slug, detail?.origin === 'org' && detail.actions.includes('edit') ? detail.identity : null);
  const hold = lock.hold;
  useEffect(() => {
    // Open the journal draft once, only while holding the editor lock. Later refetches (after a
    // save this definition ID may be superseded and read 404) never reopen or unmount a mounted editor.
    if (!hold || openedFor.current === hold || !detail || detail.origin !== 'org' || !detail.actions.includes('edit')) return;
    openedFor.current = hold;
    const current = () => alive.current && openedFor.current === hold;
    openExisting(slug, detail).then(async v => {
      // A create draft whose first save produced this identity edits the same journal entry.
      const ok = await holdAliases(slug, hold, detail.identity);
      if (!ok) hold.end();
      if (current()) setLoad(ok ? v : { busy: true });
    }).catch(e => {
      // A failed open is terminal for this route: no editor exists, so the lock is released now.
      hold.end();
      if (current()) setLoad({ error: errorCode(e) });
    });
  }, [slug, detail, hold]);
  // A workflow this page confirmed deleted: its edit URL lands on the list too.
  if (wasRetired(slug, definitionId)) return <Navigate replace to={`/orgs/${slug}/workflows`} />;
  if (load && !('error' in load) && !('busy' in load) && detail && hold) return <WorkflowEditor key={load.key} slug={slug} load={load} title={name(detail)} definitionId={definitionId} hold={hold} />;
  // A 404 here is usually a version a later save replaced (possibly this browser's own
  // unconfirmed save). The list opens the identity's current version, where an unresolved
  // save still offers Check save status.
  if (q.isError && q.error instanceof ApiError && q.error.status === 404) return <EditGone slug={slug} />;
  if (q.isError) return <OpenError code={errorCode(q.error)} retry={() => void q.refetch()} />;
  if (!detail) return <p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p>;
  // Read-only for everyone without edit (shipped presets, non-founders): show the definition.
  if (detail.origin !== 'org' || !detail.actions.includes('edit')) return <Navigate replace to={detailPath(slug, definitionId)} />;
  // Without Web Locks this browser can't keep to one editor, so editing is refused (never unlocked).
  if (lock.state === 'unavailable') return <OpenError code="workflow_storage_unavailable" />;
  // Open for editing in another tab: read-only here, no take-over and no Save/Check/Discard.
  if (lock.state === 'busy' || (load && 'busy' in load)) return <WorkflowOpenElsewhere d={detail} slug={slug} title={name(detail)} />;
  if (!load) return <p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p>;
  const code = 'error' in load ? load.error : 'workflow_draft_invalid';
  // A locked identity may be the result of an unresolved first save from this browser.
  // Offer those original drafts (never guessing which one) so Check save status can resolve it.
  return <OpenError code={code} recovery={code === 'workflow_draft_locked' ? <LockedRecovery slug={slug} /> : undefined} />;
}

function LockedRecovery({ slug }: { slug: string }): JSX.Element {
  const { creates } = usePendingSaves(slug);
  return <div className="mt-1 w-full"><PendingCreates slug={slug} creates={creates} /></div>;
}

/**
 * Create routes mount only after a fresh successful Founder-only list read in this
 * mount (see useCreateAdmission). Admission is separate from ongoing capability: once
 * admitted the editor stays mounted, and a later failed list refresh only pauses
 * saving (`writable` false) while the draft is kept.
 */
function CreateGate({ slug, children }: { slug: string; children: (gate: CreateGateState) => JSX.Element }): JSX.Element {
  const { t } = useTranslation();
  const { q, allowed, fresh } = useCreateAdmission(slug);
  const admitted = useRef(false);
  if (allowed) admitted.current = true;
  if (admitted.current) return children({ writable: !q.isError, retry: () => void q.refetch(), fresh });
  // While the list read is in flight nothing is admitted or allocated yet.
  const waiting = q.isPending || q.isFetching;
  return <><Breadcrumbs current={t('wfa.new')} />
    <div role={waiting ? 'status' : 'alert'} aria-busy={waiting || undefined} className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
      <h1 className="font-display text-text-primary text-lg">{t(waiting ? 'wfa.createPending' : 'wfa.createUnavailable')}</h1>
      <p className="text-text-secondary text-sm">{t(waiting ? 'wfa.createPendingBody' : 'wfa.createUnavailableBody')}</p>
      {!waiting && q.isError && <p className="text-text-muted font-mono text-xs">{errorCode(q.error)}</p>}
      <div className="flex gap-2">
        {!waiting && q.isError && <Button variant="outline" onClick={() => void q.refetch()}>{t('wfa.retry')}</Button>}
        <Button asChild variant="outline"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>
      </div>
    </div></>;
}

/** /workflows/new allocates a draft key, then reopens it from the URL. */
export interface CreateGateState { writable: boolean; retry: () => void; fresh: () => boolean }

export function WorkflowCreateRoute(): JSX.Element {
  const { slug = '' } = useParams();
  return <CreateGate slug={slug}>{gate => <CreateStart slug={slug} fresh={gate.fresh} />}</CreateGate>;
}

function CreateStart({ slug, fresh }: { slug: string; fresh: () => boolean }): JSX.Element {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const done = t('wfa.defaultLabel');
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    // Re-check the grant at the moment of allocation: no draft key without a fresh read.
    if (!fresh()) { setError('workflow_create_unadmitted'); return; }
    createDraft(slug, blankState(done)).then(key => navigate(`/orgs/${slug}/workflows/new/${key}`, { replace: true }), e => setError(errorCode(e)));
  }, [slug, navigate, done, fresh]);
  if (error) return <OpenError code={error} />;
  return <p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p>;
}

export function WorkflowCreateDraftRoute(): JSX.Element {
  const { slug = '', draftKey = '' } = useParams();
  return <CreateGate slug={slug}>{gate => <CreateDraft slug={slug} draftKey={draftKey} gate={gate} />}</CreateGate>;
}

function CreateDraft({ slug, draftKey, gate }: { slug: string; draftKey: string; gate: CreateGateState }): JSX.Element {
  const { t } = useTranslation();
  const [load, setLoad] = useState<DraftLoad | { saved: string } | { error: string } | { busy: true } | null | undefined>(undefined);
  // Rule 6: one editor per draft per browser; a confirmed draft also takes its identity's lock.
  const lock = useEditorLock(slug, draftKey);
  const hold = lock.hold;
  useEffect(() => {
    if (!hold) return;
    let live = true;
    openCreate(slug, draftKey).then(async v => {
      const ok = !v || !('aliased' in v) || !v.aliased || await hold.add(v.key);
      // Only an editor keeps the lock. "This draft was saved", a missing draft or a peer-held
      // alias are terminal panels with no editor, so another tab can edit that workflow.
      if (!ok || !v || 'saved' in v) hold.end();
      if (live) setLoad(ok ? v : { busy: true });
    }).catch(e => {
      hold.end();
      if (live) setLoad({ error: errorCode(e) });
    });
    return () => { live = false; };
  }, [slug, draftKey, hold]);
  if (lock.state === 'unavailable') return <OpenError code="workflow_storage_unavailable" />;
  if (lock.state === 'busy' || (load && 'busy' in load)) return <><Breadcrumbs current={t('wfa.new')} />
    <div role="status" className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
      <h1 className="font-display text-text-primary text-lg">{t('wfa.lockedTitle')}</h1>
      <p className="text-text-secondary text-sm">{t('wfa.lockedDraftBody')}</p>
      <Button asChild variant="outline"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>
    </div></>;
  if (load === undefined || !hold) return <p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p>;
  if (load === null || 'saved' in load) return <><Breadcrumbs current={t('wfa.new')} />
    <div role="status" className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
      <h1 className="font-display text-text-primary text-lg">{t(load === null ? 'wfa.draftMissing' : 'wfa.draftSaved')}</h1>
      <Button asChild variant="outline"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>
    </div></>;
  if ('error' in load) return <OpenError code={load.error} />;
  return <WorkflowEditor key={load.key} slug={slug} load={load} gate={gate} hold={hold} />;
}

function EditGone({ slug }: { slug: string }): JSX.Element {
  const { t } = useTranslation();
  return <><Breadcrumbs current={t('wfa.notFoundCrumb')} />
    <div role="alert" className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
      <h1 className="font-display text-text-primary text-lg">{t('wfa.editGoneTitle')}</h1>
      <p className="text-text-secondary text-sm">{t('wfa.editGoneBody')}</p>
      <Button asChild variant="outline"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>
    </div></>;
}

/** Codes this browser's draft journal raises; anything else is a server or read error. */
const STORAGE_CODES = new Set(['workflow_local_changes_lost', 'workflow_draft_stale', 'workflow_draft_locked', 'workflow_retire_pending', 'workflow_storage_unavailable',
  'workflow_storage_unverified', 'workflow_draft_invalid', 'workflow_draft_conflict', 'workflow_receipt_mismatch']);

function OpenError({ code, retry, recovery }: { code: string; retry?: () => void; recovery?: JSX.Element }): JSX.Element {
  const { t } = useTranslation();
  const storage = STORAGE_CODES.has(code);
  return <><Breadcrumbs current={t('wfa.detailErrorCrumb')} />
    <div role="alert" className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
      <h1 className="font-display text-text-primary text-lg">{t(storage ? 'wfa.storageTitle' : 'wfa.detailError')}</h1>
      {storage && <p className="text-text-secondary text-sm">{t(storageMessage(code))}</p>}
      <p className="text-text-muted font-mono text-xs">{code}</p>
      {retry && <Button variant="outline" onClick={retry}>{t('wfa.retry')}</Button>}
      {recovery}
    </div></>;
}

const storageMessage = (code: string): MessageKey =>
  code === 'workflow_local_changes_lost' ? 'wfa.storage.lost'
    : code === 'workflow_draft_stale' ? 'wfa.storage.stale'
      : code === 'workflow_draft_locked' ? 'wfa.storage.locked'
        : code === 'workflow_retire_pending' ? 'wfa.storage.retirePending' : 'wfa.storage.unavailable';

// ---- editor ----------------------------------------------------------------

/** Decodes each segment as the router does before matching, so an encoded spelling of the same ID matches too. */
const routerPath = (pathname: string): string => pathname.split('/').map(segment => {
  try { return decodeURIComponent(segment).replaceAll('/', '%2F'); } catch { return segment; }
}).join('/');
const ORIGINAL_ROUTES = ['/orgs/:slug/workflows/w/:definitionId', '/orgs/:slug/workflows/w/:definitionId/edit'];

const ALWAYS: CreateGateState = { writable: true, retry: () => undefined, fresh: () => true };

function WorkflowEditor({ slug, load, title, definitionId, gate = ALWAYS, hold }: { slug: string; load: DraftLoad; title?: string; definitionId?: string; gate?: CreateGateState; hold: EditorHold }): JSX.Element {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const create = !definitionId;
  const leaving = useRef(false);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  // The identity and definition an earlier confirmed save produced while later edits stay here.
  const [saved, setSaved] = useState<{ identity: string; definition_id: string } | null>(null);
  const [landing, setLanding] = useState(false);
  // Cancel, Discard or Leave in progress: the form is read-only until the editor actually leaves.
  const [exiting, setExiting] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const custodyRef = useRef<ReturnType<typeof useDraftCustody> | null>(null);
  const onSaved = useCallback((result: SavedResult) => {
    // Track the confirmed identity the moment it is known: from here every exit goes to the
    // list, never to the definition ID this editor opened (now superseded).
    setSaved({ identity: result.receipt.identity, definition_id: result.receipt.definition_id });
    // Earlier version saved; later edits stay mounted here as a separate unsaved draft.
    // The editor never navigates in this case: remounting would drop any edit the journal could not store.
    if (result.dirty) return;
    // Clean: land by identity, named from the confirmed revision (never this editor's state).
    // The form is read-only while the landing read runs; recheck right before leaving anyway.
    setLanding(true);
    void landingFor(qc, slug, result.receipt).then(({ to, state }) => {
      if (!mounted.current || leaving.current) return;
      const c = custodyRef.current;
      if (!c || c.generation() !== result.generation || c.localOnlyNow()) { setLanding(false); c?.setNotice('earlierSaved'); return; }
      leaving.current = true;
      navigate(to, { state });
    });
  }, [navigate, qc, slug]);
  const custody = useDraftCustody(slug, load, onSaved, load.aliased ? 'earlierSaved' : null);
  custodyRef.current = custody;
  const { state, phase } = custody;
  // The route's editor lock is released only after this editor's queued journal writes finish.
  const { drained } = custody;
  useEffect(() => { hold.drain(drained); }, [hold, drained]);
  const [sel, setSel] = useState(state.nodes[0].key);
  const [tried, setTried] = useState(false);
  const [focusTarget, setFocusTarget] = useState<string | null>(null);
  const [announce, setAnnounce] = useState('');
  const [confirm, setConfirmState] = useState<null | ConfirmState>(null);
  // Escape/Keep editing return focus to whatever opened the dialog (Cancel, a link, the sidebar).
  // An opener captured before the form froze (freezing disables Cancel and drops its focus) wins.
  const lastOpener = useRef<HTMLElement | null>(null);
  const setConfirm = useCallback((value: null | Omit<ConfirmState, 'opener'>, opener?: HTMLElement | null) => {
    if (value) lastOpener.current = opener !== undefined ? opener : document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setConfirmState(value && { ...value, opener: lastOpener.current });
  }, []);
  // Sole outcome labels that were ever invalid stay editable so they can be corrected in place.
  const [openLabels, setOpenLabels] = useState<ReadonlySet<string>>(() => new Set());
  const done = t('wfa.defaultLabel');

  const selIndex = Math.max(0, state.nodes.findIndex(n => n.key === sel));
  const node = state.nodes[selIndex];
  const untitled = t('wfa.untitledNode');
  const label = nodeLabelOf(editorNames(state), untitled);

  const clientIssues = useMemo(() => (tried ? validate(state) : liveIssues(state)), [state, tried]);
  const issues = useMemo(() => [...custody.serverIssues.filter(s => !clientIssues.some(c => c.field === s.field)), ...clientIssues], [clientIssues, custody.serverIssues]);
  const errs = useMemo(() => new Map(issues.map(i => [i.field, i])), [issues]);
  const summary = tried || custody.serverIssues.length ? issues : [];

  useEffect(() => {
    const add = issues.map(i => i.field).filter(f => f.startsWith('wf-label-') && !openLabels.has(f));
    if (add.length) setOpenLabels(s => new Set([...s, ...add]));
  }, [issues, openLabels]);

  useEffect(() => {
    if (!focusTarget) return;
    // A refused field removed since it was submitted falls back to the error summary.
    const el = document.getElementById(focusTarget) ?? document.getElementById('wf-errsum');
    if (el) { el.scrollIntoView({ block: 'center' }); el.focus({ preventScroll: true }); }
    setFocusTarget(null);
  }, [focusTarget, sel]);

  const goto = (issue: Issue) => { if (issue.node) setSel(issue.node); setFocusTarget(issue.field); };
  // Server issues focus the offending field as soon as they arrive.
  useEffect(() => { if (custody.serverIssues[0]) goto(custody.serverIssues[0]); }, [custody.serverIssues]);

  const unresolved = phase.kind === 'uncertain';
  // An action is in flight: the form and its actions are read-only and nothing leaves.
  const acting = exiting || phase.kind === 'saving' || (phase.kind === 'uncertain' && phase.lookup === 'checking');
  // Also read-only while a confirmed clean save lands (leaving then goes to the list).
  const frozen = acting || landing;
  const onSave = () => {
    setTried(true);
    const found = validate(state);
    if (found.length) {
      setAnnounce(t('wfa.issuesAnnounce', { count: found.length }));
      goto(found[0]);
      return;
    }
    if (!gate.writable) return;
    void custody.save();
  };

  const edit = (next: EditorState) => { custody.setServerIssues([]); custody.change(next); };

  // Leaving with unsaved edits asks first. Under an unresolved save the journal keeps the
  // original claim and every stored edit (never discarded), so leaving is free unless an edit
  // shown here never reached the journal: then the founder must confirm losing it.
  // `leaving` is set only immediately before an actual navigation, so both guards stay armed
  // until then; while an action is in flight every in-app navigation is held.
  const { discard, localOnly, localOnlyNow } = custody;
  const actingRef = useRef(acting);
  actingRef.current = acting;
  // The definition ID this editor opened may be superseded after a confirmed save, an
  // unresolved save (possibly applied) or a base_version_stale refusal (another writer). Once
  // that is possible it stays so for this editor's lifetime, whatever the latest phase says:
  // every exit goes straight to the list, where unresolved saves are marked, and a history
  // transition (browser Back/Forward) to that ID is redirected there. The journal entry, its
  // pending operation and CAS base are untouched by leaving.
  const supersedable = useRef(false);
  if (saved || unresolved || (phase.kind === 'refused' && phase.code === 'base_version_stale')) supersedable.current = true;
  const superseded = supersedable.current;
  const listPath = `/orgs/${slug}/workflows`;
  // Matched the way the router matches it (trailing slash, case, percent-encoding), by org and definition ID.
  const toOriginal = (pathname: string) => !!definitionId && supersedable.current
    && ORIGINAL_ROUTES.some(pattern => {
      const m = matchPath(pattern, routerPath(pathname));
      return !!m && m.params.slug === slug && m.params.definitionId === definitionId;
    });
  const toOriginalRef = useRef(toOriginal);
  toOriginalRef.current = toOriginal;
  const dirtyRef = useRef(custody.dirty);
  dirtyRef.current = custody.dirty;
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    !leaving.current && currentLocation.pathname !== nextLocation.pathname
      && (actingRef.current || toOriginalRef.current(nextLocation.pathname) || (unresolved ? localOnlyNow() : custody.dirty)));
  const blockerRef = useRef(blocker);
  blockerRef.current = blocker;
  const unresolvedRef = useRef(unresolved);
  unresolvedRef.current = unresolved;
  // Document unload (reload, closing the tab) bypasses the router blocker. Warn while any
  // edit shown here is unverified: an action in flight, an unresolved save, or an edit the
  // journal has not stored.
  const unloadRisk = useRef(false);
  unloadRisk.current = acting || landing || unresolved;
  useEffect(() => {
    const onUnload = (e: BeforeUnloadEvent) => {
      if (leaving.current || !(unloadRisk.current || localOnlyNow())) return;
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  }, [localOnlyNow]);
  const go = useCallback((to: () => void) => { leaving.current = true; to(); }, []);
  /**
   * Discards (journal-confirmed) with the form frozen, then leaves; a failure keeps everything
   * here. A proven stale revision (the journal holds a newer copy, so this discard can never
   * match) offers an explicit Leave without local edits to `dest`, keeping that newer copy; the
   * discard comparison itself is unchanged and nothing leaves silently.
   */
  const discardThen = useCallback((to: () => void, keep: () => void, dest: string) => {
    setExiting(true);
    discard().then(() => { setDiscardError(null); go(to); },
      error => {
        setExiting(false); keep();
        const code = errorCode(error);
        setDiscardError(code);
        if (code === 'workflow_draft_stale') {
          setConfirm({ kind: 'stale', onDiscard: () => go(() => navigate(dest)), onKeep: () => undefined }, lastOpener.current);
        }
      });
  }, [discard, go, navigate, setConfirm]);
  // One dialog per blocked transition; a transition attempted while an action runs is held.
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    if (actingRef.current) { blockerRef.current.reset?.(); return; }
    const next = blocker.location;
    // History back/forward to the possibly superseded original goes to the list instead.
    const redirect = toOriginalRef.current(next.pathname);
    const dest = redirect ? listPath : next.pathname + next.search + next.hash;
    // The confirmed exit does not depend on this blocker surviving: if a later attempt replaced it
    // (for example a second click while the discard ran), the exit still goes to `dest`.
    const proceed = () => {
      const b = blockerRef.current;
      if (!redirect && b.state === 'blocked' && b.location.key === next.key) { b.proceed(); return; }
      b.reset?.();
      navigate(dest);
    };
    const reset = () => blockerRef.current.reset?.();
    if (!(unresolvedRef.current ? localOnlyNow() : dirtyRef.current)) { go(proceed); return; }
    setConfirm(unresolvedRef.current
      ? { kind: 'leave', onDiscard: () => go(proceed), onKeep: reset }
      : { kind: 'discard', onDiscard: () => discardThen(proceed, reset, dest), onKeep: reset });
  }, [blocker.state, blocker.location, discardThen, go, setConfirm, listPath, localOnlyNow, navigate]);
  const backTo = superseded || create ? listPath : detailPath(slug, definitionId);
  const leave = () => go(() => navigate(backTo));
  const cancel = async () => {
    if (acting) return;
    // Captured before the form freezes: disabling Cancel would otherwise lose the dialog's opener.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (unresolved) {
      setExiting(true);
      const local = await localOnly();
      if (!mounted.current) return;
      setExiting(false);
      if (!local) { leave(); return; }
      setConfirm({ kind: 'leave', onDiscard: leave, onKeep: () => undefined }, opener);
      return;
    }
    if (!custody.dirty) { leave(); return; }
    setConfirm({ kind: 'discard', onDiscard: () => discardThen(leave, () => undefined, backTo), onKeep: () => undefined }, opener);
  };

  const structural = (next: EditorState, message: string) => { edit(next); setAnnounce(message); };
  const nodeName = (i: number) => state.nodes[i]?.name.trim() || String(i + 1);

  return <div className="@container max-w-310">
    <Breadcrumbs parent={create ? undefined : { label: title ?? '', to: backTo }} current={create ? t('wfa.new') : t('wfa.editCrumb')} />
    <PageTitle className="mt-2.5 mb-5 sm:items-end" title={<span className="wrap-anywhere">{create ? t('wfa.new') : t('wfa.editTitle', { name: title ?? '' })}</span>} lede={t('wfa.editLede')}
      actions={<div className="flex gap-2">
        <Button variant="outline" onClick={() => void cancel()} disabled={acting}>{t('wfa.cancel')}</Button>
        {unresolved
          ? <Button onClick={() => void custody.check()} disabled={frozen}>{t('wfa.checkSave')}</Button>
          : <Button onClick={onSave} disabled={frozen || !gate.writable} aria-disabled={frozen || !gate.writable}>{t('wfa.save')}</Button>}
      </div>} />

    {!gate.writable && <Banner tone="bad" role="alert" action={<Button variant="outline" size="sm" onClick={gate.retry}>{t('wfa.retry')}</Button>}>{t('wfa.writesPaused')}</Banner>}
    <StatusBanners custody={custody} discardError={discardError} />

    {summary.length > 0 && <div role="alert" id="wf-errsum" tabIndex={-1} className="bg-danger-soft border-danger/30 mb-4 flex items-start gap-2.5 rounded-md border px-3.5 py-3 text-body-sm">
      <TriangleAlert aria-hidden="true" className="text-danger mt-0.5 size-4 shrink-0" />
      <div><strong>{t('wfa.issuesTitle', { count: summary.length })}</strong> {t('wfa.issuesKept')}
        <ul className="mt-1.5 list-disc pl-4.5">{summary.map(issue => {
          const index = issue.node ? state.nodes.findIndex(n => n.key === issue.node) : -1;
          return <li key={issue.field}><a href={`#${issue.field}`} className="text-danger font-semibold"
            onClick={e => { e.preventDefault(); goto(issue); }}>
            {index >= 0 ? `${t('wfa.nodeWhere', { n: index + 1, name: state.nodes[index].name.trim() })}: ` : issue.node ? '' : `${t('wfa.workflowName')}: `}{t(issue.message, issue.params ?? {})}
          </a></li>;
        })}</ul></div>
    </div>}

    {/* Read-only while a save, check, discard or exit runs: no edit can begin after the action. */}
    <fieldset disabled={frozen} className="m-0 min-w-0 border-0 p-0">
    <div className="mb-4 max-w-130">
      <label htmlFor={fieldId.name()} className="text-text-primary mb-1 block text-body-sm font-semibold">{t('wfa.workflowName')}</label>
      <input id={fieldId.name()} type="text" autoComplete="off" className={inputCls} value={state.name}
        onChange={e => edit({ ...state, name: e.target.value })} {...errAttrs(errs, fieldId.name())} />
      <FieldError errs={errs} id={fieldId.name()} />
    </div>

    <div className="flex flex-col items-stretch gap-4 @2xl:flex-row @2xl:items-start">
      <nav aria-label={t('wfa.outlineAria')} className="border-border-default bg-surface-raised rounded-lg border p-3 @2xl:sticky @2xl:top-3 @2xl:w-60 @2xl:shrink-0 @5xl:w-76">
        <div className="flex items-baseline justify-between px-1 pt-0.5 pb-2 text-xs">
          <h2 className="text-text-primary text-body-sm font-semibold">{t('wfa.outline')}</h2>
          <span className="text-text-muted">{t('wfa.nodeCount', { count: state.nodes.length })}</span>
        </div>
        <ol className="grid gap-1.5">{state.nodes.map((n, i) => {
          const bad = issues.some(issue => issue.node === n.key);
          const on = n.key === node.key;
          return <li key={n.key} className={cn('border-border-default bg-surface-raised rounded-md border p-1.5', on && 'border-accent-default ring-1 ring-accent-default')}>
            <button type="button" aria-current={on ? 'true' : undefined} onClick={() => setSel(n.key)}
              className="text-text-primary hover:bg-surface-sunken flex w-full items-center gap-2 rounded-sm p-1 text-left text-sm font-semibold">
              <NodeNumber n={i + 1} />
              <span className="min-w-0 flex-1 wrap-anywhere">{n.name.trim() || <em className="text-text-muted font-normal">{untitled}</em>}</span>
              {i === 0 && <Tag>{t('wfa.entry')}</Tag>}
              {bad && <Tag tone="danger"><TriangleAlert aria-hidden="true" className="size-3" />{t('wfa.fix')}</Tag>}
            </button>
            <ul aria-label={t('wfa.pathsFrom', { name: n.name.trim() || String(i + 1) })} className="my-0.5 ml-9 grid gap-1 text-xs">
              {n.paths.map(p => <li key={p.id} className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                <span className="text-text-secondary font-medium wrap-anywhere">{p.label.trim() || (n.paths.length > 1 ? t('wfa.unlabelled') : done)}</span>
                <DestinationText small resolved={resolve(state, i, p.to)} nodeLabel={label} from={i} auto={p.to?.kind === 'auto'} />
              </li>)}
            </ul>
          </li>;
        })}</ol>
        <Button variant="outline" size="sm" className="mt-2 w-full" disabled={state.nodes.length >= MAX_NODES} aria-describedby="wf-node-cap"
          onClick={() => { const r = addNode(state, done); if (r) { structural(r.state, t('wfa.announce.added', { n: r.state.nodes.length })); setSel(r.key); setFocusTarget(fieldId.nodeName(r.key)); } }}>
          <Plus aria-hidden="true" />{t('wfa.addNode')}</Button>
        <p id="wf-node-cap" className="text-text-muted mt-1.5 px-1 text-xs">{t(state.nodes.length >= MAX_NODES ? 'wfa.nodeCapReached' : 'wfa.nodeCap', { max: MAX_NODES })}</p>
        <p className="text-text-muted mt-1 px-1 text-xs">{t('wfa.reorderNote')}</p>
      </nav>

      <section aria-labelledby="wf-ed-title" className="@container/ed border-border-default bg-surface-raised min-w-0 flex-1 rounded-lg border px-5 py-4.5">
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2.5">
          <h2 id="wf-ed-title" className="font-display text-text-primary text-lg font-medium">{t(selIndex === 0 ? 'wfa.nodeOfEntry' : 'wfa.nodeOf', { n: selIndex + 1, total: state.nodes.length })}</h2>
          <div className="flex flex-wrap gap-1">
            <Button variant="ghost" size="sm" disabled={selIndex === 0} aria-label={t('wfa.moveUpNamed', { name: nodeName(selIndex) })}
              onClick={() => structural(moveNode(state, node.key, -1), t('wfa.announce.moved', { name: nodeName(selIndex), n: selIndex }))}><ArrowUp aria-hidden="true" />{t('wfa.up')}</Button>
            <Button variant="ghost" size="sm" disabled={selIndex === state.nodes.length - 1} aria-label={t('wfa.moveDownNamed', { name: nodeName(selIndex) })}
              onClick={() => structural(moveNode(state, node.key, 1), t('wfa.announce.moved', { name: nodeName(selIndex), n: selIndex + 2 }))}><ArrowDown aria-hidden="true" />{t('wfa.down')}</Button>
            <Button variant="ghost" size="sm" disabled={state.nodes.length === 1} title={state.nodes.length === 1 ? t('wfa.keepOneNode') : undefined}
              aria-label={t('wfa.removeNamed', { name: nodeName(selIndex) })}
              onClick={() => { const next = removeNode(state, node.key); structural(next, t('wfa.announce.removed', { name: nodeName(selIndex) })); setSel(next.nodes[Math.min(selIndex, next.nodes.length - 1)].key); }}>
              <Trash2 aria-hidden="true" />{t('wfa.remove')}</Button>
          </div>
        </div>

        <div className="mb-4">
          <label htmlFor={fieldId.nodeName(node.key)} className="text-text-primary mb-1 block text-body-sm font-semibold">{t('wfa.nodeName')}</label>
          <input id={fieldId.nodeName(node.key)} type="text" autoComplete="off" className={inputCls} value={node.name}
            onChange={e => edit(updateNode(state, node.key, { name: e.target.value }))} {...errAttrs(errs, fieldId.nodeName(node.key))} />
          <FieldError errs={errs} id={fieldId.nodeName(node.key)} />
        </div>
        <div className="mb-4">
          <label htmlFor={fieldId.responsibilities(node.key)} className="text-text-primary mb-1 block text-body-sm font-semibold">{t('wfa.responsibilities')}</label>
          <textarea id={fieldId.responsibilities(node.key)} rows={5} className={cn(inputCls, 'min-h-28 resize-y leading-normal')} value={node.responsibilities}
            onChange={e => edit(updateNode(state, node.key, { responsibilities: e.target.value }))} {...errAttrs(errs, fieldId.responsibilities(node.key), 'wf-resp-hint')} />
          <p id="wf-resp-hint" className="text-text-secondary mt-1.5 text-caption">{t('wfa.responsibilitiesHint')}</p>
          <FieldError errs={errs} id={fieldId.responsibilities(node.key)} />
        </div>

        <PathsEditor state={state} index={selIndex} errs={errs} openLabels={openLabels} label={label} edit={edit} structural={structural} done={done} setFocusTarget={setFocusTarget} />
      </section>
    </div>
    </fieldset>
    <div aria-live="polite" className="sr-only">{announce}</div>
    <DiscardDialog confirm={confirm} close={() => setConfirm(null)} />
  </div>;
}

function PathsEditor({ state, index, errs, openLabels, label, edit, structural, done, setFocusTarget }: {
  state: EditorState; index: number; errs: Map<string, Issue>; openLabels: ReadonlySet<string>; label: (i: number) => string; edit: (s: EditorState) => void;
  structural: (s: EditorState, message: string) => void; done: string; setFocusTarget: (id: string) => void;
}): JSX.Element {
  const { t } = useTranslation();
  const node = state.nodes[index];
  const single = node.paths.length === 1;
  const pathsId = fieldId.paths(node.key);
  const capId = useId();
  const encode = (to: Destination | null) => (!to ? '' : to.kind === 'node' ? `node:${to.key}` : to.kind);
  const decode = (v: string): Destination | null => (v === 'auto' || v === 'complete' ? { kind: v } : v.startsWith('node:') ? { kind: 'node', key: v.slice(5) } : null);
  return <fieldset id={pathsId} tabIndex={-1} aria-describedby={errs.has(pathsId) ? `e-${pathsId}` : undefined} className="m-0 border-0 p-0">
    <legend className="text-text-primary p-0 text-body-sm font-semibold">{t('wfa.nextPaths')}</legend>
    <p className="text-text-secondary mt-1.5 text-caption">{t(single ? 'wfa.onePathHint' : 'wfa.severalPathsHint')}</p>
    {errs.has(pathsId) && <p id={`e-${pathsId}`} className="bg-danger-soft text-danger my-2 flex items-start gap-1.5 rounded-sm px-2.5 py-2 text-caption font-semibold">
      <TriangleAlert aria-hidden="true" className="mt-px size-3.5 shrink-0" />{t(errs.get(pathsId)!.message, errs.get(pathsId)!.params ?? {})}</p>}
    <ul className="my-2.5 grid gap-2">
      {node.paths.map((p, pi) => {
        const lid = fieldId.label(node.key, p.id), did = fieldId.destination(node.key, p.id);
        const auto = resolve(state, index, { kind: 'auto' });
        return <li key={p.id} className="border-border-default bg-surface-sunken flex flex-col items-stretch gap-2 rounded-md border p-2.5 @lg/ed:flex-row @lg/ed:items-start">
          {single && !errs.has(lid) && !openLabels.has(lid) ? <div className="min-w-35 flex-1">
            <span className="text-text-secondary block text-xs font-semibold">{t('wfa.outcome')}</span>
            <span className="text-text-primary mt-2 block text-sm font-semibold wrap-anywhere">{p.label.trim() || done}</span>
          </div> : <div className="min-w-35 flex-1">
            <label htmlFor={lid} className="text-text-secondary mb-1 block text-xs font-semibold">{t('wfa.outcomeLabel')}</label>
            <input id={lid} type="text" autoComplete="off" className={inputCls} value={p.label}
              onChange={e => edit(updatePath(state, node.key, p.id, { label: e.target.value }))} {...errAttrs(errs, lid)} />
            <FieldError errs={errs} id={lid} />
          </div>}
          <span aria-hidden="true" className="text-text-muted hidden w-5 shrink-0 pt-7.5 @lg/ed:block"><ArrowRight className="size-4" /></span>
          <div className="min-w-0 flex-1">
            <label htmlFor={did} className="text-text-secondary mb-1 block text-xs font-semibold">{t('wfa.destination')}</label>
            <select id={did} className={inputCls} value={encode(p.to)} onChange={e => edit(updatePath(state, node.key, p.id, { to: decode(e.target.value) }))} {...errAttrs(errs, did)}>
              {!p.to && <option value="">{t(p.removed ? 'wfa.destRemovedChoose' : 'wfa.chooseDest')}</option>}
              {single && <option value="auto">{t('wfa.autoOption', { dest: auto.kind === 'node' ? label(auto.index) : t('wfa.complete') })}</option>}
              {state.nodes.map((n, i) => n.key === node.key ? null
                : <option key={n.key} value={`node:${n.key}`}>{label(i)}{isReturn(index, { kind: 'node', key: n.key, index: i }) ? ` ${t('wfa.returnSuffix')}` : ''}</option>)}
              <option value="complete">{t('wfa.complete')}</option>
            </select>
            <FieldError errs={errs} id={did} />
            {single && p.to?.kind === 'auto' && <p className="text-text-secondary mt-1.5 text-caption">{t('wfa.autoHint')}</p>}
          </div>
          {single ? <span aria-hidden="true" className="hidden w-8 shrink-0 @lg/ed:block" /> : <Button variant="ghost" size="icon" className="self-end @lg/ed:self-auto" aria-label={t('wfa.removePath', { label: p.label.trim() || String(pi + 1) })}
            onClick={() => structural(removePath(state, node.key, p.id, done), t('wfa.announce.pathRemoved'))}><X aria-hidden="true" /></Button>}
        </li>;
      })}
      <CantProceedRow />
    </ul>
    <Button variant="outline" size="sm" disabled={node.paths.length >= MAX_PATHS} aria-describedby={capId}
      onClick={() => { const next = addPath(state, node.key); const added = next.nodes[index].paths.at(-1)!; structural(next, t('wfa.announce.pathAdded')); setFocusTarget(fieldId.label(node.key, added.id)); }}>
      <Plus aria-hidden="true" />{t('wfa.addPath')}</Button>
    <p id={capId} className="text-text-muted mt-1.5 text-xs">{t(node.paths.length >= MAX_PATHS ? 'wfa.pathCapReached' : 'wfa.pathCap', { max: MAX_PATHS })}</p>
  </fieldset>;
}

/** Before a save attempt only cleared destinations (from removing a node) are flagged. */
function liveIssues(state: EditorState): Issue[] {
  return state.nodes.flatMap(n => n.paths.filter(p => p.removed && !p.to)
    .map(p => ({ field: fieldId.destination(n.key, p.id), node: n.key, message: 'wfa.err.destinationRemoved' as const })));
}

function errAttrs(errs: Map<string, Issue>, id: string, hint?: string) {
  const described = [hint, errs.has(id) ? `e-${id}` : undefined].filter(Boolean).join(' ');
  return { 'aria-invalid': errs.has(id) ? true : undefined, 'aria-describedby': described || undefined };
}
function FieldError({ errs, id }: { errs: Map<string, Issue>; id: string }): JSX.Element | null {
  const { t } = useTranslation();
  const issue = errs.get(id);
  if (!issue) return null;
  return <p id={`e-${id}`} className="text-danger mt-1.5 flex items-start gap-1.5 text-caption font-semibold">
    <TriangleAlert aria-hidden="true" className="mt-px size-3.5 shrink-0" />{t(issue.message, issue.params ?? {})}</p>;
}

function StatusBanners({ custody, discardError }: { custody: ReturnType<typeof useDraftCustody>; discardError: string | null }): JSX.Element {
  const { t } = useTranslation();
  const { phase, notice, storageError } = custody;
  // Every path where edits shown here may not be stored gives the same guidance, once:
  // keep this editor open and do not reload (reopening would lose them).
  const notSent = phase.kind === 'notSent' ? phase.code : null;
  const notStored = notSent && notSent !== 'request_too_large' ? notSent : storageError ?? discardError;
  return <>
    {notStored && <Banner tone="bad" role="alert"><strong>{t(notSent ? 'wfa.notSentTitle' : 'wfa.storageTitle')}</strong> {t('wfa.storage.pageOnly')} <span className="font-mono text-xs">{notStored}</span></Banner>}
    {notSent === 'request_too_large' && <Banner tone="bad" role="alert"><strong>{t('wfa.notSentTitle')}</strong> {t('wfa.refused.tooLarge')} <span className="font-mono text-xs">{notSent}</span></Banner>}
    {phase.kind === 'saving' && <Banner tone="info"><span aria-busy="true">{t('wfa.saving')}</span></Banner>}
    {phase.kind === 'uncertain' && (phase.lookup === 'checking'
      ? <Banner tone="info"><span aria-busy="true">{t('wfa.checking')}</span></Banner>
      : <Banner tone="warn" role="alert"><strong>{t('wfa.uncertainTitle')}</strong> {t('wfa.uncertainBody')}
        {phase.lookup === 'absent' && <p className="mt-1">{t('wfa.checkAbsent')}</p>}
        {phase.lookup === 'error' && <p className="mt-1">{t('wfa.checkError')} <span className="font-mono text-xs">{phase.detail}</span></p>}
      </Banner>)}
    {phase.kind === 'refused' && phase.code !== 'invalid_document' && <Banner tone="bad" role="alert">{t(refusedMessage(phase.code))} <span className="font-mono text-xs">{phase.code}</span></Banner>}
    {notice === 'earlierSaved' && <Banner tone="warn" role="status">{t('wfa.earlierSaved')}</Banner>}
    {notice === 'restored' && phase.kind !== 'uncertain' && <Banner tone="info" role="status">{t('wfa.restored')}</Banner>}
  </>;
}

const refusedMessage = (code: string): MessageKey =>
  code === 'base_version_stale' ? 'wfa.refused.stale'
    : code === 'preset_read_only' ? 'wfa.refused.preset'
      : code === 'retired' ? 'wfa.refused.retired'
        : code === 'request_too_large' ? 'wfa.refused.tooLarge'
          : code === 'org_secret_content_refused' ? 'wfa.refused.secret' : 'wfa.refused.other';

/**
 * `discard` drops unsaved journal edits; `leave` keeps the journal (and any unresolved claim) and
 * loses only edits it never stored; `stale` leaves after a proven stale discard, keeping the
 * journal's newer copy and losing only the edits shown on this page.
 */
interface ConfirmState { kind: 'discard' | 'leave' | 'stale'; onDiscard: () => void; onKeep: () => void; opener: HTMLElement | null }

function DiscardDialog({ confirm, close }: { confirm: null | ConfirmState; close: () => void }): JSX.Element {
  const { t } = useTranslation();
  const opener = useRef<HTMLElement | null>(null);
  const kind = useRef<ConfirmState['kind']>('discard');
  if (confirm) { opener.current = confirm.opener; kind.current = confirm.kind; }
  const copy = { discard: ['wfa.discardTitle', 'wfa.discardBody', 'wfa.discard'], leave: ['wfa.leaveTitle', 'wfa.leaveBody', 'wfa.leave'],
    stale: ['wfa.staleLeaveTitle', 'wfa.staleLeaveBody', 'wfa.staleLeave'] } as const satisfies Record<ConfirmState['kind'], readonly MessageKey[]>;
  const [title, body, action] = copy[kind.current];
  return <Dialog open={!!confirm} onOpenChange={open => { if (!open) { confirm?.onKeep(); close(); } }}>
    {/* Focus returns to the opener once it is enabled again (it may be disabled while the form is frozen). */}
    <DialogContent onCloseAutoFocus={e => { if (opener.current?.isConnected) { e.preventDefault(); const el = opener.current; requestAnimationFrame(() => el.focus()); } }}>
      <DialogHeader>
        <DialogTitle>{t(title)}</DialogTitle>
        <DialogDescription>{t(body)}</DialogDescription>
      </DialogHeader>
      <DialogFooter>
        <Button variant="outline" onClick={() => { confirm?.onKeep(); close(); }}>{t('wfa.keepEditing')}</Button>
        <Button variant="destructive" onClick={() => { confirm?.onDiscard(); close(); }}>{t(action)}</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}
