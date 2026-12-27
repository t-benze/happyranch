/**
 * Contextual owner gate (THR-387 S6-W2a; handoff v2.4 §3, C1/C2).
 *
 * `OwnerGateProvider` owns the app document's ONE owner registry
 * (`@/lib/owners/ownerRegistry`) and the ONE gate prompt. Every transition
 * that can hide or retire an editor asks the gate first:
 * - opening Connection from Settings (the desktop host requests the
 *   transition for Settings owners, leaving retained Main owners alone);
 * - in-app navigation including org switches (the router blocker stays mounted
 *   for private guards, non-clean owners and active decisions);
 * - native close/quit/relaunch (`app.lifecycleRequested`, S6-W2b): every owner;
 *   `NativeOwnersBridge` also pushes the all-owner summary (`app.ownersChanged`).
 *
 * Gate outcome for the AFFECTED owners only (an editor the transition leaves
 * mounted is untouched; opening a dialog over a Main editor is not consent):
 * - none affected/clean → the transition runs at once;
 * - any pending/unknown → `hold`: a waiting panel names each owner; unknown
 *   owners offer Check result. Escape does nothing, there is no Discard and
 *   no close button; "Back to {page}" cancels the transition. When every
 *   result arrives the gate re-evaluates: clean → the transition runs;
 *   unsent edits left → the keep/discard prompt.
 * - else dirty/failed → ONE prompt naming every affected owner (Main and
 *   Settings together, page · computer · org), "Keep editing" (default focus,
 *   Escape, close button) or "Discard changes and <effect>". Discard rechecks
 *   all owners first and only discards owners with unsent edits.
 * While the gate is open a repeated request focuses it; no second prompt.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from 'react';
import { useBlocker, type Location } from 'react-router-dom';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/design-system/primitives/Dialog';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import { appEntryName, type AppCandidate } from '@/lib/native/appStatus';
import { callConnection } from '@/lib/native/connection';
import { useNativeAppStatus } from '@/lib/native/hooks';
import {
  createOwnerRegistry,
  sameOwnerIdentity,
  selectOwnerBlocking,
  sharedRouterGuardNeeded,
  type OwnerRecord,
  type OwnerRegistry,
} from '@/lib/owners/ownerRegistry';
import { navigationTransition, type OwnerGateEffect } from '@/lib/owners/ownerTransitions';
import { NativeOwnersBridge } from './NativeOwnersBridge';
import { ownerContextParams } from './ownerCopy';

export { navigationTransition, orgOfPath, type OwnerGateEffect } from '@/lib/owners/ownerTransitions';

export interface OwnerTransition {
  effect: OwnerGateEffect;
  /** Owners this transition would hide or retire. */
  affects: (owner: OwnerRecord) => boolean;
  /** Run the transition (after consent, or at once when nothing blocks). */
  proceed: () => void;
  /** Called when the transition is cancelled (Keep editing / Back). */
  cancel?: () => void;
}

/** Editor-provided callbacks, keyed by owner id. */
export interface OwnerHandlers {
  /** Reset the editor's unsent draft after Discard consent. */
  discard?: () => void;
  /** Same-context reconciliation of an unknown result (Check result). */
  check?: () => Promise<void>;
  acknowledgeUnknown?: () => boolean;
  observation?: () => ReactNode;
}

type DesktopMain = { current: Location | null } | undefined;

/** The retained outlet still sees its own location while Settings is in front. */
export const MainBehindSettings = createContext(false);

// Only a router departure can use an editor's own presentation. Native
// requests, Connection and editor closes use the shared prompt or hold.
type GateRequest = OwnerTransition & { privateOwner?: OwnerRecord };

interface PrivatePrompt {
  id: string;
  ref: { current: HTMLDivElement | null };
  reset: () => void;
  proceed: () => void;
}

interface OwnerGateContextValue {
  privatePrompt: PrivatePrompt | null;
  cancelAffectedExit: (id: string) => void;
  desktopMain: DesktopMain;
  refocusActiveGate: () => boolean;
  registry: OwnerRegistry;
  handlers: Map<string, OwnerHandlers>;
  /** Ask the gate; returns true when the transition ran immediately. */
  requestOwnerTransition: (transition: GateRequest) => boolean;
}

const OwnerGateContext = createContext<OwnerGateContextValue | null>(null);

export function useOwnerGateContext(): OwnerGateContextValue {
  const value = useContext(OwnerGateContext);
  if (!value) throw new Error('owner gate hooks must be used inside <OwnerGateProvider>');
  return value;
}

/** Live owner records (re-renders on every registry change). */
export function useOwnerRecords(): readonly OwnerRecord[] {
  const { registry } = useOwnerGateContext();
  return useSyncExternalStore(registry.subscribe, registry.getSnapshot, registry.getSnapshot);
}

/**
 * Read the live owner records at CALL time (not render time): a gate
 * `proceed()` runs right after Discard, before React re-renders.
 */
export function useOwnerSnapshotReader(): () => readonly OwnerRecord[] {
  const { registry } = useOwnerGateContext();
  return registry.getSnapshot;
}

/** The gate API for transition owners (dialog host, org switcher, ...). */
export function useOwnerGate(): Pick<OwnerGateContextValue, 'requestOwnerTransition'> {
  const { requestOwnerTransition } = useOwnerGateContext();
  return { requestOwnerTransition };
}

/** Long actions wrap at compact sizes / 200% text instead of overflowing. */
const WRAP = 'h-auto max-w-full whitespace-normal text-left break-words';

export function OwnerGateProvider({ children, desktopMain }: { children: ReactNode; desktopMain?: DesktopMain }): JSX.Element {
  const [registry] = useState(createOwnerRegistry);
  const handlers = useRef(new Map<string, OwnerHandlers>()).current;
  const [active, setActive] = useState<GateRequest | null>(null);
  const activeRef = useRef<GateRequest | null>(null);
  const gateRef = useRef<HTMLDivElement | null>(null);
  const invoker = useRef<Element | null>(null);

  const focusGate = useCallback(() => {
    const target = gateRef.current?.querySelector<HTMLElement>('[data-owner-gate-default]');
    target?.focus({ preventScroll: true });
  }, []);

  const requestOwnerTransition = useCallback(
    (transition: GateRequest): boolean => {
      if (activeRef.current) {
        // One gate at a time: a repeated request focuses the open gate.
        transition.cancel?.();
        focusGate();
        return false;
      }
      const blocking = selectOwnerBlocking(registry.getSnapshot(), transition.affects);
      if (blocking.level === 'none') {
        transition.proceed();
        return true;
      }
      invoker.current = document.activeElement;
      activeRef.current = transition;
      setActive(transition);
      return false;
    },
    [registry, focusGate],
  );

  const finish = useCallback((run: boolean) => {
    const transition = activeRef.current;
    activeRef.current = null;
    invoker.current = null;
    setActive(null);
    if (!transition) return;
    if (run) transition.proceed();
    else transition.cancel?.();
  }, []);

  // Forget the callbacks of owners the registry dropped (detached owners
  // keep theirs until their save resolves).
  useEffect(
    () =>
      registry.subscribe(() => {
        for (const id of [...handlers.keys()]) if (!registry.has(id)) handlers.delete(id);
      }),
    [registry, handlers],
  );

  const refocusActiveGate = useCallback(() => {
    if (!activeRef.current) return false;
    focusGate();
    return true;
  }, [focusGate]);

  const cancelAffectedExit = useCallback((id: string) => {
    const transition = activeRef.current;
    if (transition && registry.getSnapshot().some(owner => owner.id === id && transition.affects(owner))) {
      // A shared dialog normally restores focus in its own Cancel handler.
      // Private cancellation already restores it through the router.
      const target = transition.privateOwner ? null : invoker.current;
      finish(false);
      if (target instanceof HTMLElement) {
        requestAnimationFrame(() => { if (target.isConnected) target.focus(); });
      }
    }
  }, [registry, finish]);

  const privatePrompt = useMemo<PrivatePrompt | null>(() => {
    const shown = active?.privateOwner;
    if (!active || !shown) return null;
    const reset = () => {
      if (activeRef.current === active) finish(false);
    };
    const proceed = () => {
      if (activeRef.current !== active) return;
      const current = selectOwnerBlocking(registry.getSnapshot(), active.affects);
      const owner = current.owners[0];
      // The private copy names only this editor. A stale click cannot consent
      // to a different draft, additional owners or a save now in flight.
      if (current.level !== 'prompt' || current.owners.length !== 1 || !owner ||
          owner.id !== shown.id || owner.detached || !sameOwnerIdentity(owner, shown) ||
          owner.draftRevision !== shown.draftRevision || !registry.discard(owner.id)) {
        reset();
        return;
      }
      handlers.get(owner.id)?.discard?.();
      finish(true);
    };
    return { id: shown.id, ref: gateRef, reset, proceed };
  }, [active, registry, handlers, finish]);

  const value = useMemo(
    () => ({ registry, handlers, requestOwnerTransition, desktopMain, refocusActiveGate, privatePrompt, cancelAffectedExit }),
    [registry, handlers, requestOwnerTransition, desktopMain, refocusActiveGate, privatePrompt, cancelAffectedExit],
  );

  return (
    <OwnerGateContext.Provider value={value}>
      {children}
      <OwnerRouterGuard holding={active !== null} />
      <NativeOwnersBridge registry={registry} requestOwnerTransition={requestOwnerTransition} />
      {active && !privatePrompt && (
        <OwnerGatePrompt
          transition={active}
          registry={registry}
          handlers={handlers}
          gateRef={gateRef}
          onFinish={finish}
        />
      )}
    </OwnerGateContext.Provider>
  );
}

// Keep the same router registration through settlement, even if the last
// owner becomes clean. React Router honours only the last registered blocker.
function OwnerRouterGuard({ holding }: { holding: boolean }): JSX.Element | null {
  const owners = useOwnerRecords();
  const { privatePrompt } = useOwnerGateContext();
  useEffect(() => {
    if (privatePrompt && !owners.some(owner => owner.id === privatePrompt.id && !owner.detached)) {
      privatePrompt.reset();
    }
  }, [owners, privatePrompt]);
  const needed = owners.some(owner => owner.ownNavigationGuard) || selectOwnerBlocking(owners).level !== 'none';
  return holding || needed ? <OwnerRouterBlocker /> : null;
}

/** Render only the editor's own decision, never React Router's latest attempt. */
export function useOwnNavigationBlocker(id: string, invalidated = false): PrivatePrompt | null {
  const { privatePrompt, cancelAffectedExit } = useOwnerGateContext();
  // Losing an eligible identity is not a save. Cancel before useConfigOwner
  // publishes a clean record, even when another editor made the gate shared.
  useLayoutEffect(() => {
    if (invalidated) cancelAffectedExit(id);
  }, [invalidated, id, cancelAffectedExit]);
  return privatePrompt?.id === id ? privatePrompt : null;
}

function OwnerRouterBlocker(): null {
  const { registry, requestOwnerTransition, desktopMain, refocusActiveGate } = useOwnerGateContext();
  const pending = useRef<Omit<GateRequest, 'proceed'> | null>(null);
  const shouldBlock = useCallback(
    ({ currentLocation, nextLocation }: { currentLocation: Location; nextLocation: Location }) => {
      // A repeat can even be a POP to an otherwise unguarded page. Let the
      // router restore the URL, but keep the original action and owner set.
      if (refocusActiveGate()) return true;
      // A portalled editor cannot be parked under a full page. Apply its
      // ordinary leave gate before routing away from a Main dialog.
      const modal = document.querySelector('[role="dialog"]:not([data-desktop-dialog])');
      const transition = navigationTransition(currentLocation, nextLocation,
        modal && desktopMain?.current?.pathname === currentLocation.pathname ? undefined : desktopMain?.current);
      const owners = registry.getSnapshot();
      const blocking = selectOwnerBlocking(owners, transition.affects);
      if (blocking.level === 'none') return false;
      pending.current = sharedRouterGuardNeeded(owners)
        ? transition
        : { ...transition, privateOwner: blocking.owners[0] };
      return true;
    },
    [registry, desktopMain, refocusActiveGate],
  );
  const blocker = useBlocker(shouldBlock);
  // Claim the decision before the dialog paints. A repeat updates React
  // Router's blocker object without replacing the stored action or reset.
  useLayoutEffect(() => {
    if (blocker.state !== 'blocked' || !pending.current) return;
    const transition = pending.current;
    pending.current = null;
    const invoker = document.activeElement;
    requestOwnerTransition({
      ...transition,
      proceed: blocker.proceed,
      cancel: () => {
        blocker.reset();
        if (transition.privateOwner && invoker instanceof HTMLElement) {
          requestAnimationFrame(() => {
            if (invoker.isConnected) invoker.focus();
          });
        }
      },
    });
  }, [blocker, requestOwnerTransition]);

  return null;
}

function OwnerGatePrompt({
  transition,
  registry,
  handlers,
  gateRef,
  onFinish,
}: {
  transition: OwnerTransition;
  registry: OwnerRegistry;
  handlers: Map<string, OwnerHandlers>;
  gateRef: { current: HTMLDivElement | null };
  onFinish: (run: boolean) => void;
}): JSX.Element {
  const { t } = useTranslation();
  const owners = useSyncExternalStore(registry.subscribe, registry.getSnapshot, registry.getSnapshot);
  const blocking = selectOwnerBlocking(owners, transition.affects);
  const returnFocus = useRef<HTMLElement | null>(
    typeof document !== 'undefined' && document.activeElement instanceof HTMLElement ? document.activeElement : null,
  );
  const [checking, setChecking] = useState<Record<string, 'running' | 'failed' | undefined>>({});

  // Re-evaluate whenever an owner changes: every result arrived and nothing
  // unsent is left → run the transition.
  useEffect(() => {
    if (blocking.level === 'none' && selectOwnerBlocking(registry.getSnapshot(), transition.affects).level === 'none') {
      onFinish(true);
    }
  }, [blocking.level, onFinish, registry, transition]);

  // Focus the default control when the gate opens or changes mode.
  useEffect(() => {
    // preventScroll: at compact sizes the prompt opens at its heading (page ·
    // computer · org first); the default control still holds focus.
    const id = requestAnimationFrame(() =>
      gateRef.current?.querySelector<HTMLElement>('[data-owner-gate-default]')?.focus({ preventScroll: true }),
    );
    return () => cancelAnimationFrame(id);
  }, [blocking.level, gateRef]);

  const cancel = (): void => {
    const target = returnFocus.current;
    onFinish(false);
    if (target?.isConnected) queueMicrotask(() => target.focus());
  };

  const discard = (): void => {
    const current = selectOwnerBlocking(registry.getSnapshot(), transition.affects);
    if (current.level !== 'prompt') return;
    // Compare against this render, never a cumulative list of past owners.
    if (current.owners.length !== blocking.owners.length || current.owners.some((owner, i) => {
      const shown = blocking.owners[i];
      return shown?.id !== owner.id || !sameOwnerIdentity(owner, shown) || shown.draftRevision !== owner.draftRevision;
    })) return;
    for (const owner of current.owners) {
      if (registry.discard(owner.id)) handlers.get(owner.id)?.discard?.();
    }
    if (selectOwnerBlocking(registry.getSnapshot(), transition.affects).level === 'none') onFinish(true);
  };

  const check = async (owner: OwnerRecord): Promise<void> => {
    const run = handlers.get(owner.id)?.check;
    if (!run) return;
    setChecking((prev) => ({ ...prev, [owner.id]: 'running' }));
    try {
      await run();
      setChecking((prev) => ({ ...prev, [owner.id]: undefined }));
    } catch {
      setChecking((prev) => ({ ...prev, [owner.id]: 'failed' }));
    }
  };

  const hold = blocking.level === 'hold';
  const first = blocking.owners[0];
  const firstParams = first ? ownerContextParams(first, t) : { page: '' };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        // Close button (prompt only) == Keep editing.
        if (!open && !hold) cancel();
      }}
    >
      <DialogContent
        ref={gateRef}
        role="alertdialog"
        data-owner-gate={hold ? 'hold' : 'prompt'}
        closeLabel={t('owners.gate.keepEditing')}
        className={`max-w-lg ${hold ? '[&>button:last-child]:hidden' : ''}`}
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
        onEscapeKeyDown={(event) => {
          event.preventDefault();
          // Escape == Keep editing in the prompt; a hold cannot be escaped.
          if (!hold) cancel();
        }}
        onPointerDownOutside={(event) => event.preventDefault()}
        onInteractOutside={(event) => event.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle className="pr-8 break-words">
            {t(hold ? 'owners.gate.holdTitle' : 'owners.gate.promptTitle')}
          </DialogTitle>
          <DialogDescription className="break-words">
            {t(hold ? 'owners.gate.holdBody' : 'owners.gate.promptBody')}
          </DialogDescription>
        </DialogHeader>
        <ul className="min-w-0 space-y-2" data-testid="owner-gate-owners">
          {blocking.owners.map((owner) => {
            const params = ownerContextParams(owner, t);
            const key =
              owner.status === 'pending'
                ? 'owners.gate.ownerPending'
                : owner.status === 'unknown'
                  ? 'owners.gate.ownerUnknown'
                  : owner.status === 'failed'
                    ? 'owners.gate.ownerFailed'
                    : 'owners.gate.ownerDirty';
            const state = checking[owner.id];
            return (
              <li
                key={owner.id}
                data-owner-status={owner.status}
                className="border-border-default bg-surface-raised text-text-primary min-w-0 rounded-md border p-3 text-sm break-words"
              >
                <p>{t(key, params)}</p>
                {owner.status === 'unknown' && (
                  <div className="mt-2 space-y-1">
                    {owner.canCheck ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={state === 'running'}
                        onClick={() => void check(owner)}
                      >
                        {t(state === 'running' ? 'owners.save.checking' : owner.unknownAcknowledgement ? 'owners.save.checkList' : 'owners.save.checkResult')}
                      </Button>
                    ) : (
                      <p className="text-text-secondary text-xs">{t('owners.save.checkUnavailable', params)}</p>
                    )}
                    {owner.unknownAcknowledgement && (
                      <>
                        <p className="text-text-secondary text-xs">{t('owners.save.unknownCreate')}</p>
                        {owner.canAcknowledgeUnknown && handlers.get(owner.id)?.observation?.()}
                        <Button size="sm" variant="secondary" disabled={!owner.canAcknowledgeUnknown || state === 'running'}
                          onClick={() => handlers.get(owner.id)?.acknowledgeUnknown?.()}>
                          {t('owners.save.acknowledgeUnknown')}
                        </Button>
                      </>
                    )}
                    {state === 'failed' && (
                      <p role="alert" className="text-feedback-danger text-xs">
                        {t('owners.save.checkFailed')}
                      </p>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
        <CandidateCancelRow />
        <DialogFooter className="flex-wrap">
          {hold ? (
            <Button size="sm" className={WRAP} data-owner-gate-default onClick={cancel}>
              {t('owners.gate.backToOwner', { page: firstParams.page })}
            </Button>
          ) : (
            <>
              <Button size="sm" className={WRAP} data-owner-gate-default onClick={cancel}>
                {t('owners.gate.keepEditing')}
              </Button>
              <Button size="sm" variant="destructiveOutline" className={WRAP} onClick={discard}>
                {t(`owners.gate.discard.${transition.effect}`)}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const CANDIDATE_PHASE: Record<AppCandidate['phase'], MessageKey> = {
  signing_in: 'connection.candidate.badge.signingIn',
  awaiting_approval: 'connection.candidate.badge.awaitingApproval',
  ready_to_switch: 'connection.candidate.badge.readyToSwitch',
  failed: 'connection.candidate.badge.failed',
  cancelled: 'connection.candidate.badge.cancelled',
};

/**
 * M13 (handoff §3): while a gate blocks (for example Settings -> Open
 * Connection with unsent edits), an active connection attempt stays
 * cancellable here. `client.cancelAttempt` runs natively (with its own
 * consent); this row never resolves the gate, discards drafts or bypasses a
 * sent-result hold. Shown only while native reports an attempt in flight or
 * ready to switch.
 */
function CandidateCancelRow(): JSX.Element | null {
  const { t } = useTranslation();
  const app = useNativeAppStatus();
  const [running, setRunning] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const candidate = app?.candidate ?? null;
  if (!candidate || (candidate.phase !== 'signing_in' && candidate.phase !== 'awaiting_approval' && candidate.phase !== 'ready_to_switch')) {
    return null;
  }
  return (
    <div
      data-testid="owner-gate-candidate"
      className="border-border-default bg-surface-raised text-text-primary rounded-md border p-3 text-sm break-words"
    >
      <p>{t('connection.candidate.gateRow', { name: appEntryName(candidate, t('owners.computer.thisComputer')), phase: t(CANDIDATE_PHASE[candidate.phase]) })}</p>
      <p className="text-text-secondary mt-1 text-xs">{t('connection.candidate.gateHint')}</p>
      <Button
        size="sm"
        variant="outline"
        className={`mt-2 ${WRAP}`}
        aria-busy={running || undefined}
        data-command="client.cancelAttempt"
        onClick={() => {
          if (running) return;
          setRunning(true);
          // The outcome arrives through app.stateChanged (phase -> cancelled).
          void callConnection('client.cancelAttempt')
            .catch(() => undefined)
            .finally(() => {
              if (alive.current) setRunning(false);
            });
        }}
      >
        {t(running ? 'connection.candidate.cancelling' : 'connection.candidate.cancel')}
      </Button>
    </div>
  );
}
