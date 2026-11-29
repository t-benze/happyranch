/**
 * Org secrets v1 content admission (Slice D): an authored post whose text
 * contains a current org-secret value is refused with HTTP 409
 * `{"detail":{"code":"org_secret_content_refused","message":...}}`.
 *
 * Feature error maps add this one code -> key entry so every composer renders
 * the fixed catalog copy from `detail.code` only. The server message and the
 * submitted text are never rendered, logged or echoed; the draft is kept.
 */
import type { MessageKey } from '@/lib/i18n';

export const ORG_SECRET_CONTENT_REFUSED = 'org_secret_content_refused';
export const ORG_SECRET_CONTENT_REFUSED_KEY: MessageKey = 'common.orgSecretContentRefused';

/** True when a thrown value carries the org-secret content refusal code. */
export function isOrgSecretContentRefused(err: unknown): boolean {
  return (err as { code?: unknown } | null | undefined)?.code === ORG_SECRET_CONTENT_REFUSED;
}
