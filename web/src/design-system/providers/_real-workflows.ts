import { useEffect, useMemo, useSyncExternalStore } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { WorkflowDrafts } from '@/lib/workflowDrafts';
import { workflowSequential } from '@/lib/api';
import { ApiError, NotSentError, ThrottledError } from '@/lib/api/client';
import { currentGeneration, currentTargetIdentity, isNativeTarget, isStaleTarget, verifiedRepin } from '@/lib/native/target';
import type { WorkflowsApi, SequentialSettingsFence, SettingsReadScope } from './DataContext';

function status(error: unknown): number | undefined { return (error as { status?: number } | null)?.status; }
/** Fixed refusal published on every sibling projection fenced by an org's access refusal (AC11). */
class SequentialAccessFenced extends Error {
  readonly status = 403;
  readonly code = 'sequential_access_fenced';
  constructor() { super('sequential_access_fenced'); }
}
/** Per-QueryClient, per-org admission generation plus the org's in-flight sequential reads. */
interface SequentialAdmission { generation: Map<string, number>; inflight: Map<string, Set<AbortController>> }
const sequentialAdmissions = new WeakMap<QueryClient, SequentialAdmission>();
function admissionStore(qc: QueryClient): SequentialAdmission {
  let value = sequentialAdmissions.get(qc);
  if (!value) { value = { generation: new Map(), inflight: new Map() }; sequentialAdmissions.set(qc, value); }
  return value;
}
/**
 * A 403/404 on ANY sequential read refuses the whole org's sequential projections:
 * bump the generation (late sibling successes then throw instead of caching), abort
 * every in-flight read, and blank every cached entry. Siblings carry the fixed fence
 * refusal until a read started after this point succeeds (fresh admission).
 */
function refuseSequentialOrg(qc: QueryClient, slug: string, ownHash: string) {
  const store = admissionStore(qc);
  store.generation.set(slug, (store.generation.get(slug) ?? 0) + 1);
  for (const controller of store.inflight.get(slug) ?? []) controller.abort();
  for (const q of qc.getQueryCache().findAll({ queryKey: ['workflow-sequential', slug] })) {
    q.setState(q.queryHash === ownHash ? { ...q.state, data: undefined, dataUpdatedAt: 0 }
      : { ...q.state, data: undefined, dataUpdatedAt: 0, error: new SequentialAccessFenced(), errorUpdatedAt: Date.now(), status: 'error' });
  }
}
/** The settings GET's 404 when no generation was ever saved for this definition identity (U8b first setup). */
function isSettingsNotSaved(kind: string, error: unknown): boolean {
  return (kind === 'settings' || kind === 'setup-settings') && status(error) === 404
    && (error as { code?: string | null } | null)?.code === 'sequential_settings_not_found';
}
/** The original-save lookup's 404 when that exact operation key was never committed (absent, not a refusal). */
function isOperationAbsent(error: unknown): boolean {
  return status(error) === 404 && (error as { code?: string | null } | null)?.code === 'sequential_settings_operation_not_found';
}
/**
 * Runs one non-cached sequential read under the org's shared admission policy:
 * it joins the org generation and abort set; a late result after a sibling
 * refusal or generation change throws the fixed fence refusal; its own 403/404
 * (other than the caller's exact positive-absence code) refuses the whole org.
 */
export async function admittedSequentialRead<T>(qc: QueryClient, slug: string, absent: (error: unknown) => boolean,
  load: (signal: AbortSignal) => Promise<T>, signal?: AbortSignal): Promise<T> {
  const store = admissionStore(qc);
  const generation = store.generation.get(slug) ?? 0;
  const controller = new AbortController();
  const relay = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', relay);
  const inflight = store.inflight.get(slug) ?? new Set<AbortController>();
  store.inflight.set(slug, inflight.add(controller));
  const fenced = () => (store.generation.get(slug) ?? 0) !== generation;
  try {
    const value = await load(controller.signal);
    if (fenced()) throw new SequentialAccessFenced();
    return value;
  } catch (error) {
    if (fenced()) throw new SequentialAccessFenced();
    if (absent(error)) throw error;
    if (status(error) === 401 || status(error) === 403 || status(error) === 404) refuseSequentialOrg(qc, slug, '');
    throw error;
  } finally {
    inflight.delete(controller);
    signal?.removeEventListener('abort', relay);
  }
}
/** PRD F6: only a transport failure (no HTTP status) is a network refresh failure. */
export function isNetworkFailure(error: unknown): boolean {
  return !!error && status(error) === undefined && (error as { name?: string }).name !== 'AbortError';
}
/**
 * Selection changes/refusals hide old data; cache never supplies fresh access.
 * A network refresh failure keeps this mount's last-loaded value with `refreshFailed`.
 */
function sequentialReadKey(slug: string, kind: string, id: string, scope?: SettingsReadScope) {
  const key = ['workflow-sequential', slug, kind, id];
  return scope ? [...key, scope.generation, scope.visit] : key;
}

function useSequentialRead<T>(kind: string, id: string, load: (slug: string, signal: AbortSignal, target?: string) => Promise<T>, enabled = true, scope?: SettingsReadScope) {
  const { slug = '' } = useParams();
  const qc = useQueryClient();
  const key = sequentialReadKey(slug, kind, id, scope);
  const query = useQuery({ queryKey: key, queryFn: async ({ signal }) => {
    const store = admissionStore(qc);
    const generation = store.generation.get(slug) ?? 0;
    const controller = new AbortController();
    const relay = () => controller.abort();
    signal.addEventListener('abort', relay);
    const inflight = store.inflight.get(slug) ?? new Set<AbortController>();
    store.inflight.set(slug, inflight.add(controller));
    const fenced = () => (store.generation.get(slug) ?? 0) !== generation;
    try {
      const value = await load(slug, controller.signal, scope?.generation ?? undefined);
      if (fenced()) throw new SequentialAccessFenced();
      return value;
    } catch (error) {
      // U8b: "nothing saved yet" for this definition identity is a positive setup
      // fact, not an access refusal; it discloses nothing and must not fence the org.
      if (isSettingsNotSaved(kind, error)) {
        if (fenced()) throw new SequentialAccessFenced();
        throw error;
      }
      // U8a: a refused read keeps no run/evidence bytes in ANY sequential entry of this org.
      if (status(error) === 401 || status(error) === 403 || status(error) === 404) {
        const owned = qc.getQueryCache().find<T>({ queryKey: key, exact: true });
        refuseSequentialOrg(qc, slug, owned?.queryHash ?? '');
        throw error;
      }
      if (fenced()) throw new SequentialAccessFenced();
      throw error;
    } finally {
      inflight.delete(controller);
      signal.removeEventListener('abort', relay);
    }
  },
    enabled: enabled && !!slug && !!id && (!scope || (scope.generation !== null && scope.visit !== null)), staleTime: 0, gcTime: 0, retry: false,
    refetchOnMount: 'always', refetchOnWindowFocus: 'always', placeholderData: undefined });
  const scoped = scope !== undefined;
  const target = scope?.generation ?? null;
  const visit = scope?.visit ?? null;
  useEffect(() => () => {
    const savedScope = scoped ? { generation: target, visit } : undefined;
    const ownedKey = sequentialReadKey(slug, kind, id, savedScope);
    void qc.cancelQueries({ queryKey: ownedKey, exact: true });
    qc.removeQueries({ queryKey: ownedKey, exact: true });
  }, [qc, slug, kind, id, scoped, target, visit]);
  const loaded = query.isFetchedAfterMount && query.data !== undefined;
  const retained = loaded && query.isError && isNetworkFailure(query.error);
  return {
    ...query,
    isError: query.isError && !retained,
    data: loaded && (!query.isError || retained) ? query.data : undefined,
    refreshFailed: retained,
    refreshError: retained ? query.error : null,
  };
}
const sequentialReads = {
  useSequentialSetupDefinitions: (enabled?: boolean, scope?: SettingsReadScope) =>
    useSequentialRead('setup-definitions', 'catalog', workflowSequential.listSequentialSetupDefinitions, enabled, scope),
  useSequentialSetupSettings: (id: string, scope?: SettingsReadScope) =>
    useSequentialRead('setup-settings', id, (slug, signal, target) => workflowSequential.getSequentialSetupSettings(slug, id, signal, target), true, scope),
  useSequentialDefinitions: () => useSequentialRead('definitions', 'catalog', workflowSequential.listSequentialDefinitions),
  useSequentialDefinition: (id: string) => useSequentialRead('definition', id, (slug, signal) => workflowSequential.getSequentialDefinition(slug, id, signal)),
  useSequentialSettings: (id: string) => useSequentialRead('settings', id, (slug, signal) => workflowSequential.getSequentialSettings(slug, id, signal)),
  useSequentialRuns: () => useSequentialRead('runs', 'all', workflowSequential.listSequentialRuns),
  useSequentialRun: (id: string) => useSequentialRead('run', id, (slug, signal) => workflowSequential.getSequentialRun(slug, id, signal)),
  useTaskSequentialWorkflow: (id: string) => useSequentialRead('task', id, (slug, signal) => workflowSequential.getTaskSequentialWorkflow(slug, id, signal)),
};
/** Setup evidence has its own query and never participates in access admission. */
function useWorkflowSetupStatus(scope?: SettingsReadScope) {
  const { slug = '' } = useParams();
  const q = useQuery({ queryKey: scope ? ['workflow-setup-status', slug, scope.generation, scope.visit] : ['workflow-setup-status', slug],
    queryFn: ({ signal }) => workflowSequential.getWorkflowSetupStatus(slug, signal, scope?.generation ?? undefined),
    enabled: !!slug && (!scope || (scope.generation !== null && scope.visit !== null)),
    gcTime: 0, staleTime: 0, retry: false, refetchOnWindowFocus: false });
  return { ...q, data: q.isSuccess && q.isFetchedAfterMount ? q.data : undefined };
}
export const realWorkflowsApi: WorkflowsApi = { useWorkflowSetupStatus, useSequentialSettingsActions, useSequentialSettingsFence, ...sequentialReads };


/** The journal claim a fence is bound to: frozen at import (another tab's claim) or at this tab's own send. */
interface ClaimOwner { owner: string; digest: string }
type SetupFence = SequentialSettingsFence & { imported?: ClaimOwner; claim?: ClaimOwner; targetIdentity?: string };
interface SequentialSendStore {
  fences: Map<string, SetupFence>;
  listeners: Set<() => void>;
}
const sequentialSends = new WeakMap<QueryClient, SequentialSendStore>();
function sendStore(qc: QueryClient): SequentialSendStore {
  let value = sequentialSends.get(qc);
  if (!value) { value = { fences: new Map(), listeners: new Set() }; sequentialSends.set(qc, value); }
  return value;
}
/** The journal's pending Setup claim (one per org, any identity) as an imported uncertain fence. */
function importedFence(entries: Awaited<ReturnType<WorkflowDrafts['read']>>['entries']): SetupFence | null {
  const owner = Object.values(entries).find(entry => entry.pending?.action === 'setup')?.pending;
  return owner?.action === 'setup' ? {
    command: workflowSequential.freezeSequentialSettingsCommand(owner.command), phase: 'uncertain',
    imported: { owner: owner.owner, digest: owner.digest },
    // Browser journals are scoped to their deployment by localStorage. The
    // native journal's origin is shared across runtimes and names no target.
    verificationUnavailable: isNativeTarget(),
  } : null;
}
function setFence(store: SequentialSendStore, slug: string, value: SetupFence | null) {
  if (value) store.fences.set(slug, value); else store.fences.delete(slug);
  store.listeners.forEach(listener => listener());
}
/**
 * Gives up this tab's own send or conflict ownership `mine` only together with a reconciled
 * journal read. While `mine` was held, storage updates were ignored, so another tab may have
 * left a pending claim meanwhile; it is imported in the same step and no control unlocks over
 * it. A newer fence than `mine` is kept. Unreadable storage leaves `unreadable` (every send
 * independently requires verified storage). Returns whether `mine` was replaced.
 */
async function releaseOwn(store: SequentialSendStore, slug: string, mine: SetupFence, unreadable: SetupFence | null): Promise<boolean> {
  let next: SetupFence | null;
  try { next = importedFence((await new WorkflowDrafts(slug).read()).entries); } catch { next = unreadable; }
  if (store.fences.get(slug) !== mine || next === mine) return false;
  setFence(store, slug, next);
  return true;
}
function useSequentialSettingsFence(): SequentialSettingsFence | null {
  const { slug = '' } = useParams();
  const store = sendStore(useQueryClient());
  useEffect(() => {
    if (!slug) return;
    const journal = new WorkflowDrafts(slug);
    let live = true;
    const refresh = async () => {
      const { entries, settledSetup, earlierSetupSettlements = [] } = await journal.read();
      if (!live) return;
      const current = store.fences.get(slug);
      // Storage never resolves a local send, uncertainty or conflict. An
      // imported lock needs evidence for that exact claim, even on remount.
      if (current) {
        const imported = current.imported;
        if (!imported || ![settledSetup, ...earlierSetupSettlements].some(proof =>
          proof?.owner === imported.owner && proof.key === current.command.operation_key && proof.digest === imported.digest)) return;
      }
      const next = importedFence(entries);
      if (next) setFence(store, slug, next);
      else if (current) setFence(store, slug, null);
    };
    const sync = () => { void refresh().catch(() => { /* Every send independently requires verified storage. */ }); };
    const unsubscribe = journal.subscribe(sync);
    sync();
    return () => { live = false; unsubscribe(); };
  }, [slug, store]);
  return useSyncExternalStore(listener => { store.listeners.add(listener); return () => { store.listeners.delete(listener); }; },
    () => store.fences.get(slug) ?? null);
}
function useSequentialSettingsActions(): ReturnType<WorkflowsApi['useSequentialSettingsActions']> {
  const { slug = '' } = useParams();
  const qc = useQueryClient();
  return useMemo(() => {
    const store = sendStore(qc);
    const mutate = async (draft: workflowSequential.SetupCommand, owner?: Parameters<ReturnType<WorkflowsApi['useSequentialSettingsActions']>['admission']>[1]) => {
        if (!slug || store.fences.has(slug)) throw new Error('sequential_settings_send_in_progress');
        const command = workflowSequential.freezeSequentialSettingsCommand(draft);
        const target = owner?.generation ?? currentGeneration() ?? undefined;
        if (owner && (!owner.canAct() || isStaleTarget(owner.generation))) throw new NotSentError();
        const grant = admissionStore(qc).generation.get(slug) ?? 0;
        const requireAdmission = () => {
          if (owner && (!owner.canAct() || (admissionStore(qc).generation.get(slug) ?? 0) !== grant)) throw new NotSentError();
        };
        const targetIdentity = currentTargetIdentity() ?? undefined;
        const sending: SetupFence = { command, targetIdentity, phase: 'sending' };
        setFence(store, slug, sending);
        const claimed: { claim?: ClaimOwner } = {};
        try {
          const saved = await new WorkflowDrafts(slug).setup(command, ({ owner: claimOwner, digest }) => {
            claimed.claim = { owner: claimOwner, digest };
            requireAdmission();
            return admittedSequentialRead(qc, slug, () => false, () =>
              workflowSequential.putSequentialSetup(slug, command, target, requireAdmission));
          });
          // A receipt is original history, never current settings cache data. A peer may have
          // confirmed this command by lookup while the response was delayed and another tab may
          // then have left a pending claim: reconcile before the send ownership is released.
          await releaseOwn(store, slug, sending, null);
          void qc.invalidateQueries({ queryKey: ['workflow-sequential', slug, 'settings'] });
          void qc.invalidateQueries({ queryKey: ['workflow-sequential', slug, 'setup-settings'] });
          return saved;
        } catch (error) {
          if (!claimed.claim) {
            // A refused local claim never dispatched this command.
            await releaseOwn(store, slug, sending, null);
            // Refused under the journal lock for a verified retirement of this definition: known retirement.
            if (error instanceof Error && error.message === 'sequential_definition_retired') {
              throw Object.assign(new Error('sequential_settings_not_sent'), { code: 'sequential_definition_retired' });
            }
            throw new Error('sequential_settings_not_sent');
          }
          const code = (error as { code?: string } | null)?.code;
          const definite = ['sequential_settings_request_invalid', 'sequential_settings_generation_stale',
            'sequential_settings_operation_conflict', 'sequential_definition_not_found',
            'sequential_definition_conflict', 'sequential_settings_format_retired', 'sequential_settings_limits_invalid', 'sequential_settings_definition_required', 'sequential_authority_denied',
            // A retired identity refuses before any publication (definite): settle it, never leave it uncertain.
            'sequential_definition_retired'];
          if (error instanceof NotSentError) {
            await releaseOwn(store, slug, sending, null);
            throw error;
          }
          if (error instanceof ThrottledError) {
            // The shell refused this exact PUT before forwarding (pre-forward 429): definitely not
            // sent. The journal released its claim; reconcile it and release, never resend here.
            await releaseOwn(store, slug, sending, null);
            throw Object.assign(new Error('sequential_settings_not_sent'), { code: 'too_many_requests' });
          }
          if (code === 'sequential_settings_generation_stale' || code === 'sequential_settings_operation_conflict') setFence(store, slug, { command, targetIdentity, phase: 'conflict' });
          else if (code && definite.includes(code) || error instanceof ApiError && (error.status === 401 || error.status === 403)) await releaseOwn(store, slug, sending, null);
          else setFence(store, slug, { command, targetIdentity, phase: 'uncertain', claim: claimed.claim });
          throw error;
        }
      };
    return {
      save: mutate,
      captureAdmission: (command, scope, committed) => {
        const grant = admissionStore(qc).generation.get(slug) ?? 0;
        const catalogKey = sequentialReadKey(slug, 'setup-definitions', 'catalog', scope);
        const settingsKey = sequentialReadKey(slug, 'setup-settings', command.definition.identity, scope);
        const catalog = qc.getQueryState<workflowSequential.SetupDefinitions>(catalogKey);
        const settings = qc.getQueryState<workflowSequential.SetupSettings>(settingsKey);
        const selected = catalog?.data?.definitions.some(({ pin }) => workflowSequential.exactSetupPin(pin, command.definition));
        const current = settings?.status === 'success' ? settings.data
          : settings?.fetchStatus === 'idle' && isSettingsNotSaved('setup-settings', settings.error) ? null : undefined;
        // The visit must already have a usable observation. A background read
        // may run alongside it, but any drift before dispatch invalidates this
        // capture. An own exact-pin receipt can only raise the generation.
        const floor = committed && workflowSequential.exactSetupPin(committed.snapshot.definition, command.definition)
          ? committed : null;
        const basis = current === undefined ? undefined
          : floor && (!current || current.generation < floor.generation) ? floor : current;
        return () => scope.visit !== null && scope.generation === currentGeneration()
          && (admissionStore(qc).generation.get(slug) ?? 0) === grant
          && catalog?.status === 'success' && catalog.fetchStatus === 'idle' && !!selected
          && basis !== undefined && (basis?.generation ?? 0) === command.expected_generation
          && (basis === null || workflowSequential.exactSetupPin(basis.snapshot.definition, command.definition))
          && catalog === qc.getQueryState(catalogKey) && settings === qc.getQueryState(settingsKey);
      },
      admission: mutate,
      adoptConflict: async (key: string) => {
        // Explicit adoption only. Storage updates were ignored while the conflict was held, so
        // the journal is reconciled first: a claim another tab left pending meanwhile is imported
        // instead of unlocking. Unreadable storage keeps the conflict.
        const fence = store.fences.get(slug);
        if (fence?.phase !== 'conflict' || fence.command.operation_key !== key) return false;
        return releaseOwn(store, slug, fence, fence);
      },
      readOperation: async (key: string) => {
        // Same admission policy as the shared sequential reads (AC11): a 403/404
        // refusal fences the org; a late receipt after a sibling refusal or
        // generation change throws the fence refusal and never releases custody.
        const original = store.fences.get(slug);
        if (!original || original.phase !== 'uncertain' || original.command.operation_key !== key) throw new Error('sequential_settings_original_required');
        const requireOriginal = () => {
          if (store.fences.get(slug) !== original) throw new Error('sequential_settings_original_required');
        };
        const originalIdentity = original.targetIdentity ?? (isNativeTarget() ? null : 'browser');
        const originalTarget = originalIdentity && verifiedRepin(originalIdentity);
        if (!originalTarget) throw new NotSentError();
        const grant = admissionStore(qc).generation.get(slug) ?? 0;
        const requireLookup = () => {
          requireOriginal();
          if (verifiedRepin(originalIdentity) !== originalTarget || (admissionStore(qc).generation.get(slug) ?? 0) !== grant) {
            throw new NotSentError();
          }
        };
        const journal = new WorkflowDrafts(slug);
        // Only the claim this fence froze (owner and digest) may be released durably; a
        // fence without one (or a different owner under the same key) releases nothing.
        const value = await journal.setup(original.command, () =>
          admittedSequentialRead(qc, slug, isOperationAbsent, async signal => {
            requireLookup();
            const receipt = await workflowSequential.getSequentialSetupOperation(slug, original.command, signal, originalTarget, requireLookup);
            requireLookup();
            return receipt;
          }), true,
          original.imported ?? original.claim ?? { owner: '', digest: '' })
          .catch(error => { requireOriginal(); throw error; });
        requireOriginal();
        // 404/error/refusal/foreign/mismatched receipts keep original custody. Reading
        // while PUT is pending cannot release its synchronous send ownership.
        if (JSON.stringify(workflowSequential.freezeSequentialSettingsCommand(value.command)) === JSON.stringify(original.command)) {
          // Release and reconcile in one step: the journal's current pending claim (a newer one
          // from any tab, whose settlement proof may have outlived ours) is imported before any
          // control unlocks. Unreadable storage keeps this original.
          const next = importedFence((await journal.read()).entries);
          requireOriginal();
          setFence(store, slug, next);
          void qc.invalidateQueries({ queryKey: ['workflow-sequential', slug, 'settings'] });
          void qc.invalidateQueries({ queryKey: ['workflow-sequential', slug, 'setup-settings'] });
        }
        return value;
      },
    };
  }, [qc, slug]);
}
