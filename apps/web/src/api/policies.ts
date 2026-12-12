import type {
  OrgSettings,
  PolicyDefinition,
  ProjectRole,
  SeedStage,
  StagePolicy,
} from '../types'
import { request } from './http'

export interface StagePolicyMutationPayload {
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

function withPolicyQuery(basePath: string, policyId?: string | null): string {
  if (!policyId) return basePath
  return `${basePath}?policy_id=${encodeURIComponent(policyId)}`
}

export const policiesApi = {
  listDefinitions: (includeArchived = false) =>
    request<PolicyDefinition[]>(
      `/api/v1/policies/definitions${includeArchived ? '?include_archived=true' : ''}`
    ),
  getDefinition: (policyId: string) =>
    request<PolicyDefinition>(
      `/api/v1/policies/definitions/${encodeURIComponent(policyId)}`
    ),
  createDefinition: (payload: {
    name: string
    slug?: string | null
    description?: string
    is_org_default?: boolean
    clone_from_policy_id?: string | null
    stage_agents?: Partial<Record<SeedStage, string | null>> | null
  }) =>
    request<PolicyDefinition>('/api/v1/policies/definitions', {
      method: 'POST',
      body: payload,
    }),
  updateDefinition: (
    policyId: string,
    payload: {
      name?: string
      slug?: string
      description?: string
      is_org_default?: boolean
    }
  ) =>
    request<PolicyDefinition>(
      `/api/v1/policies/definitions/${encodeURIComponent(policyId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  deleteDefinition: (policyId: string) =>
    request<void>(
      `/api/v1/policies/definitions/${encodeURIComponent(policyId)}`,
      {
        method: 'DELETE',
      }
    ),
  updateDefinitionStage: (
    policyId: string,
    stage: SeedStage,
    payload: StagePolicyMutationPayload
  ) =>
    request<StagePolicy>(
      `/api/v1/policies/definitions/${encodeURIComponent(policyId)}/stages/${encodeURIComponent(stage)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  list: (policyId?: string | null) =>
    request<StagePolicy[]>(withPolicyQuery('/api/v1/policies', policyId)),
  updateOrg: (
    stage: SeedStage,
    payload: StagePolicyMutationPayload,
    policyId?: string | null
  ) =>
    request<StagePolicy>(
      withPolicyQuery(`/api/v1/policies/${encodeURIComponent(stage)}`, policyId),
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  listProject: (projectId: string, policyId?: string | null) =>
    request<StagePolicy[]>(
      withPolicyQuery(
        `/api/v1/policies/projects/${encodeURIComponent(projectId)}`,
        policyId
      )
    ),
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
    },
    policyId?: string | null
  ) =>
    request<StagePolicy>(
      withPolicyQuery(
        `/api/v1/policies/projects/${encodeURIComponent(projectId)}/${encodeURIComponent(stage)}`,
        policyId
      ),
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  resetProject: (projectId: string, stage: SeedStage, policyId?: string | null) =>
    request<StagePolicy>(
      withPolicyQuery(
        `/api/v1/policies/projects/${encodeURIComponent(projectId)}/${encodeURIComponent(stage)}`,
        policyId
      ),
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

