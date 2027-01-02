import { useCallback, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronDown, ChevronRight, LockKeyhole, Plus, X } from 'lucide-react';

import { Avatar } from '@/design-system/primitives/Avatar';
import { Button } from '@/design-system/primitives/Button';
import {
  Dialog, DialogClose, DialogOverlay, DialogPortal, DialogSurface, DialogTitle,
} from '@/design-system/primitives/Dialog';
import { useTranslation } from '@/hooks/i18n';

import './attachmentViewer.css';
import './subThreads.css';

// Detached inspection only. No command, grant or parent history belongs here.
export interface Discussion {
  readonly child: string;
  readonly phase: 'opening' | 'follow_up' | 'summary' | 'finished' | 'unresolved' | 'stopped';
  readonly version: number;
  readonly question: string;
  readonly lead: string;
  readonly invitees: readonly string[];
  readonly replies: readonly (readonly [id: string, author: string, text: string])[];
  readonly count: number;
  readonly summary: readonly [
    result: 'resolved' | 'unresolved' | 'disagreement',
    takeaway: string,
    support: readonly string[],
    issues: readonly string[],
  ] | null;
  readonly reason: string;
}

const focusRing = 'focus-visible:outline-accent-text focus-visible:outline-2 focus-visible:outline-offset-2';
const jump = 'discussion-jump text-accent-text inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-sm px-0.75 py-1.25 leading-4.5 font-semibold lg:hidden ' + focusRing;

// Keep both panes mounted. On narrow screens only the stack moves, never
// the document, transcript, composer or app bar.
export function DiscussionPanes({ crumb, children, rail }: {
  crumb: ReactNode;
  children: (navigation: ReactNode) => ReactNode;
  rail: ReactNode;
}) {
  const { t } = useTranslation();
  const stack = useRef<HTMLDivElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  const details = useRef<HTMLButtonElement>(null);
  function showDetails() {
    const pane = stack.current;
    const button = back.current;
    if (!pane || !button?.parentElement) return;
    pane.scrollTop += button.parentElement.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    button.focus({ preventScroll: true });
  }
  function showConversation() {
    const pane = stack.current;
    if (!pane) return;
    pane.scrollTop = 0;
    const composer = pane.querySelector<HTMLTextAreaElement>('footer textarea');
    composer?.focus({ preventScroll: true });
    if (document.activeElement !== composer) details.current?.focus({ preventScroll: true });
  }

  return (
    <div ref={stack} data-thread-pane="" className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
      <div className="flex h-full min-h-0 min-w-0 shrink-0 flex-col lg:h-auto lg:flex-1">
        {children(
          <div className="-my-1.5 flex items-center justify-between gap-0.75 lg:my-0 lg:block">
            {crumb}
            <button type="button" ref={details} className={jump} onClick={showDetails}>
              {t('threads.view.detailsLink')} <ChevronDown strokeWidth={1.8} aria-hidden="true" size={14} />
            </button>
          </div>,
        )}
      </div>
      <aside
        data-thread-pane=""
        aria-label={t('threads.page.rail.aria')}
        className="border-t-border-default lg:border-l-border-default lg:w-rail-wide flex min-h-full w-full min-w-0 shrink-0 flex-col gap-4 border-t p-3.5 lg:min-h-0 lg:gap-5.5 lg:overflow-auto lg:border-t-0 lg:border-l lg:p-5"
      >
        <button type="button" ref={back} className={'text-body-sm self-start ' + jump} onClick={showConversation}>
          {t('threads.view.back')}
        </button>
        {rail}
      </aside>
    </div>
  );
}

// A keyed row can move behind the list or rail edge while its dialog is open.
// Reveal the focus ring from the inside out without moving the parent reader.
function focusDiscussion(target: HTMLElement) {
  target.focus({ preventScroll: true });
  const style = getComputedStyle(target);
  const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
  const panes = '.discussion-list, [data-thread-pane]';
  let pane = target.parentElement?.closest<HTMLElement>(panes);
  while (pane) {
    if (pane.scrollHeight > pane.clientHeight && getComputedStyle(pane).overflowY === 'auto') {
      const top = pane.getBoundingClientRect().top + pane.clientTop;
      const rect = target.getBoundingClientRect();
      const above = Math.floor(rect.top - ring - top);
      const below = Math.ceil(rect.bottom + ring - top - pane.clientHeight);
      if (above < 0 || rect.height + 2 * ring > pane.clientHeight) pane.scrollTop += above;
      else if (below > 0) pane.scrollTop += below;
    }
    pane = pane.parentElement?.closest<HTMLElement>(panes);
  }
}

// The supplying owner keeps this object stable for one uninterrupted offer.
// Inspection data alone never enables Stop.
type StopControl = {
  readonly version: number;
  readonly confirm: (child: string, version: number) => void;
};

type Views = readonly Discussion[] | 'loading' | 'error' | 'unavailable' | 'denied';

/**
 * Insert after Participants. The owner supplies only current, verified rows
 * for one uninterrupted scope. It must drop unverified rows, reject late
 * returns and unmount the section on scope change, even for the same child.
 */
export function SubThreads({ views, subject, setup, stops }: {
  views: Views;
  stops?: ReadonlyMap<string, StopControl>;
  subject: string;
  setup?: { source: SetupSource; latest: number };
}) {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  const restore = useCallback(() => {
    if (heading.current) focusDiscussion(heading.current);
  }, []);
  // Radix normally restores focus after unmount. If a row disappears with
  // its viewer, return to the section in this commit, before the next input.
  const active = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (active.current && !active.current.isConnected) {
      active.current = null;
      if (document.activeElement === document.body) restore();
    }
  });

  const rows = typeof views === 'string' ? [] : views;
  return (
    <section className="min-w-0 shrink-0">
      <h3 ref={heading} tabIndex={-1} className={'text-eyebrow text-text-secondary mb-2 uppercase ' + focusRing}>
        {t('threads.view.section')}{rows.length > 0 && <span className="font-medium"> ({rows.length})</span>}
      </h3>
      {setup && <SetupLauncher source={setup.source} latest={setup.latest} restore={restore} />}
      {views === 'loading' && <p role="status" className="text-body-sm text-text-muted">{t('threads.view.loading')}</p>}
      {views === 'error' && <p role="alert" className="text-body-sm text-feedback-danger">{t('threads.view.error')}</p>}
      {views === 'unavailable' && <p className="text-body-sm text-text-muted">{t('threads.view.unavailable')}</p>}
      {views === 'denied' && <p className="text-body-sm text-text-secondary leading-4.5">{t('threads.view.denied')}</p>}
      {rows.length > 0 && (
        <div
          onKeyDownCapture={event => {
            // A held key can outlive a dialog and land on another button.
            if (event.repeat && event.target instanceof HTMLButtonElement
              && (event.key === 'Enter' || event.key === ' ')) event.preventDefault();
          }}
          className="-mx-1 mt-1 -mb-1 flex flex-col gap-1.5 p-1 discussion-list md:max-h-73.5 md:overflow-auto any-pointer-coarse:max-h-none any-pointer-coarse:overflow-visible" aria-live="polite">
          {rows.map(row => (
            <DiscussionRow key={row.child} incoming={row} control={stops?.get(row.child)} active={active} subject={subject} restore={restore} />
          ))}
        </div>
      )}
    </section>
  );
}

type RowProps = {
  incoming: Discussion;
  control?: StopControl;
  active: { current: HTMLButtonElement | null };
  subject: string;
  restore: () => void;
};

function DiscussionRow({ incoming, control, active, subject, restore }: RowProps) {
  const { t } = useTranslation();
  // A version orders updates only while this keyed row is present. A
  // committed result and a stopped prefix are both final.
  const [row, setRow] = useState(incoming);
  const stopped = row.phase === 'stopped';
  const finished = row.phase === 'finished' || row.phase === 'unresolved';
  if (!stopped && !finished && incoming.version > row.version) setRow(incoming);

  const [consumed, setConsumed] = useState<StopControl>();
  const stop = !finished && !stopped && control && control !== consumed
    && Number.isSafeInteger(row.version) && control.version === row.version ? control : undefined;

  const [open, setVisible] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  function setOpen(next: boolean) {
    active.current = next ? opener.current : null;
    setVisible(next);
  }
  const position = useRef<number | null>(null); // null follows the end
  useLayoutEffect(() => {
    const button = opener.current;
    return () => {
      if (button && button === document.activeElement) restore();
      position.current = null;
    };
  }, [restore]);

  const state = stopped ? t('threads.view.stopped') : finished ? t('threads.view.done')
    : row.phase === 'summary' ? t('threads.view.summarizing') : t('threads.view.discussing');
  const status = [state, t('threads.view.count', { count: row.count })].join(' · ');
  const label = row.summary?.[0] === 'resolved' ? t('threads.view.takeaway')
    : row.summary?.[0] === 'disagreement' ? t('threads.view.disagreement') : t('threads.view.unresolved');
  const outcome = stopped ? t('threads.view.partial') : row.summary ? [label, row.summary[1]].join(' · ')
    : row.reason ? [label, t('threads.view.summaryFailed')].join(' · ') : '';
  const name = [row.question, status, outcome].filter(Boolean).join(' · ');

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <button
        type="button"
        ref={opener}
        title={name}
        aria-label={name}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        className={'text-caption border-border-default text-text-secondary grid w-full shrink-0 items-center gap-x-1 gap-y-0.5 rounded-sm border px-2.25 py-2 text-left ' + focusRing}
      >
        <strong className="text-body-sm text-text-primary line-clamp-2 leading-4.5 font-semibold wrap-anywhere">{row.question}</strong>
        <ChevronRight strokeWidth={1.8} size={14} aria-hidden="true" />
        <span className={'col-span-2 tabular-nums ' + (finished || stopped ? '' : 'text-accent-text font-semibold')}>{status}</span>
        {outcome && <span className="text-text-primary col-span-2 mt-0.5 wrap-anywhere">{outcome}</span>}
      </button>
      {open && (
        <DiscussionViewer
          row={row}
          stop={stop}
          consume={setConsumed}
          subject={subject}
          status={status}
          label={label}
          notice={stopped || row.reason ? outcome : ''}
          position={position}
          restore={() => {
            if (document.activeElement !== document.body) return;
            if (opener.current?.isConnected) focusDiscussion(opener.current);
            else restore();
          }}
        />
      )}
    </Dialog>
  );
}

function DiscussionViewer({ row, stop, consume, subject, status, label, notice, position, restore }: {
  row: Discussion;
  stop?: StopControl;
  consume: (control: StopControl) => void;
  subject: string;
  status: string;
  label: string;
  notice: string;
  position: { current: number | null };
  restore: () => void;
}) {
  const { t, locale } = useTranslation();
  const factsId = useId();
  const hide = useRef<HTMLButtonElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  // Give each uninterrupted offer its own native button. A held Space or
  // pointer press must not finish on a replacement, even at the same version.
  const [opening, setOpening] = useState({ stop, key: 0 });
  if (opening.stop !== stop) setOpening({ stop, key: opening.key + 1 });

  const [prompt, setPrompt] = useState<StopControl>();
  // Discard the old choice in the accepting render, even for an identical
  // transcript. A later offer cannot restore a dismissed confirmation.
  if (prompt && prompt !== stop) setPrompt(undefined);

  const previous = useRef(prompt);
  const offered = useRef(stop);
  useLayoutEffect(() => {
    if (previous.current && !prompt) {
      const target = previous.current === stop ? trigger : hide;
      target.current?.focus({ preventScroll: true });
    } else if (offered.current && offered.current !== stop && document.activeElement === document.body) {
      hide.current?.focus({ preventScroll: true });
    }
    previous.current = prompt;
    offered.current = stop;
  }, [prompt, stop]);

  const feed = useRef<HTMLElement>(null);
  const [details, setDetails] = useState(false);
  const [behind, setBehind] = useState(position.current !== null);

  const remember = useCallback((el: HTMLElement) => {
    const away = el.scrollHeight - el.clientHeight - el.scrollTop >= 2;
    position.current = away ? el.scrollTop : null;
    setBehind(away);
  }, [position]);

  const restorePosition = useCallback(() => {
    const el = feed.current;
    if (!el) return;
    el.scrollTop = position.current ?? el.scrollHeight;
    remember(el);
  }, [position, remember]);

  // The portal mounts after the first render. On subsequent updates preserve
  // the top of the unchanged prefix, including when a summary arrives.
  // Stop can arrive separately and change the height of a wrapping header.
  const showStop = !!stop;
  useLayoutEffect(restorePosition, [restorePosition, row, details, locale, showStop]);

  const summary = row.summary;
  const citations = summary?.[2].map(id => {
    const index = row.replies.findIndex(([reply]) => reply === id);
    return index >= 0 ? '#' + (index + 2) : null;
  }).filter(Boolean);

  return (
    <DialogPortal>
      <DialogOverlay className="motion-reduce:animate-none" />
      <DialogSurface
        aria-modal="true"
        aria-describedby={undefined}
        onOpenAutoFocus={event => {
          event.preventDefault();
          hide.current?.focus({ preventScroll: true });
          restorePosition();
        }}
        onCloseAutoFocus={event => {
          event.preventDefault();
          restore();
        }}
        className="discussion-view attachment-viewer bg-surface-overlay text-text-primary text-body sm:border-border-default overflow-hidden wrap-anywhere shadow-pasture-lg sm:rounded-lg sm:border"
      >
        <header className="border-b-border-default shrink-0 overflow-auto border-b pt-2.25 pr-2.5 pb-2 pl-3.5 sm:pt-3 sm:pr-3 sm:pb-2.5 sm:pl-5">
          <div className="attachment-viewer-header">
            <DialogTitle data-area="title" tabIndex={0} className={'text-body! overflow-auto font-semibold! whitespace-pre-wrap ' + focusRing}>
              {row.question}
            </DialogTitle>
            <div data-area="actions" className="flex gap-1">
              {stop && (
                <Button key={opening.key} type="button" ref={trigger} aria-haspopup="dialog" variant="secondary"
                  onTouchStartCapture={guardDetachedTap}
                  className={'discussion-stop text-danger min-h-11 gap-1.5! px-2.25! py-1.5! sm:px-3.5! sm:py-2! ' + stopFocus}
                  onClick={() => setPrompt(stop)}>
                  {t('threads.stop.open')}
                </Button>
              )}
              <DialogClose asChild>
                <Button
                  ref={hide}
                  type="button"
                  variant="ghost"
                  className="min-h-11 gap-1.5! px-2.25! py-1.5! focus-visible:outline-solid focus-visible:outline-accent-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:ring-0 focus-visible:ring-offset-0 sm:px-3.5! sm:py-2!"
                >
                  <X strokeWidth={1.8} size={16} aria-hidden="true" />{t('threads.view.hide')}
                </Button>
              </DialogClose>
            </div>
            <div data-area="meta" className="text-caption text-text-secondary flex min-w-0 flex-wrap items-start gap-x-1 gap-y-0 leading-4.5 max-sm:text-task-meta sm:items-center sm:gap-x-1.75">
              <span className="max-sm:w-full">{t('threads.view.kind')} · {subject}</span>
              <span aria-hidden="true" className="max-sm:hidden">·</span>
              <span role="status">{status}</span>
              <span aria-hidden="true" className="max-sm:hidden">·</span>
              <button
                type="button"
                aria-expanded={details}
                aria-controls={factsId}
                onClick={() => setDetails(!details)}
                className={'text-caption text-accent-text inline-flex min-h-6.5 items-center gap-1.5 rounded-sm px-1 py-0.75 leading-5 font-semibold max-sm:my-0! max-sm:min-h-4.5! max-sm:p-px ' + focusRing}
              >
                {t('threads.view.details')}<ChevronDown strokeWidth={1.8} size={13} aria-hidden="true" className={details ? 'rotate-180' : ''} />
              </button>
            </div>
          </div>
        </header>
        <section id={factsId} hidden={!details} className="border-b-border-default text-body-sm leading-5.5 discussion-facts shrink-0 overflow-auto border-b px-5 py-3">
          <p>{t('threads.view.lead')} <b>{row.lead}</b> · {row.invitees.join(' · ')}</p>
          {!!citations?.length && <p>{t('threads.view.support')} {citations.join(' · ')}</p>}
        </section>
        <section
          aria-label={t('threads.view.transcript')}
          tabIndex={0}
          ref={feed}
          onScroll={event => remember(event.currentTarget)}
          className="bg-surface-sunken min-h-0 flex-1 overflow-auto overscroll-contain px-3.5 pb-5 discussion-feed focus-visible:outline-accent-text focus-visible:outline-2 focus-visible:-outline-offset-3 sm:px-7 sm:pt-1.75 sm:pb-7"
        >
          <div className="mx-auto w-full max-w-3xl min-w-0">
            <Turn ordinal={1} author={row.lead} body={row.question} label={t('threads.view.question')} />
            {row.replies.map(([id, author, body], i) => (
              <Turn key={id} ordinal={i + 2} author={author} body={body} />
            ))}
            {summary && (
              <Turn
                ordinal={row.count + 2}
                author={row.lead}
                body={summary[1]}
                label={summary[0] === 'resolved' ? t('threads.view.summary') : [t('threads.view.summary'), label].join(' · ')}
                issues={summary[3]}
              />
            )}
            {notice && <p className="text-body-sm border-t-border-default text-text-secondary mt-6 border-t py-4.5 text-center">{notice}</p>}
          </div>
        </section>
        <footer className="text-caption border-t-border-default text-text-secondary flex min-h-13 shrink-0 items-center justify-end gap-2.5 border-t px-3 py-0.75 text-right font-medium leading-4 max-sm:text-task-meta sm:min-h-11 sm:px-5">
          {behind ? (
            <button
              type="button"
              className={'text-caption text-accent-text inline-flex min-h-11 items-center gap-1.5 rounded-sm px-2.25 py-1.25 leading-5 font-semibold sm:min-h-8.5 ' + focusRing}
              onClick={() => {
                const el = feed.current;
                if (el) {
                  el.scrollTop = el.scrollHeight;
                  el.focus({ preventScroll: true });
                }
              }}
            >
              {t('threads.view.latest')}<ChevronDown strokeWidth={1.8} size={15} aria-hidden="true" />
            </button>
          ) : <span>{summary ? t('threads.view.included') : notice || t('threads.view.running')}</span>}
        </footer>
        {prompt && (
          <StopConfirmation
            cancel={() => setPrompt(undefined)}
            confirm={() => {
              consume(prompt);
              prompt.confirm(row.child, prompt.version);
            }}
          />
        )}
      </DialogSurface>
    </DialogPortal>
  );
}

const stopFocus = 'transition-none focus-visible:outline-solid focus-visible:outline-accent-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:ring-0 focus-visible:ring-offset-0';

// A compatibility click can land on whatever replaced a tapped control.
// Touchend still goes to the original target, even after it was detached.
function guardDetachedTap(event: React.TouchEvent) {
  const target = event.target;
  if (!(target instanceof Element)) return;
  const finish = (end: Event) => {
    target.removeEventListener('touchend', finish);
    target.removeEventListener('touchcancel', finish);
    if (!target.isConnected) end.preventDefault();
  };
  target.addEventListener('touchend', finish, { passive: false });
  target.addEventListener('touchcancel', finish);
}

function StopConfirmation({ cancel, confirm }: { cancel: () => void; confirm: () => void }) {
  const { t } = useTranslation();
  const warning = useId();
  const accepted = useRef(false);
  const keep = useRef<HTMLButtonElement>(null);
  const action = 'min-h-11 gap-1.5! px-2.5! py-1.5! sm:min-h-9.5 sm:px-3.5! sm:py-2! ' + stopFocus;

  return (
    <Dialog open onOpenChange={open => { if (!open) cancel(); }}>
      <DialogPortal>
        <DialogOverlay className="motion-reduce:animate-none" />
        <DialogSurface aria-modal="true" aria-describedby={warning}
          className="discussion-confirm bg-surface-overlay text-text-primary border-border-default text-body fixed inset-0 z-50 m-auto flex h-fit max-w-lg flex-col overflow-hidden rounded-lg border font-sans wrap-anywhere"
          onOpenAutoFocus={event => { event.preventDefault(); keep.current?.focus({ preventScroll: true }); }}
          onCloseAutoFocus={event => event.preventDefault()}
          onTouchStartCapture={guardDetachedTap}
          onKeyDown={event => event.stopPropagation()}>
          <header className="flex shrink-0 items-center justify-between gap-2 pt-2.5 pr-2 pb-2 pl-4 sm:pt-4 sm:pr-3 sm:pb-2.5 sm:pl-6">
            <DialogTitle className="font-sans text-base leading-6 font-semibold tracking-normal">{t('threads.stop.title')}</DialogTitle>
            <DialogClose asChild>
              <Button type="button" variant="ghost" aria-label={t('common.close')} className={'size-9 min-h-9.5 gap-1.5! p-1.5! ' + stopFocus}>
                <X className="size-4.25!" strokeWidth={1.8} aria-hidden="true" />
              </Button>
            </DialogClose>
          </header>
          <section id={warning} className="min-h-0 overflow-auto overscroll-contain px-4 pb-3.5 sm:px-6 sm:pb-5">
            {t('threads.stop.warning')}
          </section>
          <footer className="shrink-0 px-4 pb-4 sm:px-6 sm:pb-5.5">
            <div className="flex flex-wrap justify-end gap-1 sm:gap-2">
              <DialogClose asChild>
                <Button ref={keep} type="button" variant="secondary" className={'discussion-keep ' + action}>{t('threads.stop.keep')}</Button>
              </DialogClose>
              <Button type="button" variant="destructive" className={action} onClick={() => {
                if (accepted.current) return;
                accepted.current = true;
                confirm();
              }}>{t('threads.stop.confirm')}</Button>
            </div>
          </footer>
        </DialogSurface>
      </DialogPortal>
    </Dialog>
  );
}

// Same layout as MessageBubble, but inspection supplies plain text and no time.
// Keep the authored whitespace and never interpret links, mentions or HTML.
function Turn({ ordinal, author, body, label, issues }: {
  ordinal: number;
  author: string;
  body: string;
  label?: string;
  issues?: readonly string[];
}) {
  const initials = author.split('_').map(word => word[0]).join('').slice(0, 2).toUpperCase();
  return (
    <div className="mt-4.5 flex min-w-0 gap-3">
      <Avatar initials={initials} tone="worker" size="md" />
      <article className="min-w-0 flex-1">
        <header className="text-caption text-text-secondary mb-1.25 flex min-w-0 items-baseline gap-1.5 sm:gap-2">
          <span className="text-body-sm text-text-primary min-w-0 font-semibold">{author}</span>
          <span className="text-mono-sm shrink-0 font-mono tabular-nums">#{ordinal}</span>
        </header>
        <div className="bg-surface-raised border-border-default shadow-pasture-sm text-body max-w-prose rounded-lg rounded-tl-sm border px-4 py-3">
          {label && <b className="text-accent-text text-caption mb-1 block leading-5.5 font-semibold">{label}</b>}
          <div className="gl-prose whitespace-pre-wrap">
            <p>{body}</p>
            {issues?.map((issue, i) => <p key={i}>{issue}</p>)}
          </div>
        </div>
      </article>
    </div>
  );
}

// Private presentation of already verified, immutable inputs. The owner
// removes setup on loss and unmounts SubThreads on a scope change. Receivers
// are local to a single preparation or selection, never wire credentials.
type Receive<T> = (value: T | null) => boolean;
type Row = [seq: number, speaker: string, text: string];
type Part = { seq: number; speaker: string; offset: number; text: string };
type Page = { rows: readonly Part[]; next: string | null; end: boolean };
type Issuer = { readonly lead: Lead; readonly opened: number };
type Pages = readonly (readonly [issuer: Issuer, cursor: string | null, page: Page])[];
type Invitee = { readonly id: string; readonly name: string; readonly team: string };
type Lead = {
  readonly id: string;
  readonly name: string;
  readonly initials: string;
  readonly common: readonly Invitee[];
  readonly projection: { readonly cutoff: number; readonly rows: readonly (readonly [number, string, string])[] };
  // Bind before delivery, including when a new issuer replaces an old one.
  readonly observe: (begin: (issuer: Issuer) => Receive<Pages>) => () => void;
};
type Opening = readonly Lead[];

export interface SetupSource {
  readonly subscribe: (prepare: () => Receive<Opening>) => () => void;
  readonly fresh: (receive: Receive<Opening>) => void;
}

const bytes = (value: string) => new TextEncoder().encode(value).length;
const identifier = (value: string) => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);
const scalar = (text: string) => !/[\uD800-\uDFFF]/u.test(text);

function validOpening(leads: Opening) {
  if (!Array.isArray(leads as unknown)) return false;
  return leads.length <= 128 && new Set(leads.map(l => l.id)).size === leads.length &&
    leads.every(({ id, name, common, projection }) =>
      identifier(id) && id !== 'founder' && name.trim() && common.length <= 128 &&
      common.every(person => identifier(person.id) && person.name.trim()) &&
      new Set(['founder', id, ...common.map(person => person.id)]).size === 2 + common.length &&
      projection.cutoff === leads[0].projection.cutoff && Number.isInteger(projection.cutoff) &&
      projection.cutoff >= 1 && projection.cutoff <= 4096 && projection.rows.length <= projection.cutoff);
}

// The projection is a comparison only. Render exclusively from a complete,
// ordered set of Pager results attributed to this selection's own issuer.
function assemble(review: Issuer, pages: Pages) {
  const { cutoff, rows: original } = review.lead.projection;
  if (!Number.isFinite(review.opened)) return null;
  const elapsed = performance.now() - review.opened;
  if (!(elapsed >= 0 && elapsed < 300000) || !pages.length || pages.length > 128) return null;
  const rows: Row[] = [];
  let cursor: string | null = null, body = 0, wire = 0, offset = 0;
  const seen = new Set<string>();
  for (const [index, [issuer, at, page]] of pages.entries()) {
    if (issuer !== review || at !== cursor || !page || !Array.isArray(page.rows)) return null;
    const size = bytes(JSON.stringify(page));
    wire += size;
    if (size > 65536 || wire > 8388608 ||
        page.rows.length > 200 || page.end !== (index === pages.length - 1) ||
        (page.end ? page.next !== null : !page.rows.length || typeof page.next !== 'string' ||
          page.next.length !== 32 || seen.has(page.next))) return null;
    cursor = page.next;
    if (cursor) seen.add(cursor);
    for (const part of page.rows) {
      if (!part) return null;
      const { seq, speaker, text } = part;
      if (!Number.isInteger(part.offset) || !identifier(speaker) || !Number.isInteger(seq) || seq < 1 || seq > cutoff ||
          typeof text !== 'string' || !text || !scalar(text)) return null;
      const last = rows.at(-1);
      if (last && seq === last[0]) {
        if (speaker !== last[1] || part.offset !== offset) return null;
        last[2] += text;
      } else {
        if (part.offset !== 0 || (last && seq < last[0])) return null;
        rows.push([seq, speaker, text]);
        offset = 0;
      }
      const n = bytes(text);
      offset += n;
      body += n;
      if (offset > 98304 || body > 1048576) return null;
    }
  }
  // Compare to supplied whole projection. Never render from it on failure.
  return performance.now() - review.opened < 300000 && rows.length === original.length &&
    rows.every(([n, who, text], i) => n === original[i][0] && who === original[i][1] && text === original[i][2])
    ? rows : null;
}

function SetupLauncher({ source, latest, restore }: {
  source: SetupSource; latest: number; restore: () => void;
}) {
  const { t } = useTranslation();
  const launch = useRef<HTMLButtonElement>(null);
  const queued = useRef<Opening | null>(null);
  const preparing = useRef<Receive<Opening> | null>(null);
  const waiting = useRef<Receive<Opening> | null>(null);
  const [current, show] = useState<{ owner: SetupSource; leads: Opening } | null>(null);
  if (current && current.owner !== source) show(null);

  useLayoutEffect(() => {
    const button = launch.current;
    let live = true;
    const disconnect = source.subscribe(() => {
      if (!live) return () => false;
      queued.current = null;
      const receive: Receive<Opening> = leads => {
        if (preparing.current !== receive) return false;
        preparing.current = null;
        if (!leads || !validOpening(leads)) return false;
        queued.current = leads;
        return true;
      };
      preparing.current = receive;
      return receive;
    });
    return () => {
      live = false;
      preparing.current = waiting.current = queued.current = null;
      disconnect();
      if (button && button === document.activeElement) restore();
    };
  }, [source, restore]);

  function open() {
    const leads = queued.current;
    preparing.current = waiting.current = queued.current = null;
    if (leads) {
      show({ owner: source, leads });
      return;
    }
    // A consumed slot is different from a verified list with no leads.
    const receive: Receive<Opening> = fresh => {
      if (waiting.current !== receive) return false;
      waiting.current = null;
      if (!fresh || !validOpening(fresh)) return false;
      show({ owner: source, leads: fresh });
      return true;
    };
    waiting.current = receive;
    source.fresh(receive);
  }

  function dismiss() {
    preparing.current = null;
    show(null);
  }

  const title = t('threads.setup.title');
  return (
    <Dialog open={!!current} onOpenChange={value => { if (!value) dismiss(); }}>
      <button ref={launch} type="button" aria-haspopup="dialog" onClick={open}
        onBlur={() => { waiting.current = null; }}
        className={'border-border-strong bg-surface-raised text-accent-text hover:bg-accent-soft flex min-h-11 w-full items-center gap-1.5 rounded-sm border px-2.5 py-1.5 text-caption leading-5 font-semibold md:min-h-8.5 ' + focusRing}>
        <Plus size={15} strokeWidth={1.8} aria-hidden="true" />{title}
      </button>
      {current && <SetupForm options={current.leads} latest={latest} title={title} restore={() => {
        if (launch.current?.isConnected) focusDiscussion(launch.current);
        else if (document.activeElement === document.body) restore();
      }} />}
    </Dialog>
  );
}

function SetupForm({ options, latest, title, restore }: {
  options: Opening; latest: number; title: string; restore: () => void;
}) {
  const { t } = useTranslation();
  const choice = useRef<HTMLSelectElement>(null);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const [selected, select] = useState<Lead | null>(options.length === 1 ? options[0] : null);
  const [question, edit] = useState('');
  const [invited, invite] = useState<string[]>([]);
  const [rows, preview] = useState<Row[] | null>(null);
  const issued = useRef(new WeakSet<Issuer>());

  useLayoutEffect(() => {
    if (!selected) return;
    let live = true;
    let pending: Receive<Pages> | null = null;
    const disconnect = selected.observe(issuer => {
      if (!live) return () => false;
      preview(null);
      pending = null;
      if (issuer.lead !== selected || issued.current.has(issuer)) return () => false;
      issued.current.add(issuer);
      const receive: Receive<Pages> = pages => {
        if (pending !== receive) return false;
        pending = null;
        const result = pages && assemble(issuer, pages);
        preview(result);
        return result !== null;
      };
      pending = receive;
      return receive;
    });
    return () => {
      live = false;
      pending = null;
      disconnect();
    };
  }, [selected]);

  function bind(lead: Lead | null) {
    preview(null);
    invite([]);
    select(lead);
  }

  const shared = selected?.common ?? options[0]?.common.filter(person =>
    options.every(l => l.common.some(other => other.id === person.id))) ?? [];
  const through = rows && selected?.projection.cutoff;
  const choose = t('threads.setup.chooseLead');
  const available = options.find(lead => lead.common.length);
  const hintId = useId();
  // Python str.strip() treats the four information separators as whitespace too.
  const nonblank = /[^\p{White_Space}\u001C-\u001F]/u.test(question);
  const tooLong = bytes(question) > 98304;
  const valid = nonblank && scalar(question) && !tooLong;
  const validation = tooLong ? t('threads.setup.shortenQuestion')
    : !shared.length ? ''
    : !valid ? t('threads.setup.enterQuestion')
    : !selected ? choose
    : !invited.length ? t('threads.setup.chooseInvitee') : '';
  const label = 'text-body-sm mb-1.25 block font-semibold leading-5';
  const field = 'border-border-strong bg-surface-raised text-text-primary focus:outline-accent-text block w-full rounded-sm border px-2.5 py-2 leading-5.5 focus:outline-2 focus:outline-offset-2';
  const note = 'text-text-secondary mt-1.75 text-caption leading-4.5';
  const action = 'min-h-11 gap-1.5! px-2.5! py-1.5! md:min-h-9.5 md:px-3.5! md:py-2!';
  return (
    <DialogPortal>
      <DialogOverlay className="motion-reduce:animate-none" />
      <DialogSurface aria-modal="true" aria-describedby={undefined}
        className="discussion-setup bg-surface-overlay text-text-primary border-border-default text-body fixed inset-0 z-50 m-auto flex h-fit max-w-lg flex-col overflow-hidden rounded-lg border font-sans wrap-anywhere"
        onOpenAutoFocus={e => { e.preventDefault(); (choice.current ?? fieldRef.current)?.focus({ preventScroll: true }); }}
        onCloseAutoFocus={e => { e.preventDefault(); restore(); }}
        onKeyDown={e => e.stopPropagation()}>
        <header className="flex shrink-0 items-center justify-between gap-2 pt-2.5 pr-2 pb-2 pl-4 md:pt-4 md:pr-3 md:pb-2.5 md:pl-6">
          <DialogTitle className="font-sans text-base leading-6 font-semibold tracking-normal">{title}</DialogTitle>
          <DialogClose asChild>
            <Button type="button" variant="ghost" aria-label={t('common.close')} className="size-9 min-h-9.5 gap-1.5! p-1.5!">
              <X className="size-4.25!" strokeWidth={1.8} aria-hidden="true" />
            </Button>
          </DialogClose>
        </header>
        <section className="min-h-0 overflow-auto overscroll-contain px-4 pb-3.5 md:px-6 md:pb-5">
          {options.length === 0 ? (
            <p className={note + ' first:mt-0'}>{t('threads.setup.noLead')}</p>
          ) : options.length === 1 ? (
            <div className="text-body-sm text-text-secondary flex items-center gap-1.5 leading-5.5">
              <Avatar size="sm" className="size-6! text-2xs!" initials={options[0].initials} />
              <b className="text-text-primary font-semibold">{options[0].name}</b>{t('threads.setup.leads')}
            </div>
          ) : <>
            <label className={label} htmlFor="main-lead">{t('threads.setup.lead')}</label>
            <select id="main-lead" ref={choice} required className={field} value={selected?.id ?? ''}
              aria-describedby={shared.length ? undefined : hintId}
              onChange={e => bind(options.find(l => l.id === e.target.value) ?? null)}>
              <option value="">{choose}</option>
              {options.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
            </select>
          </>}
          <label className={label + ' mt-4'} htmlFor="setup-question">{t('threads.setup.question')}</label>
          <textarea ref={fieldRef} id="setup-question" rows={2} required aria-invalid={!valid} value={question} onChange={e => edit(e.target.value)}
            className={field + ' max-h-52.5 min-h-15.5 resize-y text-base md:text-body'} />
          <fieldset className="mt-3.5 min-w-0">
            <legend className={label}>{t('threads.setup.invite')}</legend>
            {shared.map(({ id, name, team }) =>
              <label key={id} className="border-border-default text-body-sm flex min-h-11 cursor-pointer items-center gap-2.5 rounded-sm border px-2.5 py-1.5 leading-5 md:min-h-9.5">
                <input type="checkbox" className="accent-accent-default size-4 shrink-0 cursor-pointer" value={id}
                  checked={invited.includes(id)} disabled={!selected}
                  onChange={e => invite(e.target.checked ? [...invited, id] : invited.filter(x => x !== id))} />
                <span className="text-caption font-mono leading-4.5 font-medium">{name}</span>
                <small className="text-caption text-text-secondary ml-auto leading-5">{team}</small>
              </label>)}
            {!shared.length && <p id={hintId} className={note} aria-live="polite">
              {!available ? t('threads.setup.noInvitees')
                : selected ? t('threads.setup.switchLead', { lead: available.name })
                : t('threads.setup.chooseForInvitees')}
            </p>}
          </fieldset>
          <p className={note}>{t('threads.setup.audience')}</p>
          {rows && through && <div className="bg-surface-sunken border-border-default mt-4 rounded-md border px-3.5 py-3">
            <details className="group">
              <summary className={'text-accent-text text-body-sm flex cursor-pointer list-none items-center gap-1.5 leading-5 font-semibold ' + focusRing}>
                <LockKeyhole size={14} strokeWidth={1.8} className="shrink-0" aria-hidden="true" />
                {t('threads.setup.through', { through, count: rows.length })}
                <ChevronDown size={13} strokeWidth={1.8} aria-hidden="true" className="shrink-0 group-open:rotate-180" />
              </summary>
              <ol tabIndex={0} aria-label={t('threads.setup.shared')} className={'text-body-sm mt-2.5 max-h-39 overflow-auto overscroll-contain leading-5 select-text ' + focusRing}>
                {rows.map(([n, who, text]) => <li key={n} className="border-t-border-default border-t py-1.5 wrap-anywhere">
                  <b className="text-text-secondary block font-mono text-overline leading-4 font-medium">#{n} · {who}</b>
                  <span className="block whitespace-pre-wrap select-text">{text}</span>
                </li>)}
              </ol>
            </details>
            <p className={note}>{t('threads.setup.scope')}</p>
          </div>}
          {through != null && <p role="status" className="text-accent-text mt-1.75 text-caption leading-4.5 font-medium empty:mt-0">
            {latest > through ? t('threads.setup.arrival', { latest }) : ''}
          </p>}
        </section>
        <footer className="shrink-0 px-4 pb-4 md:px-6 md:pb-5.5">
          <div role="alert" className={validation ? 'text-body-sm text-danger mb-2 font-medium' : undefined}>
            {validation}
          </div>
          <div className="flex flex-wrap justify-end gap-1 md:gap-2">
            <DialogClose asChild>
              <Button type="button" variant="ghost" className={action}>{t('common.cancel')}</Button>
            </DialogClose>
            <Button type="button" className={action}
              disabled={!rows || !valid || !invited.length || !invited.every(id => selected?.common.some(person => person.id === id))}>
              {t('threads.setup.start')}
            </Button>
          </div>
        </footer>
      </DialogSurface>
    </DialogPortal>
  );
}
