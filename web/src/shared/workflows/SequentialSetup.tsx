/** Admission-only Setup for each named release workflow (Coding, Draft → Review),
 * chosen by `?workflow=` (absent = Coding). The provider fences one original
 * action/key per org; page memory is per org AND workflow, and a result is filed
 * under the identity of the command that was sent.
 * Receipts and lookup state survive navigation and locale changes;
 * current reads never replace an uncertain original or lower a known commit.
 */
import { useEffect, useReducer } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { Button } from '@/design-system/primitives/Button';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { useTranslation } from '@/hooks/i18n';
import {
  useSequentialSetupDefinitions,
  useSequentialSetupSettings,
  useSequentialSettingsActions,
  useSequentialSettingsFence,
  type SetupPin, type SequentialLimits, type GenericSequentialLimits,
} from '@/hooks/workflows';
import { ApiError } from '@/lib/api';
import { parseSetupDefinition } from '@/lib/workflowSequentialView';
import { isAccessRefusal } from '@/shared/workflows/SequentialTaskBanner';
import { ReadState, StaleNotice } from './SequentialCommon';
import { reviewDiagnostic } from './workflowDiagnostics';

type Actions = ReturnType<typeof useSequentialSettingsActions>;
type Receipt = Awaited<ReturnType<Actions['admission']>>;
type Settings = Receipt['original'];
type Pin = SetupPin;
type Limits = SequentialLimits | GenericSequentialLimits;

type Outcome =
  | { kind: 'none' }
  | { kind: 'notSent' }
  | { kind: 'saved'; receipt: Receipt }
  | { kind: 'confirmed'; receipt: Receipt }
  /** `rejected` is the expected_generation the server refused; adoption needs a read past it. */
  | { kind: 'conflict'; code: string; rejected: number }
  | { kind: 'refused'; status: number; code: string };
type Lookup = { kind: 'reading' } | { kind: 'absent' } | { kind: 'error'; detail: string };
/**
 * The newest generation this form knows was committed (its own admission receipt or
 * confirmed original lookup). It is a generation floor: a current read older
 * than it never lowers admission CAS, and it is never written into the read cache.
 */
interface Committed { identity: string; settings: Settings }
interface Memory { outcome: Outcome; lookup: { key: string; state: Lookup } | null; committed: Committed | null }

/** Per-QueryClient, per-org-and-workflow setup memory: survives pane unmount, org and
 * workflow switches, never persisted. */
const memories = new WeakMap<QueryClient, Map<string, { value: Memory; listeners: Set<() => void> }>>();
function memoryCell(qc: QueryClient, slug: string, identity: string) {
  let byOrg = memories.get(qc);
  if (!byOrg) { byOrg = new Map(); memories.set(qc, byOrg); }
  const key = JSON.stringify([slug, identity]);
  let cell = byOrg.get(key);
  if (!cell) { cell = { value: { outcome: { kind: 'none' }, lookup: null, committed: null }, listeners: new Set() }; byOrg.set(key, cell); }
  return cell;
}
/** `update` is bound to this workflow's cell, so a late result of a command sent
 * from here is filed here even after the user switched workflow. */
function useSetupMemory(slug: string, identity: string): [Memory, (change: (m: Memory) => Memory) => void] {
  const cell = memoryCell(useQueryClient(), slug, identity);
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

/** The release workflows this page has names for; any other listed identity is not shown. */
const WORKFLOWS = [
  { value: 'coding', identity: 'release/happyranch/coding', label: 'seqwf.setup.workflowCoding' },
  { value: 'draft-review', identity: 'release/happyranch/draft-review', label: 'seqwf.setup.workflowDraftReview' },
] as const;
type Workflow = typeof WORKFLOWS[number];
const workflowOf = (value: string | null): Workflow => WORKFLOWS.find(w => w.value === value) ?? WORKFLOWS[0];

export function SequentialSetup({ slug }: { slug: string }): JSX.Element {
  const { t } = useTranslation();
  const defs = useSequentialSetupDefinitions();
  const [params, setParams] = useSearchParams();
  const workflow = workflowOf(params.get('workflow'));
  // Coding keeps the bare URL so existing links and redirects stay valid.
  const choose = (value: string) => setParams(prev => {
    const next = new URLSearchParams(prev);
    if (value === 'coding') next.delete('workflow'); else next.set('workflow', value);
    return next;
  });
  return <div className="flex flex-col gap-4">
    <SegmentedControl className="self-start" aria-label={t('seqwf.setup.workflowAria')} value={workflow.value} onValueChange={choose}
      options={WORKFLOWS.map(w => ({ value: w.value, label: t(w.label) }))} />
    <ReadState q={defs}>{() => {
      const data = defs.data!;
      if (data.storage !== 'storage readable') return <div className="border-border-default rounded-md border p-4" role="status"><p className="font-medium">{t('seqwf.unavailable')}</p><p className="text-text-muted mt-1 text-sm">{t('seqwf.unavailableBody')}</p></div>;
      // Latest version of the chosen workflow only, never the highest across workflows.
      const latest = data.definitions.filter(d => d.pin.identity === workflow.identity).sort((a, b) => b.pin.version - a.pin.version)[0];
      if (!latest) return data.definitions.length ? <p role="status" className="text-text-muted">{t('seqwf.setup.notInstalled', { workflow: t(workflow.label) })}</p>
        : <p className="text-text-muted">{t('seqwf.definitionsEmpty')}</p>;
      const def = parseSetupDefinition(latest.definition_json);
      if (!def || def.identity !== latest.pin.identity || def.version !== latest.pin.version
        || ('max_recoveries' in def.limits) !== (latest.pin.compiler === 'workflow-sequential-compiler@2')) return <p role="alert">{t('seqwf.defUnparsed')}</p>;
      return <SetupForm key={JSON.stringify([slug, latest.id])} slug={slug} pin={latest.pin} definitionLimits={def.limits} onOpen={choose} />;
    }}</ReadState>
  </div>;
}

function SetupForm({ slug, pin, definitionLimits, onOpen }: { slug: string; pin: Pin; definitionLimits: Limits; onOpen: (workflow: string) => void }): JSX.Element {
  const { t } = useTranslation();
  const settings = useSequentialSetupSettings(pin.identity);
  const actions = useSequentialSettingsActions();
  const orgFence = useSequentialSettingsFence();
  const [memory, update] = useSetupMemory(slug, pin.identity);
  // The send lock stays one per org. A fence held by another workflow's command only
  // locks this page; its panels, receipt and recovery stay on that workflow's page.
  const fence = orgFence && orgFence.command.definition.identity === pin.identity ? orgFence : null;
  const otherFence = orgFence && !fence ? orgFence : null;
  const otherWorkflow = otherFence ? WORKFLOWS.find(w => w.identity === otherFence.command.definition.identity) ?? null : null;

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
  const adopt = () => {
    if (!adoptable || !current) return;
    if (fence?.phase === 'conflict') actions.adoptConflict(fence.command.operation_key);
    update(m => ({ ...m, outcome: { kind: 'none' } }));
  };
  const controlBlocked = !!otherFence || locked || conflictPending || !currentKnown || settings.isError && !notSaved
    || !!baseline && baseline.snapshot.definition.definition_digest !== pin.definition_digest;
  const control = async (admission: 'Allowed' | 'Disabled') => {
    if (controlBlocked || baseline?.snapshot.admission === admission) return;
    await send({ format: 'workflow-sequential-admission@1', operation_key: `sequential-admission:${crypto.randomUUID()}`,
      expected_generation: baseline?.generation ?? 0, definition: pin, admission });
  };
  const send = async (command: Parameters<Actions['admission']>[0]) => {
    update(m => m.outcome.kind === 'conflict' ? m : { ...m, outcome: { kind: 'none' }, lookup: null });
    const rejected = command.expected_generation;
    // The provider takes the org fence synchronously before its first await; the
    // continuation writes to provider-lifetime memory, so it lands even after unmount.
    try {
      const receipt = await actions.admission(command);
      update(m => withCommit(m, pin.identity, { kind: 'saved', receipt }));
    } catch (error) {
      // The provider refused a second send synchronously: nothing was sent.
      if (error instanceof Error && error.message === 'sequential_settings_send_in_progress') return;
      const code = errCode(error) ?? '';
      if (error instanceof Error && error.message === 'sequential_settings_not_sent') {
        update(m => ({ ...m, outcome: { kind: 'notSent' } }));
      } else if (CONFLICT.has(code)) {
        update(m => ({ ...m, lookup: null, outcome: { kind: 'conflict', code, rejected } }));
        void settings.refetch();
      } else if (error instanceof ApiError && actionsReleased(code)) {
        update(m => ({ ...m, outcome: { kind: 'refused', status: error.status, code } }));
      }
      // Anything else: the provider kept the fence as `uncertain`.
    }
  };
  const check = async () => {
    if (!fence || fence.phase !== 'uncertain' || lookup?.kind === 'reading') return;
    const key = fence.command.operation_key;
    // A different tab may settle this operation while its GET is pending.
    // A send or another lookup replaces the token, even across remounts.
    const reading = { key, state: { kind: 'reading' } } as const;
    update(m => ({ ...m, lookup: reading }));
    try {
      const receipt = await actions.readOperation(key);
      update(m => m.lookup !== reading ? m : { ...withCommit(m, pin.identity, { kind: 'confirmed', receipt }), lookup: null });
    } catch (error) {
      const absent = error instanceof ApiError && error.status === 404 && error.code === 'sequential_settings_operation_not_found';
      update(m => {
        if (m.lookup !== reading) return m;
        if (error instanceof Error && error.message === 'sequential_settings_original_required') return { ...m, lookup: null };
        return { ...m, lookup: { key, state: absent ? { kind: 'absent' } : { kind: 'error', detail: reviewDiagnostic(error) } } };
      });
    }
  };

  const otherAction = otherFence ? (otherFence.command.format === 'workflow-sequential-admission@1'
    ? t(otherFence.command.admission === 'Allowed' ? 'seqwf.setup.allow' : 'seqwf.setup.disable') : t('seqwf.setup.save')) : '';

  return <div className="flex flex-col gap-4">
    {otherFence && <section role="status" className="border-attention bg-attention-soft rounded-lg border px-4 py-3 text-sm">
      <p className="text-text-primary font-medium">{t('seqwf.setup.otherLocked', { action: otherAction, workflow: otherWorkflow ? t(otherWorkflow.label) : otherFence.command.definition.identity })}</p>
      {otherWorkflow && <Button className="mt-3" size="sm" variant="outline" onClick={() => onOpen(otherWorkflow.value)}>{t('seqwf.setup.otherOpen', { workflow: t(otherWorkflow.label) })}</Button>}
    </section>}
    {settings.refreshFailed && <StaleNotice error={settings.refreshError} refetch={settings.refetch} />}

    {/* Effective saved configuration (current read), or Last confirmed while uncertain. */}
    <section aria-labelledby="seqwf-setup-current" className="border-border-default bg-surface-raised rounded-lg border">
      <header className="border-border-default flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b px-4 py-3">
        <h2 id="seqwf-setup-current" className="text-text-primary font-medium">{t(uncertain ? 'seqwf.setup.lastConfirmed' : 'seqwf.setup.current')}</h2>
        <span className="text-text-muted text-xs">{t('seqwf.versionLink', { identity: pin.identity, version: pin.version })}</span>
      </header>
      {settings.isError && !notSaved ? <div role="alert" className="p-4"><p className="font-medium">{t('seqwf.setup.currentError')}</p>
        <pre className="text-text-muted mt-2 text-xs whitespace-pre-wrap wrap-anywhere">{reviewDiagnostic(settings.error)}</pre>
        <Button className="mt-3" size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button></div>
        : !currentKnown ? <p role="status" className="text-text-muted p-4">{t('seqwf.loading')}</p>
          : !current ? <div className="min-w-0 p-4"><p className="text-sm">{t('seqwf.setup.notConfigured')}</p>
              <p className="text-text-muted mt-2 text-xs uppercase">{t('seqwf.setup.definitionLimits')}</p>
              <LimitsLine limits={definitionLimits} /></div>
            : <div className="min-w-0 p-4">
                <p className="text-text-muted text-xs uppercase">{t('seqwf.setup.newRuns')}</p>
                <p className="mt-1"><span className={`rounded-md px-2 py-0.5 text-sm font-medium ${current.snapshot.admission === 'Allowed' ? 'bg-tier-green-tint text-tier-green' : 'bg-bg-muted text-text-primary'}`}>{t(current.snapshot.admission === 'Allowed' ? 'seqwf.setup.admissionAllowed' : 'seqwf.setup.admissionDisabled')}</span></p>
                <p className="text-text-muted mt-2 text-xs wrap-anywhere">{t('seqwf.setup.generation', { generation: current.generation, digest: shortDigest(current.snapshot_digest) })}</p>
                <LimitsLine limits={current.snapshot.limits} />
                {current.snapshot.definition.definition_digest !== pin.definition_digest && <p className="text-attention mt-2 text-xs">{t('seqwf.setup.versionMismatch', { version: current.snapshot.definition.version })}</p>}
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
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={lookup?.kind === 'reading'} className="aria-disabled:opacity-50">
          {t(lookup?.kind === 'reading' ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>
        <span className="text-text-muted text-xs">{t('seqwf.setup.checkHelp')}</span>
      </div>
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
        <Button size="sm" variant="outline" onClick={adopt} aria-disabled={!adoptable} className="aria-disabled:opacity-50">{t('seqwf.setup.adopt')}</Button>
        {!adoptable && <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button>}
        <span className="text-text-muted text-xs">{adoptable ? t(admissionAction ? 'seqwf.setup.admissionAdoptHelp' : 'seqwf.setup.adoptHelp', { action: admissionAction ?? '' }) : t('seqwf.setup.adoptWaitingHelp', { generation: adoptFloor - 1 })}</span>
      </div>
    </section>}

    {memory.outcome.kind === 'notSent' && <div role="alert" className="border-danger bg-danger-soft rounded-lg border px-4 py-3 text-sm">
      {t('seqwf.setup.notSent')}
    </div>}

    {!fence && memory.outcome.kind === 'refused' && <div role="alert" className="border-danger bg-danger-soft rounded-lg border px-4 py-3 text-sm">
      <p className="text-text-primary font-medium">{t('seqwf.setup.refused', { status: memory.outcome.status })}</p>
      <p className="text-text-muted mt-1 font-mono text-xs">{memory.outcome.code}</p>
    </div>}

    <section aria-labelledby="seqwf-setup-admission" className="border-border-default bg-surface-raised rounded-lg border px-4 py-3 text-sm">
      <h2 id="seqwf-setup-admission" className="text-text-primary font-medium">{t('seqwf.setup.newRuns')}</h2>
      <p className="mt-1">{t('seqwf.setup.admissionBody')}</p>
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
function withCommit(m: Memory, identity: string, outcome: Extract<Outcome, { kind: 'saved' | 'confirmed' }>): Memory {
  const committed = newer(m.committed, identity, outcome.receipt.original);
  return { ...m, outcome, committed };
}

/** Keeps the highest committed generation known for this definition identity. */
function newer(prev: Committed | null, identity: string, settings: Settings): Committed {
  return prev?.identity === identity && prev.settings.generation >= settings.generation ? prev : { identity, settings };
}

/** A definite refusal the provider already released (no fence remains). */
function actionsReleased(code: string): boolean {
  return ['sequential_settings_request_invalid', 'sequential_settings_format_retired', 'sequential_definition_not_found', 'sequential_definition_conflict',
    'sequential_settings_limits_invalid', 'sequential_settings_definition_required', 'sequential_authority_denied'].includes(code);
}

function LimitsLine({ limits }: { limits: Limits }): JSX.Element {
  const { t } = useTranslation();
  return <p className="text-text-muted mt-1 text-xs wrap-anywhere">{'max_recoveries' in limits
    ? t('seqwf.setup.genericLimits', { visits: limits.max_visits, events: limits.max_events, recoveries: limits.max_recoveries,
      revisions: Object.entries(limits.node_revisions ?? {}).map(([node, value]) => `${node}: ${value}`).join(', ') || '—' })
    : t('seqwf.limits', { returns: limits.content_returns, epochs: limits.max_content_epochs, visits: limits.max_visits, events: limits.max_events })}</p>;
}
