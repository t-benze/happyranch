import { useIdentityPresentation } from '@/hooks/identities';
/**
 * TodosPage — the main list view for agent Todos (scheduled commitments).
 *
 * Routes at /orgs/:slug/todos. When the route includes :scheduleId, the
 * detail pane is rendered instead.
 */
import { useQueries } from '@tanstack/react-query'
import { useTargetGeneration } from '@/lib/native/hooks'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { AlertCircle, Clock, RefreshCw } from 'lucide-react'
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap'
import { PageTitle } from '@/design-system/patterns/PageTitle'
import { Button } from '@/design-system/primitives/Button'
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl'
import { EmptyState } from '@/design-system/patterns/EmptyState'
import { cn } from '@/lib/utils'
import { useTranslation } from '@/hooks/i18n'
import { formatCountFor } from '@/lib/i18n/format'
import { useTodoList, type ScheduleVersion } from './hooks'
import { TodoRow } from './components/TodoRow'
import {
  FILTER_GROUPS,
  SECTION_ORDER,
  type FilterGroup,
} from './strings'
import { TodoDetailPage } from './TodoDetailPage'

export function TodosPage(): JSX.Element {
  const { slug, scheduleId: routeScheduleId } = useParams<{
    slug: string
    scheduleId?: string
  }>()
  const org = slug ?? ''
  const { t, locale } = useTranslation()
  const presentation = useIdentityPresentation()
  const [activeFilter, setActiveFilter] = useState<FilterGroup>('all')
  const [agentFilter, setAgentFilter] = useState<string | undefined>(undefined)

  const { data, isLoading, isError, refetch, isFetchedAfterMount, isFetching, fetchStatus } = useTodoList(org, {
    agent: agentFilter,
    limit: 200,
  })

  const generation = useTargetGeneration()
  const rows = data?.schedules ?? []
  const versions = useQueries({
    queries: rows.map(row => ({
      queryKey: ['scheduleVersion', generation, org, row.schedule_id],
      enabled: false,
      select: (value: ScheduleVersion) => value,
    })),
  })
  const allSchedules = rows.map((row, i) => versions[i].data?.row ?? row)
  // The list stays mounted behind detail. Trust a write witnessed here
  // during its refresh, never an old confirmation from a previous mount.
  const saved = new Set(versions.flatMap(version =>
    version.isFetchedAfterMount && version.data?.action ? [version.data.row.schedule_id] : [],
  ))
  const fresh = new Set(versions.flatMap(({ data: version }) =>
    version && version.order === data?.order && isFetchedAfterMount && !isFetching ? [version.row.schedule_id] : [],
  ))

  const agentNames = Array.from(new Set(allSchedules.map((s) => s.agent_name))).sort()

  const filteredSchedules =
    activeFilter === 'all'
      ? allSchedules
      : allSchedules.filter((s) => {
          const groupStatuses = SECTION_ORDER.find(
            (sec) => sec.key === activeFilter,
          )?.statuses
          return groupStatuses?.includes(s.status)
        })

  const sections = SECTION_ORDER.map((sec) => {
    const items = filteredSchedules.filter((s) => sec.statuses.includes(s.status))
    return { ...sec, items }
  }).filter((sec) => sec.items.length > 0)

  const activeCount = allSchedules.filter((s) =>
    ['armed', 'firing'].includes(s.status),
  ).length
  const attentionCount = allSchedules.filter((s) =>
    ['failed', 'timeout'].includes(s.status),
  ).length

  if (routeScheduleId) {
    return <TodoDetailPage key={org + routeScheduleId} scheduleId={routeScheduleId} />
  }

  return (
    <ContentWrap>
      <div className="mb-6">
        <PageTitle
          eyebrow={t('todos.list.eyebrow')}
          title={t('todos.list.title')}
          lede={t('todos.list.subtitle')}
        />
        <p className="text-text-muted mt-1.5 text-sm">{t('todos.list.trustLine')}</p>
      </div>

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        {/* THR-376 r2 To7: shared accent-soft SegmentedControl (was a custom white-chip group). */}
        <SegmentedControl
          aria-label={t('todos.filter.statusLabel')}
          value={activeFilter}
          onValueChange={setActiveFilter}
          options={FILTER_GROUPS.map((fg) => ({ value: fg.key, label: t(fg.labelKey) }))}
        />

        <div className="flex max-w-full flex-wrap items-center gap-3">
          {(agentNames.length > 0 || agentFilter) && (
            <select
              value={agentFilter ?? ''}
              onChange={(e) => setAgentFilter(e.target.value || undefined)}
              className="border-border-default bg-surface-raised text-text-secondary focus:ring-accent-default max-w-full rounded-md border px-2.5 py-1.5 text-sm focus:ring-2 focus:outline-none"
              aria-label={t('todos.filter.agentLabel')}
            >
              <option value="">{t('todos.filter.allAgents')}</option>
              {agentNames.map((name) => (
                <option key={name} value={name}>
                  {presentation.label(name)}
                </option>
              ))}
            </select>
          )}

          <span className="text-text-muted text-xs">
            {activeCount > 0 &&
              t('todos.list.summaryActive', {
                count: activeCount,
                n: formatCountFor(locale, activeCount),
              })}
            {activeCount > 0 && attentionCount > 0 && ' · '}
            {attentionCount > 0 &&
              t('todos.list.summaryAttention', {
                count: attentionCount,
                n: formatCountFor(locale, attentionCount),
              })}
          </span>
        </div>
      </div>

      {isLoading && (
        <div className="space-y-3 overflow-hidden">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="border-border-default bg-surface-raised animate-pulse rounded-lg border px-6 py-4"
            >
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-center gap-2.5">
                  <div className="bg-surface-sunken h-6 w-16 rounded-full" />
                  <div className="bg-surface-sunken h-6 w-72 rounded-sm" />
                </div>
                <div className="bg-surface-sunken h-12 w-24 rounded-sm" />
              </div>
              <div className="mt-2 flex items-center gap-2">
                <div className="bg-surface-sunken size-4 rounded-full" />
                <div className="bg-surface-sunken h-4 w-44 rounded-sm" />
              </div>
            </div>
          ))}
        </div>
      )}

      {isError && !isLoading && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <AlertCircle size={32} className="text-feedback-danger mb-3" aria-hidden="true" />
          <h3 className="text-h3 text-text-primary">{t('todos.list.errorTitle')}</h3>
          <p className="text-body text-text-secondary mt-2 mb-6">{t('todos.list.errorBody')}</p>
          <Button onClick={() => refetch()}>
            <RefreshCw size={14} className="mr-1.5" />
            {t('todos.retry')}
          </Button>
        </div>
      )}

      {!isLoading && !isError && allSchedules.length === 0 && !agentFilter && (
        <EmptyState
          icon={<Clock size={32} />}
          title={t('todos.list.emptyTitle')}
          body={<p>{t('todos.list.emptyBody')}</p>}
        />
      )}

      {!isLoading &&
        !isError &&
        (allSchedules.length > 0 || agentFilter) &&
        filteredSchedules.length === 0 && (
          <EmptyState
            title={t('todos.list.filteredEmptyTitle')}
            body={<p>{t('todos.list.filteredEmptyBody')}</p>}
          />
        )}

      {!isLoading && !isError && filteredSchedules.length > 0 && (
        <div className="space-y-4">
          {sections.map((sec) => (
            <div key={sec.key}>
              <div className="text-text-muted text-overline px-6 py-1 font-semibold tracking-wider uppercase">
                {t(sec.labelKey)} · {formatCountFor(locale, sec.items.length)}
              </div>
              <div
                className={cn(
                  'overflow-hidden rounded-lg border',
                  sec.key === 'needs_attention'
                    ? 'border-attention-soft bg-attention-soft/30'
                    : 'border-border-default bg-surface-raised',
                )}
              >
                {sec.items.map((schedule) => (
                  <TodoRow
                    key={schedule.schedule_id}
                    schedule={schedule}
                    current={fresh.has(schedule.schedule_id)}
                    linkReady={fetchStatus === 'idle' || saved.has(schedule.schedule_id)}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </ContentWrap>
  )
}
