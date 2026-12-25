import { useEffect, useReducer } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useTranslation } from '@/hooks/i18n'
import type { ScheduleRecord } from '@/lib/api/types'
import type { Locale, MessageKey } from '@/lib/i18n'
import { useLinkedTask } from './hooks'
import { dayName, formatRecurringRule } from './recurrence'
import { scheduleStatusBadge, type Translate } from './strings'
import { instant, localStamp } from './timezone'

export function validTaskId(id: unknown): id is string {
  return typeof id === 'string' && /^TASK-\d+$/.test(id)
}

function repeat(s: ScheduleRecord, t: Translate, locale: Locale) {
  const rule = s.recurrence
  if (!rule || !rule.time || !/^([01]\d|2[0-3]):[0-5]\d$/.test(rule.time) || rule.tz !== s.timezone) return ''
  if (s.kind === 'recurring') return formatRecurringRule(rule, s.timezone, t, locale)
  const day = String(rule.day).toUpperCase()
  if (!/^(MON|TUE|WED|THU|FRI|SAT|SUN)$/.test(day)) return ''
  return t('todos.schedule.every', { day: dayName(day.slice(0, 2), t), time: rule.time }) + ' ' + s.timezone
}

// One deadline, measured from the due instant even on a late mount. No network timer.
export function useSchedulePresentation(s: ScheduleRecord | undefined, current: boolean) {
  const { t, locale } = useTranslation()
  const [, refresh] = useReducer((n) => n + 1, 0)
  const due = instant(s?.fire_at)
  const now = Date.now()
  const deadline = s?.status === 'armed' ? due : s?.status === 'firing' ? due + 15000 : NaN
  useEffect(() => {
    if (!(deadline > now)) return
    const timer = window.setTimeout(refresh, Math.min(2147483647, Math.max(0, deadline - Date.now())))
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener('pageshow', refresh)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener('pageshow', refresh)
    }
  }, [deadline, now])

  if (!s) return null
  const once = s.kind === 'one_shot'
  const stamp = localStamp(s.fire_at, s.timezone, locale)
  const rule = once ? '' : repeat(s, t, locale)
  const links = s.spawned_task_ids ?? []
  const active = s.active === 1 && !!stamp && (once
    ? s.fire_count === 0 && links.length === 0 && !s.last_fired_at && !s.recurrence
    : !!rule && (!s.last_fired_at || instant(s.last_fired_at) < due))
  const updated = instant(s.updated_at)
  const upcoming = active && s.status === 'armed' && due > now
  const creating = active && s.status === 'firing' && current && due <= updated &&
    updated <= now && now < deadline
  const created = once && s.status === 'fired' && s.active === 0 && s.fire_count === 1 &&
    links.length === 1 && validTaskId(links[0])
  const ended = !once && (s.status === 'fired' || s.status === 'expired' ||
    (s.status === 'failed' && s.error === 'recurrence_no_candidate'))
  const review = !once && s.indefinite === 0 && localStamp(s.expires_at, s.timezone, locale)
  const badge = scheduleStatusBadge(upcoming ? 'armed' : creating ? 'firing' : created ? 'fired' :
    ended ? 'expired' : s.status === 'paused' || s.status === 'cancelled' ? s.status : 'failed', t)
  if (s.status === 'expired' && s.active === 0 && s.kind === 'recurring' && rule && review) {
    badge.label = t('todos.renewalStopped')
  }
  const uncertain = (s.status === 'failed' && !ended) || s.status === 'timeout' ||
    (s.status === 'firing' && !creating) || (once && s.status === 'fired' && !created) ||
    (s.status === 'armed' && due <= now)
  const earlier = !!s.error && !uncertain && !(ended && s.status === 'failed')
  const kind = t(once ? 'todos.kind.oneShot' : 'todos.kind.recurring')
  return {
    badge, kind, uncertain, earlier,
    next: upcoming ? t(once ? 'todos.scheduledFor' : 'todos.row.nextFire') + ' ' + stamp : '',
    description: once ? stamp && !upcoming ? t('todos.schedule.onceOn', { when: stamp }) : kind
      : rule || t('todos.recurrence.fallback'),
    renewal: review && ['armed', 'paused', 'firing'].includes(s.status)
      ? t('todos.row.reviewBy', { date: review }) : '',
  }
}

const outcomes: Record<string, MessageKey> = {
  pending: 'todos.last.pending', in_progress: 'todos.last.in_progress', blocked: 'todos.last.waiting',
  completed: 'todos.last.completed', failed: 'todos.last.failed', escalated: 'todos.last.escalated',
  cancelled: 'todos.last.cancelled', superseded: 'todos.last.superseded',
}

export function LastTask({ schedule, uncertain, earlier, linkReady, detail = false }: {
  schedule: ScheduleRecord; uncertain: boolean; earlier: boolean; linkReady: boolean; detail?: boolean
}) {
  const { slug = '' } = useParams()
  const { t, locale } = useTranslation()
  const latest = schedule.spawned_task_ids?.at(-1)
  // Cached history is still useful while a stale schedule is being
  // revalidated, but it cannot establish which task is latest.
  const id = linkReady && validTaskId(latest) ? latest : undefined
  const task = useLinkedTask(slug, id)
  const cancelled = task?.status === 'cancelled' || (task?.status === 'failed' && task.cancelled_at)
  const status = cancelled ? 'cancelled' : task?.status
  const key = task?.block_kind === 'escalated' && (status === 'in_progress' || status === 'blocked')
    ? 'todos.last.escalated' : status === 'in_progress' && task?.block_kind ? 'todos.last.waiting'
    : status && Object.hasOwn(outcomes, status) ? outcomes[status] : null
  const stamp = cancelled ? task?.cancelled_at :
    status === 'completed' || status === 'failed' ? task?.completed_at : null
  const date = localStamp(stamp ?? null, schedule.timezone, locale, true)
  const history = '/orgs/' + slug + '/todos/' + schedule.schedule_id + '#history'
  const text = uncertain || earlier ? t('todos.uncertain') :
    latest || schedule.fire_count ? t('todos.unknown') : t('todos.emptyHistory')
  return (
    <div className="relative flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      {key && <Link className="text-accent-default hover:underline" to={`/orgs/${slug}/tasks/${id}`}>
        {t(key)}{date && ' ' + date} · {id}
      </Link>}
      {(uncertain || earlier || !key) && <span>
        {earlier && t('todos.earlier') + ' · '}{text}{' '}
        <Link className="text-accent-default underline" to={history}
          aria-label={t('todos.historyLink') + ' ' + schedule.schedule_id}
          onClick={() => { if (detail) document.getElementById('history')?.focus() }}>
          {t('todos.historyLink')}
        </Link>
      </span>}
    </div>
  )
}
