/** Unknown dream statuses stay verbatim. */
import type { MessageKey } from '@/lib/i18n';

const STATUS_KEYS: Record<string, MessageKey> = {
  completed: 'dreams.status.completed',
  failed: 'dreams.status.failed',
  missed: 'dreams.status.missed',
  running: 'dreams.status.running',
  timeout: 'dreams.status.timeout',
  skipped: 'dreams.status.skipped',
  pending: 'dreams.status.pending',
};

/** Localized label for a known dream status; an unknown token stays verbatim. */
export function dreamStatusLabel(status: string, t: (key: MessageKey) => string): string {
  return Object.prototype.hasOwnProperty.call(STATUS_KEYS, status) ? t(STATUS_KEYS[status]) : status;
}
