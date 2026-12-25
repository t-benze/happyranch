import { request } from './client'
import type {
  ScheduleRecord,
  ScheduleListResponse,
  ScheduleEditFields,
  ScheduleRenewBody,
} from './types'

export type { ScheduleRecord, ScheduleListResponse, ScheduleEditFields, ScheduleRenewBody }

export async function listSchedules(
  org: string,
  params: {
    agent?: string
    status?: string
    limit?: number
  } = {},
  pinnedRead?: string,
): Promise<ScheduleListResponse> {
  return request<ScheduleListResponse>(`/orgs/${org}/schedules`, {
    pinnedRead,
    params: { agent: params.agent, status: params.status, limit: params.limit },
  })
}

export async function getSchedule(
  org: string,
  scheduleId: string,
  pinnedRead?: string,
): Promise<ScheduleRecord> {
  return request<ScheduleRecord>(`/orgs/${org}/schedules/${scheduleId}`, { pinnedRead })
}

export async function pauseSchedule(
  org: string,
  scheduleId: string,
): Promise<ScheduleRecord> {
  return request<ScheduleRecord>(`/orgs/${org}/schedules/${scheduleId}/pause`, {
    method: 'POST',
  })
}

export async function cancelSchedule(
  org: string,
  scheduleId: string,
): Promise<ScheduleRecord> {
  return request<ScheduleRecord>(
    `/orgs/${org}/schedules/${scheduleId}/cancel`,
    { method: 'POST' },
  )
}

export async function renewSchedule(
  org: string,
  scheduleId: string,
  body: ScheduleRenewBody = {},
): Promise<ScheduleRecord> {
  return request<ScheduleRecord>(`/orgs/${org}/schedules/${scheduleId}/renew`, {
    method: 'POST',
    body,
  })
}

export async function editSchedule(
  org: string,
  scheduleId: string,
  fields: ScheduleEditFields,
): Promise<ScheduleRecord> {
  return request<ScheduleRecord>(`/orgs/${org}/schedules/${scheduleId}`, {
    method: 'PATCH',
    body: fields,
  })
}
