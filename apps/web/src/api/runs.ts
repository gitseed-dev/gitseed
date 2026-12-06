import type { ActivityEvent, Run, SeedStage } from '../types'
import { request } from './http'

export const runsApi = {
  list: (limit = 100, offset = 0) =>
    request<Run[]>(
      offset > 0 ? `/api/v1/runs?limit=${limit}&offset=${offset}` : `/api/v1/runs?limit=${limit}`
    ),
  get: (runId: string) => request<Run>(`/api/v1/runs/${encodeURIComponent(runId)}`),
  getLogs: (runId: string, tail = 800) =>
    request<{ run_id: string; status: Run['status']; log_tail: string }>(
      `/api/v1/runs/${encodeURIComponent(runId)}/logs?tail=${tail}`
    ),
  create: (payload: {
    seed_id: string
    task_id?: string | null
    stage?: SeedStage | null
    agent_id: string
    compute_backend_id?: string | null
  }) =>
    request<Run>('/api/v1/runs', {
      method: 'POST',
      body: payload,
    }),
  cancel: (runId: string) =>
    request<Run>(`/api/v1/runs/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
    }),
}

export const activityApi = {
  list: (
    limit = 25,
    params?: {
      seed_id?: string | null
      project_id?: string | null
      offset?: number
      before_id?: number
    }
  ) => {
    const qs = new URLSearchParams({ limit: String(limit) })
    if (params?.seed_id) qs.set('seed_id', params.seed_id)
    if (params?.project_id) qs.set('project_id', params.project_id)
    if (typeof params?.offset === 'number' && params.offset > 0) {
      qs.set('offset', String(params.offset))
    }
    if (typeof params?.before_id === 'number') {
      qs.set('before_id', String(params.before_id))
    }
    return request<ActivityEvent[]>(`/api/v1/activity?${qs.toString()}`)
  },
}

