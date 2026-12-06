import type { OrgSettings, ProjectRole, SeedStage, StagePolicy } from '../types'
import { request } from './http'

export const policiesApi = {
  list: () => request<StagePolicy[]>('/api/v1/policies'),
  updateOrg: (
    stage: SeedStage,
    payload: {
      enabled?: boolean
      agent_id?: string | null
      requires_approval?: boolean
      min_approvers?: number
      min_approver_role?: ProjectRole
      allow_auto_approve?: boolean
      allow_self_approval?: boolean
      allow_second_opinions?: boolean
      max_attempts?: number
      timeout_minutes?: number
      min_acceptance_criteria?: number | null
      max_acceptance_criteria?: number | null
      max_tasks?: number | null
      instructions?: string | null
    }
  ) =>
    request<StagePolicy>(`/api/v1/policies/${encodeURIComponent(stage)}`, {
      method: 'PATCH',
      body: payload,
    }),
  listProject: (projectId: string) =>
    request<StagePolicy[]>(`/api/v1/policies/projects/${encodeURIComponent(projectId)}`),
  updateProject: (
    projectId: string,
    stage: SeedStage,
    payload: {
      enabled?: boolean | null
      agent_id?: string | null
      requires_approval?: boolean | null
      min_approvers?: number | null
      min_approver_role?: ProjectRole | null
      allow_auto_approve?: boolean | null
      allow_self_approval?: boolean | null
      allow_second_opinions?: boolean | null
      max_attempts?: number | null
      timeout_minutes?: number | null
      min_acceptance_criteria?: number | null
      max_acceptance_criteria?: number | null
      max_tasks?: number | null
      instructions?: string | null
    }
  ) =>
    request<StagePolicy>(
      `/api/v1/policies/projects/${encodeURIComponent(projectId)}/${encodeURIComponent(stage)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  resetProject: (projectId: string, stage: SeedStage) =>
    request<StagePolicy>(
      `/api/v1/policies/projects/${encodeURIComponent(projectId)}/${encodeURIComponent(stage)}`,
      {
        method: 'DELETE',
      }
    ),
}

export const settingsApi = {
  get: () => request<OrgSettings>('/api/v1/settings'),
  update: (payload: Partial<OrgSettings>) =>
    request<OrgSettings>('/api/v1/settings', {
      method: 'PATCH',
      body: payload,
    }),
}

