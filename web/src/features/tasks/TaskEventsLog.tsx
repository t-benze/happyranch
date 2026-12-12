import { IdentityName } from '@/shared/identities/IdentityName';
import { presentEventPayload } from '@/lib/taskRunPresentation';
import { useCallback, useRef, useState } from 'react';
import { useTaskTailSSE } from '@/hooks/tasks';
import type { TaskEvent } from '@/lib/api/types';
import { useTranslation } from '@/hooks/i18n';
import { translate, type Locale, type MessageKey } from '@/lib/i18n';

/**
 * Stable signature for an SSE TaskEvent. EventBus.subscribe replays the full
 * task history on every reconnect, and fetch-event-source reconnects on
 * transient failures — so the same event can arrive more than once. Dedup
 * client-side by hashing the full payload, since the daemon doesn't expose a
 * sequence/cursor (unlike threads' `since_seq`).
 */
function signature(ev: TaskEvent): string {
  return JSON.stringify([ev.timestamp, ev.type, ev.agent ?? null, ev.payload ?? null]);
}

/** Render an SSE timestamp in the browser viewer's local date and time.
 * Missing or malformed timestamps (e.g. legacy synthetic terminal events that
 * predate timestamp synthesis) must never visibly render 'Invalid Date'. */
function formatEventTimestamp(timestamp: string | null | undefined, locale: Locale): string {
  if (!timestamp) return translate(locale, 'tasks.events.timeUnavailable');
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return translate(locale, 'tasks.events.timeUnavailable');
  return date.toLocaleString(locale);
}

/**
 * The daemon wraps every audit row with `type: "audit"` and spreads the row
 * fields, so the real semantic name lives in `ev.action`. Terminal events
 * (`task_failed` / `task_complete` / `task_blocked`) come through with the
 * status as the `type` and no `action` — fall back to `type` for those.
 */
export function eventLabel(ev: TaskEvent): string {
  const action = (ev as { action?: unknown }).action;
  if (typeof action === 'string' && action) return action;
  return ev.type;
}

/**
 * Human-readable labels for fan-out audit actions (TASK-1717 polish). Ordinary
 * event labels pass through unchanged — only the three fan-out lifecycle
 * actions are prettified. Kept separate from `eventLabel` so `rowTone` still
 * matches on the raw semantic action name.
 */
const FANOUT_LABELS: Readonly<Record<string, MessageKey>> = {
  fanout_spawned: 'tasks.events.fanoutSpawned',
  fanout_join: 'tasks.events.fanoutJoined',
};

export function prettyLabel(rawLabel: string, locale: Locale): string {
  return Object.prototype.hasOwnProperty.call(FANOUT_LABELS, rawLabel)
    ? translate(locale, FANOUT_LABELS[rawLabel])
    : rawLabel;
}

function rowTone(label: string): string {
  if (label === 'task_failed' || label.endsWith('_failure') || label.endsWith('_failed')) {
    return 'bg-tier-red-tint text-status-abandoned';
  }
  if (label === 'task_blocked' || label === 'escalated') {
    return 'bg-tier-yellow-tint text-attention-text';
  }
  if (label === 'task_complete') return 'bg-tier-green-tint text-status-open';
  return 'text-text-primary';
}

export function TaskEventsLog({ taskId, hiddenTaskIds = [] }: { taskId: string; hiddenTaskIds?: string[] }): JSX.Element {
  const { locale, t } = useTranslation();
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [connectionState, setConnectionState] = useState<'connecting' | 'empty' | 'error'>(
    'connecting',
  );
  const seen = useRef<Set<string>>(new Set());

  const append = useCallback((ev: TaskEvent) => {
    const sig = signature(ev);
    if (seen.current.has(sig)) return;
    seen.current.add(sig);
    setEvents((prev) => [...prev, ev]);
  }, []);

  const markConnected = useCallback(() => setConnectionState('empty'), []);
  const markFailed = useCallback(() => setConnectionState('error'), []);

  useTaskTailSSE(taskId, append, { onOpen: markConnected, onError: markFailed });

  const toggle = (sig: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(sig)) next.delete(sig);
      else next.add(sig);
      return next;
    });

  if (events.length === 0) {
    if (connectionState === 'error') {
      return (
        <p role="alert" className="text-status-abandoned text-xs">
          {t('tasks.events.error', { taskId })}
        </p>
      );
    }
    if (connectionState === 'connecting') {
      return <p className="text-text-secondary text-xs">{t('tasks.events.loading', { taskId })}</p>;
    }
    return <p className="text-text-secondary text-xs">{t('tasks.events.empty', { taskId })}</p>;
  }
  return (
    <ol className="space-y-1 text-xs">
      {events.map((ev) => {
        const sig = signature(ev);
        const label = eventLabel(ev);
        const isOpen = expanded.has(sig);
        const hasPayload = ev.payload && Object.keys(ev.payload).length > 0;
        return (
          <li key={sig}>
            <button
              type="button"
              onClick={() => hasPayload && toggle(sig)}
              className={`flex w-full items-baseline gap-2 rounded-sm px-1 py-0.5 text-left ${
                hasPayload ? 'hover:bg-surface-sunken cursor-pointer' : 'cursor-default'
              }`}
              aria-expanded={hasPayload ? isOpen : undefined}
            >
              <span className="text-text-secondary font-mono">{formatEventTimestamp(ev.timestamp, locale)}</span>
              <span
                className={`inline-block rounded-sm px-1.5 py-px font-mono font-semibold ${rowTone(label)}`}
              >
                {prettyLabel(label, locale)}
              </span>
              {ev.agent && <span className="text-text-secondary">· <IdentityName canonicalId={ev.agent} /></span>}
              {hasPayload && (
                <span className="text-text-secondary ml-auto">{isOpen ? '▾' : '▸'}</span>
              )}
            </button>
            {hasPayload && isOpen && (
              <pre className="bg-surface-sunken text-text-secondary mt-1 ml-4 overflow-x-auto rounded-sm p-2 font-mono text-xs whitespace-pre-wrap">
                {JSON.stringify(presentEventPayload(ev.payload, new Set(hiddenTaskIds)), null, 2)}
              </pre>
            )}
          </li>
        );
      })}
    </ol>
  );
}
