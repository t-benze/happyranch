/**
 * Settings → Organization → Storage: read-only status and dry-run visibility
 * for Shared Artifacts automatic cleanup (THR-417 seq13–17). The toggle itself
 * lives in OrganizationSection and saves through the normal Settings save.
 *
 * Shows only what `GET /settings` returned for `org.shared_artifacts`
 * (docs/agent-guides/contracts/shared-artifacts.md). A null count, size or
 * date means unavailable: it renders a dash or "Unavailable", never 0. Dates
 * render in the viewer's locale and local timezone.
 */
import type { SharedArtifactsSettings } from '@/lib/api/types';
import { formatAttachmentSizeFor, formatCountFor, formatDateShapeFor } from '@/lib/i18n';
import { useTranslation } from '@/hooks/i18n';

const DASH = '—';

export function SharedArtifactsCleanupStatus({
  value,
  unsaved,
}: {
  value: SharedArtifactsSettings;
  /** The toggle draft differs from the saved value shown here. */
  unsaved: boolean;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const date = (iso: string) => formatDateShapeFor(locale, new Date(iso), 'dateTime');
  const available = value.visibility.available;
  const checks = value.safety_checks;

  let status: string;
  if (value.effective_status === 'off') status = t('settings.organization.storage.status.off');
  else if (value.effective_status === 'active') status = t('settings.organization.storage.status.active');
  else if (checks.complete_preview_windows === null) {
    status = t('settings.organization.storage.status.waitingUnknown', { required: checks.required_preview_windows });
  } else {
    status = t('settings.organization.storage.status.waiting', {
      complete: checks.complete_preview_windows,
      required: checks.required_preview_windows,
    });
  }
  const reason = value.effective_status !== 'on_waiting_for_safety_checks' ? null
    : checks.refusal_reason === 'artifact_visibility_unavailable' ? t('settings.organization.storage.reason.visibility')
      : checks.refusal_reason === 'configuration_unavailable' ? t('settings.organization.storage.reason.configuration')
        : null;

  const inventory = available && value.legacy_file_count !== null && value.legacy_bytes !== null
    ? t('settings.organization.storage.inventoryValue', {
      count: value.legacy_file_count,
      countText: formatCountFor(locale, value.legacy_file_count),
      size: formatAttachmentSizeFor(locale, value.legacy_bytes) ?? DASH,
    })
    : DASH;
  const deadline = value.legacy_deadline === null ? DASH
    : value.legacy_deadline_projected
      ? t('settings.organization.storage.projected', { date: date(value.legacy_deadline) })
      : date(value.legacy_deadline);
  // Null while OFF or with nothing deletable means "none"; unavailable inventory is a dash.
  const earliest = value.earliest_possible_permanent_deletion_at !== null
    ? date(value.earliest_possible_permanent_deletion_at)
    : available ? t('settings.organization.storage.none') : DASH;

  return (
    <div data-testid="shared-artifacts-cleanup-status" className="px-3 py-2 text-sm">
      <div className="flex flex-col gap-1">
        <p>
          <span className="text-text-secondary">{t('settings.organization.storage.status')}: </span>
          <span className="text-text-primary font-medium" data-status={value.effective_status}>{status}</span>
        </p>
        {reason && <p className="text-attention-text text-xs">{reason}</p>}
        {unsaved && <p className="text-text-muted text-xs">{t('settings.organization.storage.unsavedStatus')}</p>}
      </div>
      {!available && (
        <p role="status" className="text-attention-text mt-2 text-xs">
          {t('settings.organization.storage.inventoryUnavailable', {
            reason: value.visibility.reason ?? t('settings.organization.storage.unavailable'),
          })}
        </p>
      )}
      <dl className="mt-2 flex flex-col gap-1 text-xs">
        <Fact label={t('settings.organization.storage.inventory')} value={inventory} />
        <Fact label={t('settings.organization.storage.legacyDeadline')} value={deadline} />
        <Fact label={t('settings.organization.storage.earliestDeletion')} value={earliest} />
        {value.first_effective_on_at && (
          <Fact label={t('settings.organization.storage.firstOn')} value={date(value.first_effective_on_at)} />
        )}
      </dl>
      <p className="text-text-muted mt-2 text-xs">{t('settings.organization.storage.help')}</p>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="flex flex-wrap gap-x-2">
      <dt className="text-text-secondary">{label}</dt>
      <dd className="text-text-primary">{value}</dd>
    </div>
  );
}
