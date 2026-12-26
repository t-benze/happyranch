/**
 * ExecutorBinariesSection — machine-local executor binary-path registry UI
 * (THR-085 SLICE A, registration-only).
 *
 * For each of the four built-in executor kinds (claude, codex, pi, opencode)
 * this shows the currently-registered absolute path + validity from
 * GET /executor-binaries, and lets the operator REGISTER a path via MANUAL
 * absolute-path entry (validated via POST /executor-binaries/validate before,
 * and again server-side at POST /executor-binaries/register).
 *
 * Founder ruling THR-085 msg45: discovery is REGISTRATION-ONLY. There is NO
 * daemon auto-detect/scan — so this UI renders NO auto-detected-candidate
 * list. When a fresh env has nothing registered, we render an actionable
 * "register your CLI" blocked banner that names the remediation (the
 * manual-entry field below) — never an opaque failure.
 *
 * Authority: KB ADR `executor-path-registry-resolution`.
 */
import type { SettingsScope } from '../useSettingsScope';
import { useParams } from 'react-router-dom';
import { OwnerSaveNotice, useConfigOwner } from '@/shared/owners';
import { isRemoteReadOnlyError, useRemoteHost } from '@/lib/remotePolicy';
import { useNativeAppStatus, useTargetGeneration } from '@/lib/native/hooks';
import { isNativeTarget } from '@/lib/native/target';
import { useLayoutEffect, useMemo, useRef, useState, type FocusEvent, type MouseEvent } from 'react';
import { AlertTriangle, CheckCircle2, ChevronRight, Terminal, XCircle } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Input } from '@/design-system/primitives/Input';
import { ApiError, NotSentError } from '@/lib/api';
import { classifySaveError } from '@/lib/owners/ownerRegistry';
import {
  EXECUTOR_BINARY_KINDS,
  useExecutorBinaries,
  useRegisterExecutorBinary,
  useValidateExecutorBinary,
  type BinaryRegistryEntry,
  type ExecutorBinaryKind,
} from '@/hooks/executor-binaries';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import { isOrgSecretContentRefused, ORG_SECRET_CONTENT_REFUSED_KEY } from '@/lib/orgSecretRefusal';

/** A failure message held in state: a raw daemon/API diagnostic shown
 *  byte-for-byte, or a product-owned fallback held as a catalog key and
 *  translated at render so a visible message follows a locale switch. */
type HeldError = { raw: string } | { key: MessageKey };

/** Extract the raw diagnostic from an ApiError (422 detail is a string) or
 *  any thrown Error; a thrown value that carries none falls back to the
 *  product-owned `fallback` key. */
function errMessage(err: unknown, fallback: MessageKey): HeldError {
  if (isOrgSecretContentRefused(err)) return { key: ORG_SECRET_CONTENT_REFUSED_KEY };
  if (err instanceof ApiError) {
    if (typeof err.detail === 'string') return { raw: err.detail };
    if (err.detail && typeof err.detail === 'object' && 'msg' in err.detail) {
      return { raw: String((err.detail as { msg: unknown }).msg) };
    }
    return { raw: err.message };
  }
  if (err instanceof Error) return { raw: err.message };
  return { key: fallback };
}

type Validity = 'valid' | 'invalid' | 'unregistered';

const VALIDITY_STYLE: Record<Validity, string> = {
  valid: 'text-status-open bg-tier-green-tint',
  invalid: 'text-status-abandoned bg-tier-red-tint',
  unregistered: 'text-status-archived border border-border-default bg-transparent',
};

const VALIDITY_LABEL_KEY = {
  valid: 'settings.executors.binaries.validity.valid',
  invalid: 'settings.executors.binaries.validity.invalid',
  unregistered: 'settings.executors.binaries.validity.unregistered',
} as const satisfies Record<Validity, string>;

function ValidityPill({ validity }: { validity: Validity }): JSX.Element {
  const { t } = useTranslation();
  return (
    <span
      className={`text-mono-sm inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-semibold tabular-nums ${VALIDITY_STYLE[validity]}`}
      data-testid="binary-validity"
      data-validity={validity}
    >
      {validity === 'valid' && (
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-current opacity-70" aria-hidden />
      )}
      {t(VALIDITY_LABEL_KEY[validity])}
    </span>
  );
}

interface KindRowProps {
  kind: ExecutorBinaryKind;
  entry: BinaryRegistryEntry | undefined;
  scope?: SettingsScope;
  available: boolean;
}

/** One kind's row: current path + validity, plus the manual-entry remediation
 *  (input → Validate → Register). */
function KindRow({ kind, entry, scope, available }: KindRowProps): JSX.Element {
  const { t, render } = useTranslation();
  const registered = entry?.path != null;
  const validity: Validity = !registered
    ? 'unregistered'
    : entry?.valid
      ? 'valid'
      : 'invalid';

  const [path, setPath] = useState('');
  const pathRevision = useRef(0);
  useLayoutEffect(() => () => { pathRevision.current += 1; }, []);
  const [check, setCheck] = useState<{ valid: boolean; error: HeldError | null } | null>(null);
  const [registerError, setRegisterError] = useState<HeldError | null>(null);

  const validate = useValidateExecutorBinary();
  const register = useRegisterExecutorBinary();
  const inputId = `binary-path-${kind}`;
  const pathInput = useRef<HTMLInputElement>(null);

  const trimmed = path.trim();
  // THR-387 S6-W2a: a typed, unregistered path is an unsent Executors edit.
  const { slug } = useParams<{ slug: string }>();
  const owner = useConfigOwner({
    page: 'settings.executors',
    subject: kind,
    org: slug ?? null,
    computer: scope?.runtime,
    dirty: trimmed !== '',
    draft: path,
    onDiscard: () => {
      pathRevision.current += 1;
      setPath('');
      setCheck(null);
      setRegisterError(null);
    },
  });
  // Receipt admission counts as registering, like the request itself.
  const registering = register.isPending || owner.busy;
  const app = useNativeAppStatus();
  const generation = useTargetGeneration();
  const pathActionsAvailable = available && generation !== null &&
    (!isNativeTarget() || (app?.target?.kind === 'local' && app.state === 'ready'));
  const busy = validate.isPending || registering;

  const onValidate = async () => {
    if (scope?.canAct() === false || !pathActionsAvailable || !generation || busy || !trimmed) return;
    setRegisterError(null);
    setCheck(null);
    const revision = pathRevision.current;
    const current = () => revision === pathRevision.current && scope?.canAct() !== false;
    try {
      const res = await validate.mutateAsync({ body: { path: trimmed }, generation });
      if (current()) setCheck({ valid: res.valid, error: res.error === null ? null : { raw: res.error } });
    } catch (err) {
      if (current()) setCheck({ valid: false, error: errMessage(err, 'settings.executors.binaries.validationFailed') });
    }
  };

  const revealKeyboardFocus = (event: FocusEvent<HTMLInputElement | HTMLButtonElement>) => {
    const control = event.currentTarget;
    if (control.matches(':focus-visible')) {
      control.scrollIntoView({ block: 'center', inline: 'nearest' });
    }
  };

  const onRegister = async (event: MouseEvent<HTMLButtonElement>) => {
    if (scope?.canAct() === false || !pathActionsAvailable || !generation || busy || !trimmed) return;
    // Native disabled drops button focus. Move it before admission starts, only
    // for keyboard activation on this button, and leave later navigation alone.
    if (event.detail === 0 && event.currentTarget === event.currentTarget.ownerDocument.activeElement) {
      pathInput.current?.focus();
    }
    setRegisterError(null);
    setCheck(null);
    const sent = path;
    const result = await owner.track(
      async () => {
        if (scope?.canAct() === false) throw new NotSentError();
        return register.mutateAsync({ body: { kind, path: trimmed }, generation });
      },
      (error) => error instanceof NotSentError ? 'failed' : classifySaveError(error),
    );
    if (result.ok) {
      // Clear only the path that was sent; a newer typed path stays unsaved.
      if (result.current) setPath((current) => (current === sent ? '' : current));
    } else if (result.outcome === 'failed' && !isRemoteReadOnlyError(result.error)) {
      // The register route validates server-side and returns 422 with a
      // human-readable reason (not absolute / missing / not executable).
      setRegisterError(errMessage(result.error, 'settings.executors.binaries.registerFailed'));
    }
  };

  return (
    <div
      className="border-border-default bg-surface-raised rounded-lg border p-4"
      data-testid={`binary-row-${kind}`}
      data-kind={kind}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Terminal size={16} aria-hidden className="text-text-secondary shrink-0" />
          <span className="text-text-primary font-mono text-sm font-medium">{kind}</span>
        </div>
        <ValidityPill validity={validity} />
      </div>

      <div className="mt-2">
        {registered ? (
          <p className="text-text-secondary text-sm">
            {render('settings.executors.binaries.registeredPath', {
              path: (
                <code className="text-text-primary bg-surface-sunken rounded-sm px-1 font-mono text-xs break-all">
                  {entry?.path}
                </code>
              ),
            })}
          </p>
        ) : (
          <p className="text-text-muted text-sm">
            {render('settings.executors.binaries.noPath', {
              kind: <span className="font-mono">{kind}</span>,
            })}
          </p>
        )}
      </div>

      {/* Manual absolute-path entry — DEMOTED to a secondary "Advanced"
          disclosure (THR-107 S3). The primary add path is the shared
          "Connect a CLI" flow; manual entry is kept as a management convenience
          (fast re-point of a moved binary). Still the only discovery mechanism
          — no auto-detect. */}
      <details className="group mt-3" hidden={!pathActionsAvailable} data-testid={`binary-manual-${kind}`}>
        <summary className="text-text-secondary hover:text-text-primary flex cursor-pointer list-none items-center gap-1.5 text-xs">
          <ChevronRight
            aria-hidden="true"
            size={14}
            className="transition-transform group-open:rotate-90"
          />
          {t('settings.executors.binaries.advanced')}
        </summary>
        <div className="mt-3 space-y-2">
        <label
          htmlFor={inputId}
          className="text-label text-text-muted font-medium tracking-wide"
        >
          {registered
            ? t('settings.executors.binaries.updatePath')
            : t('settings.executors.binaries.registerPath')}
        </label>
        {scope?.label && <p id={`${inputId}-scope`} className="text-text-secondary text-xs break-words">
          {t('settings.executors.actionScope', { scope: scope.label })}
        </p>}
        <div className="flex flex-wrap items-start gap-2">
          <Input
            id={inputId}
            ref={pathInput}
            onFocus={revealKeyboardFocus}
            value={path}
            onChange={(e) => {
              pathRevision.current += 1;
              setPath(e.target.value);
              setCheck(null);
              setRegisterError(null);
            }}
            placeholder={`/absolute/path/to/${kind}`}
            className="font-mono focus-visible:ring-inset"
            spellCheck={false}
            autoComplete="off"
          />
          <Button
            type="button"
            variant="secondary"
            onClick={onValidate}
            disabled={!trimmed || busy || !pathActionsAvailable}
          >
            {validate.isPending
              ? t('settings.executors.binaries.validating')
              : t('settings.executors.binaries.validate')}
          </Button>
          <Button
            type="button"
            onClick={onRegister}
            onFocus={revealKeyboardFocus}
            className="min-w-0 max-w-full whitespace-normal wrap-anywhere focus-visible:ring-inset focus-visible:ring-offset-0"
            aria-describedby={scope?.label ? `${inputId}-scope` : undefined}
            disabled={!trimmed || busy || !pathActionsAvailable}
          >
            {registering
              ? t('settings.executors.binaries.registering')
              : scope?.runtime ? t('settings.executors.binaries.registerOn', { runtime: scope.runtime }) : t('settings.executors.binaries.register')}
          </Button>
        </div>

        {/* Inline validate result */}
        {check && (
          <p
            className={`flex items-center gap-1.5 text-sm ${check.valid ? 'text-status-open' : 'text-feedback-danger'}`}
            role="status"
            data-testid={`binary-check-${kind}`}
          >
            {check.valid ? (
              <CheckCircle2 size={14} aria-hidden />
            ) : (
              <XCircle size={14} aria-hidden />
            )}
            {check.valid
              ? t('settings.executors.binaries.checkValid')
              : check.error === null
                ? t('settings.executors.binaries.checkInvalid')
                : 'raw' in check.error
                  ? check.error.raw
                  : t(check.error.key)}
          </p>
        )}

        {/* C3 failed / unknown / pending for this row's register (S6-W2a). */}
        <OwnerSaveNotice owner={owner} className="mt-2" />
        {/* Register failure (server-side validation) */}
        {registerError !== null && (
          <p
            className="text-feedback-danger flex items-center gap-1.5 text-sm"
            role="alert"
            data-testid={`binary-register-error-${kind}`}
          >
            <XCircle size={14} aria-hidden />
            {'raw' in registerError ? registerError.raw : t(registerError.key)}
          </p>
        )}
        </div>
      </details>
    </div>
  );
}

export function ExecutorBinariesSection({ scope }: { scope?: SettingsScope } = {}): JSX.Element {
  const { t, render } = useTranslation();
  const query = useExecutorBinaries(scope ? scope.generation : undefined, scope?.readVisit, !scope || !!scope.label);
  const remoteHost = useRemoteHost();
  const available = !!query.data && !query.isError && (!scope || !!scope.label);
  const availableRef = useRef(available);
  availableRef.current = available;
  const rowScope = scope && { ...scope, canAct: () => availableRef.current && scope.canAct() };

  const byKind = useMemo(() => {
    const map = new Map<string, BinaryRegistryEntry>();
    for (const e of (available ? query.data?.entries : undefined) ?? []) map.set(e.kind, e);
    return map;
  }, [available, query.data]);

  // Fresh-env blocked state: nothing registered across ANY known kind.
  const anyRegistered = EXECUTOR_BINARY_KINDS.some((k) => byKind.get(k)?.path != null);

  return (
    <section className="space-y-4" data-testid="executor-binaries-section">
      {!remoteHost && <p className="text-text-secondary text-sm">
        {render('settings.executors.binaries.intro', {
          connect: <span className="font-medium">{t('settings.executors.connectCli')}</span>,
          advanced: (
            <span className="font-medium">{t('settings.executors.binaries.advanced')}</span>
          ),
        })}
      </p>}

      {query.isLoading && (
        <p className="text-text-secondary text-sm">
          {t('settings.executors.binaries.loading')}
        </p>
      )}

      {query.isError && (
        <p className="text-feedback-danger text-sm" role="alert">
          {query.error?.message
            ? t('settings.executors.binaries.loadErrorDetail', {
                detail: query.error.message,
              })
            : t('settings.executors.binaries.loadError')}
        </p>
      )}

      <div hidden={!available}>
        {/* Actionable fresh-env "register your CLI" blocked banner. Never an
            opaque failure — it names the remediation (Connect a CLI below, or
            the per-row Advanced manual-entry disclosure). */}
        {available && !anyRegistered && !remoteHost && (
          <div
            className="border-tier-red-tint bg-tier-red-tint/40 flex items-start gap-3 rounded-lg border p-4"
            role="alert"
            data-testid="fresh-env-blocked"
          >
            <AlertTriangle size={18} aria-hidden className="text-status-abandoned mt-0.5 shrink-0" />
            <div className="space-y-1">
              <h3 className="text-text-primary text-sm font-semibold">
                {t('settings.executors.binaries.fresh.title')}
              </h3>
              <p className="text-text-secondary text-sm">
                {render('settings.executors.binaries.fresh.body', {
                  connect: (
                    <span className="font-medium">{t('settings.executors.connectCli')}</span>
                  ),
                  advanced: (
                    <span className="font-medium">
                      {t('settings.executors.binaries.advanced')}
                    </span>
                  ),
                  command: (
                    <code className="text-text-primary bg-surface-sunken rounded-sm px-1 font-mono text-xs">
                      which claude
                    </code>
                  ),
                })}
              </p>
            </div>
          </div>
        )}

        <div className="space-y-3" data-testid="binary-rows">
          {EXECUTOR_BINARY_KINDS.map((kind) => (
            <KindRow key={kind} kind={kind} entry={byKind.get(kind)} scope={rowScope} available={available} />
          ))}
        </div>
      </div>
    </section>
  );
}
