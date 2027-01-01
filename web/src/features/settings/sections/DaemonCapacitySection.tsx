import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Info, Minus, Plus, RotateCcw } from 'lucide-react';
import { useConfigOwner, useOwnNavigationBlocker } from '@/shared/owners';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { Input } from '@/design-system/primitives/Input';
import { Textarea } from '@/design-system/primitives/Textarea';
import {
  CapacityContextChanged, CapacityNotSent, classifyCapacitySnapshot, confirmsApply, editableCapacity, samePair,
  type CapacityObservation, type LiveCapacity,
} from '@/design-system/providers/_capacity-ordering';
import { useDaemonCapacity, useUpdateDaemonCapacity } from '@/hooks/settings';
import { useTranslation } from '@/hooks/i18n';
import { ApiError } from '@/lib/api';
import type { CapacityPair, DaemonCapacityWrite } from '@/lib/api/types';
import type { MessageKey } from '@/lib/i18n';
import { useTargetGeneration } from '@/lib/native/hooks';
import { isOrgSecretContentRefused, ORG_SECRET_CONTENT_REFUSED_KEY } from '@/lib/orgSecretRefusal';
import {
  dirtyFields, forecast, formatReceipt, keepDraft, numericTextMessage, parseCapacityText,
  REASON_MAX_LENGTH, reviewOf, sameReview, seed, type Draft,
} from './capacityModel';
import { recoverDraft, recoveryOwner, storeDraft } from './capacityDraft';

// The shared translucent ring and primary resting tone miss the Capacity
// contrast thresholds. Preserve the local treatment, including in portals.
const FOCUS_RING = 'focus-visible:ring-accent-default';
const DIALOG_FOCUS_RING = '[&>button:focus-visible]:ring-accent-default [&>button:focus-visible]:opacity-100';
const PRIMARY_TONE = 'bg-accent-hover hover:bg-accent-text active:bg-accent-text';
const NOTICE = 'bg-attention-soft mb-3.5 rounded-md p-3';
const LINK = 'text-accent-text focus-visible:ring-accent-default px-1 underline';
const labelKeys = {
  workers: 'settings.capacity.field.queue_workers',
  cap: 'settings.capacity.field.host_global_session_cap',
} as const;

type Read = { snapshot: LiveCapacity; observation: CapacityObservation; context: string };
type Hold = 'conflict' | 'unknown' | 'review' | 'recovered';
type Choice = 'activate' | 'replace';
type Notice = { message: MessageKey; artifact?: MessageKey; unknown?: boolean };

function refusal(error: unknown): Notice {
  if (error instanceof CapacityContextChanged) return { message: 'settings.capacity.readonly' };
  if (error instanceof CapacityNotSent) return { message: 'settings.capacity.readBlockedSave' };
  if (isOrgSecretContentRefused(error)) return { message: ORG_SECRET_CONTENT_REFUSED_KEY };
  if (error instanceof ApiError) {
    const detail = error.detail as { artifact_state?: unknown } | null;
    const artifact = detail?.artifact_state === 'present' ? 'settings.capacity.artifact.present'
      : detail?.artifact_state === 'unknown' ? 'settings.capacity.artifact.unknown' : undefined;
    if (error.status === 401 || error.status === 403) return { message: 'settings.capacity.error.unauthorized' };
    if (error.code === 'config_publication_uncertain') {
      return { message: 'settings.capacity.error.publicationUncertain', unknown: true, artifact };
    }
    if (error.code === 'config_write_failed') return { message: 'settings.capacity.error.configWriteFailed', artifact };
    if (error.code === 'audit_failed') return { message: 'settings.capacity.error.auditFailed', artifact };
    if (error.status === 409) return { message: 'settings.capacity.conflict' };
    if (error.status === 422) return { message: 'settings.capacity.error.rejectedValues' };
    if (error.status === 428 || error.status === 400) return { message: 'settings.capacity.error.ifMatch' };
  }
  return { message: 'settings.capacity.unknownOutcome', unknown: true };
}

function Impact({ result, preview }: { result: ReturnType<typeof forecast>; preview: boolean }) {
  const { t, render, locale } = useTranslation();
  if (!result) return <>{t('settings.capacity.unavailable')}</>;
  const { fit, others, limit, workers, busy, total, suggested, hostDrain, taskDrain } = result;
  const gap = locale === 'en' ? ' ' : '';
  const limited = fit < workers;
  return (
    <>
      {preview && <strong>{t('settings.capacity.preview')}</strong>}
      {hostDrain && (
        <>
          <strong>{t('settings.capacity.running', { count: total })}</strong>{gap}
          {t(total === limit ? 'settings.capacity.full' : 'settings.capacity.drain', { below: limit - 1 })}{gap}
        </>
      )}
      {taskDrain && (
        <>
          <strong>{t('settings.capacity.runningTasks', { count: busy })}</strong>{gap}
          {t('settings.capacity.taskDrain', { below: workers - 1 })}{gap}
          {total < limit && t('settings.capacity.otherRoom')}{gap}
        </>
      )}
      {hostDrain || taskDrain ? t('settings.capacity.fifo') : result.hostOpening ? (
        <><strong>{t('settings.capacity.running', { count: total })}</strong>{gap}{t('settings.capacity.room')}</>
      ) : result.taskOpening ? (
        <><strong>{t('settings.capacity.runningTasks', { count: busy })}</strong>{gap}{t('settings.capacity.taskRoom')}</>
      ) : (
        <>
          {limited ? <strong>{t('settings.capacity.limited', { count: fit })}</strong>
            : render('settings.capacity.ready', { fit: <strong>{t('settings.capacity.fit', { count: fit })}</strong> })}
          {gap}{t('settings.capacity.others', { others, count: limit })}
          {limited && suggested !== null && <>{gap}{t('settings.capacity.suggest', { count: workers, needed: suggested })}
            {gap}{t('settings.capacity.wait', { count: workers - fit })}</>}
        </>
      )}
    </>
  );
}

function LimitRow({ field, text, active, change, error }: {
  field: keyof typeof labelKeys; text: string; active: number; change: (text: string) => void; error: string;
}) {
  const { t } = useTranslation();
  const label = t(labelKeys[field]);
  const id = 'capacity-' + field;
  const parsed = parseCapacityText(text);
  const step = (delta: number) => (
    <Button id={id + (delta > 0 ? '-plus' : '-minus')} type="button" variant="ghost" className={FOCUS_RING}
      aria-label={t(delta > 0 ? 'settings.capacity.increase' : 'settings.capacity.decrease', { field: label })}
      disabled={!parsed.ok || (delta < 0 ? parsed.value === 1 : parsed.value === Number.MAX_SAFE_INTEGER)}
      onClick={() => { if (parsed.ok) change(String(parsed.value + delta)); }}>
      {delta > 0 ? <Plus aria-hidden /> : <Minus aria-hidden />}
    </Button>
  );
  return (
    <div className="capacity-row">
      <div className="min-w-0 flex-1">
        <div className="capacity-label">
          <label htmlFor={id}>{label}</label>
          <span id={id + '-active'} className="text-accent-text text-body-sm font-medium tabular-nums">
            {String(active) !== text && t('settings.capacity.current', { value: active })}
          </span>
        </div>
        <p className="text-text-secondary" id={id + '-help'}>
          {t(field === 'workers' ? 'settings.capacity.workersHelp' : 'settings.capacity.capHelp')}
        </p>
      </div>
      <div className="capacity-stepper">
        {step(-1)}
        <Input id={id} type="text" autoComplete="off" inputMode="numeric" value={text} className={FOCUS_RING}
          aria-invalid={!!error} aria-describedby={`${id}-help ${id}-active capacity-effect`}
          onChange={event => change(event.target.value)} />
        {step(1)}
      </div>
    </div>
  );
}

export function DaemonCapacitySection(): JSX.Element {
  const generation = useTargetGeneration();
  const { slug } = useParams();
  return <CapacityReader key={JSON.stringify([generation, slug])} org={slug ?? ''} />;
}

function CapacityReader({ org }: { org: string }) {
  const query = useDaemonCapacity();
  const { t } = useTranslation();
  const observation = query.observation;
  // Cached data on mount is not fresh proof for this editor. The provider
  // always starts a network read. Keep the last good receipt across errors.
  const [floor] = useState(() => observation?.settledSeq ?? 0);
  const [last, setLast] = useState<Read | null>(null);
  const [denied, setDenied] = useState(false);
  const fresh = observation && observation.settledSeq > floor && observation.outcome === 'usable';
  const classified = classifyCapacitySnapshot(query.data);
  const snapshot = fresh && classified.status === 'usable' ? classified.snapshot : null;
  const usable = snapshot && editableCapacity(snapshot) ? snapshot : null;
  const unauthorized = query.error instanceof ApiError && [401, 403].includes(query.error.status);
  const restricted = unauthorized || query.error instanceof CapacityContextChanged || (!!snapshot && !usable);
  useLayoutEffect(() => {
    if (restricted) setLast(null);
    else if (usable && observation?.context && (observation.origin === 'read' || last?.context === observation.context)) {
      setLast({ snapshot: usable, context: observation.context, observation });
      setDenied(false);
    }
  }, [usable, observation, restricted, last?.context]);

  if ((query.isLoading || query.isFetching) && !last) return <p role="status">{t('settings.capacity.loading')}</p>;
  const refresh = <Button id="capacity-refresh" variant="outline" className={FOCUS_RING} disabled={query.isFetching}
    onClick={() => void query.refetch()}>{t('settings.capacity.retry')}</Button>;
  if (denied || restricted) {
    const shadow = snapshot?.environment_shadowed.length;
    return (
      <>
        <div className={NOTICE} role="alert">
          {t(shadow ? 'settings.capacity.override' : snapshot && !snapshot.live_apply_supported
            ? 'settings.capacity.legacy' : 'settings.capacity.readonly')}
          {snapshot?.live_apply_supported && snapshot.active && (
            <p>{t('settings.capacity.active')} · {snapshot.active.queue_workers} / {snapshot.active.host_global_session_cap}</p>
          )}
          {shadow && snapshot ? <p>{t('settings.capacity.file')} · {snapshot.persisted_yaml.queue_workers ?? t('settings.capacity.notSetInFile')}
            {' / '}{snapshot.persisted_yaml.host_global_session_cap ?? t('settings.capacity.notSetInFile')}</p> : null}
        </div>
        {refresh}
      </>
    );
  }
  if (!last) {
    return (
      <>
        <p className={NOTICE} role="alert">{t(query.isError ? 'settings.capacity.loadError'
          : classified.status === 'inconsistent' ? 'settings.capacity.inconsistentResponse' : 'settings.capacity.readUnusable')}</p>
        {refresh}
      </>
    );
  }
  return <CapacityEditor key={last.context} read={last} org={org} query={query} deny={() => setDenied(true)} />;
}

function CapacityEditor({ read, org, query, deny }: {
  read: Read; org: string; query: ReturnType<typeof useDaemonCapacity>; deny: () => void;
}) {
  const { t, render, locale } = useTranslation();
  const { snapshot, observation, context } = read;
  const save = useUpdateDaemonCapacity();
  const [draft, setDraft] = useState(() => seed(snapshot));
  const [choice, setChoice] = useState<Choice | null>(null);
  const [ack, setAck] = useState(false);
  const [hold, setHold] = useState<Hold | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [success, setSuccess] = useState<number | null>(null);
  const [dialog, setDialog] = useState(false);
  const [submitted, setSubmitted] = useState<CapacityPair | null>(null);
  const [sensitive, setSensitive] = useState(false);
  const [memoryOnly, setMemoryOnly] = useState(false);
  const [expired, setExpired] = useState(false);
  const outcome = useRef<HTMLDivElement>(null);
  const [checked, setChecked] = useState(0);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const workers = parseCapacityText(draft.workers);
  const cap = parseCapacityText(draft.cap);
  const pair = workers.ok && cap.ok ? { queue_workers: workers.value, host_global_session_cap: cap.value } : null;
  const changed = dirtyFields(draft);
  const dirty = changed.workers || changed.cap || !!draft.reason || !!choice || !!hold;
  const pending = !samePair(snapshot.active, snapshot.next_start);
  const owner = useConfigOwner({
    page: 'settings.capacity', org, dirty, draft: { draft, choice, ack },
    ownNavigationGuard: true, onDiscard: () => cancel(),
  });
  const blocker = useOwnNavigationBlocker(owner.id);
  const storage = recoveryOwner(owner.record, context);
  const restored = useRef(false);
  const seen = useRef(observation);
  const busy = owner.busy || save.isPending;
  const failed = query.isError || query.observation?.outcome !== 'usable';
  const blocked = failed || query.isFetching || query.observation !== observation;
  const mismatch = !sameReview(draft.base, snapshot);
  const needsCheck = hold === 'conflict' || hold === 'unknown';
  const canReview = !!hold && !blocked && !busy && (!needsCheck || checked === observation.settledSeq);
  const reasonLength = Array.from(draft.reason).length;
  const preview = !!pair && !samePair(snapshot.active, pair);
  const choiceValid = !!pair && choice === (samePair(pair, snapshot.next_start) ? 'activate' : 'replace');
  const canApply = !busy && !blocked && !hold && !mismatch && !owner.saveRefused && !sensitive
    && !!pair && !!draft.reason.trim() && reasonLength <= REASON_MAX_LENGTH
    && (pending ? choiceValid && ack : preview);

  function resetConsent() {
    setChoice(null);
    setAck(false);
  }

  function cancel() {
    storeDraft(storage, null);
    setDraft(seed(snapshot));
    resetConsent();
    setNotice(null);
    setSensitive(false);
    setSuccess(null);
  }

  useLayoutEffect(() => {
    if (!owner.record || restored.current) return;
    restored.current = true;
    const recovered = storage && recoverDraft(storage);
    if (recovered) {
      setDraft(recovered);
      setHold('recovered');
    }
  }, [owner.record, storage]);

  useLayoutEffect(() => {
    if (!restored.current) return;
    const retain = dirty && !sensitive;
    const saved = storeDraft(storage, retain ? draft : null);
    setMemoryOnly(dirty && (!saved || sensitive));
  }, [storage, dirty, draft, sensitive]);

  useEffect(() => {
    if (!dirty && !busy) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, busy]);

  useLayoutEffect(() => {
    if (seen.current === observation) {
      if (!busy && !hold && mismatch && dirty) setHold('review');
      return;
    }
    seen.current = observation;
    setDialog(false);
    resetConsent();
    if (busy || hold) return;
    if (!dirty) setDraft(seed(snapshot));
    else if (mismatch) setHold('review');
  }, [observation, busy, dirty, hold, mismatch, snapshot]);

  // Match the app's 30s query freshness window without polling or tying
  // network traffic to renders, language changes or operator keystrokes.
  useEffect(() => {
    const left = (observation.receiptAt ?? 0) + 30_000 - Date.now();
    setExpired(left <= 0);
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, left));
    return () => window.clearTimeout(timer);
  }, [observation]);

  function edit(patch: Partial<Draft>) {
    setDraft({ ...draft, ...patch });
    if ('reason' in patch) setSensitive(false);
    else setChoice(null);
    setAck(false);
    setSuccess(null);
    if (!hold) setNotice(null);
  }

  async function refresh() {
    if (query.isFetching) return;
    const next = await query.refetch();
    if (next.status === 'success' && classifyCapacitySnapshot(next.data).status === 'usable') {
      // Only a newly published GET can arm the comparison. No automatic retry.
      if (next.observation?.origin === 'read' && next.observation.settledSeq > observation.settledSeq) {
        setChecked(next.observation.settledSeq);
      }
    }
  }

  useEffect(() => {
    if (notice || success === observation.settledSeq) outcome.current?.scrollIntoView({ block: 'nearest' });
  }, [notice, success, observation]);

  const current = useRef({ draft, observation });
  current.current = { draft, observation };
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function submit() {
    if (!canApply || !pair || owner.isBusy() || !owner.record || owner.record.org !== org) return;
    const intent = {
      ...pair, revision: snapshot.revision, rationale: draft.reason,
      apply_live: true as const, expected_active: snapshot.active, expected_saved: snapshot.next_start,
    };
    const request: DaemonCapacityWrite = pending && choice
      ? { ...intent, pending_action: choice, confirm_pending: true } : intent;
    setSuccess(null);
    setNotice(null);
    setChecked(0);
    setSubmitted(pair);
    const result = await owner.track(async () => {
      // Native receipt admission is asynchronous. Never send consent for an
      // edited draft or a different observation after that wait.
      if (!mounted.current || current.current.draft !== draft || current.current.observation !== observation) {
        throw new CapacityNotSent();
      }
      const reply = await save.mutateAsync(request, observation);
      const settlement = save.settlementOf(request);
      if (!confirmsApply(reply, request) || settlement?.outcome !== 'usable' || !mounted.current) {
        throw new Error('Unconfirmed publication');
      }
      const next = await query.refetch();
      if (next.status !== 'success' || next.observation?.origin !== 'read'
        || next.observation.context !== context || next.observation.issuedSeq <= settlement.settledSeq
        || !confirmsApply(next.data, request) || next.data.revision !== reply.revision) {
        throw new Error('Unconfirmed readback');
      }
      return { snapshot: next.data, receipt: next.observation.settledSeq };
    }, error => refusal(error).unknown ? 'unknown' : 'failed');
    if (!mounted.current || (!result.ok && result.refused)) return;
    resetConsent();
    if (result.ok) {
      if (current.current.draft === draft) {
        storeDraft(storage, null);
        setDraft(seed(result.value.snapshot));
      } else {
        // Preserve even a reason-only edit made during submission.
        setDraft(previous => ({ ...previous, base: reviewOf(result.value.snapshot), fromSaved: false }));
      }
      setSuccess(result.value.receipt);
      return;
    }
    if (result.error instanceof CapacityContextChanged
      || (result.error instanceof ApiError && [401, 403].includes(result.error.status))) {
      storeDraft(storage, null);
      deny();
      return;
    }
    const message = refusal(result.error);
    setNotice(message);
    if (isOrgSecretContentRefused(result.error)) {
      storeDraft(storage, null);
      if (current.current.draft.reason === draft.reason) {
        setSensitive(true);
        setDraft(previous => ({ ...previous, reason: '' }));
      } else {
        // A later, different reason was never the refused submission.
        setMemoryOnly(!storeDraft(storage, current.current.draft));
      }
    } else if (message.unknown) setHold('unknown');
    else if (message.message === 'settings.capacity.conflict') setHold('conflict');
  }

  function resolve(keep: boolean) {
    if (!canReview) return;
    setDraft(keep ? keepDraft(draft, snapshot) : seed(snapshot, true));
    if (!keep) {
      storeDraft(storage, null);
      setSensitive(false);
    }
    resetConsent();
    setDialog(false);
    setHold(null);
    setNotice(null);
    // A read can establish today's pair, never attribute a lost response.
    if (owner.saveRefused) owner.reconcile('not_saved');
  }

  const workersLabel = t(labelKeys.workers);
  const capLabel = t(labelKeys.cap);
  const pairLabel = (values: CapacityPair) => t('settings.capacity.pair', {
    workersLabel, capLabel, workers: String(values.queue_workers), cap: String(values.host_global_session_cap),
  });
  const errors = {
    workers: workers.ok ? '' : numericTextMessage(workers.reason, workersLabel, locale),
    cap: cap.ok ? '' : numericTextMessage(cap.reason, capLabel, locale),
  };
  const receipt = formatReceipt(observation.receiptAt, locale);
  const editing = dirty || (draft.fromSaved && pending) || busy;
  const showImpact = !blocked && !busy && !hold && !!pair;
  const impact = showImpact ? forecast(snapshot, pair) : null;
  const attention = impact && impact.fit < impact.workers && !impact.hostDrain && !impact.taskDrain;
  const action = t('settings.capacity.save');
  const safety = snapshot.safety_cap;
  const effective = snapshot.effective_admission_cap;
  const hasSafetyCap = safety !== null;

  return (
    <div id="capacity-panel" className="capacity-editor text-text-primary text-sm">
      <div id="capacity-outcome" ref={outcome} aria-live="polite">
        {failed && (
          <p role="alert" className={NOTICE}>
            {t(query.isError ? 'settings.capacity.refreshFailed' : 'settings.capacity.readUnusable')}{' '}
            {t('settings.capacity.lastKnown')} · {pairLabel(snapshot.active)} · {receipt}
          </p>
        )}
        {success === observation.settledSeq && !blocked && (
          <p role="status" className="bg-accent-soft mb-3.5 rounded-md p-3">
            <strong className="text-accent-text">{t('settings.capacity.success')}</strong> · {pairLabel(snapshot.active)}
            {dirty && <> {t('settings.capacity.newer')}</>}
          </p>
        )}
        {busy && <p role="status" className={NOTICE}>{t('settings.capacity.saving')}</p>}
        {notice && (
          <p role="alert" className={NOTICE}>
            {t(notice.message, { workersLabel, capLabel })}{notice.artifact && t(notice.artifact)}
          </p>
        )}
        {hold && (
          <div role="status" className={NOTICE}>
            {hold === 'recovered' && t('settings.capacity.recovered')}
            {hold === 'review' && t('settings.capacity.conflict')}
            {canReview ? (
              <>
                {hold === 'unknown' && <p id="capacity-checked">{t('settings.capacity.checked')}</p>}
                <p id="capacity-base">{t('settings.capacity.base')} · {pairLabel(draft.base.active)}</p>
                {hold === 'unknown' && submitted && (
                  <p id="capacity-submitted">{t('settings.capacity.submitted')} · {pairLabel(submitted)}</p>
                )}
                {pair && <p id="capacity-draft">{t('settings.capacity.draft')} · {pairLabel(pair)}</p>}
                <p>{t('settings.capacity.active')} · {pairLabel(snapshot.active)}</p>
                <p id="capacity-saved">{t('settings.capacity.saved')} · {pairLabel(snapshot.next_start)}</p>
                <Button type="button" id="capacity-review" ref={reviewButton} variant="link"
                  className={LINK} aria-haspopup="dialog" onClick={() => setDialog(true)}>{t('settings.capacity.review')}</Button>
              </>
            ) : (
              <Button id="capacity-check" variant="link" className={LINK}
                disabled={busy || query.isFetching} onClick={() => void refresh()}>{t('settings.capacity.check')}</Button>
            )}
          </div>
        )}
        {memoryOnly && <p className={NOTICE} role="alert">{t('settings.capacity.memory')}</p>}
      </div>
      <p className="text-text-secondary">
        {render('settings.capacity.intro', { apply: <strong className="text-text-primary whitespace-nowrap">{action}</strong> })}
      </p>
      {(hasSafetyCap || effective < snapshot.active.host_global_session_cap) && (
        <p role="status" className="bg-attention-soft mt-3.5 rounded-md p-3">
          {t(hasSafetyCap ? 'settings.capacity.safety' : 'settings.capacity.effective',
            { cap: String(safety), effective: String(effective), reason: snapshot.effective_admission_reason })}
        </p>
      )}
      <form noValidate onSubmit={event => { event.preventDefault(); void submit(); }}>
        {pending && !hold && (
          <div id="capacity-pending" className="bg-attention-soft mt-3.5 rounded-md p-3">
            <strong>{t('settings.capacity.pending')}</strong>
            <p>{t('settings.capacity.active')} · {pairLabel(snapshot.active)}</p>
            <p id="capacity-saved">{t('settings.capacity.saved')} · {pairLabel(snapshot.next_start)}</p>
            <p>{t('settings.capacity.pendingHint')}</p>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="link" className={LINK} id="capacity-activate" aria-pressed={choice === 'activate'}
                disabled={busy || blocked} onClick={() => {
                  edit({ workers: String(snapshot.next_start.queue_workers), cap: String(snapshot.next_start.host_global_session_cap) });
                  setChoice('activate');
                }}>{t('settings.capacity.activate')}</Button>
              <Button type="button" variant="link" className={LINK} id="capacity-replace" aria-pressed={choice === 'replace'}
                disabled={busy || blocked || !pair || samePair(pair, snapshot.next_start)}
                onClick={() => { setChoice('replace'); setAck(false); }}>{t('settings.capacity.replace')}</Button>
            </div>
          </div>
        )}
        <div className="capacity-card">
          <LimitRow field="workers" text={draft.workers} active={snapshot.active.queue_workers}
            change={value => edit({ workers: value })} error={errors.workers} />
          <LimitRow field="cap" text={draft.cap} active={snapshot.active.host_global_session_cap}
            change={value => edit({ cap: value })} error={errors.cap} />
          <div id="capacity-effect" role="status" className={attention ? 'bg-attention-soft' : 'bg-surface-sunken text-text-secondary'}>
            <Info className="mt-0.5 size-4.25 shrink-0" aria-hidden />
            <div className="[&_strong]:text-text-primary">
              {!pair ? <p id={errors.workers ? 'capacity-workers-error' : 'capacity-cap-error'} role="alert" className="text-danger font-semibold">{errors.workers} {errors.cap}</p>
                : showImpact && !expired ? <Impact result={impact} preview={preview} />
                : t('settings.capacity.unavailable')}
            </div>
          </div>
        </div>
        {editing && (
          <div className="mt-3.5">
            <p className="mb-2.5 flex flex-wrap gap-x-3 font-semibold">
              <span className="text-text-secondary font-medium">{t('settings.nav.allOrgs')}</span>
              {String(snapshot.active.queue_workers) !== draft.workers && <span>{workersLabel} {snapshot.active.queue_workers} → {draft.workers}</span>}
              {String(snapshot.active.host_global_session_cap) !== draft.cap && <span>{capLabel} {snapshot.active.host_global_session_cap} → {draft.cap}</span>}
            </p>
            <div className="flex flex-wrap items-center justify-between gap-1">
              <label htmlFor="capacity-reason" className="font-semibold">{t('settings.capacity.reason.label')}{' '}
                <span className="text-text-secondary text-body-sm font-normal">{t('settings.capacity.required')}</span>
              </label>
              <span id="capacity-count" className="text-text-secondary text-body-sm">{reasonLength} / {REASON_MAX_LENGTH.toLocaleString(locale)}</span>
            </div>
            <Textarea id="capacity-reason" rows={2} required autoComplete="off" className={FOCUS_RING}
              value={draft.reason} placeholder={t('settings.capacity.reason.placeholder')}
              aria-describedby="capacity-reason-help capacity-count capacity-reason-error"
              aria-invalid={reasonLength > REASON_MAX_LENGTH || reasonLength > 0 && !draft.reason.trim()}
              onChange={event => edit({ reason: event.target.value })} />
            <p id="capacity-reason-error" className="text-danger" aria-live="polite">
              {reasonLength > REASON_MAX_LENGTH ? t('settings.capacity.reasonTooLong', { max: REASON_MAX_LENGTH })
                : reasonLength > 0 && !draft.reason.trim() && t('settings.capacity.reasonRequired')}
            </p>
            <p id="capacity-reason-help" className="text-text-secondary text-body-sm">{t('settings.capacity.audit', { org })}</p>
            {pending && choice && !hold && (
              <label className="mt-2.5 flex gap-2.25">
                <input id="capacity-ack" type="checkbox" checked={ack} disabled={busy || blocked}
                  className="accent-accent-default focus-visible:ring-accent-default mt-0.5 size-4.25 shrink-0 focus-visible:ring-2"
                  onChange={event => setAck(event.target.checked)} />
                {t(choice === 'activate' ? 'settings.capacity.ackActivate' : 'settings.capacity.ackReplace')}
              </label>
            )}
          </div>
        )}
        <div className="capacity-actions">
          <Button type="button" id="capacity-refresh" variant="ghost" className={FOCUS_RING}
            disabled={query.isFetching} onClick={() => void refresh()}>
            <RotateCcw aria-hidden />{t('settings.capacity.refresh')}
          </Button>
          {editing && <Button type="button" id="capacity-cancel" variant="outline" className={FOCUS_RING}
            disabled={busy || !!hold} onClick={cancel}>{t('settings.capacity.discard')}</Button>}
          <Button id="capacity-apply" type="submit" disabled={!canApply} className={`${PRIMARY_TONE} ${FOCUS_RING}`}>{action}</Button>
        </div>
      </form>
      <p id="capacity-receipt" className="text-text-secondary mt-2 text-xs">{receipt}</p>
      <Dialog open={dialog && canReview} onOpenChange={setDialog}>
        <DialogContent className={`capacity-compare wrap-anywhere motion-reduce:animate-none ${DIALOG_FOCUS_RING}`} closeLabel={t('common.close')}
          onCloseAutoFocus={event => {
            event.preventDefault();
            (reviewButton.current ?? document.getElementById('capacity-workers'))?.focus();
          }}>
          <DialogHeader>
            <DialogTitle className="font-display text-h1 font-medium">{t('settings.capacity.review')}</DialogTitle>
          </DialogHeader>
          <table className="w-full table-fixed text-center text-sm tabular-nums">
            <thead className="text-text-secondary">
              <tr><th className="w-1/3 text-left">{t('settings.capacity.limit')}</th><th>{t('settings.capacity.draft')}</th>
                <th>{t('settings.capacity.active')}</th><th>{t('settings.capacity.saved')}</th></tr>
            </thead>
            <tbody>
              {(['workers', 'cap'] as const).map(field => {
                const key = field === 'workers' ? 'queue_workers' : 'host_global_session_cap';
                return <tr key={field} className="border-border-default border-y">
                  <th className="py-2 text-left">{t(labelKeys[field])}</th>
                  <td>{draft[field]}</td><td>{snapshot.active[key]}</td><td>{snapshot.next_start[key]}</td>
                </tr>;
              })}
            </tbody>
          </table>
          <div className="border-border-default border-b pb-3 text-sm">
            <p className="font-medium">{t('settings.capacity.draftReason')}</p>
            <p id="capacity-draft-reason" className="text-text-secondary max-h-28 overflow-auto whitespace-pre-wrap">{draft.reason}</p>
          </div>
          <DialogDescription>{t('settings.capacity.reviewHelp')}</DialogDescription>
          <DialogFooter className="flex-row gap-2">
            <Button id="capacity-keep" variant="outline" className={`min-h-10 flex-1 px-3 whitespace-normal ${FOCUS_RING}`} onClick={() => resolve(true)}>{t('settings.capacity.keep')}</Button>
            <Button id="capacity-replace-draft" variant="destructiveOutline" className={`bg-danger-soft text-foreground min-h-10 flex-1 px-3 whitespace-normal ${FOCUS_RING}`}
              onClick={() => resolve(false)}>{t('settings.capacity.replaceDraft')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={!!blocker} onOpenChange={(open) => { if (!open) blocker?.reset(); }}>
        <DialogContent ref={blocker?.ref} data-owner-gate="prompt" className={DIALOG_FOCUS_RING} closeLabel={t('common.close')}>
          <DialogHeader>
            <DialogTitle>{t('settings.capacity.dialog.title')}</DialogTitle>
            <DialogDescription>
              {t('settings.capacity.dialog.description')}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              size="sm"
              variant="ghost"
              className={FOCUS_RING}
              data-owner-gate-default
              onClick={blocker?.reset}
            >
              {t('settings.capacity.dialog.stay')}
            </Button>
            {/* A sent save whose result is pending/unknown is never
                discardable (shared owner rule); only Stay is offered. */}
            {owner.record?.status !== 'pending' && owner.record?.status !== 'unknown' && (
              <Button
                size="sm"
                className={`${PRIMARY_TONE} ${FOCUS_RING}`}
                onClick={() => { storeDraft(storage, null); blocker?.proceed(); }}
              >
                {t('settings.capacity.dialog.discardContinue')}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
