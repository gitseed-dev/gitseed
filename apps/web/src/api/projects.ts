import type {
  AgentRuntime,
  AgentSession,
  InitLocalProjectRepositoryRequest,
  InitLocalProjectRepositoryResponse,
  Project,
  ProjectMember,
  ProjectPolicyAttachment,
  ProjectRepository,
  ProjectRole,
  ProjectRolePreset,
  ProjectVisibility,
  ProjectWebhookConfig,
  RepoBlobResponse,
  RepoBranchesResponse,
  RepoTreeResponse,
  SandboxRunConfig,
  SandboxSession,
  SeedStage,
  SessionPushDraft,
  SessionPushResult,
  SessionWorkspaceFileContent,
  SessionWorkspaceFilesResponse,
  StagePolicy,
  WebhookTestResponse,
} from '../types'
import { request } from './http'

export const projectsApi = {
  list: (includeArchived = true, limit = 100, offset = 0) =>
    request<Project[]>(
      `/api/v1/projects?include_archived=${includeArchived}&limit=${limit}&offset=${offset}`
    ),
  get: (projectId: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(projectId)}`),
  create: (payload: {
    name: string
    slug?: string | null
    description?: string
    tags?: string[]
    visibility?: ProjectVisibility
    monthly_budget?: string | number | null
    seed_budget_cap?: string | number | null
    spend_checkpoint?: string | number | null
    max_concurrent_runs?: number | null
    backends_restricted?: boolean
    sandbox_config?: Record<string, unknown> | null
  }) =>
    request<Project>('/api/v1/projects', {
      method: 'POST',
      body: payload,
    }),
  update: (
    projectId: string,
    payload: {
      name?: string
      slug?: string
      description?: string
      tags?: string[]
      visibility?: ProjectVisibility
      monthly_budget?: string | number | null
      seed_budget_cap?: string | number | null
      spend_checkpoint?: string | number | null
      max_concurrent_runs?: number | null
      sandbox_config?: Record<string, unknown> | null
      backends_restricted?: boolean
    }
  ) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  archive: (projectId: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(projectId)}/archive`, {
      method: 'POST',
    }),
  importAvatarFromRepo: (projectId: string, repoId?: number | null) =>
    request<Project>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/avatar/from-repo${
        repoId ? `?repo_id=${encodeURIComponent(repoId)}` : ''
      }`,
      { method: 'POST' }
    ),
  restore: (projectId: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(projectId)}/restore`, {
      method: 'POST',
    }),
  listRepos: (projectId: string) =>
    request<ProjectRepository[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/repositories`),
  addRepo: (
    projectId: string,
    payload: {
      backend_id: string
      full_name: string
      default_branch?: string
      is_primary?: boolean
    }
  ) =>
    request<ProjectRepository>(`/api/v1/projects/${encodeURIComponent(projectId)}/repositories`, {
      method: 'POST',
      body: payload,
    }),
  initLocalRepo: (
    projectId: string,
    payload: InitLocalProjectRepositoryRequest = {}
  ) =>
    request<InitLocalProjectRepositoryResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/init-local`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  updateRepo: (
    projectId: string,
    repoId: number,
    payload: {
      default_branch?: string
      is_primary?: boolean
    }
  ) =>
    request<ProjectRepository>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/${encodeURIComponent(repoId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  removeRepo: (projectId: string, repoId: number) =>
    request<void>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/${encodeURIComponent(repoId)}`,
      {
        method: 'DELETE',
      }
    ),
  listRepoBranches: (projectId: string, repoId: number) =>
    request<RepoBranchesResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/${encodeURIComponent(repoId)}/branches`
    ),
  getRepoTree: (
    projectId: string,
    repoId: number,
    params?: { ref?: string; path?: string }
  ) => {
    const qs = new URLSearchParams()
    if (params?.ref) qs.set('ref', params.ref)
    if (params?.path) qs.set('path', params.path)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<RepoTreeResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/${encodeURIComponent(repoId)}/tree${suffix}`
    )
  },
  getRepoBlob: (
    projectId: string,
    repoId: number,
    params: { path: string; ref?: string }
  ) => {
    const qs = new URLSearchParams({ path: params.path })
    if (params.ref) qs.set('ref', params.ref)
    return request<RepoBlobResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/${encodeURIComponent(repoId)}/blob?${qs.toString()}`
    )
  },
  listMembers: (projectId: string) =>
    request<ProjectMember[]>(`/api/v1/projects/${encodeURIComponent(projectId)}/members`),
  addMember: (
    projectId: string,
    payload: {
      user_id: string
      role?: ProjectRole
      role_preset?: ProjectRolePreset | string | null
      allowed_stages?: SeedStage[] | null
    }
  ) =>
    request<ProjectMember>(`/api/v1/projects/${encodeURIComponent(projectId)}/members`, {
      method: 'POST',
      body: payload,
    }),
  updateMember: (
    projectId: string,
    userId: string,
    payload: {
      role?: ProjectRole
      role_preset?: ProjectRolePreset | string | null
      allowed_stages?: SeedStage[] | null
    }
  ) =>
    request<ProjectMember>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(userId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  removeMember: (projectId: string, userId: string) =>
    request<void>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(userId)}`,
      {
        method: 'DELETE',
      }
    ),
  allowBackend: (projectId: string, backendId: string) =>
    request<Project>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/backends/${encodeURIComponent(backendId)}`,
      {
        method: 'POST',
      }
    ),
  disallowBackend: (projectId: string, backendId: string) =>
    request<Project>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/backends/${encodeURIComponent(backendId)}`,
      {
        method: 'DELETE',
      }
    ),
  listPolicies: (projectId: string, policyId?: string | null) =>
    request<StagePolicy[]>(
      `/api/v1/policies/projects/${encodeURIComponent(projectId)}${
        policyId ? `?policy_id=${encodeURIComponent(policyId)}` : ''
      }`
    ),
  listAttachedPolicies: (projectId: string) =>
    request<ProjectPolicyAttachment[]>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/policies`
    ),
  updateAttachedPolicies: (
    projectId: string,
    payload: { policy_ids: string[]; default_policy_id?: string | null }
  ) =>
    request<ProjectPolicyAttachment[]>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/policies`,
      {
        method: 'PUT',
        body: payload,
      }
    ),
  getWebhooks: (projectId: string) =>
    request<ProjectWebhookConfig>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/webhooks`
    ),
  updateWebhooks: (
    projectId: string,
    payload: {
      enabled?: boolean
      secret?: string | null
      issue_label_trigger?: string
      auto_create_seed_on_issue?: boolean
      sync_pr_comments?: boolean
      auto_remediate_ci?: boolean
      auto_create_pr?: boolean
      outbound_url?: string | null
      outbound_events?: string[]
    }
  ) =>
    request<ProjectWebhookConfig>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/webhooks`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  rotateWebhookSecret: (projectId: string) =>
    request<ProjectWebhookConfig>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/webhooks/rotate-secret`,
      {
        method: 'POST',
      }
    ),
  testWebhook: (projectId: string) =>
    request<WebhookTestResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/webhooks/test`,
      {
        method: 'POST',
      }
    ),
  getSandboxConfig: (
    projectId: string,
    params?: { repo_id?: number | null; ref?: string | null }
  ) => {
    const qs = new URLSearchParams()
    if (params?.repo_id != null) qs.set('repo_id', String(params.repo_id))
    if (params?.ref) qs.set('ref', params.ref)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<SandboxRunConfig>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/config${suffix}`
    )
  },
  listSandboxes: (projectId: string, limit = 25) =>
    request<SandboxSession[]>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes?limit=${limit}`
    ),
  createSandbox: (
    projectId: string,
    payload: {
      repository_id?: number | null
      seed_id?: string | null
      ref?: string | null
      image?: string
      setup_command?: string | null
      command?: string
      artifact_globs?: string[]
      initial_stdin?: string | null
      as_root?: boolean
      kind?: 'job' | 'terminal'
      title?: string | null
    }
  ) =>
    request<SandboxSession>(`/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes`, {
      method: 'POST',
      body: payload,
    }),
  getSandbox: (projectId: string, sandboxId: string) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}`
    ),
  sendSandboxInput: (
    projectId: string,
    sandboxId: string,
    payload: { input?: string; append_newline?: boolean; eof?: boolean }
  ) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/input`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  stopSandbox: (projectId: string, sandboxId: string) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/stop`,
      {
        method: 'POST',
      }
    ),
  resumeSandbox: (projectId: string, sandboxId: string) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/resume`,
      {
        method: 'POST',
      }
    ),
  getSandboxArtifactDownloadUrl: (
    projectId: string,
    sandboxId: string,
    relPath: string
  ) =>
    `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/artifacts/${relPath
      .split('/')
      .map(encodeURIComponent)
      .join('/')}`,

  listAgentSessions: (projectId: string, savedOnly = false, limit = 30) =>
    request<AgentSession[]>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions?saved_only=${savedOnly}&limit=${limit}`
    ),
  createAgentSession: (
    projectId: string,
    payload: {
      repository_id?: number | null
      ref?: string | null
      agent_id?: string | null
      runtime?: AgentRuntime | null
      model?: string | null
      inference_backend_id?: string | null
      models_backend_id?: string | null
      provider_backend_id?: string | null
      title?: string | null
      initial_prompt?: string | null
      is_saved?: boolean
    }
  ) =>
    request<AgentSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  getAgentSession: (projectId: string, sessionId: string) =>
    request<AgentSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions/${encodeURIComponent(sessionId)}`
    ),
  updateAgentSession: (
    projectId: string,
    sessionId: string,
    payload: { title?: string | null; is_saved?: boolean | null; agent_id?: string | null }
  ) =>
    request<AgentSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions/${encodeURIComponent(sessionId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  stopAgentSession: (projectId: string, sessionId: string) =>
    request<AgentSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions/${encodeURIComponent(sessionId)}/stop`,
      {
        method: 'POST',
      }
    ),
  deleteAgentSession: (projectId: string, sessionId: string) =>
    request<{ deleted: boolean }>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent-sessions/${encodeURIComponent(sessionId)}`,
      {
        method: 'DELETE',
      }
    ),

  updateSandbox: (projectId: string, sandboxId: string, payload: { title?: string | null }) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}`,
      { method: 'PATCH', body: payload }
    ),
  deleteSandbox: (projectId: string, sandboxId: string) =>
    request<void>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}`,
      { method: 'DELETE' }
    ),
  saveSandboxArtifact: (projectId: string, sandboxId: string, path: string) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/artifacts`,
      { method: 'POST', body: { path } }
    ),
  deleteSandboxArtifact: (projectId: string, sandboxId: string, relPath: string) =>
    request<SandboxSession>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/sandboxes/${encodeURIComponent(sandboxId)}/artifacts/${relPath
        .split('/')
        .map(encodeURIComponent)
        .join('/')}`,
      { method: 'DELETE' }
    ),
  draftSessionPush: (projectId: string, kind: 'chat' | 'terminal', sessionId: string) =>
    request<SessionPushDraft>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/push/draft`,
      { method: 'POST' }
    ),
  pushSession: (
    projectId: string,
    kind: 'chat' | 'terminal',
    sessionId: string,
    payload: {
      title: string
      summary: string
      acceptance_criteria: string[]
      target_seed_id?: string | null
    }
  ) =>
    request<SessionPushResult>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/push`,
      { method: 'POST', body: payload }
    ),
  listSessionFiles: (projectId: string, kind: 'chat' | 'terminal', sessionId: string) =>
    request<SessionWorkspaceFilesResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/files`
    ),
  getSessionFile: (
    projectId: string,
    kind: 'chat' | 'terminal',
    sessionId: string,
    path: string
  ) =>
    request<SessionWorkspaceFileContent>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/file?path=${encodeURIComponent(path)}`
    ),
  saveSessionFile: (
    projectId: string,
    kind: 'chat' | 'terminal',
    sessionId: string,
    payload: { path: string; content: string }
  ) =>
    request<SessionWorkspaceFileContent>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/file`,
      { method: 'PUT', body: payload }
    ),
  deleteSessionFile: (
    projectId: string,
    kind: 'chat' | 'terminal',
    sessionId: string,
    path: string
  ) =>
    request<void>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/file?path=${encodeURIComponent(path)}`,
      { method: 'DELETE' }
    ),
  discardSessionChanges: (
    projectId: string,
    kind: 'chat' | 'terminal',
    sessionId: string,
    path?: string | null
  ) =>
    request<SessionWorkspaceFilesResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/${
        kind === 'chat' ? 'agent-sessions' : 'sandboxes'
      }/${encodeURIComponent(sessionId)}/discard`,
      { method: 'POST', body: { path: path ?? null } }
    ),
  sessionPtyUrl: (projectId: string, kind: 'chat' | 'terminal', sessionId: string) => {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${proto}//${window.location.host}/api/v1/projects/${encodeURIComponent(projectId)}/${
      kind === 'chat' ? 'agent-sessions' : 'sandboxes'
    }/${encodeURIComponent(sessionId)}/pty`
  },
}

export const localWorkspacesApi = {
  init: (
    projectId: string,
    payload: InitLocalProjectRepositoryRequest = {}
  ) =>
    request<InitLocalProjectRepositoryResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/init-local`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  linkDirectory: (
    projectId: string,
    workspacePath: string,
    defaultBranch = 'main'
  ) =>
    request<InitLocalProjectRepositoryResponse>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/repositories/init-local`,
      {
        method: 'POST',
        body: {
          workspace_path: workspacePath,
          default_branch: defaultBranch,
        },
      }
    ),
  getCloneUrl: (repoSlug: string) =>
    `${typeof window !== 'undefined' ? window.location.origin : ''}/api/v1/local-git/${encodeURIComponent(repoSlug.replace(/\.git$/i, ''))}.git`,
}

