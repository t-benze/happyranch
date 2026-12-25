/**
 * Todos hooks — React Query wrappers over the shipped schedules API client.
 */
import { ApiError, tasks } from '@/lib/api'
import { useTargetGeneration } from '@/lib/native/hooks'
import { currentGeneration } from '@/lib/native/target'
import { useEffect, useLayoutEffect } from 'react'
import { useParams } from 'react-router-dom'
import { QueryObserver, type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
// eslint-disable-next-line no-restricted-imports -- schedule API has no @/hooks accessor yet; THR-105 local hook wrapper
import {
  listSchedules,
  getSchedule,
  pauseSchedule,
  cancelSchedule,
  editSchedule,
  type ScheduleRecord,
  type ScheduleEditFields,
} from '@/lib/api/schedules'

export type { ScheduleRecord, ScheduleEditFields }
export { listSchedules, getSchedule, pauseSchedule, cancelSchedule, editSchedule }

/** Query key factory scoped to the active org. */
export const scheduleKeys = {
  all: (org: string) => ['schedules', org] as const,
  linked: (org: string) => [...scheduleKeys.all(org), 'lastTask'] as const,
  list: (org: string, filters: Record<string, unknown>) =>
    [...scheduleKeys.all(org), 'list', filters] as const,
  detail: (org: string, id: string) =>
    [...scheduleKeys.all(org), 'detail', id] as const,
}

export interface TodoListFilters {
  agent?: string
  status?: string
  limit?: number
}

// List, filter and detail reads overlap. Keep one observed version per schedule
// in the generation-scoped cache. A late reply must not roll back a newer row.
let readOrder = 0
export interface ScheduleVersion {
  row: ScheduleRecord
  order: number
  action: boolean
}

function observe(
  client: QueryClient, org: string, generation: string, row: ScheduleRecord, order: number, action = false,
) {
  if (generation !== currentGeneration()) return
  client.setQueryData<ScheduleVersion>(
    ['scheduleVersion', generation, org, row.schedule_id],
    (previous) => {
      if (previous) {
        const delta = Date.parse(row.updated_at) - Date.parse(previous.row.updated_at)
        if (delta < 0 || (!delta && order < previous.order) ||
            row.fire_count < previous.row.fire_count) return previous
      }
      return { row, order, action }
    },
  )
}

export function useScheduleVersion(org: string, id: string) {
  const generation = useTargetGeneration()
  return useQuery<ScheduleVersion>({
    queryKey: ['scheduleVersion', generation, org, id],
    enabled: false,
  }).data
}

// Filters unmount rows while the same list still owns its initial reads.
// Share only sends that have started. Queued work stays owned by visible
// rows, and leaving the list releases even the active batch.
const listReaders = new Set<(org: string, id: string, generation: string) => void>()

export function useTodoList(org: string, filters: TodoListFilters = {}) {
  const generation = useTargetGeneration()
  const client = useQueryClient()
  const { scheduleId } = useParams()
  // Cached rows can mount with the list. Register before their passive
  // query subscriptions start the first batch of reads.
  useLayoutEffect(() => {
    if (scheduleId || !generation) return
    const pending = new Set<() => void>()
    const retain = (owner: string, id: string, target: string) => {
      if (owner !== org || target !== generation) return
      const observer = new QueryObserver(client, {
        ...linkedTaskOptions(org, id, generation),
        enabled: false,
      })
      const release = observer.subscribe(result => {
        if (result.fetchStatus !== 'idle') return
        pending.delete(release)
        release()
      })
      pending.add(release)
    }
    listReaders.add(retain)
    return () => {
      listReaders.delete(retain)
      for (const release of pending) release()
    }
  }, [client, org, generation, scheduleId])
  return useQuery({
    queryKey: [...scheduleKeys.list(org, filters as Record<string, unknown>), generation],
    queryFn: async () => {
      const order = ++readOrder
      const data = await listSchedules(org, filters, generation!)
      for (const row of data.schedules) observe(client, org, generation!, row, order)
      return { ...data, order }
    },
    enabled: !!org && !!generation,
    staleTime: 30_000,
  })
}

export function useTodoDetail(org: string, scheduleId: string) {
  const generation = useTargetGeneration()
  const client = useQueryClient()
  return useQuery({
    queryKey: [...scheduleKeys.detail(org, scheduleId), generation],
    queryFn: async () => {
      const order = ++readOrder
      const row = await getSchedule(org, scheduleId, generation!)
      if (row.schedule_id !== scheduleId) throw new Error('schedule_id mismatch')
      observe(client, org, generation!, row, order)
      return { row, order }
    },
    enabled: !!org && !!scheduleId && !!generation,
    staleTime: 15_000,
  })
}

// Share slots across filter mounts. Keep each slot until the transport
// (including its own retry delays) settles. Never carry queued work to a new Host.
let running = 0
const waiting: Array<() => void> = []
export async function readLinkedTask(org: string, id: string, generation: string, signal: AbortSignal) {
  signal.throwIfAborted()
  if (running < 4) running++
  else await new Promise<void>((resolve, reject) => {
    const start = () => {
      signal.removeEventListener('abort', cancel)
      resolve()
    }
    const cancel = () => {
      waiting.splice(waiting.indexOf(start), 1)
      reject(signal.reason)
    }
    waiting.push(start)
    signal.addEventListener('abort', cancel, { once: true })
  })
  try {
    signal.throwIfAborted()
    if (currentGeneration() !== generation) return null
    for (const retain of listReaders) retain(org, id, generation)
    const { task } = await tasks.getTask(org, id, { pinnedRead: generation, signal })
    if (currentGeneration() !== generation || task?.task_id !== id) return null
    // The task detail wire includes completed_at. closed_at is not a substitute.
    const { status, block_kind, cancelled_at } = task
    const completed_at = 'completed_at' in task && typeof task.completed_at === 'string'
      ? task.completed_at : null
    return { status, block_kind, completed_at, cancelled_at }
  } finally {
    const next = waiting.shift()
    if (next) next()
    else running--
  }
}

export function linkedTaskOptions(org: string, id: string | undefined, generation: string | null) {
  return {
    queryKey: [...scheduleKeys.linked(org), generation, id],
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      try {
        return await readLinkedTask(org, id!, generation!, signal)
      } catch (error) {
        // Cache an unavailable link across filter changes for the same short
        // freshness window. Transient failures still reach native recovery.
        if (error instanceof ApiError && [403, 404].includes(error.status)) return null
        throw error
      }
    },
    enabled: !!org && !!generation && !!id,
    staleTime: 15_000,
    retryOnMount: false,
  }
}

export function useLinkedTask(org: string, id: string | undefined) {
  const generation = useTargetGeneration()
  const query = useQuery(linkedTaskOptions(org, id, generation))
  return query.isSuccess && !query.isFetching ? query.data : null
}

// Task detail reads under separate keys. Drop its previous schedule snapshot
// on entry so Back starts a pinned read only if this task is still linked.
export function useClearVisitedTaskResult() {
  const client = useQueryClient()
  const generation = useTargetGeneration()
  const { slug, task_id: id } = useParams()
  useEffect(() => {
    if (!slug || !id || !generation) return
    const { queryKey } = linkedTaskOptions(slug, id, generation)
    client.removeQueries({ queryKey, exact: true, type: 'inactive' })
  }, [client, generation, slug, id])
}

// Keep the write and its reply on the same client, org and target, even
// if the component changes while the request is outstanding.
async function refreshSchedules(
  client: QueryClient, org: string, id: string, request: () => Promise<ScheduleRecord>,
) {
  const generation = currentGeneration()
  const row = await request()
  if (!generation || generation !== currentGeneration() || row?.schedule_id !== id ||
      !Number.isFinite(Date.parse(row.updated_at)) || !Array.isArray(row.spawned_task_ids) ||
      !Number.isInteger(row.fire_count) || !row.status || !row.kind || !row.agent_name ||
      !row.timezone || !row.fire_at || (row.active !== 0 && row.active !== 1)) {
    throw new Error('schedule response mismatch')
  }

  // A successful write is itself an observation. Publish it before closing
  // the dialog, ahead of any older GETs still in flight.
  const order = ++readOrder
  observe(client, org, generation, row, order, true)
  // Reset cancels even a pending first read before refreshing the outcome.
  const latest = row.spawned_task_ids.at(-1)
  if (latest) void client.resetQueries({ queryKey: linkedTaskOptions(org, latest, generation).queryKey, exact: true })
  void client.invalidateQueries({
    queryKey: [...scheduleKeys.all(org), 'list'],
    predicate: query => query.queryKey.at(-1) === generation,
  })
  void client.invalidateQueries({ queryKey: [...scheduleKeys.detail(org, id), generation] })
  return { generation, order }
}

export function usePauseTodo(org: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => refreshSchedules(qc, org, id, () => pauseSchedule(org, id)),
  })
}

export function useCancelTodo(org: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => refreshSchedules(qc, org, id, () => cancelSchedule(org, id)),
  })
}

export function useEditTodo(org: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      scheduleId,
      fields,
    }: {
      scheduleId: string
      fields: ScheduleEditFields
    }) => refreshSchedules(qc, org, scheduleId, () => editSchedule(org, scheduleId, fields)),
  })
}
