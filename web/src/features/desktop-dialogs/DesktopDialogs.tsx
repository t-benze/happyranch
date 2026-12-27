/**
 * In desktop Main the native v2 entry names remain "settings" and
 * "connection". Settings uses the same routes as the browser. Connection
 * alone owns a modal, its focus trap and return target.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Dialog, DialogContent } from '@/design-system/primitives/Dialog';
import { features } from '@/config/features';
import { useTranslation } from '@/hooks/i18n';
import {
  CLOSED,
  applyOpenRequest,
  dialogLinkTarget,
  nativeDialogRequest,
  parseDialogRequested,
  settingsRequestFromPath,
  type DesktopDialogRequest,
  type DesktopDialogState,
} from './dialogModel';
import { isDesktopShell } from './desktopShell';
import { OpenConnectionProvider, type OpenConnection } from '@/shared/connection/openConnection';
import { orgOfPath, useOwnerGate } from '@/shared/owners';

/** Id of the Main content landmark: the focus-return fallback. */
export const MAIN_CONTENT_ID = 'happyranch-main-content';

export interface DesktopDialogsApi {
  openDesktopDialog: (request: DesktopDialogRequest, invoker?: HTMLElement | null) => void;
  requestDesktopDialogClose: (options?: { navigateTo?: string }) => void;
}

/** `window.happyranchConnection` as far as this host uses it (`on` only). */
interface DialogEventFacade {
  on?: (event: string, handler: (data: string) => void) => unknown;
}

/** What the host gives the Connection dialog body it is composed with (S6-W3). */
export interface DesktopConnectionBodySlot {
  headingRef: RefObject<HTMLHeadingElement>;
  onOpenSettings: () => void;
}

const DesktopDialogsContext = createContext<DesktopDialogsApi | null>(null);

export function useDesktopDialogs(): DesktopDialogsApi {
  const value = useContext(DesktopDialogsContext);
  if (!value) throw new Error('useDesktopDialogs must be used inside <DesktopDialogsProvider>');
  return value;
}

function restoreFocus(target: HTMLElement | null): void {
  if (target && target.isConnected) {
    target.focus();
    return;
  }
  const recoveryControl = document.querySelector<HTMLElement>('[data-native-recovery] button');
  if (recoveryControl) {
    recoveryControl.focus();
    return;
  }
  document.getElementById(MAIN_CONTENT_ID)?.focus();
}

export function DesktopDialogsProvider({
  children,
  renderConnectionBody,
}: {
  children: ReactNode;
  renderConnectionBody: (slot: DesktopConnectionBodySlot) => ReactNode;
}): JSX.Element {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const isOpen = useRef(false);
  const openingSettings = useRef(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const returnTarget = useRef<HTMLElement | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const current = useRef({ navigate, location });
  current.current = { navigate, location };
  const { requestOwnerTransition } = useOwnerGate();

  const openDesktopDialog = useCallback(
    (request: DesktopDialogRequest, invoker?: HTMLElement | null) => {
      const { location: page, navigate: go } = current.current;
      const selected = settingsRequestFromPath(page.pathname, features.task_attributes_ui ? ['task-attributes'] : []);
      const surface: DesktopDialogState = isOpen.current ? { dialog: 'connection' }
        : selected?.dialog === 'settings' && selected.section ? { dialog: 'settings', section: selected.section } : CLOSED;
      const next = applyOpenRequest(surface, request);
      if (next.dialog === 'settings') {
        // Only a direct repeat keeps the current URL (including query and
        // fragment). Coming from Connection is a fresh entry.
        requestOwnerTransition({
          effect: 'changePage',
          affects: () => false,
          proceed: () => {
            if (next === surface) {
              const selector = window.matchMedia('(width < 600px)').matches ? '#settings-heading' : '[data-settings-page] [aria-current="page"]';
              document.querySelector<HTMLElement>(selector)?.focus();
              return;
            }
            openingSettings.current = isOpen.current;
            isOpen.current = false;
            setOpen(false);
            const org = orgOfPath(page.pathname);
            go((org ? `/orgs/${org}` : '') + `/settings/${next.section}`);
          },
        });
        return;
      }
      requestOwnerTransition({
        effect: 'openConnection',
        affects: owner => owner.scope === 'settings',
        proceed: () => {
          if (isOpen.current) {
            headingRef.current?.focus();
            return;
          }
          returnTarget.current = invoker ?? null;
          isOpen.current = true;
          setOpen(true);
        },
      });
    },
    [requestOwnerTransition],
  );

  const requestDesktopDialogClose = useCallback<DesktopDialogsApi['requestDesktopDialogClose']>(
    (options) => {
      isOpen.current = false;
      setOpen(false);
      if (options?.navigateTo) {
        returnTarget.current = null;
        navigate(options.navigateTo);
      }
    }, [navigate],
  );

  // Native entry (bridge spec "v2 dialog request event"): exactly
  // {"schema":2,"dialog":"settings"|"connection"}; anything else is ignored.
  // No invoker: focus returns to the Main fallback. A shell without this
  // event (on() throws or is absent) simply has no native entry.
  useEffect(() => {
    if (!isDesktopShell()) return;
    const facade = (window as { happyranchConnection?: DialogEventFacade }).happyranchConnection;
    if (typeof facade?.on !== 'function') return;
    let unsubscribe: unknown;
    try {
      unsubscribe = facade.on('app.dialogRequested', (data) => {
        const dialog = parseDialogRequested(data);
        if (!dialog) return;
        openDesktopDialog(nativeDialogRequest(dialog, window.location.pathname), null);
      });
    } catch {
      return;
    }
    return () => {
      if (typeof unsubscribe === 'function') {
        try {
          (unsubscribe as () => void)();
        } catch {
          // Teardown of an already retired subscription.
        }
      }
    };
  }, [openDesktopDialog]);

  const value = useMemo(
    () => ({ openDesktopDialog, requestDesktopDialogClose }),
    [openDesktopDialog, requestDesktopDialogClose],
  );

  // THR-402 v1.1: Create agent's drawer-owned Connection menu hands off to
  // this same open request (desktop only; null in browser mode).
  const openConnection = useMemo<OpenConnection | null>(
    () => (isDesktopShell() ? (invoker) => openDesktopDialog({ dialog: 'connection' }, invoker) : null),
    [openDesktopDialog],
  );

  return (
    <DesktopDialogsContext.Provider value={value}>
      <OpenConnectionProvider value={openConnection}>{children}</OpenConnectionProvider>
      <Dialog open={open} onOpenChange={(shown) => { if (!shown) requestDesktopDialogClose(); }}>
        <DialogContent
          data-desktop-dialog="connection"
          closeLabel={t('desktopDialogs.close')}
          aria-describedby={undefined}
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            headingRef.current?.focus();
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (!openingSettings.current) restoreFocus(returnTarget.current);
            openingSettings.current = false;
          }}
          onClickCapture={(event) => {
            // In-app links leave Connection before navigating.
            const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
            if (!(link instanceof HTMLAnchorElement)) return;
            const path = dialogLinkTarget(
              { href: link.href, target: link.target, hasDownload: link.hasAttribute('download') },
              {
                button: event.button,
                modified: event.metaKey || event.ctrlKey || event.shiftKey || event.altKey,
              },
              window.location,
            );
            if (path === null) return;
            event.preventDefault();
            requestDesktopDialogClose({ navigateTo: path });
          }}
          onPointerDownOutside={(event) => event.preventDefault()}
          onInteractOutside={(event) => event.preventDefault()}
          className={
            // Compact (below md, e.g. 760x560 at 200%): fill the whole Main
            // content area. md and wider: a large centered dialog.
            'inset-0 top-0 left-0 flex h-dvh max-h-dvh w-full max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-none p-0 ' +
            'md:inset-auto md:top-1/2 md:left-1/2 md:h-[min(46rem,calc(100dvh-4rem))] md:max-h-[calc(100dvh-4rem)] md:w-[calc(100%-4rem)] md:max-w-5xl md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-lg ' +
            '[&>button:last-child]:top-3.5 [&>button:last-child]:right-3.5 [&>button:last-child]:p-1.5 [&>button:last-child]:opacity-100'
          }
        >
          {open && renderConnectionBody({
            headingRef,
            onOpenSettings: () => openDesktopDialog(nativeDialogRequest('settings', location.pathname)),
          })}
        </DialogContent>
      </Dialog>
    </DesktopDialogsContext.Provider>
  );
}
