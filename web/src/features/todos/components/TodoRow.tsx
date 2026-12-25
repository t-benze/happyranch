import { IdentityName } from '@/shared/identities/IdentityName';
import { Link, useParams } from 'react-router-dom'
import type { ScheduleRecord } from '@/lib/api/types'
import { useTranslation } from '@/hooks/i18n'
import { LastTask, useSchedulePresentation } from '../presentation'
import { formatCountFor } from '@/lib/i18n/format'
import { StatusBadge } from '@/design-system/patterns/StatusBadge'
import { Avatar } from '@/design-system/primitives/Avatar'
/** Initials from agent name for the owner avatar. */
function agentInitials(name: string): string {
  return name
    .split(/[_\-.]+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('')
}

export function TodoRow({ schedule, current, linkReady }: {
  schedule: ScheduleRecord; current: boolean; linkReady: boolean
}): JSX.Element {
  const { slug } = useParams()
  const { t, locale } = useTranslation()
  const view = useSchedulePresentation(schedule, current)!
  return (
    <div className="relative flex w-full flex-col gap-2.5 border-b border-border-subtle px-6 py-4 text-left transition-colors last:border-b-0 hover:bg-surface-sunken wrap-anywhere">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <StatusBadge {...view.badge} />
          <Link to={`/orgs/${slug}/todos/${schedule.schedule_id}`}
            aria-label={schedule.normalized_brief + ' ' + schedule.schedule_id}
            className="text-text-primary text-sm font-semibold after:absolute after:inset-0">
            {schedule.normalized_brief}
          </Link>
        </div>
        {view.next && <span className="text-text-primary text-sm font-semibold tabular-nums">{view.next}</span>}
      </div>
      <div className="text-text-secondary flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className="inline-flex min-w-0 items-center gap-1">
          <Avatar initials={agentInitials(schedule.agent_name)} tone="soft" size="sm" />
          <IdentityName canonicalId={schedule.agent_name} />
        </span>
        <span>{view.kind}{view.description !== view.kind && ' · ' + view.description}</span>
        {view.renewal && <span>{view.renewal}</span>}
        <span>{t('todos.row.runs', { count: schedule.fire_count, n: formatCountFor(locale, schedule.fire_count) })}</span>
        <span className="text-text-muted ml-auto font-mono">{schedule.schedule_id}</span>
      </div>
      <LastTask linkReady={linkReady} schedule={schedule} uncertain={view.uncertain} earlier={view.earlier} />
    </div>
  )
}
