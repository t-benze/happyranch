import type { MessageKey } from '@/lib/i18n';

const labels = {
  primary: 'tasks.detail.escalationReason',
  decision_requested: 'tasks.detail.decisionRequested',
  recommendation: 'tasks.detail.recommendation',
  secondary: 'tasks.detail.automaticEscalation',
} as const;

/** Thread payloads and older cached responses may lack all or part of the group. */
export function EscalationText({ value, t }: {
  value: unknown;
  t: (key: MessageKey) => string;
}): JSX.Element | null {
  if (!value || typeof value !== 'object') return null;
  const group = value as Record<string, unknown>;
  return (
    <span className="block space-y-1 whitespace-pre-wrap [overflow-wrap:anywhere]">
      {Object.entries(labels).map(([field, label]) => {
        const text = group[field];
        if (typeof text !== 'string' || !text) return null;
        return (
          <span key={field} className={field === 'secondary' ? 'text-text-secondary block' : 'block'}>
            <span className="font-semibold">{t(label)}</span>{' '}{text}
          </span>
        );
      })}
    </span>
  );
}
