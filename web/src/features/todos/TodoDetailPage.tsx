import { IdentityName } from '@/shared/identities/IdentityName';
/**
 * TodoDetailPage — detail view for a single Todo (schedule).
 *
 * Routes at /orgs/:slug/todos/:scheduleId.
 */
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { ArrowLeft, ExternalLink, Pause, Pencil, X } from 'lucide-react'
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap'
import { Button } from '@/design-system/primitives/Button'
import { useScheduleVersion, useTodoDetail, usePauseTodo, useCancelTodo, useEditTodo } from './hooks'
import { StatusBadge } from '@/design-system/patterns/StatusBadge'
import { Avatar } from '@/design-system/primitives/Avatar'
import { ConfirmDialog } from './components/ConfirmDialog'
import { EditDialog } from './components/EditDialog'
import { localStamp } from './timezone'
import { LastTask, useSchedulePresentation, validTaskId } from './presentation'
import { classifyTodoError, type TodoErrorView } from './strings'
import { useTargetGeneration } from '@/lib/native/hooks'
import { useTranslation } from '@/hooks/i18n'
import { formatCountFor } from '@/lib/i18n/format'
import type { ScheduleEditFields } from '@/lib/api/types'
import { REMOTE_OPS, isRemoteReadOnlyError, useRemoteHost, useRemoteReadOnly } from '@/lib/remotePolicy'
import { RemoteReadOnlyNote } from '@/shared/remotePolicy/RemoteReadOnlyNote'
import { isOrgSecretContentRefused } from '@/lib/orgSecretRefusal'

interface TodoDetailPageProps {
  scheduleId: string
}

/** Initials from agent name. */
function agentInitials(name: string): string {
  return name
    .split(/[_\-.]+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('')
}

/** Derive the actions available for a given status. */
function permittedActions(status: string): 'armed' | 'paused' | 'readonly' {
  if (status === 'armed') return 'armed'
  if (status === 'paused') return 'paused'
  return 'readonly'
}

export function TodoDetailPage({
  scheduleId,
}: TodoDetailPageProps): JSX.Element {
  const { slug } = useParams<{ slug: string }>()
  const org = slug ?? ''
  const { t, locale } = useTranslation()

  const { data, isLoading, isError, refetch, isFetching, fetchStatus, isFetchedAfterMount } = useTodoDetail(org, scheduleId)
  const generation = useTargetGeneration()
  const version = useScheduleVersion(org, scheduleId)
  const schedule = version?.row ?? data?.row
  // The parallel list can return the identical claim after the detail read.
  // Require fresh detail evidence for this occurrence, regardless of send order.
  const confirmed = isFetchedAfterMount && !isError && !isFetching && !!data &&
    data.row.status === schedule?.status && data.row.fire_at === schedule.fire_at &&
    data.row.updated_at === schedule.updated_at && data.row.fire_count === schedule.fire_count &&
    data.row.active === schedule.active
  const view = useSchedulePresentation(schedule, confirmed)
  const { hash } = useLocation()
  const loaded = !!schedule && !isLoading && !isError
  useEffect(() => {
    if (loaded && hash === '#history') document.getElementById('history')?.focus()
  }, [loaded, hash])
  const pauseMutation = usePauseTodo(org)
  const cancelMutation = useCancelTodo(org)
  const editMutation = useEditTodo(org)
  // S8-2b: the policy classifies schedule PATCH (edit) as configuration, so
  // Edit is read-only on a remote Host; Pause/Cancel stay operations.
  const editReadOnlyHost = useRemoteReadOnly(REMOTE_OPS.editSchedule)
  const liveHost = useRemoteHost()
  const [editRefused, setEditRefused] = useState(false)

  const trigger = useRef<HTMLButtonElement | null>(null)
  const heading = useRef<HTMLHeadingElement | null>(null)
  const restoreFocus = () => {
    const target = trigger.current?.isConnected ? trigger.current : heading.current
    target?.focus()
  }
  const [pauseOpen, setPauseOpen] = useState(false)
  const [cancelOpen, setCancelOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
  const [validationError, setValidationError] = useState<TodoErrorView | null>(null)
  const [conflict, setConflict] = useState(false)

  if (isLoading) {
    return (
      <ContentWrap>
        <div className="animate-pulse space-y-4 overflow-hidden">
          <div className="bg-surface-sunken h-8 w-32 rounded-sm" />
          <div className="bg-surface-sunken h-16 w-96 rounded-sm" />
          <div className="bg-surface-sunken h-24 rounded-lg" />
        </div>
      </ContentWrap>
    )
  }

  // A fresh cache hit needs no fetch after mount. During revalidation
  // only a confirmed action on this detail can establish a current link.
  const saved = [pauseMutation.data, cancelMutation.data, editMutation.data].some(action =>
    action && action.generation === generation && version && version.order >= action.order &&
    (!data || data.order < action.order),
  )
  if (!schedule || !view || (isError && !saved && (!data || schedule.status !== 'firing'))) {
    return (
      <ContentWrap>
        <div className="flex flex-col items-center py-16 text-center">
          <p className="text-text-secondary mb-4">{t('todos.detail.loadError')}</p>
          <Button onClick={() => refetch()}>{t('todos.retry')}</Button>
        </div>
      </ContentWrap>
    )
  }

  const actions = permittedActions(schedule.status)

  const handlePause = async () => {
    try {
      await pauseMutation.mutateAsync(scheduleId)
      setPauseOpen(false)
    } catch {
      // stays open — user sees error via mutation state
    }
  }

  const handleCancel = async () => {
    try {
      await cancelMutation.mutateAsync(scheduleId)
      setCancelOpen(false)
    } catch {
      // stays open
    }
  }

  const handleEditSave = async (fields: ScheduleEditFields) => {
    if (editReadOnlyHost !== null) return
    setValidationError(null)
    setConflict(false)
    setEditRefused(false)
    try {
      await editMutation.mutateAsync({ scheduleId, fields })
      setEditOpen(false)
    } catch (err: unknown) {
      const status = (err as { status?: number } | null | undefined)?.status
      if (isRemoteReadOnlyError(err)) {
        // Native refused before forwarding: keep the dialog and its draft.
        setEditRefused(true)
      } else if (status === 409 && !isOrgSecretContentRefused(err)) {
        setConflict(true)
      } else {
        setValidationError(classifyTodoError(err, 'todos.error.editFailed'))
      }
    }
  }

  const tz = schedule.timezone

  return (
    <ContentWrap>
      <Link
        to={`/orgs/${org}/todos`}
        className="text-text-secondary hover:text-text-primary mb-8 inline-flex items-center gap-1.5 text-sm transition-colors"
      >
        <ArrowLeft size={16} />
        {t('todos.list.title')}
      </Link>

      <div className="mb-8 flex flex-col gap-4 wrap-anywhere lg:flex-row lg:items-start lg:justify-between">
        <div>
          {/* THR-376 r2 To2: clamp the brief to two lines; the full text stays
              in the DOM (screen readers) and in the hover title. */}
          <h1
            ref={heading}
            tabIndex={-1}
            className="text-display font-display text-text-primary line-clamp-2 leading-tight break-words"
            title={schedule.normalized_brief}
          >
            {schedule.normalized_brief}
          </h1>
          <div className="text-text-secondary mt-3 flex flex-wrap items-center gap-3 text-sm">
            <StatusBadge {...view.badge} />
            <Avatar initials={agentInitials(schedule.agent_name)} tone="soft" size="sm" />
            <span className="text-text-primary"><IdentityName canonicalId={schedule.agent_name} /></span>
            <span className="text-text-muted font-mono text-xs">
              {schedule.schedule_id}
            </span>
          </div>
        </div>

        {actions !== 'readonly' && (
          <div className="flex flex-wrap items-center gap-2">
            {actions === 'armed' && (
              <Button variant="secondary" onClick={(event) => { trigger.current = event.currentTarget; setPauseOpen(true) }}>
                <Pause size={16} className="mr-1.5" />
                {t('todos.action.pause')}
              </Button>
            )}
            <Button variant="secondary" onClick={(event) => { trigger.current = event.currentTarget; setEditOpen(true) }} disabled={editReadOnlyHost !== null}>
              <Pencil size={16} className="mr-1.5" />
              {t('todos.action.edit')}
            </Button>
            <Button variant="destructive" onClick={(event) => { trigger.current = event.currentTarget; setCancelOpen(true) }}>
              <X size={16} className="mr-1.5" />
              {t('todos.action.cancel')}
            </Button>
          </div>
        )}
      </div>
      {actions !== 'readonly' && editReadOnlyHost && <RemoteReadOnlyNote host={editReadOnlyHost} />}

      <div className="mb-8 space-y-2 wrap-anywhere">
        {view.next && (
          <div className="border-tier-green bg-tier-green-tint text-status-open flex flex-wrap items-center justify-between gap-2 rounded-lg border px-6 py-3">
            <span className="text-lg font-semibold tabular-nums">{view.next}</span>
            <span className="text-sm font-semibold">{view.kind}</span>
          </div>
        )}
        <LastTask
          schedule={schedule}
          uncertain={view.uncertain}
          earlier={view.earlier}
          linkReady={saved || (fetchStatus === 'idle' && !isError)}
          detail
        />
      </div>

      <div className="flex flex-col gap-8 lg:flex-row wrap-anywhere">
        <div className="min-w-0 flex-1 space-y-6">
          <div className="border-border-default bg-surface-raised space-y-4 rounded-lg border p-6">
            <h2 className="text-text-muted text-overline font-semibold tracking-wider uppercase">
              {t('todos.detail.schedule')}
            </h2>
            <p className="text-text-primary text-h1 font-display">
              {view.description}
            </p>
            <div className="border-border-subtle grid grid-cols-1 sm:grid-cols-2 gap-4 border-t pt-4">
              <div>
                <span className="text-text-muted text-overline block font-semibold tracking-wider uppercase">
                  {t('todos.detail.recurrence')}
                </span>
                <span className="text-text-primary text-sm font-medium">{view.kind}</span>
              </div>
              <div>
                <span className="text-text-muted text-overline block font-semibold tracking-wider uppercase">
                  {t('todos.detail.timezone')}
                </span>
                <span className="text-text-primary text-sm font-medium">{tz}</span>
              </div>
            </div>
            {view.renewal && <p className="text-text-secondary text-sm">{view.renewal}</p>}
          </div>

          <div className="border-border-default bg-surface-raised space-y-2 rounded-lg border p-6">
            <h2 className="text-text-muted text-overline font-semibold tracking-wider uppercase">
              {t('todos.detail.normalized')}
            </h2>
            <p className="text-text-primary text-sm">{schedule.normalized_brief}</p>
          </div>

          <div className="border-border-default bg-surface-raised space-y-2 rounded-lg border p-6">
            <h2 className="text-text-muted text-overline font-semibold tracking-wider uppercase">
              {t('todos.detail.original')}
            </h2>
            <blockquote className="border-border-subtle bg-surface-sunken text-text-secondary rounded-lg border-l-4 px-4 py-3 text-sm italic">
              {schedule.source_instruction}
            </blockquote>
          </div>

        </div>

        <div className="min-w-0 space-y-6 lg:w-72">
          <div id="history" tabIndex={-1} className="border-border-default bg-surface-raised space-y-3 rounded-lg border p-6">
            <h2 className="text-text-muted text-overline font-semibold tracking-wider uppercase">
              {t('todos.detail.activity')}
            </h2>
            <div className="flex justify-between gap-2 text-sm">
              <span className="text-text-muted">{t('todos.detail.runs')}</span>
              <span className="text-text-primary font-semibold tabular-nums">{formatCountFor(locale, schedule.fire_count)}</span>
            </div>
            {!schedule.spawned_task_ids?.some(validTaskId) && <p className="text-sm">{t('todos.emptyHistory')}</p>}
            {schedule.spawned_task_ids && schedule.spawned_task_ids.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {Array.from(new Set(schedule.spawned_task_ids.filter(validTaskId))).map((taskId) => (
                  <Link
                    key={taskId}
                    to={`/orgs/${org}/tasks/${taskId}`}
                    className="bg-surface-sunken text-text-secondary hover:text-text-primary inline-flex items-center rounded-sm px-2 py-1 font-mono text-xs"
                  >
                    {taskId}
                  </Link>
                ))}
              </div>
            )}
            <Link
              to={`/orgs/${org}/audit?task_id=${schedule.schedule_id}`}
              className="text-accent-default inline-flex items-center gap-1 text-sm hover:underline"
            >
              {t('todos.detail.viewActivity')}
              <ExternalLink size={12} aria-hidden="true" />
            </Link>
            <span className="text-text-muted block font-mono text-xs">
              task_id={schedule.schedule_id}
            </span>
          </div>

          <div className="border-border-default bg-surface-raised space-y-2 rounded-lg border p-6">
            <h2 className="text-text-muted text-overline mb-2 font-semibold tracking-wider uppercase">
              {t('todos.detail.recordDetails')}
            </h2>
            <dl className="space-y-2 text-xs">
              <div className="flex justify-between gap-2">
                <dt className="text-text-muted shrink-0">{t('todos.detail.created')}</dt>
                <dd className="text-text-secondary text-right">{localStamp(schedule.created_at, tz, locale)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-text-muted shrink-0">{t('todos.detail.updated')}</dt>
                <dd className="text-text-secondary text-right">{localStamp(schedule.updated_at, tz, locale)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-text-muted shrink-0">{t('todos.detail.team')}</dt>
                <dd className="text-text-secondary text-right">{schedule.team}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-text-muted shrink-0">{t('todos.detail.scheduleId')}</dt>
                <dd className="text-text-secondary font-mono">{schedule.schedule_id}</dd>
              </div>
            </dl>
          </div>
        </div>
      </div>

      {schedule && (
        <>
          <ConfirmDialog
            open={pauseOpen}
            restoreFocus={restoreFocus}
            onOpenChange={setPauseOpen}
            title={t('todos.pause.title')}
            description={t('todos.pause.description')}
            confirmLabel={t('todos.action.pause')}
            confirmVariant="default"
            loading={pauseMutation.isPending}
            onConfirm={handlePause}
          />

          <ConfirmDialog
            open={cancelOpen}
            restoreFocus={restoreFocus}
            onOpenChange={setCancelOpen}
            title={t('todos.cancel.title')}
            description={t('todos.cancel.description')}
            confirmLabel={t('todos.cancel.confirm')}
            confirmVariant="destructive"
            loading={cancelMutation.isPending}
            onConfirm={handleCancel}
          />

          <EditDialog
            open={editOpen}
            restoreFocus={restoreFocus}
            onOpenChange={(open) => {
              setEditOpen(open)
              if (!open) {
                setValidationError(null)
                setConflict(false)
                setEditRefused(false)
              }
            }}
            schedule={schedule}
            onSave={handleEditSave}
            validationError={validationError}
            conflict={conflict}
            loading={editMutation.isPending}
            remoteRefusedHost={editRefused ? (liveHost ?? t('remotePolicy.theHost')) : null}
          />
        </>
      )}
    </ContentWrap>
  )
}
