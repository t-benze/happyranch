/**
 * Todos hooks — React Query wrappers over the shipped schedules API client.
 */
import { ApiError, tasks } from '@/lib/api'
import { useTargetGeneration } from '@/lib/native/hooks'
import { currentGeneration } from '@/lib/native/target'
import { type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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
function observe(client: QueryClient, org: string, generation: string, row: ScheduleRecord, order: number) {
  if (generation !== currentGeneration()) return
  client.setQueryData<{ row: ScheduleRecord; order: number }>(
    ['scheduleVersion', generation, org, row.schedule_id],
    (previous) => {
      if (previous) {
        const delta = Date.parse(row.updated_at) - Date.parse(previous.row.updated_at)
        if (delta < 0 || (!delta && order < previous.order) ||
            row.fire_count < previous.row.fire_count) return previous
      }
      return { row, order }
    },
  )
}

export function useScheduleVersion(org: string, id: string) {
  const generation = useTargetGeneration()
  return useQuery<{ row: ScheduleRecord; order: number }>({
    queryKey: ['scheduleVersion', generation, org, id],
    enabled: false,
  }).data
}

export function useTodoList(org: string, filters: TodoListFilters = {}) {
  const generation = useTargetGeneration()
  const client = useQueryClient()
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
export async function readLinkedTask(org: string, id: string, generation: string) {
  if (running >= 4) await new Promise<void>((resolve) => waiting.push(resolve))
  else running++
  try {
    if (currentGeneration() !== generation) return null
    const { task } = await tasks.getTask(org, id, { pinnedRead: generation })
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

export function useLinkedTask(org: string, id: string | undefined) {
  const generation = useTargetGeneration()
  const query = useQuery({
    queryKey: [...scheduleKeys.all(org), 'lastTask', generation, id],
    queryFn: async () => {
      try {
        return await readLinkedTask(org, id!, generation!)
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
  })
  return query.isSuccess && !query.isFetching ? query.data : null
}

export function usePauseTodo(org: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (scheduleId: string) => pauseSchedule(org, scheduleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.all(org) })
    },
  })
}

export function useCancelTodo(org: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (scheduleId: string) => cancelSchedule(org, scheduleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.all(org) })
    },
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
    }) => editSchedule(org, scheduleId, fields),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: scheduleKeys.all(org) })
    },
  })
}
