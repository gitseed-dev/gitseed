import type { Backend, BackendType } from '../types'
import { request } from './http'

export interface CliAuthStateResponse {
  status: string
  auth_url: string | null
  user_code: string | null
  log_output: string
  authenticated: boolean
  error: string | null
  backend: Backend | null
}

export const backendsApi = {
  list: () => request<Backend[]>('/api/v1/backends'),
  get: (backendId: string) =>
    request<Backend>(`/api/v1/backends/${encodeURIComponent(backendId)}`),
  create: (payload: {
    name: string
    type: BackendType
    provider: string
    endpoint?: string | null
    config?: Record<string, unknown>
    secrets?: Record<string, string>
    capacity?: number | null
    access_restricted?: boolean
    enabled?: boolean
  }) =>
    request<Backend>('/api/v1/backends', {
      method: 'POST',
      body: payload,
    }),
  update: (
    backendId: string,
    payload: {
      name?: string
      endpoint?: string | null
      config?: Record<string, unknown>
      secrets?: Record<string, string>
      capacity?: number | null
      access_restricted?: boolean
      enabled?: boolean
    }
  ) =>
    request<Backend>(`/api/v1/backends/${encodeURIComponent(backendId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  delete: (backendId: string) =>
    request<void>(`/api/v1/backends/${encodeURIComponent(backendId)}`, {
      method: 'DELETE',
    }),
  grantAgent: (backendId: string, agentId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/agents/${encodeURIComponent(agentId)}`,
      {
        method: 'POST',
      }
    ),
  revokeAgent: (backendId: string, agentId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/agents/${encodeURIComponent(agentId)}`,
      {
        method: 'DELETE',
      }
    ),
  test: (backendId: string) =>
    request<Backend>(`/api/v1/backends/${encodeURIComponent(backendId)}/test`, {
      method: 'POST',
    }),
  discoverRepos: (backendId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/discover-repos`,
      {
        method: 'POST',
      }
    ),
  createRepo: (
    backendId: string,
    payload: {
      name: string
      description?: string
      private?: boolean
      auto_init?: boolean
    }
  ) =>
    request<{
      full_name: string
      default_branch: string
      private: boolean
      web_url: string | null
      backend: Backend
    }>(`/api/v1/backends/${encodeURIComponent(backendId)}/create-repo`, {
      method: 'POST',
      body: payload,
    }),
  discoverModels: (backendId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/discover-models`,
      {
        method: 'POST',
      }
    ),
  setSdlcDefault: (backendId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/sdlc-default`,
      {
        method: 'POST',
      }
    ),
  probe: (payload: {
    type: BackendType
    provider: string
    endpoint?: string | null
    config?: Record<string, unknown>
    secrets?: Record<string, string>
  }) =>
    request<{
      health: 'unknown' | 'healthy' | 'degraded' | 'unreachable'
      latency_ms: number | null
      error: string | null
      models?: Array<{ id: string; owned_by?: string; enabled?: boolean }>
      repositories?: Array<Record<string, unknown>>
    }>('/api/v1/backends/probe', {
      method: 'POST',
      body: payload,
    }),
  startCliAuth: (backendId: string) =>
    request<CliAuthStateResponse>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/cli-auth/start`,
      {
        method: 'POST',
      }
    ),
  getCliAuthStatus: (backendId: string) =>
    request<CliAuthStateResponse>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/cli-auth/status`
    ),
  submitCliAuthCode: (backendId: string, code: string) =>
    request<CliAuthStateResponse>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/cli-auth/submit`,
      {
        method: 'POST',
        body: { code },
      }
    ),
  cancelCliAuth: (backendId: string) =>
    request<CliAuthStateResponse>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/cli-auth/cancel`,
      {
        method: 'POST',
      }
    ),
  startGitHubAppManifest: (payload: {
    backend_id?: string | null
    name?: string | null
    organization?: string | null
    endpoint?: string | null
    origin?: string | null
  }) =>
    request<{
      action_url: string
      manifest: string
      state: string
      backend: Backend
    }>('/api/v1/backends/github-app/manifest-start', {
      method: 'POST',
      body: payload,
    }),
  syncGitHubApp: (backendId: string) =>
    request<Backend>(
      `/api/v1/backends/${encodeURIComponent(backendId)}/github-app/sync`,
      {
        method: 'POST',
      }
    ),
}

