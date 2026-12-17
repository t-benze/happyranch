/**
 * THR-441 slice 4: receipt recovery for stored discussion sends, shown on
 * task detail (whatever the tree's link state) and inside the composer.
 *
 * Each stored command is resolved only by reading ITS receipt, never by the
 * task's link (another tab's send may have won) and never by resending. A
 * result that arrives after the desktop target changed is ignored: the record
 * stays with its original target until that target is current again.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { useTaskDiscussion } from '@/hooks/tasks';
import { useThreadRoutes } from '@/hooks/threads';
import { useTranslation } from '@/hooks/i18n';
import { currentTargetIdentity } from '@/lib/native/target';
import {
  clearPendingDiscussion,
  usePendingDiscussions,
  writePendingDiscussion,
  type DiscussionFormDraft,
  type PendingDiscussionSend,
} from './discussionStore';

interface Props {
  records: PendingDiscussionSend[];
  /** The tree's destination as read from the server, if any (never proof of this send). */
  winnerThreadId: string | null;
  /** Called after a receipt proves this command committed. */
  onCommitted?: (threadId: string) => void;
  /** Offered for a proven-undelivered draft when the tree is still unlinked. */
  onEdit?: (form: DiscussionFormDraft) => void;
}

interface Delivered { key: string; question: string; threadId: string }

export function DiscussionRecovery({ records, winnerThreadId, onCommitted, onEdit }: Props): JSX.Element | null {
  const { t, render } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const [delivered, setDelivered] = useState<Delivered[]>([]);
  const onDelivered = useCallback((record: PendingDiscussionSend, threadId: string) => {
    setDelivered((prev) => [...prev, { key: record.command.request_key, question: record.form.question, threadId }]);
  }, []);

  if (records.length === 0 && delivered.length === 0) return null;
  return (
    <section
      aria-label={t('tasks.discuss.recovery.heading')}
      className="border-border-default bg-surface-raised flex min-w-0 flex-col gap-3 rounded-md border p-3 text-sm"
    >
      <h3 className="text-text-primary font-semibold">{t('tasks.discuss.recovery.heading')}</h3>
      {delivered.map((d) => (
        <div key={d.key} role="status" className="flex min-w-0 flex-col gap-2">
          <p className="text-text-primary break-words">
            {render('tasks.discuss.recovery.delivered', {
              thread: <Link className="whitespace-nowrap underline" to={threadRoutes.detail(d.threadId)}>{d.threadId}</Link>,
            })}
          </p>
          <QuestionText text={d.question} />
          <Button type="button" size="sm" variant="ghost" className="self-start" onClick={() => setDelivered((prev) => prev.filter((x) => x.key !== d.key))}>
            {t('common.dismiss')}
          </Button>
        </div>
      ))}
      {records.map((record) => (
        <RecoveryItem
          key={record.command.request_key}
          record={record}
          winnerThreadId={winnerThreadId}
          onDelivered={onDelivered}
          onCommitted={onCommitted}
          onEdit={onEdit}
        />
      ))}
    </section>
  );
}

function QuestionText({ text }: { text: string }): JSX.Element {
  return <p className="text-text-primary bg-surface-sunken rounded-sm p-2 break-words whitespace-pre-wrap">{text}</p>;
}

type ItemState = 'checking' | 'uncertain' | 'undelivered';

function RecoveryItem({ record, winnerThreadId, onDelivered, onCommitted, onEdit }: {
  record: PendingDiscussionSend;
  winnerThreadId: string | null;
  onDelivered: (record: PendingDiscussionSend, threadId: string) => void;
  onCommitted?: (threadId: string) => void;
  onEdit?: (form: DiscussionFormDraft) => void;
}): JSX.Element {
  const { t, render, locale } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const actions = useTaskDiscussion(record.scope.taskId);
  const [state, setState] = useState<ItemState>(record.undelivered ? 'undelivered' : 'checking');
  const [copied, setCopied] = useState(false);
  const aliveRef = useRef(true);
  const busyRef = useRef(false);
  useEffect(() => () => { aliveRef.current = false; }, []);

  const key = record.command.request_key;
  const onTarget = () => currentTargetIdentity() === record.scope.target;

  const check = useCallback(async () => {
    if (busyRef.current || !onTarget()) return;
    busyRef.current = true;
    setState('checking');
    let result: Awaited<ReturnType<typeof actions.receipt>> | null = null;
    try {
      result = await actions.receipt(key);
    } catch {
      // A failed lookup never proves absence.
    }
    busyRef.current = false;
    // Fence: a late answer for another target (or an unmounted view) changes nothing.
    if (!onTarget()) return;
    if (result?.state === 'committed') {
      onDelivered(record, result.thread_id);
      clearPendingDiscussion(record.scope, key);
      await actions.settled(result.thread_id).catch(() => undefined);
      onCommitted?.(result.thread_id);
      return;
    }
    if (result?.state === 'absent') {
      try {
        writePendingDiscussion({ ...record, undelivered: true });
      } catch {
        // Keep showing the draft in this view even if the browser refuses the write.
      }
      if (aliveRef.current) setState('undelivered');
      return;
    }
    if (aliveRef.current) setState('uncertain');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actions, key, onDelivered, onCommitted, record]);

  // Exactly one automatic receipt read per stored command; never a resend.
  useEffect(() => {
    if (!record.undelivered) void check();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const until = Number(key.split('.')[0]) * 1000;
  const time = Number.isFinite(until)
    ? new Date(until).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })
    : null;

  if (state === 'undelivered') {
    const discard = () => clearPendingDiscussion(record.scope, key);
    return (
      <div role="status" className="border-border-default flex min-w-0 flex-col gap-2 border-t pt-3 first-of-type:border-t-0 first-of-type:pt-0">
        <p className="text-text-primary font-medium">{t('tasks.discuss.recovery.undelivered')}</p>
        {winnerThreadId ? (
          <p className="text-text-secondary break-words">
            {render('tasks.discuss.recovery.winner', {
              thread: <Link className="whitespace-nowrap underline" to={threadRoutes.detail(winnerThreadId)}>{winnerThreadId}</Link>,
            })}
          </p>
        ) : (
          <p className="text-text-secondary break-words">{t('tasks.discuss.recovery.undeliveredBody')}</p>
        )}
        <QuestionText text={record.form.question} />
        <div className="flex flex-wrap gap-2">
          {!winnerThreadId && onEdit && (
            <Button type="button" size="sm" variant="outline" onClick={() => { discard(); onEdit(record.form); }}>
              {t('tasks.discuss.recovery.edit')}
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
    <div role="status" className="border-border-default flex min-w-0 flex-col gap-2 border-t pt-3 first-of-type:border-t-0 first-of-type:pt-0">
      <p className="text-text-primary font-medium">{t('tasks.discuss.uncertain.title')}</p>
      <p className="text-text-secondary">{t('tasks.discuss.uncertain.body')}</p>
      {state === 'uncertain' && time && (
        <p className="text-text-secondary text-xs">{t('tasks.discuss.uncertain.until', { time })}</p>
      )}
      <QuestionText text={record.form.question} />
      <Button type="button" size="sm" variant="outline" className="self-start" onClick={() => void check()} loading={state === 'checking'} disabled={state === 'checking'}>
        {state === 'checking' ? t('tasks.discuss.uncertain.checking') : t('tasks.discuss.uncertain.check')}
      </Button>
    </div>
  );
}

/**
 * Tasks list: stored discussion sends for the current target and org, each
 * linking to its step's detail page where the receipt is read. Shown whatever
 * the row's link state, so a lost response is never stranded.
 */
export function PendingDiscussionNotice({ target, slug, detailHref }: {
  target: string | null;
  slug: string;
  detailHref: (taskId: string) => string;
}): JSX.Element | null {
  const { t } = useTranslation();
  const records = usePendingDiscussions(target, slug);
  const taskIds = [...new Set(records.map((r) => r.scope.taskId))];
  if (taskIds.length === 0) return null;
  return (
    <div role="status" className="border-border-default bg-surface-raised mb-4 flex min-w-0 flex-col gap-2 rounded-md border p-3 text-sm">
      <p className="text-text-primary font-medium">{t('tasks.discuss.recovery.listHeading', { count: taskIds.length })}</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-2">
        {taskIds.map((id) => (
          <li key={id}>
            <Link
              to={detailHref(id)}
              className="text-info focus-visible:ring-ring inline-flex min-h-11 items-center rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none sm:min-h-0"
              aria-label={t('tasks.discuss.recovery.checkTaskAria', { task: id })}
            >
              <span className="font-mono">{id}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
