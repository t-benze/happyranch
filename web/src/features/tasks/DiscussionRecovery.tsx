/**
 * THR-441 slice 4: receipt recovery for stored discussion sends, shown on
 * task detail (whatever the tree's link state) and inside the composer.
 *
 * Each stored command is resolved only by reading ITS receipt, never by the
 * task's link (another tab's send may have won) and never by resending. All
 * panels share one resolution per command (discussionStore), so a command is
 * looked up once per tab. A resolution only changes what these panels show:
 * a committed receipt is reported in place with its thread link; it never
 * closes a composer, discards its text or navigates. A proven-absent command
 * offers an action only after a fresh read of the task's destination.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { useTaskDiscussion } from '@/hooks/tasks';
import { useThreadRoutes } from '@/hooks/threads';
import { useTranslation } from '@/hooks/i18n';
import type { TaskDiscussion } from '@/lib/api/types';
import {
  clearPendingDiscussion,
  clearRefusedDiscussionDraft,
  dismissDeliveredDiscussion,
  resolveDiscussion,
  showDiscussion,
  useDeliveredDiscussions,
  useDiscussionResolution,
  usePendingDiscussions,
  useRefusedDiscussionDrafts,
  type DiscussionScope,
  type PendingDiscussionSend,
  type RefusedDiscussionDraft,
} from './discussionStore';

interface Props {
  /** Target, org and step whose stored commands are shown. */
  scope: DiscussionScope;
  records: PendingDiscussionSend[];
  /**
   * Offered for a proven-undelivered draft when a fresh read shows the tree
   * still unlinked. The stored draft is kept until a new send replaces it.
   */
  onEdit?: (record: PendingDiscussionSend) => void;
  /**
   * The page's current read of this step on this target: its discussion
   * projection, or `null` while that read is failing. It is never older than
   * a draft's own destination read (which writes the same cache), and a
   * linked tree never becomes unlinked, so a winner here is final and a
   * failing read offers no Edit and send.
   */
  latest?: { discussion: TaskDiscussion | null | undefined } | null;
  /**
   * The step's kept refused-send drafts, each with its own identity (task
   * detail only; the composer shows its own restored-draft notice).
   * `onEditDraft` reopens the composer with that one draft, which requires a
   * fresh preview and an explicit click.
   */
  drafts?: RefusedDiscussionDraft[];
  onEditDraft?: (draft: RefusedDiscussionDraft) => void;
}

export function DiscussionRecovery({ scope, records, onEdit, latest, drafts = [], onEditDraft }: Props): JSX.Element | null {
  const { t, render } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const delivered = useDeliveredDiscussions(scope.target, scope.slug, scope.taskId);

  if (records.length === 0 && delivered.length === 0 && drafts.length === 0) return null;
  return (
    <section
      aria-label={t('tasks.discuss.recovery.heading')}
      className="border-border-default bg-surface-raised flex min-w-0 flex-col gap-3 rounded-md border p-3 text-sm"
    >
      <h3 className="text-text-primary font-semibold">{t('tasks.discuss.recovery.heading')}</h3>
      {delivered.map((d) => (
        <div key={d.id} role="status" className="flex min-w-0 flex-col gap-2">
          <p className="text-text-primary break-words">
            {render('tasks.discuss.recovery.delivered', {
              thread: <Link className="whitespace-nowrap underline" to={threadRoutes.detail(d.threadId)}>{d.threadId}</Link>,
            })}
          </p>
          <QuestionText text={d.question} />
          <Button type="button" size="sm" variant="ghost" className="self-start" onClick={() => dismissDeliveredDiscussion(d.id)}>
            {t('common.dismiss')}
          </Button>
        </div>
      ))}
      {records.map((record) => (
        <RecoveryItem key={record.command.request_key} record={record} onEdit={onEdit} latest={latest} />
      ))}
      {drafts.map((draft) => (
        <RefusedDraftItem key={draft.id} draft={draft} onEdit={onEditDraft ? () => onEditDraft(draft) : undefined} latest={latest} />
      ))}
    </section>
  );
}

/**
 * A send the daemon refused (403, or 409 after a valid preview). Its text is
 * kept as an unsent draft: no command, no receipt, nothing to resolve. Edit
 * reopens the composer only while the page's current read shows the tree
 * unlinked; otherwise the text can be copied or discarded.
 */
function RefusedDraftItem({ draft, onEdit, latest }: {
  draft: RefusedDiscussionDraft;
  onEdit?: () => void;
  latest?: Props['latest'];
}): JSX.Element {
  const { t, render } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const [copied, setCopied] = useState(false);
  const aliveRef = useRef(true);
  useEffect(() => () => { aliveRef.current = false; }, []);
  const discussion = latest?.discussion;
  const winner = discussion && (discussion.kind === 'native' || discussion.kind === 'manual') && discussion.thread_id ? discussion.thread_id : null;
  const editable = !winner && discussion?.kind === 'none';
  const box = 'border-border-default flex min-w-0 flex-col gap-2 border-t pt-3 first-of-type:border-t-0 first-of-type:pt-0';
  return (
    <div role="status" className={box}>
      <p className="text-text-primary font-medium">{t('tasks.discuss.draft.title')}</p>
      {winner ? (
        <p className="text-text-secondary break-words">
          {render('tasks.discuss.recovery.winner', {
            thread: <Link className="whitespace-nowrap underline" to={threadRoutes.detail(winner)}>{winner}</Link>,
          })}
        </p>
      ) : (
        <p className="text-text-secondary break-words">{editable ? t('tasks.discuss.recovery.undeliveredBody') : t('tasks.discuss.draft.body')}</p>
      )}
      <QuestionText text={draft.form.question} />
      <div className="flex flex-wrap gap-2">
        {editable && onEdit && (
          <Button type="button" size="sm" variant="outline" onClick={onEdit}>{t('tasks.discuss.recovery.edit')}</Button>
        )}
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => {
            void navigator.clipboard?.writeText(draft.form.question).then(() => { if (aliveRef.current) setCopied(true); }, () => undefined);
          }}
        >
          {copied ? t('tasks.discuss.recovery.copied') : t('tasks.discuss.recovery.copy')}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => clearRefusedDiscussionDraft(draft.scope, draft.id)}>{t('tasks.discuss.recovery.discard')}</Button>
      </div>
    </div>
  );
}

function QuestionText({ text }: { text: string }): JSX.Element {
  return <p className="text-text-primary bg-surface-sunken rounded-sm p-2 break-words whitespace-pre-wrap">{text}</p>;
}

function RecoveryItem({ record, onEdit, latest }: {
  record: PendingDiscussionSend;
  onEdit?: (record: PendingDiscussionSend) => void;
  latest?: Props['latest'];
}): JSX.Element {
  const { t, render, locale } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const actions = useTaskDiscussion(record.scope.taskId);
  const resolution = useDiscussionResolution(record);
  const [copied, setCopied] = useState(false);
  const aliveRef = useRef(true);
  useEffect(() => () => { aliveRef.current = false; }, []);

  const key = record.command.request_key;
  const check = useCallback((auto: boolean) => { void resolveDiscussion(record, actions, auto); }, [record, actions]);

  // At most one automatic resolution per stored command per tab, shared by
  // every panel showing it; never a resend.
  useEffect(() => {
    check(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [record.undelivered]);

  // A settled draft shown again re-reads its destination (shared per tab).
  useEffect(() => showDiscussion(record, actions),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []);

  // A record stored as undelivered never shows as an unconfirmed send.
  const stale = record.undelivered && (resolution?.state === 'checking' || resolution?.state === 'uncertain');
  const state = !resolution || stale ? (record.undelivered ? 'reconciling' : 'checking') : resolution.state;
  const until = Number(key.split('.')[0]) * 1000;
  const time = Number.isFinite(until)
    ? new Date(until).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })
    : null;
  const box = 'border-border-default flex min-w-0 flex-col gap-2 border-t pt-3 first-of-type:border-t-0 first-of-type:pt-0';

  if (state === 'undelivered' || state === 'reconciling') {
    const discussion = resolution?.state === 'undelivered' ? resolution.discussion : null;
    const linked = (d: TaskDiscussion | null | undefined) => d && (d.kind === 'native' || d.kind === 'manual') && d.thread_id ? d.thread_id : null;
    const winner = linked(latest?.discussion) ?? linked(discussion);
    // Edit and send only while every current read agrees the tree is unlinked.
    const editable = state === 'undelivered' && !winner && discussion?.kind === 'none'
      && latest !== null && latest?.discussion?.kind !== 'unavailable';
    const unknown = state === 'undelivered' && !winner && !editable;
    const discard = () => clearPendingDiscussion(record.scope, key);
    return (
      <div role="status" className={box}>
        <p className="text-text-primary font-medium">{t('tasks.discuss.recovery.undelivered')}</p>
        {state === 'reconciling' ? (
          <p className="text-text-secondary">{t('tasks.discuss.uncertain.checking')}</p>
        ) : winner ? (
          <p className="text-text-secondary break-words">
            {render('tasks.discuss.recovery.winner', {
              thread: <Link className="whitespace-nowrap underline" to={threadRoutes.detail(winner)}>{winner}</Link>,
            })}
          </p>
        ) : editable ? (
          <p className="text-text-secondary break-words">{t('tasks.discuss.recovery.undeliveredBody')}</p>
        ) : (
          <p className="text-text-secondary break-words">{t('tasks.discuss.recovery.destinationUnknown')}</p>
        )}
        <QuestionText text={record.form.question} />
        <div className="flex flex-wrap gap-2">
          {editable && onEdit && (
            <Button type="button" size="sm" variant="outline" onClick={() => onEdit(record)}>
              {t('tasks.discuss.recovery.edit')}
            </Button>
          )}
          {unknown && (
            <Button type="button" size="sm" variant="outline" onClick={() => check(false)}>
              {t('tasks.discuss.uncertain.check')}
            </Button>
          )}
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => {
              void navigator.clipboard?.writeText(record.form.question).then(() => { if (aliveRef.current) setCopied(true); }, () => undefined);
            }}
          >
            {copied ? t('tasks.discuss.recovery.copied') : t('tasks.discuss.recovery.copy')}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={discard}>{t('tasks.discuss.recovery.discard')}</Button>
        </div>
      </div>
    );
  }

  return (
    <div role="status" className={box}>
      <p className="text-text-primary font-medium">{t('tasks.discuss.uncertain.title')}</p>
      <p className="text-text-secondary">{t('tasks.discuss.uncertain.body')}</p>
      {state === 'uncertain' && time && (
        <p className="text-text-secondary text-xs">{t('tasks.discuss.uncertain.until', { time })}</p>
      )}
      <QuestionText text={record.form.question} />
      <Button type="button" size="sm" variant="outline" className="self-start" onClick={() => check(false)} loading={state === 'checking'} disabled={state === 'checking'}>
        {state === 'checking' ? t('tasks.discuss.uncertain.checking') : t('tasks.discuss.uncertain.check')}
      </Button>
    </div>
  );
}

/**
 * Tasks list: stored discussion commands for the current target and org,
 * each linking to its step's detail page. Unconfirmed sends (receipt not yet
 * known) and saved drafts (proven not sent) are counted separately, per
 * command. Shown whatever the row's link state, so nothing is stranded.
 */
export function PendingDiscussionNotice({ target, slug, detailHref }: {
  target: string | null;
  slug: string;
  detailHref: (taskId: string) => string;
}): JSX.Element | null {
  const { t } = useTranslation();
  const records = usePendingDiscussions(target, slug);
  const refused = useRefusedDiscussionDrafts(target, slug);
  const unconfirmed = records.filter((r) => !r.undelivered);
  // Saved drafts: proven-undelivered commands and refused-send drafts alike.
  const drafts: { scope: DiscussionScope }[] = [...records.filter((r) => r.undelivered), ...refused];
  if (records.length === 0 && refused.length === 0) return null;
  const group = (items: { scope: DiscussionScope }[], heading: string, aria: (task: string) => string) => {
    const taskIds = [...new Set(items.map((r) => r.scope.taskId))];
    return (
      <div className="flex min-w-0 flex-col gap-2">
        <p className="text-text-primary font-medium">{heading}</p>
        <ul className="flex flex-wrap gap-x-4 gap-y-2">
          {taskIds.map((id) => (
            <li key={id}>
              <Link
                to={detailHref(id)}
                className="text-info focus-visible:ring-ring inline-flex min-h-11 items-center rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none sm:min-h-0"
                aria-label={aria(id)}
              >
                <span className="font-mono">{id}</span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    );
  };
  return (
    <div role="status" className="border-border-default bg-surface-raised mb-4 flex min-w-0 flex-col gap-3 rounded-md border p-3 text-sm">
      {unconfirmed.length > 0 && group(
        unconfirmed,
        t('tasks.discuss.recovery.listHeading', { count: unconfirmed.length }),
        (task) => t('tasks.discuss.recovery.checkTaskAria', { task }),
      )}
      {drafts.length > 0 && group(
        drafts,
        t('tasks.discuss.recovery.listDrafts', { count: drafts.length }),
        (task) => t('tasks.discuss.recovery.openDraftAria', { task }),
      )}
    </div>
  );
}
