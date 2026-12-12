import type {
  CreateRoutinePayload,
  PromoteRoutineSeedPayload,
  Routine,
  RoutineArtifactItem,
  RoutineOutcome,
  RoutineReceiptEnvelope,
  RoutineRun,
  RoutineRunLogsResponse,
  RoutineRunStatus,
  RoutineSchedulePreview,
  Seed,
  UpdateRoutinePayload,
} from '../types'
import { ApiError, notifyUnauthorized, request } from './http'

export const routinesApi = {
  list: (params?: {
    project_id?: string | null
    enabled?: boolean
    needs_attention?: boolean
    include_archived?: boolean
  }) => {
    const qs = new URLSearchParams()
    if (params?.project_id) qs.set('project_id', params.project_id)
    if (typeof params?.enabled === 'boolean') qs.set('enabled', String(params.enabled))
    if (params?.needs_attention) qs.set('needs_attention', 'true')
    if (params?.include_archived) qs.set('include_archived', 'true')
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<Routine[]>(`/api/v1/routines${suffix}`)
  },
  get: (routineId: string) =>
    request<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}`),
  create: (payload: CreateRoutinePayload) =>
    request<Routine>('/api/v1/routines', {
      method: 'POST',
      body: payload,
    }),
  update: (routineId: string, payload: UpdateRoutinePayload) =>
    request<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  archive: (routineId: string) =>
    request<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}`, {
      method: 'DELETE',
    }),
  restore: (routineId: string) =>
    request<Routine>(`/api/v1/routines/${encodeURIComponent(routineId)}/restore`, {
      method: 'POST',
    }),
  previewSchedule: (payload: {
    schedule_cron: string | null
    timezone: string
    count?: number
  }) =>
    request<RoutineSchedulePreview>('/api/v1/routines/preview-schedule', {
      method: 'POST',
      body: payload,
    }),
  runNow: (
    routineId: string,
    payload?: { inputs?: Record<string, unknown>; ref_override?: string | null }
  ) =>
    request<RoutineRun>(`/api/v1/routines/${encodeURIComponent(routineId)}/run`, {
      method: 'POST',
      body: payload || {},
    }),
  listRuns: (
    routineId: string,
    params?: {
      status?: RoutineRunStatus
      outcome?: RoutineOutcome
      active_only?: boolean
      limit?: number
    }
  ) => {
    const qs = new URLSearchParams()
    if (params?.status) qs.set('status', params.status)
    if (params?.outcome) qs.set('outcome', params.outcome)
    if (params?.active_only) qs.set('active_only', 'true')
    if (params?.limit) qs.set('limit', String(params.limit))
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<RoutineRun[]>(
      `/api/v1/routines/${encodeURIComponent(routineId)}/runs${suffix}`
    )
  },
  listAllRuns: (params?: {
    project_id?: string | null
    active_only?: boolean
    limit?: number
  }) => {
    const qs = new URLSearchParams()
    if (params?.project_id) qs.set('project_id', params.project_id)
    if (params?.active_only) qs.set('active_only', 'true')
    if (params?.limit) qs.set('limit', String(params.limit))
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<RoutineRun[]>(`/api/v1/routine-runs${suffix}`)
  },
  getRun: (runId: string) =>
    request<RoutineRun>(`/api/v1/routine-runs/${encodeURIComponent(runId)}`),
  getRunReceipt: (runId: string) =>
    request<RoutineReceiptEnvelope>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/receipt`
    ),
  getRunLogs: (runId: string, tail = 4000) =>
    request<RoutineRunLogsResponse>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/logs?tail=${tail}`
    ),
  listRunArtifacts: (runId: string) =>
    request<RoutineArtifactItem[]>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/artifacts`
    ),
  cancelRun: (runId: string) =>
    request<RoutineRun>(`/api/v1/routine-runs/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
    }),
  promoteSeed: (runId: string, payload: PromoteRoutineSeedPayload) =>
    request<Seed>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/promote-seed`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  setFindingIgnored: (runId: string, findingIndex: number, ignored: boolean) =>
    request<RoutineRun>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/findings/${findingIndex}`,
      {
        method: 'PATCH',
        body: { ignored },
      }
    ),
  acknowledgeRun: (
    runId: string,
    payload?: { acknowledged?: boolean; ignore_remaining?: boolean }
  ) =>
    request<RoutineRun>(
      `/api/v1/routine-runs/${encodeURIComponent(runId)}/acknowledge`,
      {
        method: 'POST',
        body: payload || { acknowledged: true },
      }
    ),
  getArtifactDownloadUrl: (runId: string, relPath: string) =>
    `/api/v1/routine-runs/${encodeURIComponent(runId)}/artifacts/${relPath
      .split('/')
      .map(encodeURIComponent)
      .join('/')}`,
  fetchArtifactBlob: async (
    runId: string,
    relPath: string,
    options?: AbortSignal | { signal?: AbortSignal }
  ): Promise<Blob> => {
    const signal: AbortSignal | undefined =
      options && 'aborted' in options
        ? options
        : (options as { signal?: AbortSignal } | undefined)?.signal
    const url = `/api/v1/routine-runs/${encodeURIComponent(runId)}/artifacts/${relPath
      .split('/')
      .map(encodeURIComponent)
      .join('/')}`
    const res = await fetch(url, {
      credentials: 'include',
      ...(signal ? { signal } : {}),
    })
    if (!res.ok) {
      if (res.status === 401) {
        notifyUnauthorized()
      }
      throw new ApiError(res.status, `Failed to load artifact (${res.status})`)
    }
    return res.blob()
  },
}

