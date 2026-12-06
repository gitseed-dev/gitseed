import type { SessionListItem } from '../types'
import { request } from './http'

export const sessionsApi = {
  list: (params: {
    scope?: 'mine' | 'everyone'
    state?: 'running' | 'ended' | 'all'
    project_id?: string | null
    limit?: number
    offset?: number
  } = {}) => {
    const qs = new URLSearchParams()
    if (params.scope) qs.set('scope', params.scope)
    if (params.state) qs.set('state', params.state)
    if (params.project_id) qs.set('project_id', params.project_id)
    if (params.limit) qs.set('limit', String(params.limit))
    if (typeof params.offset === 'number' && params.offset > 0) {
      qs.set('offset', String(params.offset))
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<SessionListItem[]>(`/api/v1/sessions${suffix}`)
  },
  get: (kind: 'chat' | 'terminal', sessionId: string) =>
    request<SessionListItem>(
      `/api/v1/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}`
    ),
}

