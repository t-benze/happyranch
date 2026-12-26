/** Admission-only Setup for the Coding release workflow. Draft → Review was withdrawn
 * (THR-436): there is no workflow choice, and any old `?workflow=` value lands on this
 * default view without being read. The provider fences one original action/key per
 * org; page memory is per org AND definition identity, and a result is filed under
 * the identity of the command that was sent. A retained claim for an identity this
 * page does not show (for example an older Draft → Review command) offers only a
 * read-only lookup of that original operation.
 * Receipts and lookup state survive navigation and locale changes;
 * current reads never replace an uncertain original or lower a known commit.
 */
import { useEffect, useReducer } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import {
  useSequentialSetupDefinitions,
  useSequentialSetupSettings,
  useSequentialSettingsActions,
  useSequentialSettingsFence,
  type SetupPin, type SequentialLimits, type GenericSequentialLimits,
} from '@/hooks/workflows';
import { ApiError, NotSentError } from '@/lib/api';
import { OwnersReceiptError } from '@/lib/native/owners';
import { useTargetGeneration, useTargetIdentity } from '@/lib/native/hooks';
import { useConfigOwner, type ConfigOwner } from '@/shared/owners';
import { exactSetupPin } from '@/lib/api/workflowSequential';
import type { MessageKey } from '@/lib/i18n';
import { parseSetupDefinition } from '@/lib/workflowSequentialView';
import { isAccessRefusal } from '@/shared/workflows/SequentialTaskBanner';
import { ReadState, StaleNotice } from './SequentialCommon';
import { reviewDiagnostic } from './workflowDiagnostics';

type SettingsReadScope = import('@/design-system/providers/DataContext').SettingsReadScope;

type Actions = ReturnType<typeof useSequentialSettingsActions>;
type Fence = NonNullable<ReturnType<typeof useSequentialSettingsFence>>;
type Receipt = Awaited<ReturnType<Actions['admission']>>;
type Settings = Receipt['original'];
type Pin = SetupPin;
type Limits = SequentialLimits | GenericSequentialLimits;

export type Outcome =
  | { kind: 'none' }
  /** `code`: the transport's proof of not sending (org Allow runs shows it), e.g. too_many_requests. */
  | { kind: 'notSent'; code?: string }
  | { kind: 'saved'; receipt: Receipt }
  | { kind: 'confirmed'; receipt: Receipt }
  /** `rejected` is the expected_generation the server refused; adoption needs a read past it. */
  | { kind: 'conflict'; code: string; rejected: number }
  /** `reread`: a settings read settled after this refusal (org Allow runs, changed head). */
  | { kind: 'refused'; status: number; code: string; reread?: boolean }
  /** Org workflow Allow runs only: a refused CAS whose current read already shows Allowed (a peer
   * applied it first). The conflict was settled through journal reconciliation; nothing was adopted. */
  | { kind: 'superseded'; code: string };
export type Lookup = { kind: 'reading' } | { kind: 'absent' } | { kind: 'error'; detail: string };
/**
 * The newest generation this form knows was committed (its own admission receipt or
 * confirmed original lookup). It is a generation floor: a current read older
 * than it never lowers admission CAS, and it is never written into the read cache.
 */
interface Committed { identity: string; settings: Settings }
export interface Memory { outcome: Outcome; lookup: { key: string; state: Lookup } | null; committed: Committed | null }

/** Per-QueryClient, per-org-and-identity setup memory: survives pane unmount and org
 * switches, never persisted. */
const memories = new WeakMap<QueryClient, Map<string, { value: Memory; listeners: Set<() => void> }>>();
function memoryCell(qc: QueryClient, slug: string, identity: string) {
  let byOrg = memories.get(qc);
  if (!byOrg) { byOrg = new Map(); memories.set(qc, byOrg); }
  const key = JSON.stringify([slug, identity]);
  let cell = byOrg.get(key);
  if (!cell) { cell = { value: { outcome: { kind: 'none' }, lookup: null, committed: null }, listeners: new Set() }; byOrg.set(key, cell); }
  return cell;
}
/** `update` is bound to this identity's cell, so a late result of a command is filed
 * under the identity it was sent for, never under the workflow on screen. */
export function useSetupMemory(slug: string, identity: string): [Memory, (change: (m: Memory) => Memory) => void] {
  const cell = memoryCell(useQueryClient(), JSON.stringify([useTargetIdentity(), slug]), identity);
  const [, rerender] = useReducer((n: number) => n + 1, 0);
  useEffect(() => { cell.listeners.add(rerender); return () => { cell.listeners.delete(rerender); }; }, [cell]);
  const update = (change: (m: Memory) => Memory) => {
    cell.value = change(cell.value);
    cell.listeners.forEach(listener => listener());
  };
  return [cell.value, update];
}

const CONFLICT = new Set(['sequential_settings_generation_stale', 'sequential_settings_operation_conflict']);
const errCode = (error: unknown): string | null => (error as { code?: string | null } | null)?.code ?? null;
const isNotSaved = (error: unknown): boolean => error instanceof ApiError && error.status === 404 && error.code === 'sequential_settings_not_found';
const shortDigest = (digest: string): string => `${digest.slice(0, 12)}…`;

/** The one release workflow this page sets up; any other listed identity is not shown. */
const CODING = { identity: 'release/happyranch/coding', label: 'seqwf.setup.workflowCoding' } as const;

export function SequentialSetup({ slug, scopeLabel, runtime, active, readScope, canAct }: { slug: string; scopeLabel: string; runtime: string | null; active: boolean; readScope: SettingsReadScope; canAct: () => boolean }): JSX.Element {
  const { t } = useTranslation();
  const { search } = useLocation();
  const query = new URLSearchParams(search);
  const requestedVersion = query.get('version');
  query.delete('version');
  const remainingQuery = query.toString();
  const currentSetup = `/orgs/${encodeURIComponent(slug)}/settings/organization${remainingQuery ? `?${remainingQuery}` : ''}#workflow-setup`;
  const defs = useSequentialSetupDefinitions(active, readScope);
  const orgFence = useSequentialSettingsFence();
  const actions = useSequentialSettingsActions();
  const [memory, update] = useSetupMemory(slug, CODING.identity);
  const owner = useConfigOwner({
    page: 'settings.workflowSetup',
    org: slug,
    computer: runtime,
    dirty: false,
    draft: null,
    checkResult: async () => {
      if (!canAct() || orgFence?.verificationUnavailable || orgFence?.command.definition.identity !== CODING.identity) return 'unknown';
      let confirmed = false;
      const lookup = memory.lookup?.key === orgFence.command.operation_key ? memory.lookup.state : null;
      await checkOriginal(actions, orgFence, lookup, update, CODING.identity, () => { confirmed = true; });
      return confirmed ? 'saved' : 'unknown';
    },
  });
  if (!active) return <></>;
  return <div className="flex flex-col gap-4">
    <ReadState q={defs}>{() => {
      const data = defs.data!;
      if (data.storage !== 'storage readable') return <div className="border-border-default rounded-md border p-4" role="status"><p className="font-medium">{t('seqwf.unavailable')}</p><p className="text-text-muted mt-1 text-sm">{t('seqwf.unavailableBody')}</p></div>;
      const coding = data.definitions.filter(d => d.pin.identity === CODING.identity);
      const selected = requestedVersion === null
        ? coding.sort((a, b) => b.pin.version - a.pin.version)[0]
        : coding.find(d => String(d.pin.version) === requestedVersion);
      // A claim for an identity without a form here (withdrawn, unlisted or missing today)
      // keeps its own original-only lookup; it is never retargeted to the form below.
      const original = orgFence && (
        !selected || !exactSetupPin(orgFence.command.definition, selected.pin)
      ) ? orgFence : null;
      const def = selected ? parseSetupDefinition(selected.definition_json) : null;
      return <>
        {original ? <OriginalOperation key={original.command.operation_key} slug={slug} fence={original} /> : <OriginalNotice slug={slug} />}
        {!selected ? (
          <div role="status" className="text-text-muted space-y-2 break-words">
            <p>{requestedVersion !== null ? t('settings.workflowSetup.versionUnavailable', { version: requestedVersion })
              : data.definitions.length ? t('seqwf.setup.notInstalled', { workflow: t(CODING.label) })
              : t('seqwf.definitionsEmpty')}</p>
            {requestedVersion !== null && (
              <Link className="text-accent-text underline" to={currentSetup}>{t('settings.workflowSetup.openCurrent')}</Link>
            )}
          </div>
        ) : !def || def.identity !== selected.pin.identity || def.version !== selected.pin.version
          || ('max_recoveries' in def.limits) !== (selected.pin.compiler === 'workflow-sequential-compiler@2') ? (
          <p role="alert">{t('seqwf.defUnparsed')}</p>
        ) : <SetupForm
          key={JSON.stringify([slug, selected.id])}
          slug={slug}
          pin={selected.pin}
          definitionLimits={def.limits}
          scopeLabel={scopeLabel}
          canAct={canAct}
          readScope={readScope}
          owner={owner}
          catalogStale={defs.isFetching || defs.refreshFailed === true}
        />}
      </>;
    }}</ReadState>
  </div>;
}

/** Org-scoped record of the last original operation confirmed from the panel below (never Coding's form memory). */
const NOTICE = '';

/**
 * Read-only recovery for an org Setup claim whose identity has no form on this page.
 * It shows the frozen original (identity, kind, key, CAS basis) and only ever reads that
 * one operation; it never sends a PUT. Only a matching receipt releases the claim, and the
 * receipt is filed under the claim's own identity.
 */
export function OriginalOperation({ slug, fence, note = 'seqwf.setup.originalElsewhere' }: { slug: string; fence: Fence; note?: MessageKey }): JSX.Element {
  const { t } = useTranslation();
  const actions = useSequentialSettingsActions();
  const identity = fence.command.definition.identity;
  const [memory, update] = useSetupMemory(slug, identity);
  const [, notice] = useSetupMemory(slug, NOTICE);
  const lookup = memory.lookup?.key === fence.command.operation_key ? memory.lookup.state : null;
  const action = fence.command.format === 'workflow-sequential-admission@1'
    ? t(fence.command.admission === 'Allowed' ? 'seqwf.setup.allow' : 'seqwf.setup.disable') : t('seqwf.setup.save');
  const workflow = t('seqwf.versionLink', { identity, version: fence.command.definition.version });
  const check = () => checkOriginal(actions, fence, lookup, update, identity, receipt => notice(m => ({ ...m, outcome: { kind: 'confirmed', receipt } })));
  return <section role="alert" aria-labelledby="seqwf-setup-original" className="border-attention bg-attention-soft rounded-lg border px-4 py-3 text-sm">
    <h2 id="seqwf-setup-original" className="text-text-primary font-medium">{t(fence.phase === 'sending' ? 'seqwf.setup.sending' : fence.phase === 'conflict' ? 'seqwf.setup.conflict' : 'seqwf.setup.uncertain')}</h2>
    <p className="mt-1 wrap-anywhere">{t(fence.phase === 'conflict' ? 'seqwf.setup.otherRefused' : 'seqwf.setup.otherLocked', { action, workflow })}</p>
    {/* Phase-specific: Check original operation exists only for genuine uncertainty. */}
    <p className="mt-1">{t(fence.phase === 'conflict' ? 'seqwf.setup.conflictElsewhere' : fence.phase === 'sending' ? 'seqwf.setup.sendingElsewhere' : note)}</p>
    <div className="mt-3 min-w-0"><p className="text-text-muted text-xs uppercase">{t('seqwf.setup.originalOperation')}</p>
      <p className="mt-2">{action}</p>
      <p className="text-text-muted mt-1 text-xs wrap-anywhere">{t('seqwf.setup.expectedGeneration', { generation: fence.command.expected_generation })}</p></div>
    <p className="text-text-muted mt-2 font-mono text-xs break-all">{fence.command.operation_key}</p>
    {lookup?.kind === 'absent' && <p className="mt-2">{t('seqwf.setup.lookupAbsent')}</p>}
    {lookup?.kind === 'error' && <p className="mt-2">{t('seqwf.setup.lookupError')} <span className="text-text-muted font-mono text-xs wrap-anywhere">{lookup.detail}</span></p>}
    {fence.phase === 'uncertain' && fence.verificationUnavailable && <p className="mt-2">{t('seqwf.setup.originalTargetUnavailable')}</p>}
    {fence.phase === 'uncertain' && !fence.verificationUnavailable && <div className="mt-3 flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={lookup?.kind === 'reading'} className="aria-disabled:opacity-50">
        {t(lookup?.kind === 'reading' ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>
      <span className="text-text-muted text-xs">{t('seqwf.setup.checkHelp')}</span>
    </div>}
    {fence.phase === 'conflict' && <ConflictRelease slug={slug} fence={fence} />}
  </section>;
}

/**
 * Releases another identity's refused CAS conflict where its own form or detail is not shown
 * (it may be deleted). Same rule as the form: an explicit Founder action, only from a current read
 * of that identity whose generation qualifies (newer than the refused basis for generation_stale,
 * at least it for operation_conflict, never below the known commit); the provider reconciles the
 * journal first and keeps the lock if another claim is pending. Nothing is sent or adopted.
 */
function ConflictRelease({ slug, fence }: { slug: string; fence: Fence }): JSX.Element {
  const { t } = useTranslation();
  const identity = fence.command.definition.identity;
  const settings = useSequentialSetupSettings(identity);
  const actions = useSequentialSettingsActions();
  const [memory, update] = useSetupMemory(slug, identity);
  const committed = memory.committed?.identity === identity ? memory.committed.settings : null;
  const floor = conflictFloor(memory.outcome, fence, committed);
  const current = !settings.isError && !settings.refreshFailed && !settings.isFetching ? settings.data ?? null : null;
  const ready = !!current && current.snapshot.definition.identity === identity && current.generation >= floor;
  const release = async () => {
    if (!ready) return;
    const held = memory.outcome;
    if (!await actions.adoptConflict(fence.command.operation_key)) return;
    update(m => m.outcome === held && m.outcome.kind === 'conflict' ? { ...m, outcome: { kind: 'none' } } : m);
  };
  return <div className="mt-3 flex flex-col gap-2">
    <p role="status" aria-busy={settings.isFetching}>{settings.isFetching ? t('seqwf.setup.conflictReading')
      : ready && current ? t('seqwf.setup.conflictCurrent', { generation: current.generation })
        : t('seqwf.setup.conflictNeedsRead', { generation: floor - 1 })}</p>
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" onClick={() => void release()} aria-disabled={!ready} className="aria-disabled:opacity-50">{t('seqwf.setup.adopt')}</Button>
      {!ready && <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button>}
    </div>
  </div>;
}

/**
 * The lowest current generation from which a refused CAS may be continued: newer than the refused
 * basis for generation_stale, at least it for operation_conflict, never below the known commit.
 * A conflict fence without a recorded outcome uses its own basis as an operation conflict.
 */
export function conflictFloor(outcome: Outcome, fence: Fence | null, committed: Settings | null): number {
  const conflict = outcome.kind === 'conflict' ? outcome
    : fence?.phase === 'conflict' ? { code: 'sequential_settings_operation_conflict', rejected: fence.command.expected_generation } : null;
  if (!conflict) return Infinity;
  return Math.max(committed?.generation ?? 0, conflict.code === 'sequential_settings_generation_stale' ? conflict.rejected + 1 : conflict.rejected);
}

/** The receipt of an original confirmed by the panel above, after its claim was released. */
function OriginalNotice({ slug }: { slug: string }): JSX.Element | null {
  const { t } = useTranslation();
  const [memory] = useSetupMemory(slug, NOTICE);
  if (memory.outcome.kind !== 'confirmed') return null;
  const { receipt } = memory.outcome;
  return <section role="status" aria-labelledby="seqwf-setup-original-receipt" className="border-tier-green bg-tier-green-tint rounded-lg border px-4 py-3 text-sm">
    <h2 id="seqwf-setup-original-receipt" className="text-text-primary font-medium">{t(receipt.command.format === 'workflow-sequential-admission@1' ? 'seqwf.setup.admissionConfirmed' : 'seqwf.setup.confirmed', { generation: receipt.original.generation })}</h2>
    <p className="text-text-muted mt-1 text-xs wrap-anywhere">{t('seqwf.versionLink', { identity: receipt.command.definition.identity, version: receipt.command.definition.version })}</p>
    <p className="mt-1">{t('seqwf.setup.noRunCreated')}</p>
    <p className="text-text-muted mt-2 font-mono text-xs break-all">{receipt.operation_key}</p>
  </section>;
}

/**
 * Check original operation: a read-only lookup of the fenced original only. A different tab
 * may settle it while the GET is pending; a send or another lookup replaces the token, even
 * across remounts. A matching receipt is filed under `identity` (the command's own).
 */
export async function checkOriginal(actions: Actions, fence: Fence | null, lookup: Lookup | null, update: (change: (m: Memory) => Memory) => void,
  identity: string, onConfirmed?: (receipt: Receipt) => void) {
  if (!fence || fence.verificationUnavailable || fence.phase !== 'uncertain' || lookup?.kind === 'reading') return;
  const key = fence.command.operation_key;
  const reading = { key, state: { kind: 'reading' } } as const;
  update(m => ({ ...m, lookup: reading }));
  try {
    const receipt = await actions.readOperation(key);
    let filed = false;
    update(m => {
      if (m.lookup !== reading) return m;
      filed = true;
      return { ...withCommit(m, identity, { kind: 'confirmed', receipt }), lookup: null };
    });
    if (filed) onConfirmed?.(receipt);
  } catch (error) {
    const absent = error instanceof ApiError && error.status === 404 && error.code === 'sequential_settings_operation_not_found';
    update(m => {
      if (m.lookup !== reading) return m;
      if (error instanceof Error && error.message === 'sequential_settings_original_required') return { ...m, lookup: null };
      return { ...m, lookup: { key, state: absent ? { kind: 'absent' } : { kind: 'error', detail: reviewDiagnostic(error) } } };
    });
  }
}

function SetupForm({ slug, pin, definitionLimits, scopeLabel, canAct, readScope, catalogStale, owner }: {
  slug: string; pin: Pin; definitionLimits: Limits; scopeLabel: string;
  canAct: () => boolean; readScope: SettingsReadScope; catalogStale: boolean; owner: ConfigOwner;
}): JSX.Element {
  const { t } = useTranslation();
  const settings = useSequentialSetupSettings(pin.identity, readScope);
  const actions = useSequentialSettingsActions();
  const orgFence = useSequentialSettingsFence();
  const [memory, update] = useSetupMemory(slug, pin.identity);
  const generation = useTargetGeneration();
  // The send lock stays one per org. A fence held by another identity's command only
  // locks this form; its read-only original lookup is shown above the form.
  const fence = orgFence && exactSetupPin(orgFence.command.definition, pin) ? orgFence : null;
  const otherFence = orgFence && !fence ? orgFence : null;

  const notSaved = settings.isError && isNotSaved(settings.error);
  const current: Settings | null = notSaved ? null : settings.data ?? null;
  const currentKnown = notSaved || settings.data !== undefined;

  if (settings.isError && !notSaved) {
    if (isAccessRefusal(settings.error)) return <ReadState q={settings}>{() => null}</ReadState>;
  }
  const committed = memory.committed?.identity === pin.identity ? memory.committed.settings : null;
  // The newest known saved configuration: the current read unless it is older than this form's own commit.
  const baseline: Settings | null = committed && (!current || current.generation < committed.generation) ? committed : current;
  const locked = fence?.phase === 'sending' || fence?.phase === 'uncertain';
  const sending = fence?.phase === 'sending';
  const uncertain = fence?.phase === 'uncertain';
  const admissionAction = fence?.command.format === 'workflow-sequential-admission@1'
    ? t(fence.command.admission === 'Allowed' ? 'seqwf.setup.allow' : 'seqwf.setup.disable') : null;
  const lookup = fence && memory.lookup?.key === fence.command.operation_key ? memory.lookup.state : null;

  const conflictPending = memory.outcome.kind === 'conflict' || fence?.phase === 'conflict';
  // Continue only from an independently read generation that cannot lower the CAS
  // basis: newer than the refused basis for a stale conflict, and never below the
  // known commit. Until then the original action and the conflict lock stay (handler AND control).
  const adoptFloor = memory.outcome.kind !== 'conflict' ? Infinity
    : Math.max(committed?.generation ?? 0, memory.outcome.code === 'sequential_settings_generation_stale' ? memory.outcome.rejected + 1 : memory.outcome.rejected);
  const adoptable = !locked && !!current && current.generation >= adoptFloor;
  const adopt = async () => {
    if (!adoptable || !current) return;
    const outcome = memory.outcome;
    // The provider reconciles the journal before releasing the conflict; a kept conflict keeps this outcome.
    if (fence?.phase === 'conflict' && !await actions.adoptConflict(fence.command.operation_key)) return;
    update(m => m.outcome === outcome ? { ...m, outcome: { kind: 'none' } } : m);
  };
  const savedMismatch = baseline !== null && !exactSetupPin(baseline.snapshot.definition, pin);
  const firstAdmissionUnavailable = baseline === null && pin.compiler !== 'workflow-sequential-compiler@2';
  const controlBlocked = owner.busy || owner.saveRefused || !!otherFence || locked || conflictPending || !currentKnown || settings.isError && !notSaved
    || (settings.isFetching && current === null) || settings.refreshFailed || catalogStale || savedMismatch || firstAdmissionUnavailable;
  const control = async (admission: 'Allowed' | 'Disabled') => {
    if (controlBlocked || owner.isBusy() || baseline?.snapshot.admission === admission || !canAct()) return;
    await send({ format: 'workflow-sequential-admission@1', operation_key: `sequential-admission:${crypto.randomUUID()}`,
      expected_generation: baseline?.generation ?? 0, definition: pin, admission });
  };
  const send = async (command: Parameters<Actions['admission']>[0]) => {
    if (!generation) return;
    const originalGrant = actions.captureAdmission(command, readScope, committed);
    const admitted = () => canAct() && originalGrant();
    if (!admitted()) return;
    const ticket = owner.begin(owner.draftRevision);
    if (!ticket) return;
    update(m => m.outcome.kind === 'conflict' ? m : { ...m, outcome: { kind: 'none' }, lookup: null });
    const rejected = command.expected_generation;
    // The provider takes the org fence synchronously before its first await; the
    // continuation writes to provider-lifetime memory, so it lands even after unmount.
    try {
      const result = await owner.track(async () => {
        if (!admitted()) throw new NotSentError();
        const receipt = await actions.admission(command, { generation, canAct: admitted });
        update(m => withCommit(m, pin.identity, { kind: 'saved', receipt }));
      }, error => {
        const code = errCode(error) ?? '';
        return CONFLICT.has(code) || actionsReleased(code)
          || (error instanceof ApiError && (error.status === 401 || error.status === 403))
          || (error instanceof Error && ['sequential_settings_send_in_progress', 'sequential_settings_not_sent'].includes(error.message)) ? 'failed' : 'unknown';
      }, ticket);
      if (!result.ok) {
        if (result.refused) return;
        throw result.error;
      }
    } catch (error) {
      // The provider refused a second send synchronously: nothing was sent.
      if (error instanceof Error && error.message === 'sequential_settings_send_in_progress') return;
      const code = errCode(error) ?? '';
      if (error instanceof NotSentError || error instanceof OwnersReceiptError || error instanceof Error && error.message === 'sequential_settings_not_sent') {
        // Keep the provider's not-sent reason (for example the shell's pre-forward too_many_requests).
        const reason = (error as { code?: unknown }).code;
        update(m => ({ ...m, outcome: typeof reason === 'string' ? { kind: 'notSent', code: reason } : { kind: 'notSent' } }));
      } else if (CONFLICT.has(code)) {
        update(m => ({ ...m, lookup: null, outcome: { kind: 'conflict', code, rejected } }));
        void settings.refetch();
      } else if (error instanceof ApiError && (actionsReleased(code) || error.status === 401 || error.status === 403)) {
        update(m => ({ ...m, outcome: { kind: 'refused', status: error.status, code } }));
      }
      // Anything else: the provider kept the fence as `uncertain`.
    }
  };
  const check = () => {
    if (!canAct()) return;
    return checkOriginal(actions, fence, lookup, update, pin.identity, () => owner.reconcile('saved'));
  };

  return <div className="flex flex-col gap-4">
    {settings.refreshFailed && <StaleNotice error={settings.refreshError} refetch={settings.refetch} />}

    <section aria-labelledby="seqwf-setup-selected" className="border-border-default bg-surface-raised rounded-lg border px-4 py-3">
      <h4 id="seqwf-setup-selected" className="text-text-primary font-medium">
        {t('settings.workflowSetup.selectedVersion', { version: pin.version })}
      </h4>
      <p className="text-text-muted mt-2 text-xs uppercase">{t('seqwf.setup.definitionLimits')}</p>
      <LimitsLine limits={definitionLimits} />
    </section>

    {/* Effective saved configuration (current read), or Last confirmed while uncertain. */}
    <section aria-labelledby="seqwf-setup-current" className="border-border-default bg-surface-raised rounded-lg border">
      <header className="border-border-default flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b px-4 py-3">
        <h2 id="seqwf-setup-current" className="text-text-primary font-medium">{t(uncertain ? 'seqwf.setup.lastConfirmed' : 'seqwf.setup.current')}</h2>
        <span className="text-text-muted text-xs">{t('seqwf.versionLink', {
          identity: pin.identity, version: current?.snapshot.definition.version ?? baseline?.snapshot.definition.version ?? pin.version,
        })}</span>
      </header>
      {settings.isError && !notSaved ? <div role="alert" className="p-4"><p className="font-medium">{t('seqwf.setup.currentError')}</p>
        <pre className="text-text-muted mt-2 text-xs whitespace-pre-wrap wrap-anywhere">{reviewDiagnostic(settings.error)}</pre>
        <Button className="mt-3" size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button></div>
        : !currentKnown ? <p role="status" className="text-text-muted p-4">{t('seqwf.loading')}</p>
          : !current ? <div className="min-w-0 p-4"><p className="text-sm">{t('seqwf.setup.notConfigured')}</p></div>
            : <div className="min-w-0 p-4">
                <p className="text-text-muted text-xs uppercase">{t('seqwf.setup.newRuns')}</p>
                <p className="mt-1"><span className={`rounded-md px-2 py-0.5 text-sm font-medium ${current.snapshot.admission === 'Allowed' ? 'bg-tier-green-tint text-tier-green' : 'bg-bg-muted text-text-primary'}`}>{t(current.snapshot.admission === 'Allowed' ? 'seqwf.setup.admissionAllowed' : 'seqwf.setup.admissionDisabled')}</span></p>
                <p className="text-text-muted mt-2 text-xs wrap-anywhere">{t('seqwf.setup.generation', { generation: current.generation, digest: shortDigest(current.snapshot_digest) })}</p>
                <LimitsLine limits={current.snapshot.limits} />
                {!exactSetupPin(current.snapshot.definition, pin) && <p className="text-attention mt-2 text-xs">{t('seqwf.setup.versionMismatch', { version: current.snapshot.definition.version })}</p>}
            </div>}
    </section>

    {sending && fence && <div role="status" className="bg-info-soft rounded-lg px-4 py-3 text-sm">
      <p className="font-medium">{t('seqwf.setup.sending')}</p>
      <p className="text-text-muted mt-1 font-mono text-xs break-all">{fence.command.operation_key}</p>
    </div>}

    {uncertain && fence && <section role="alert" aria-labelledby="seqwf-setup-uncertain" className="border-attention bg-attention-soft rounded-lg border px-4 py-3 text-sm">
      <h2 id="seqwf-setup-uncertain" className="text-text-primary font-medium">{t('seqwf.setup.uncertain')}</h2>
      <p className="mt-1">{t('seqwf.setup.uncertainBody')}</p>
      <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="min-w-0"><p className="text-text-muted text-xs uppercase">{t('seqwf.setup.originalOperation')}</p>
          <p className="mt-2">{admissionAction}</p>
          <p className="text-text-muted mt-1 text-xs wrap-anywhere">{t('seqwf.setup.expectedGeneration', { generation: fence.command.expected_generation })}</p></div>
        <div className="min-w-0"><p className="text-text-muted text-xs uppercase">{current ? t('seqwf.setup.lastConfirmedGeneration', { generation: current.generation }) : t('seqwf.setup.lastConfirmedNone')}</p>
          {current && <p className="mt-2">{t(current.snapshot.admission === 'Allowed' ? 'seqwf.setup.admissionAllowed' : 'seqwf.setup.admissionDisabled')}</p>}</div>
      </div>
      <p className="text-text-muted mt-2 font-mono text-xs break-all">{fence.command.operation_key}</p>
      {lookup?.kind === 'absent' && <p className="mt-2">{t('seqwf.setup.lookupAbsent')}</p>}
      {lookup?.kind === 'error' && <p className="mt-2">{t('seqwf.setup.lookupError')} <span className="text-text-muted font-mono text-xs wrap-anywhere">{lookup.detail}</span></p>}
      {fence.verificationUnavailable ? <p className="mt-2">{t('seqwf.setup.originalTargetUnavailable')}</p> : <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={lookup?.kind === 'reading'} className="aria-disabled:opacity-50">
          {t(lookup?.kind === 'reading' ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>
        <span className="text-text-muted text-xs">{t('seqwf.setup.checkHelp')}</span>
      </div>}
    </section>}

    {!fence && (memory.outcome.kind === 'saved' || memory.outcome.kind === 'confirmed') && <section role="status" aria-labelledby="seqwf-setup-receipt" className="border-tier-green bg-tier-green-tint rounded-lg border px-4 py-3 text-sm">
      <h2 id="seqwf-setup-receipt" className="text-text-primary font-medium">{t(memory.outcome.receipt.command.format === 'workflow-sequential-admission@1' ? 'seqwf.setup.admissionConfirmed' : memory.outcome.kind === 'saved' ? 'seqwf.setup.saved' : 'seqwf.setup.confirmed', { generation: memory.outcome.receipt.original.generation })}</h2>
      <p className="mt-1">{t('seqwf.setup.noRunCreated')}</p>
      <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="min-w-0"><p className="text-text-muted text-xs uppercase">{t('seqwf.setup.receiptHeading', { generation: memory.outcome.receipt.original.generation })}</p>
          <LimitsLine limits={memory.outcome.receipt.original.snapshot.limits} />
          <p className="text-text-muted mt-1 text-xs">{t(memory.outcome.receipt.original.snapshot.admission === 'Allowed' ? 'seqwf.setup.admissionAllowed' : 'seqwf.setup.admissionDisabled')}</p></div>
        <div className="min-w-0"><p className="text-text-muted text-xs uppercase">{current ? t('seqwf.setup.currentGeneration', { generation: current.generation }) : t('seqwf.loading')}</p>
          {current && current.generation > memory.outcome.receipt.original.generation
            ? <><LimitsLine limits={current.snapshot.limits} /><p className="mt-1 text-xs">{t('seqwf.setup.currentNewer')}</p></>
            : current && current.generation < memory.outcome.receipt.original.generation
              ? <p className="text-xs">{t('seqwf.setup.currentOlder')}</p>
              : current && <p className="text-xs">{t('seqwf.setup.currentSame')}</p>}</div>
      </div>
      <p className="text-text-muted mt-2 font-mono text-xs break-all">{memory.outcome.receipt.operation_key}</p>
    </section>}

    {!locked && memory.outcome.kind === 'conflict' && <section role="alert" className="border-attention bg-attention-soft rounded-lg border px-4 py-3 text-sm">
      <h2 className="text-text-primary font-medium">{t('seqwf.setup.conflict')}</h2>
      {adoptable && current
        ? <p className="mt-1">{t(admissionAction ? 'seqwf.setup.admissionConflictBody' : 'seqwf.setup.conflictBody', { generation: current.generation, action: admissionAction ?? '' })}</p>
        : <p className="mt-1">{t(admissionAction ? 'seqwf.setup.admissionConflictWaiting' : 'seqwf.setup.conflictWaiting', { generation: adoptFloor - 1, action: admissionAction ?? '' })}</p>}
      <p className="text-text-muted mt-1 font-mono text-xs">{memory.outcome.code}</p>
      {fence?.phase === 'conflict' && <p className="text-text-muted mt-1 text-xs wrap-anywhere">{t('seqwf.setup.expectedGeneration', { generation: fence.command.expected_generation })} · {fence.command.operation_key}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => void adopt()} aria-disabled={!adoptable} className="aria-disabled:opacity-50">{t('seqwf.setup.adopt')}</Button>
        {!adoptable && <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button>}
        <span className="text-text-muted text-xs">{adoptable ? t(admissionAction ? 'seqwf.setup.admissionAdoptHelp' : 'seqwf.setup.adoptHelp', { action: admissionAction ?? '' }) : t('seqwf.setup.adoptWaitingHelp', { generation: adoptFloor - 1 })}</span>
      </div>
    </section>}

    {memory.outcome.kind === 'notSent' && <div role="alert" className="border-danger bg-danger-soft rounded-lg border px-4 py-3 text-sm">
      {/* The storage-lock message is reserved for actual storage failures; a lock-level refusal after a verified
          Delete of this definition is known removal. */}
      {t(memory.outcome.code === 'too_many_requests' ? 'seqwf.setup.notSentThrottled'
        : memory.outcome.code === 'sequential_definition_retired' ? 'seqwf.setup.notSentRetired' : 'seqwf.setup.notSent')}
      {memory.outcome.code && <p className="text-text-muted mt-1 font-mono text-xs">{memory.outcome.code}</p>}
    </div>}

    {!fence && memory.outcome.kind === 'refused' && <div role="alert" className="border-danger bg-danger-soft rounded-lg border px-4 py-3 text-sm">
      <p className="text-text-primary font-medium">{t('seqwf.setup.refused', { status: memory.outcome.status })}</p>
      <p className="text-text-muted mt-1 font-mono text-xs">{memory.outcome.code}</p>
    </div>}

    <section aria-labelledby="seqwf-setup-admission" className="border-border-default bg-surface-raised rounded-lg border px-4 py-3 text-sm">
      <h2 id="seqwf-setup-admission" className="text-text-primary font-medium">{t('seqwf.setup.newRuns')}</h2>
      <p className="mt-1">{scopeLabel}</p>
      <p className="mt-1">{t('seqwf.setup.admissionBody')}</p>
      {firstAdmissionUnavailable && currentKnown && (
        <p className="text-attention mt-2 text-xs">{t('settings.workflowSetup.firstAdmissionUnavailable')}</p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={() => void control('Allowed')} aria-disabled={controlBlocked || baseline?.snapshot.admission === 'Allowed'} className="aria-disabled:opacity-50">{t('seqwf.setup.allow')}</Button>
        <Button size="sm" variant="outline" onClick={() => void control('Disabled')} aria-disabled={controlBlocked || baseline?.snapshot.admission === 'Disabled'} className="aria-disabled:opacity-50">{t('seqwf.setup.disable')}</Button>
      </div>
      {locked && <p className="text-text-muted mt-2 text-xs">{t('seqwf.setup.admissionLocked', { action: admissionAction ?? '' })}</p>}
    </section>
  </div>;
}

/**
 * Records an own committed receipt without lowering the known generation.
 * The current read cache stays separate.
 */
export function withCommit(m: Memory, identity: string, outcome: Extract<Outcome, { kind: 'saved' | 'confirmed' }>): Memory {
  const committed = newer(m.committed, identity, outcome.receipt.original);
  return { ...m, outcome, committed };
}

/** Keeps the highest committed generation known for this definition identity. */
function newer(prev: Committed | null, identity: string, settings: Settings): Committed {
  return prev?.identity === identity && prev.settings.generation >= settings.generation ? prev : { identity, settings };
}

/** A definite refusal the provider already released (no fence remains). */
export function actionsReleased(code: string): boolean {
  return ['sequential_settings_request_invalid', 'sequential_settings_format_retired', 'sequential_definition_not_found', 'sequential_definition_conflict',
    'sequential_settings_limits_invalid', 'sequential_settings_definition_required', 'sequential_authority_denied', 'sequential_definition_retired'].includes(code);
}

function LimitsLine({ limits }: { limits: Limits }): JSX.Element {
  const { t } = useTranslation();
  return <p className="text-text-muted mt-1 text-xs wrap-anywhere">{'max_recoveries' in limits
    ? t('seqwf.setup.genericLimits', { visits: limits.max_visits, events: limits.max_events, recoveries: limits.max_recoveries,
      revisions: Object.entries(limits.node_revisions ?? {}).map(([node, value]) => `${node}: ${value}`).join(', ') || '—' })
    : t('seqwf.limits', { returns: limits.content_returns, epochs: limits.max_content_epochs, visits: limits.max_visits, events: limits.max_events })}</p>;
}
