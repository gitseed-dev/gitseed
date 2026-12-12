import type {
  Agent,
  AgentBenchmarksResponse,
  AgentKind,
  AgentRuntime,
  AgentRuntimeAvailability,
  ProposedSeedDraft,
  SeedStage,
  Skill,
} from '../types'
import { request } from './http'

export const agentsApi = {
  list: (includeArchived = false) =>
    request<Agent[]>(`/api/v1/agents?include_archived=${includeArchived}`),
  benchmarks: (params?: { project_id?: string | null; stage?: SeedStage | null }) => {
    const qs = new URLSearchParams()
    if (params?.project_id) qs.set('project_id', params.project_id)
    if (params?.stage) qs.set('stage', params.stage)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<AgentBenchmarksResponse>(`/api/v1/agents/benchmarks${suffix}`)
  },
  runtimeAvailability: () =>
    request<AgentRuntimeAvailability>('/api/v1/agents/runtimes/availability'),
  get: (agentId: string) => request<Agent>(`/api/v1/agents/${encodeURIComponent(agentId)}`),
  create: (payload: {
    name: string
    handle?: string | null
    kind?: AgentKind
    template?: string | null
    instructions?: string
    runtime?: AgentRuntime
    model?: string
    skills?: string[]
    tools?: string[]
    enabled?: boolean
  }) =>
    request<Agent>('/api/v1/agents', {
      method: 'POST',
      body: payload,
    }),
  update: (
    agentId: string,
    payload: {
      name?: string
      handle?: string
      kind?: AgentKind
      template?: string | null
      instructions?: string
      runtime?: AgentRuntime
      model?: string
      skills?: string[]
      tools?: string[]
      enabled?: boolean
    }
  ) =>
    request<Agent>(`/api/v1/agents/${encodeURIComponent(agentId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  archive: (agentId: string) =>
    request<Agent>(`/api/v1/agents/${encodeURIComponent(agentId)}/archive`, {
      method: 'POST',
    }),
  restore: (agentId: string) =>
    request<Agent>(`/api/v1/agents/${encodeURIComponent(agentId)}/restore`, {
      method: 'POST',
    }),
  chatCoordinator: (
    payload: {
      messages: Array<{ role: 'user' | 'assistant'; content: string }>
      project_id?: string | null
      seed_id?: string | null
      mode?: 'general' | 'brainstorm'
      propose_seeds?: boolean
      request_id?: string | null
    },
    options?: { signal?: AbortSignal }
  ) =>
    request<{
      reply: string
      agent_handle: string
      model: string
      input_tokens: number
      output_tokens: number
      proposed_seeds?: ProposedSeedDraft[]
      referenced_files?: string[]
    }>('/api/v1/agents/coordinator/chat', {
      method: 'POST',
      body: payload,
      signal: options?.signal,
    }),
  cancelCoordinator: (requestId?: string | null) =>
    request<{ cancelled: number }>('/api/v1/agents/coordinator/cancel', {
      method: 'POST',
      body: requestId ? { request_id: requestId } : {},
    }),
}

export const skillsApi = {
  list: (includeArchived = false) =>
    request<Skill[]>(`/api/v1/skills?include_archived=${includeArchived}`),
  get: (skillId: string) => request<Skill>(`/api/v1/skills/${encodeURIComponent(skillId)}`),
  create: (payload: {
    name: string
    slug?: string | null
    description?: string
    content?: string
  }) =>
    request<Skill>('/api/v1/skills', {
      method: 'POST',
      body: payload,
    }),
  update: (
    skillId: string,
    payload: {
      name?: string
      slug?: string
      description?: string
      content?: string
    }
  ) =>
    request<Skill>(`/api/v1/skills/${encodeURIComponent(skillId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  archive: (skillId: string) =>
    request<Skill>(`/api/v1/skills/${encodeURIComponent(skillId)}/archive`, {
      method: 'POST',
    }),
  restore: (skillId: string) =>
    request<Skill>(`/api/v1/skills/${encodeURIComponent(skillId)}/restore`, {
      method: 'POST',
    }),
}

