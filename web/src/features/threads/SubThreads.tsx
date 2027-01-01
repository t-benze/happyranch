import { useCallback, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronDown, ChevronRight, X } from 'lucide-react';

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

type Views = readonly Discussion[] | 'loading' | 'error' | 'unavailable' | 'denied';

/**
 * Insert after Participants. The owner supplies only current, verified rows
 * for one uninterrupted scope. It must drop unverified rows, reject late
 * returns and unmount the section on scope change, even for the same child.
 */
export function SubThreads({ views, subject }: { views: Views; subject: string }) {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  const restore = useCallback(() => {
    if (heading.current) focusDiscussion(heading.current);
  }, []);
  const rows = typeof views === 'string' ? [] : views;
  return (
    <section className="min-w-0 shrink-0">
      <h3 ref={heading} tabIndex={-1} className={'text-eyebrow text-text-secondary mb-2 uppercase ' + focusRing}>
        {t('threads.view.section')}{rows.length > 0 && <span className="font-medium"> ({rows.length})</span>}
      </h3>
      {/* The sole launch position is reserved here for the authorized owner. */}
      {views === 'loading' && <p role="status" className="text-body-sm text-text-muted">{t('threads.view.loading')}</p>}
      {views === 'error' && <p role="alert" className="text-body-sm text-feedback-danger">{t('threads.view.error')}</p>}
      {views === 'unavailable' && <p className="text-body-sm text-text-muted">{t('threads.view.unavailable')}</p>}
      {views === 'denied' && <p className="text-body-sm text-text-secondary leading-4.5">{t('threads.view.denied')}</p>}
      {rows.length > 0 && (
        <div className="-mx-1 mt-1 -mb-1 flex flex-col gap-1.5 p-1 discussion-list md:max-h-73.5 md:overflow-auto any-pointer-coarse:max-h-none any-pointer-coarse:overflow-visible" aria-live="polite">
          {rows.map(row => (
            <DiscussionRow key={row.child} incoming={row} subject={subject} restore={restore} />
          ))}
        </div>
      )}
    </section>
  );
}

type RowProps = { incoming: Discussion; subject: string; restore: () => void };

function DiscussionRow({ incoming, subject, restore }: RowProps) {
  const { t } = useTranslation();
  // A version orders updates only while this keyed row is present. A
  // committed result and a stopped prefix are both final.
  const [row, setRow] = useState(incoming);
  const stopped = row.phase === 'stopped';
  const finished = row.phase === 'finished' || row.phase === 'unresolved';
  if (!stopped && !finished && incoming.version > row.version) setRow(incoming);

  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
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
          subject={subject}
          status={status}
          label={label}
          notice={stopped || row.reason ? outcome : ''}
          position={position}
          restore={() => {
            if (opener.current?.isConnected) focusDiscussion(opener.current);
            else if (document.activeElement === document.body) restore();
          }}
        />
      )}
    </Dialog>
  );
}

function DiscussionViewer({ row, subject, status, label, notice, position, restore }: {
  row: Discussion;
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
  useLayoutEffect(restorePosition, [restorePosition, row, details, locale]);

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
      </DialogSurface>
    </DialogPortal>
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
