/**
 * Settings → Secrets (org secrets v1, Slice C; handoff v1.0 §3–§6, case
 * design TASK-19862 r3).
 *
 * One pane for the selected org on this computer: metadata list (names and
 * updated times only), an inline New / Replace form and an inline Delete
 * confirmation. A saved value is never read or shown; there is no reveal or
 * copy. The value editor is a concealed multi-line textarea, rendered only
 * where the renderer supports `-webkit-text-security` (otherwise writes fail
 * closed; Delete stays available).
 *
 * Results (`secretsModel`): success is shown only for a reply that matches
 * the attempt (O-MATCH). Every other outcome is a confirmed refusal (known
 * code) or UNKNOWN; an unknown result is held, with Check result as the only
 * way forward, and is never resent. The form is one owner in the shared
 * owner registry, so unsent drafts get the discard prompt and a pending or
 * unknown save holds close/page/org/target changes until it settles.
 *
 * Notices (intro, lifecycle, trust) render once at page level (D4). Remote
 * targets show named unavailability and send no Secrets request.
 */
import { NotSentError } from '@/lib/api';
import type { SettingsScope } from '../useSettingsScope';
import { Info, KeyRound, Plus } from 'lucide-react';
import { useEffect, useId, useRef, useState, type KeyboardEvent, type CSSProperties, type ReactNode, type RefObject } from 'react';
import { useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { Input } from '@/design-system/primitives/Input';
import { Textarea } from '@/design-system/primitives/Textarea';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import { useTargetGeneration } from '@/lib/native/hooks';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import { useRemoteHost } from '@/lib/remotePolicy';
import { useConfigOwner, useOwnerGate } from '@/shared/owners';
import { Callout, formatWhen } from '../task-attributes/parts';
import {
  classifyMutationError,
  contextComputer,
  formDirty,
  matchesDirectReply,
  matchesReceipt,
  ownerDraft,
  requiredErrors,
  sameContext,
  secretsAccess,
  type SecretAction,
  type SecretAttempt,
  type SecretFailureKind,
  type SecretFormMode,
} from './secretsModel';
import { useOrgSecretActions, useOrgSecretsList } from '@/hooks/orgSecrets';

type CheckState = 'idle' | 'checking' | 'still' | 'failed';

interface FormState {
  mode: SecretFormMode;
  name: string;
  value: string;
  valueEdits: number;
  required: { name: boolean; value: boolean };
  failure: SecretFailureKind | null;
  phase: 'edit' | 'pending' | 'unknown';
  check: CheckState;
}

interface DeleteState {
  name: string;
  phase: 'confirm' | 'pending' | 'unknown' | 'failed';
  failure: SecretFailureKind | null;
  check: CheckState;
}

type Notice = { kind: 'saved' | 'replaced' | 'deleted'; refreshFailed: boolean } | null;

/** A direct reply that is not this attempt's: the result is unknown. */
class UnmatchedReplyError extends Error {}

/** Concealment support (read once per mount; never falls back to plaintext). */
function canConceal(): boolean {
  try {
    return typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && CSS.supports('-webkit-text-security', 'disc');
  } catch {
    return false;
  }
}

const FAILURE_COPY: Record<SecretFailureKind, MessageKey | null> = {
  invalidName: 'settings.secrets.error.invalidName',
  reserved: 'settings.secrets.error.reserved',
  invalidValue: 'settings.secrets.error.valueInvalid',
  emptyValue: 'settings.secrets.error.valueRequired',
  tooLarge: 'settings.secrets.error.valueTooLarge',
  limit: 'settings.secrets.error.limitReached',
  exists: 'settings.secrets.error.exists',
  notFound: 'settings.secrets.error.notFound',
  locked: 'settings.secrets.error.lockedNotSaved',
  // Mode-specific OS12 copy.
  generic: null,
};

const UNKNOWN_COPY: Record<SecretAction, MessageKey> = {
  create: 'settings.secrets.unknown.create',
  replace: 'settings.secrets.unknown.replace',
  delete: 'settings.secrets.unknown.delete',
};

export function SecretsSection({ scope }: { scope?: SettingsScope } = {}): JSX.Element {
  const scopedSlug = useOrgSlugOptional();
  const { slug: routeSlug = '' } = useParams<{ slug: string }>();
  const slug = scopedSlug ?? routeSlug;
  const { t, locale } = useTranslation();
  const remoteHost = useRemoteHost();
  const generation = useTargetGeneration();
  const actions = useOrgSecretActions();
  const { requestOwnerTransition } = useOwnerGate();
  const [concealSupported] = useState(canConceal);

  const [form, setForm] = useState<FormState | null>(null);
  const [del, setDel] = useState<DeleteState | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [keyCheck, setKeyCheck] = useState<'idle' | 'checking' | 'failed'>('idle');
  const attemptRef = useRef<SecretAttempt | null>(null);
  const contextRef = useRef({ slug, generation });
  contextRef.current = { slug, generation };
  const newButtonRef = useRef<HTMLButtonElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const valueRef = useRef<HTMLTextAreaElement>(null);
  const cancelDeleteRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const formId = useId();

  const ownerBusy = form !== null || del !== null;
  const remoteOrPending = secretsAccess({
    remoteHost,
    targetGeneration: generation,
    keyState: null,
    readFailed: false,
    concealSupported,
    ownerBusy,
  });
  const list = useOrgSecretsList(slug, remoteOrPending.read && (!scope || !!scope.label), scope?.generation ?? undefined, scope?.readVisit);
  const data = list.isFetchedAfterMount && list.isSuccess && (!scope || !!scope.label) ? list.data : undefined;
  const readAdmitted = useRef(false);
  readAdmitted.current = data !== undefined;
  const access = secretsAccess({
    remoteHost,
    targetGeneration: generation,
    keyState: data?.key_state ?? null,
    readFailed: list.isError,
    concealSupported,
    ownerBusy,
  });

  const computer = scope?.runtime ?? contextComputer(remoteHost, t('owners.computer.thisComputer'));
  const ctx = { org: slug, computer };

  // ---- owner registration (one owner: the open form or confirmation)
  const checkRef = useRef<() => Promise<'saved' | 'unknown'>>(async () => 'unknown');
  const owner = useConfigOwner({
    page: 'settings.secrets',
    subject: form?.name || del?.name || null,
    org: slug || null,
    // Keep the unsent draft represented while the ticket holds navigation.
    // A definitive failure must become a prompt in the same registry update.
    dirty: formDirty(form),
    draft: ownerDraft(form),
    onDiscard: () => closeAll(),
    checkResult: () => checkRef.current(),
  });

  const closeAll = (): void => {
    setForm(null);
    setDel(null);
  };

  const focusAfterSuccess = (name: string | null): void => {
    requestAnimationFrame(() => {
      const rows = listRef.current?.querySelectorAll<HTMLButtonElement>('[data-secret-replace]') ?? [];
      const match = name ? Array.from(rows).find((b) => b.dataset.secretReplace === name) : undefined;
      (match ?? newButtonRef.current)?.focus();
    });
  };

  /** Apply a matched success for `attempt` (direct reply or receipt). */
  const applySuccess = (attempt: SecretAttempt): void => {
    attemptRef.current = null;
    closeAll();
    const kind = attempt.action === 'create' ? 'saved' : attempt.action === 'replace' ? 'replaced' : 'deleted';
    setNotice({ kind, refreshFailed: false });
    void actions.refresh(attempt.org).then((ok) => {
      if (!ok && attempt.action === 'create') setNotice({ kind, refreshFailed: true });
      if (attempt.action === 'delete') {
        requestAnimationFrame(() => {
          const first = listRef.current?.querySelector<HTMLButtonElement>('[data-secret-replace]');
          (first ?? newButtonRef.current)?.focus();
        });
      } else focusAfterSuccess(attempt.name);
    });
  };

  // ---- Check result (O-MATCH b). Never resends; never claims "not saved".
  const setCheck = (check: CheckState): void => {
    setForm((f) => (f && f.phase === 'unknown' ? { ...f, check } : f));
    setDel((d) => (d && d.phase === 'unknown' ? { ...d, check } : d));
  };
  checkRef.current = async () => {
    const attempt = attemptRef.current;
    if (!attempt || scope?.canAct() === false) return 'unknown';
    setCheck('checking');
    try {
      const receipt = await actions.outcome(attempt.org, attempt.operationId);
      const now = contextRef.current;
      if (sameContext(attempt, now.slug, now.generation) && matchesReceipt(attempt, receipt)) {
        applySuccess(attempt);
        return 'saved';
      }
      setCheck('still');
      return 'unknown';
    } catch {
      setCheck('failed');
      return 'unknown';
    }
  };
  const checkResult = (): void => {
    if (owner.checking) return;
    void owner.check().catch(() => undefined);
  };

  // ---- send one mutation under the owner (single flight, never resent)
  const send = async (
    action: SecretAction,
    name: string,
    run: (operationId: string) => Promise<unknown>,
  ): Promise<{ ok: true } | { ok: false; unknown: true } | { ok: false; unknown: false; failure: SecretFailureKind; field: 'name' | 'value' | null } | null> => {
    if (scope?.canAct() === false || !readAdmitted.current || owner.isBusy() || owner.saveRefused || generation === null) return null;
    const attempt: SecretAttempt = { org: slug, target: generation, action, name, operationId: crypto.randomUUID() };
    const result = await owner.track(
      async () => {
        if (scope?.canAct() === false || !readAdmitted.current) throw new NotSentError();
        attemptRef.current = attempt;
        const reply = await run(attempt.operationId);
        if (!matchesDirectReply(attempt, reply)) throw new UnmatchedReplyError();
        return reply;
      },
      (error) => (error instanceof NotSentError || classifyMutationError(error).kind === 'failed' ? 'failed' : 'unknown'),
    );
    if (result.ok) {
      applySuccess(attempt);
      return { ok: true };
    }
    if (result.refused) return owner.saveRefused ? { ok: false, unknown: true } : null;
    // Desktop admission refused: nothing was sent.
    if (result.error instanceof NotSentError || (result.error as Error | null)?.name === 'OwnersReceiptError') {
      attemptRef.current = null;
      return { ok: false, unknown: false, failure: 'generic', field: null };
    }
    const classified = classifyMutationError(result.error);
    if (classified.kind === 'unknown') return { ok: false, unknown: true };
    attemptRef.current = null;
    return { ok: false, unknown: false, failure: classified.failure, field: classified.field };
  };

  const submitForm = async (): Promise<void> => {
    if (!form || form.phase !== 'edit') return;
    const required = requiredErrors(form);
    if (required.name || required.value) {
      setForm({ ...form, required, failure: null });
      requestAnimationFrame(() => (required.name ? nameRef.current : valueRef.current)?.focus());
      return;
    }
    const { mode, name, value } = form;
    setNotice(null);
    setForm({ ...form, required: { name: false, value: false }, failure: null, phase: 'pending', check: 'idle' });
    const outcome = await send(mode === 'new' ? 'create' : 'replace', name, (operationId) =>
      mode === 'new' ? actions.create(slug, name, value, operationId) : actions.replace(slug, name, value, operationId),
    );
    if (!outcome || outcome.ok) {
      if (!outcome) setForm((f) => (f && f.phase === 'pending' ? { ...f, phase: 'edit' } : f));
      return;
    }
    if (outcome.unknown) {
      setForm((f) => (f ? { ...f, phase: 'unknown', check: 'idle' } : f));
      return;
    }
    setForm((f) => (f ? { ...f, phase: 'edit', failure: outcome.failure } : f));
    if (outcome.failure === 'notFound' || outcome.failure === 'locked') void actions.refresh(slug);
    requestAnimationFrame(() => (outcome.field === 'name' ? nameRef.current : valueRef.current)?.focus());
  };

  const confirmDelete = async (): Promise<void> => {
    if (!del || del.phase !== 'confirm') return;
    const { name } = del;
    setNotice(null);
    setDel({ ...del, phase: 'pending', failure: null, check: 'idle' });
    const outcome = await send('delete', name, (operationId) => actions.remove(slug, name, operationId));
    if (!outcome || outcome.ok) {
      if (!outcome) setDel((d) => (d && d.phase === 'pending' ? { ...d, phase: 'confirm' } : d));
      return;
    }
    if (outcome.unknown) {
      setDel((d) => (d ? { ...d, phase: 'unknown', check: 'idle' } : d));
      return;
    }
    setDel((d) => (d ? { ...d, phase: 'failed', failure: outcome.failure } : d));
    if (outcome.failure === 'notFound') void actions.refresh(slug);
  };

  // ---- open / close (close goes through the owner gate)
  const openNew = (): void => {
    if (!access.canCreate) return;
    setNotice(null);
    setForm({ mode: 'new', name: '', value: '', valueEdits: 0, required: { name: false, value: false }, failure: null, phase: 'edit', check: 'idle' });
    setOpened((o) => ({ seq: (o?.seq ?? 0) + 1, mode: 'new' }));
  };
  const openReplace = (name: string): void => {
    setNotice(null);
    setDel(null);
    setForm({ mode: 'replace', name, value: '', valueEdits: 0, required: { name: false, value: false }, failure: null, phase: 'edit', check: 'idle' });
    setOpened((o) => ({ seq: (o?.seq ?? 0) + 1, mode: 'replace' }));
  };
  const openDelete = (name: string): void => {
    setNotice(null);
    setDel({ name, phase: 'confirm', failure: null, check: 'idle' });
  };
  const requestClose = (): void => {
    requestOwnerTransition({ effect: 'close', affects: (record) => record.id === owner.id, proceed: closeAll });
  };
  /** Duplicate name: Replace for that name, via the unsent-draft gate (blank value). */
  const switchToReplace = (): void => {
    if (!form) return;
    const name = form.name;
    requestOwnerTransition({
      effect: 'close',
      affects: (record) => record.id === owner.id,
      proceed: () => openReplace(name),
    });
  };

  // Focus on open only: New → Name, Replace → blank New value.
  const [opened, setOpened] = useState<{ seq: number; mode: SecretFormMode } | null>(null);
  useEffect(() => {
    if (!opened) return;
    (opened.mode === 'new' ? nameRef.current : valueRef.current)?.focus();
  }, [opened]);
  useEffect(() => {
    if (del?.phase === 'confirm') cancelDeleteRef.current?.focus();
  }, [del?.phase, del?.name]);

  const checkStatus = async (): Promise<void> => {
    if (scope?.canAct() === false) return;
    if (keyCheck === 'checking') return;
    setKeyCheck('checking');
    try {
      await actions.checkKey(slug);
      const ok = await actions.refresh(slug);
      setKeyCheck(ok ? 'idle' : 'failed');
    } catch {
      setKeyCheck('failed');
    }
  };

  // ---------------------------------------------------------------- render
  const heading = (
    <header className="mb-4 min-w-0">
      <h2 className="font-display text-text-primary mb-2 text-2xl break-words">{t('settings.secrets.title')}</h2>
      <p className="sr-only">{t('settings.secrets.context', ctx)}</p>
      <div className="flex min-w-0 flex-wrap items-center gap-2" aria-hidden="true">
        <ContextChip>{slug}</ContextChip>
        <ContextChip>{computer}</ContextChip>
      </div>
    </header>
  );
  const notices = (
    <div className="mb-6 flex min-w-0 flex-col gap-2">
      <p className="text-text-secondary max-w-2xl text-sm break-words">{t('settings.secrets.intro')}</p>
      <Callout tone="info" testId="secrets-lifecycle">
        <strong className="font-semibold">{t('settings.secrets.lifecycle')}</strong>
      </Callout>
      <div className="border-border-default bg-surface-raised text-text-secondary flex min-w-0 gap-2 rounded-md border px-3 py-2.5 text-xs" data-testid="secrets-trust">
        <Info size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
        <p className="min-w-0 break-words">{t('settings.secrets.trust')}</p>
      </div>
    </div>
  );

  if (access.mode === 'remote') {
    return (
      <Shell>
        {heading}
        <section className="border-border-default bg-surface-raised rounded-md border p-5" data-testid="secrets-remote">
          <h3 className="text-text-primary flex min-w-0 items-start gap-2 text-sm font-semibold break-words">
            <KeyRound size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
            <span className="min-w-0">{t('settings.secrets.remote.title')}</span>
          </h3>
          <p className="text-text-secondary mt-2 text-sm break-words">{t('settings.secrets.remote.body', { host: remoteHost ?? '' })}</p>
        </section>
      </Shell>
    );
  }

  const loading = access.mode === 'pending' || (list.isLoading && !data) || (!data && !list.isError);
  const firstLoadFailed = !data && list.isError;
  const locked = data?.key_state === 'locked' && !list.isError;
  const rows = data?.secrets ?? [];
  const lockedReasonId = `${formId}-locked-reason`;
  const writeReason = access.writeBlockedBy === 'locked' ? lockedReasonId : access.writeBlockedBy === 'conceal' ? `${formId}-conceal` : undefined;

  const newButton = (
    <Button
      ref={newButtonRef}
      className="shrink-0"
      disabled={!access.canCreate}
      aria-describedby={writeReason}
      onClick={openNew}
    >
      <Plus aria-hidden="true" />
      {t('settings.secrets.new')}
    </Button>
  );

  return (
    <Shell>
      {heading}
      {notices}
      <div role="status" aria-live="polite" className="empty:hidden mb-3" data-testid="secrets-live">
        {notice && (
          <Callout tone="info">
            {notice.refreshFailed
              ? t('settings.secrets.success.refreshFailed')
              : t(notice.kind === 'saved' ? 'settings.secrets.success.saved' : notice.kind === 'replaced' ? 'settings.secrets.success.replaced' : 'settings.secrets.success.deleted')}
          </Callout>
        )}
      </div>
      {notice?.refreshFailed && (
        <div className="mb-3">
          <Button variant="outline" size="sm" onClick={() => void actions.refresh(slug).then((ok) => ok && setNotice({ kind: 'saved', refreshFailed: false }))}>
            {t('settings.secrets.retryLoad')}
          </Button>
        </div>
      )}

      {loading ? (
        <div aria-busy="true" data-testid="secrets-loading">
          <p role="status" className="text-text-secondary mb-3 text-sm">{t('settings.secrets.loading')}</p>
          <div className="border-border-default bg-surface-raised rounded-lg border" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="border-border-default flex items-center gap-4 border-b p-4 last:border-b-0">
                <div className="bg-surface-sunken h-4 w-48 rounded-sm" />
                <div className="bg-surface-sunken h-3 w-24 rounded-sm" />
              </div>
            ))}
          </div>
        </div>
      ) : (
        <>
          {list.isError && (
            <div className="mb-4">
              <Callout
                tone="danger"
                role="alert"
                testId="secrets-load-error"
                actions={
                  <Button variant="outline" className="bg-surface-raised" size="sm" onClick={() => void list.refetch()}>
                    {t('settings.secrets.retryLoad')}
                  </Button>
                }
              >
                {t('settings.secrets.loadError', ctx)}
              </Callout>
            </div>
          )}
          {locked && (
            <div className="mb-4">
              <Callout
                tone="attention"
                role="alert"
                testId="secrets-locked"
                title={t('settings.secrets.locked.title')}
                actions={
                  <Button
                    variant="outline"
                    className="bg-surface-raised"
                    size="sm"
                    loading={keyCheck === 'checking'}
                    disabled={keyCheck === 'checking'}
                    onClick={() => void checkStatus()}
                  >
                    {t('settings.secrets.locked.check')}
                  </Button>
                }
              >
                {t('settings.secrets.locked.body')}
              </Callout>
              {keyCheck === 'checking' && <p role="status" className="text-text-secondary mt-2 text-xs">{t('settings.secrets.locked.checking')}</p>}
              {keyCheck === 'failed' && <p role="alert" className="text-feedback-danger mt-2 text-xs">{t('settings.secrets.locked.checkFailed')}</p>}
            </div>
          )}
          {!firstLoadFailed && (
            <div className="mb-3 flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <h3 className="text-text-primary text-sm font-semibold">
                {t('settings.secrets.listHeading')} <span className="text-text-muted font-normal">{rows.length}</span>
              </h3>
              {newButton}
            </div>
          )}
          {access.writeBlockedBy === 'locked' && (
            <p id={lockedReasonId} className="text-text-muted mb-3 text-xs">{t('settings.secrets.locked.actionReason')}</p>
          )}
          {access.writeBlockedBy === 'conceal' && (
            <p id={`${formId}-conceal`} className="text-text-muted mb-3 text-xs" data-testid="secrets-conceal-unsupported">{t('settings.secrets.concealUnsupported')}</p>
          )}

          {form && (
            <SecretForm
              form={form}
              setForm={setForm}
              ctx={ctx}
              nameRef={nameRef}
              valueRef={valueRef}
              idBase={formId}
              locked={access.writeBlockedBy === 'locked'}
              lockedReasonId={lockedReasonId}
              concealSupported={concealSupported}
              checking={owner.checking}
              onSubmit={() => void submitForm()}
              onCancel={requestClose}
              onCheck={checkResult}
              onSwitchToReplace={switchToReplace}
            />
          )}
          {del && (
            <DeleteConfirm
              del={del}
              ctx={ctx}
              cancelRef={cancelDeleteRef}
              checking={owner.checking}
              onConfirm={() => void confirmDelete()}
              onCancel={requestClose}
              onRetry={() => setDel((d) => (d ? { ...d, phase: 'confirm', failure: null } : d))}
              onCheck={checkResult}
            />
          )}

          {!firstLoadFailed && (rows.length === 0 ? (
            <div className="border-border-default bg-surface-raised flex flex-col items-center gap-2 rounded-lg border px-4 py-10 text-center" data-testid="secrets-empty">
              <span className="bg-accent-soft text-accent-text grid size-10 place-items-center rounded-md">
                <KeyRound size={18} aria-hidden="true" />
              </span>
              <h3 className="font-display text-text-primary text-lg">{t('settings.secrets.empty')}</h3>
            </div>
          ) : (
            <div ref={listRef} className="border-border-default bg-surface-raised min-w-0 rounded-lg border" data-testid="secrets-list">
              <div className="border-border-default text-overline text-text-secondary hidden gap-4 border-b px-4 py-2.5 tracking-wider uppercase md:flex" aria-hidden="true">
                <span className="min-w-0 flex-1">{t('settings.secrets.col.name')}</span>
                <span className="w-44 shrink-0">{t('settings.secrets.col.updated')}</span>
                <span className="w-52 shrink-0 text-right">{t('settings.secrets.col.actions')}</span>
              </div>
              <ul aria-label={t('settings.secrets.listHeading')}>
                {rows.map((row) => {
                  const when = formatWhen(locale, row.updated_at);
                  const rowBusy = (form?.name === row.name && form.mode === 'replace') || del?.name === row.name;
                  return (
                    <li
                      key={row.name}
                      className="border-border-default flex min-w-0 flex-col gap-2 border-b px-4 py-3 last:border-b-0 md:flex-row md:items-center md:gap-4"
                      data-secret-row={row.name}
                    >
                      <span className="text-text-primary min-w-0 font-mono text-sm font-semibold break-all select-text md:flex-1">{row.name}</span>
                      <span className="text-text-secondary min-w-0 text-sm md:w-44 md:shrink-0">
                        <time dateTime={row.updated_at} title={when}>
                          <span className="md:hidden">{t('settings.secrets.row.updatedAt', { time: when })}</span>
                          <span className="hidden md:inline">{when}</span>
                        </time>
                      </span>
                      <span className="flex flex-wrap items-center gap-2 md:w-52 md:shrink-0 md:justify-end">
                        <Button
                          variant="outline"
                          size="sm"
                          className="bg-surface-raised"
                          data-secret-replace={row.name}
                          aria-label={t('settings.secrets.row.replaceFor', { name: row.name })}
                          aria-describedby={writeReason}
                          disabled={!access.canReplace || rowBusy}
                          onClick={() => openReplace(row.name)}
                        >
                          {t('settings.secrets.row.replace')}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-destructive hover:text-destructive"
                          aria-label={t('settings.secrets.row.deleteFor', { name: row.name })}
                          disabled={!access.canDelete || rowBusy}
                          onClick={() => openDelete(row.name)}
                        >
                          {t('settings.secrets.row.delete')}
                        </Button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </>
      )}
    </Shell>
  );
}

function Shell({ children }: { children: ReactNode }): JSX.Element {
  return (
    <div className="max-w-4xl min-w-0 p-4 sm:p-8" data-testid="secrets-pane">
      {children}
    </div>
  );
}

function ContextChip({ children }: { children: ReactNode }): JSX.Element {
  return (
    <span className="border-border-default bg-surface-raised text-text-primary inline-flex max-w-full min-w-0 items-center rounded-full border px-2.5 py-0.5 text-xs font-medium break-all">
      {children}
    </span>
  );
}

/** Concealed glyphs (Chromium and WebKit); rendered only when supported. */
const CONCEALED = { WebkitTextSecurity: 'disc' } as CSSProperties;

const preventLeak = (event: { preventDefault: () => void }): void => event.preventDefault();

function SecretForm({
  form,
  setForm,
  ctx,
  nameRef,
  valueRef,
  idBase,
  locked,
  lockedReasonId,
  concealSupported,
  checking,
  onSubmit,
  onCancel,
  onCheck,
  onSwitchToReplace,
}: {
  form: FormState;
  setForm: (update: (f: FormState | null) => FormState | null) => void;
  ctx: { org: string; computer: string };
  nameRef: RefObject<HTMLInputElement>;
  valueRef: RefObject<HTMLTextAreaElement>;
  idBase: string;
  locked: boolean;
  lockedReasonId: string;
  concealSupported: boolean;
  checking: boolean;
  onSubmit: () => void;
  onCancel: () => void;
  onCheck: () => void;
  onSwitchToReplace: () => void;
}): JSX.Element {
  const { t } = useTranslation();
  const editable = form.phase === 'edit';
  const isNew = form.mode === 'new';
  const nameId = `${idBase}-name`;
  const valueId = `${idBase}-value`;
  const nameErrId = `${idBase}-name-err`;
  const valueErrId = `${idBase}-value-err`;
  const failureId = `${idBase}-failure`;
  const action: SecretAction = isNew ? 'create' : 'replace';

  const nameError: MessageKey | null = form.required.name
    ? 'settings.secrets.error.nameRequired'
    : form.failure === 'invalidName' || form.failure === 'reserved' || form.failure === 'exists'
      ? FAILURE_COPY[form.failure]
      : null;
  const valueError: MessageKey | null = form.required.value
    ? 'settings.secrets.error.valueRequired'
    : form.failure === 'invalidValue' || form.failure === 'emptyValue' || form.failure === 'tooLarge'
      ? FAILURE_COPY[form.failure]
      : null;
  const formFailure: MessageKey | null =
    form.failure === 'generic'
      ? isNew ? 'settings.secrets.error.saveFailed' : 'settings.secrets.error.replaceFailed'
      : form.failure === 'limit' || form.failure === 'locked' || form.failure === 'notFound'
        ? FAILURE_COPY[form.failure]
        : null;
  const removed = form.failure === 'notFound';

  const onKeyDown = (event: KeyboardEvent<HTMLElement>): void => {
    if (event.key === 'Escape' && editable) {
      event.preventDefault();
      onCancel();
    }
  };

  return (
    <form
      className="border-border-default bg-surface-raised mb-4 flex min-w-0 flex-col gap-4 rounded-lg border p-4 sm:p-5"
      aria-labelledby={`${idBase}-title`}
      aria-describedby={`${idBase}-context`}
      data-testid="secrets-form"
      data-mode={form.mode}
      data-phase={form.phase}
      noValidate
      onKeyDown={onKeyDown}
      onSubmit={(event) => {
        event.preventDefault();
        if (editable && !removed) onSubmit();
      }}
    >
      <div className="min-w-0">
        <h3 id={`${idBase}-title`} className="font-display text-text-primary text-lg break-words">
          {t(isNew ? 'settings.secrets.form.newTitle' : 'settings.secrets.form.replaceTitle')}
        </h3>
        <p id={`${idBase}-context`} className="text-text-secondary mt-0.5 text-xs break-words">
          {t('settings.secrets.form.context', ctx)}
          {!isNew && <> · <span className="text-text-primary font-mono font-semibold break-all">{form.name}</span></>}
        </p>
      </div>

      {form.phase === 'unknown' && (
        <Callout
          tone="attention"
          role="alert"
          testId="secrets-unknown"
          actions={
            <Button variant="outline" className="bg-surface-raised" size="sm" loading={checking} disabled={checking} onClick={onCheck}>
              {t('settings.secrets.unknown.check')}
            </Button>
          }
        >
          {t(UNKNOWN_COPY[action])}
          {form.check === 'still' && <> {t('settings.secrets.unknown.still')}</>}
          {form.check === 'failed' && <> {t('settings.secrets.unknown.checkFailed')}</>}
          {form.check === 'checking' && <span className="sr-only"> {t('settings.secrets.unknown.checking')}</span>}
        </Callout>
      )}
      {formFailure && form.phase === 'edit' && (
        <Callout tone="danger" role="alert" id={failureId} testId="secrets-form-failure">
          {t(formFailure, ctx)}
        </Callout>
      )}

      <div className={`grid min-w-0 gap-4 ${isNew ? 'md:grid-cols-2' : ''}`}>
        {isNew && (
          <div className="flex min-w-0 flex-col gap-1.5">
            <label htmlFor={nameId} className="text-text-primary text-sm font-semibold">
              {t('settings.secrets.form.name')} <span className="text-feedback-danger" aria-hidden="true">*</span>
              <span className="sr-only"> ({t('settings.secrets.form.required')})</span>
            </label>
            <Input
              ref={nameRef}
              id={nameId}
              className="font-mono"
              value={form.name}
              readOnly={!editable}
              required
              aria-required="true"
              aria-invalid={nameError ? true : undefined}
              aria-describedby={`${nameId}-help${nameError ? ` ${nameErrId}` : ''}`}
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              data-1p-ignore=""
              data-lpignore="true"
              onChange={(event) => {
                const name = event.target.value;
                setForm((f) => (f && f.phase === 'edit' ? { ...f, name, required: { ...f.required, name: false }, failure: f.failure && f.failure !== 'limit' ? null : f.failure } : f));
              }}
            />
            <p id={`${nameId}-help`} className="text-text-muted text-xs break-words">{t('settings.secrets.form.nameHelp')}</p>
            {nameError && (
              <p id={nameErrId} className="text-feedback-danger text-xs break-words" data-testid="secrets-name-error">
                {t(nameError)}
                {form.failure === 'invalidName' && <> {t('settings.secrets.error.nameSyntax')}</>}
              </p>
            )}
            {form.failure === 'exists' && editable && (
              <div>
                <Button type="button" variant="outline" size="sm" className="bg-surface-raised" onClick={onSwitchToReplace}>
                  {t('settings.secrets.row.replace')}
                </Button>
              </div>
            )}
          </div>
        )}
        <div className="flex min-w-0 flex-col gap-1.5">
          <label htmlFor={valueId} className="text-text-primary text-sm font-semibold">
            {t(isNew ? 'settings.secrets.form.value' : 'settings.secrets.form.newValue')} <span className="text-feedback-danger" aria-hidden="true">*</span>
            <span className="sr-only"> ({t('settings.secrets.form.required')})</span>
          </label>
          {concealSupported && (
            <Textarea
              ref={valueRef}
              id={valueId}
              className="min-h-18 font-mono text-sm"
              rows={3}
              value={form.value}
              readOnly={!editable}
              required
              aria-required="true"
              aria-invalid={valueError ? true : undefined}
              aria-describedby={`${valueId}-help${valueError ? ` ${valueErrId}` : ''}${!isNew ? ` ${idBase}-context` : ''}`}
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              data-1p-ignore=""
              data-lpignore="true"
              data-secret-value=""
              // eslint-disable-next-line react/forbid-component-props -- concealment is a security property, not styling; no design token exists for -webkit-text-security
              style={CONCEALED}
              onCopy={preventLeak}
              onCut={preventLeak}
              onDragStart={preventLeak}
              onChange={(event) => {
                const value = event.target.value;
                setForm((f) => (f && f.phase === 'edit'
                  ? { ...f, value, valueEdits: f.valueEdits + 1, required: { ...f.required, value: false }, failure: f.failure === 'invalidValue' || f.failure === 'emptyValue' || f.failure === 'tooLarge' ? null : f.failure }
                  : f));
              }}
            />
          )}
          <p id={`${valueId}-help`} className="text-text-muted text-xs break-words">
            {t(isNew ? 'settings.secrets.form.valueHelp' : 'settings.secrets.form.newValueHelp')}
          </p>
          {valueError && (
            <p id={valueErrId} className="text-feedback-danger text-xs break-words" data-testid="secrets-value-error">{t(valueError)}</p>
          )}
        </div>
      </div>

      {!isNew && <p className="text-text-secondary text-sm break-words">{t('settings.secrets.form.replaceNote')}</p>}

      {form.phase !== 'unknown' && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="submit"
            loading={form.phase === 'pending'}
            disabled={form.phase === 'pending' || removed || locked || !concealSupported}
            aria-describedby={locked ? lockedReasonId : undefined}
          >
            {form.phase === 'pending'
              ? t(isNew ? 'settings.secrets.form.saving' : 'settings.secrets.form.replacing')
              : t(isNew ? 'settings.secrets.form.save' : 'settings.secrets.form.replace')}
          </Button>
          {form.phase === 'edit' && (
            <Button type="button" variant="outline" className="bg-surface-raised" onClick={onCancel}>
              {t('settings.secrets.form.cancel')}
            </Button>
          )}
        </div>
      )}
    </form>
  );
}

function DeleteConfirm({
  del,
  ctx,
  cancelRef,
  checking,
  onConfirm,
  onCancel,
  onRetry,
  onCheck,
}: {
  del: DeleteState;
  ctx: { org: string; computer: string };
  cancelRef: RefObject<HTMLButtonElement>;
  checking: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  onRetry: () => void;
  onCheck: () => void;
}): JSX.Element {
  const { t } = useTranslation();
  const titleId = useId();
  const failure: MessageKey | null =
    del.phase !== 'failed' ? null : del.failure === 'notFound' ? 'settings.secrets.error.notFound' : 'settings.secrets.error.deleteFailed';
  return (
    <section
      role="group"
      aria-labelledby={titleId}
      className="border-destructive/40 bg-surface-raised mb-4 flex min-w-0 flex-col gap-3 rounded-lg border p-4 sm:p-5"
      data-testid="secrets-delete"
      data-phase={del.phase}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && (del.phase === 'confirm' || del.phase === 'failed')) {
          event.preventDefault();
          onCancel();
        }
      }}
    >
      <div className="min-w-0">
        <h3 id={titleId} className="font-display text-text-primary text-lg">{t('settings.secrets.delete.title')}</h3>
        <p className="text-text-secondary mt-0.5 text-xs break-words">
          {t('settings.secrets.form.context', ctx)} · <span className="text-text-primary font-mono font-semibold break-all">{del.name}</span>
        </p>
      </div>
      {del.phase === 'unknown' && (
        <Callout
          tone="attention"
          role="alert"
          testId="secrets-unknown"
          actions={
            <Button variant="outline" className="bg-surface-raised" size="sm" loading={checking} disabled={checking} onClick={onCheck}>
              {t('settings.secrets.unknown.check')}
            </Button>
          }
        >
          {t('settings.secrets.unknown.delete')}
          {del.check === 'still' && <> {t('settings.secrets.unknown.still')}</>}
          {del.check === 'failed' && <> {t('settings.secrets.unknown.checkFailed')}</>}
        </Callout>
      )}
      {failure && <Callout tone="danger" role="alert" testId="secrets-delete-failure">{t(failure, ctx)}</Callout>}
      <p className="text-text-secondary text-sm break-words">{t('settings.secrets.delete.body', { name: del.name })}</p>
      {del.phase !== 'unknown' && (
        <div className="flex flex-wrap items-center gap-2">
          {del.phase !== 'pending' && (
            <Button ref={cancelRef} type="button" variant="outline" className="bg-surface-raised" onClick={onCancel}>
              {t('settings.secrets.form.cancel')}
            </Button>
          )}
          {del.phase === 'failed' ? (
            del.failure !== 'notFound' && (
              <Button type="button" variant="destructiveOutline" onClick={onRetry}>{t('settings.secrets.delete.retry')}</Button>
            )
          ) : (
            <Button type="button" variant="destructive" loading={del.phase === 'pending'} disabled={del.phase === 'pending'} onClick={onConfirm}>
              {del.phase === 'pending' ? t('settings.secrets.delete.deleting') : t('settings.secrets.delete.confirm')}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
