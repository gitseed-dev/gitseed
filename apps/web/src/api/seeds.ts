import type {
  Approval,
  ApprovalDecision,
  FollowUpSuggestionsResponse,
  GovernanceReceiptEnvelope,
  PullRequestCommentItem,
  PullRequestStatus,
  ReceiptPublicKey,
  Run,
  Seed,
  SeedAttachment,
  SeedAutonomy,
  SeedChangesResponse,
  SeedComment,
  SeedLinkItem,
  SeedStage,
  SeedTask,
  TaskStatus,
  WorkflowTrack,
} from '../types'
import { ApiError, notifyUnauthorized, request } from './http'

export const receiptsApi = {
  getPublicKey: () => request<ReceiptPublicKey>('/api/v1/receipts/public-key'),
}

export const seedsApi = {
  list: (
    projectId?: string | null,
    limit = 100,
    offset = 0,
    options?: { openOnly?: boolean }
  ) => {
    const qs = new URLSearchParams({ limit: String(limit) })
    if (projectId) qs.set('project_id', projectId)
    if (offset > 0) qs.set('offset', String(offset))
    if (options?.openOnly) qs.set('open_only', 'true')
    return request<Seed[]>(`/api/v1/seeds?${qs.toString()}`)
  },
  get: (seedId: string) => request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}`),
  getReceipt: (seedId: string) =>
    request<GovernanceReceiptEnvelope>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/receipt`
    ),
  create: (payload: {
    project_id: string
    title: string
    description?: string
    specification?: string
    acceptance_criteria?: string[]
    plan?: string | null
    tags?: string[]
    stage?: SeedStage | null
    fast_track?: boolean
    workflow_track?: WorkflowTrack | null
    policy_id?: string | null
    autonomy?: SeedAutonomy
    budget_cap?: string | number | null
    staged?: boolean | null
    ideate_agent_ids?: string[]
  }) =>
    request<Seed>('/api/v1/seeds', {
      method: 'POST',
      body: payload,
    }),
  start: (seedId: string) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/start`, {
      method: 'POST',
    }),
  update: (
    seedId: string,
    payload: {
      title?: string
      description?: string
      specification?: string
      acceptance_criteria?: string[]
      plan?: string | null
      tags?: string[]
      autonomy?: SeedAutonomy
      workflow_track?: WorkflowTrack
      policy_id?: string | null
      budget_cap?: string | number | null
    }
  ) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  advance: (
    seedId: string,
    stage?: SeedStage | null,
    fastTrack?: boolean,
    workflowTrack?: WorkflowTrack | null
  ) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/advance`, {
      method: 'POST',
      body: {
        ...(stage ? { stage } : {}),
        ...(fastTrack ? { fast_track: true } : {}),
        ...(workflowTrack ? { workflow_track: workflowTrack } : {}),
      },
    }),
  approveCheckpoint: (seedId: string, approvedThrough: string | number) =>
    request<Seed>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/approve-checkpoint`,
      {
        method: 'POST',
        body: { approved_through: approvedThrough },
      }
    ),
  close: (seedId: string) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/close`, {
      method: 'POST',
    }),
  reopen: (seedId: string) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/reopen`, {
      method: 'POST',
    }),
  /** Stop the agent working on the seed (cancels its run); the seed waits as 'stopped' */
  stop: (seedId: string) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/stop`, {
      method: 'POST',
    }),
  /** Re-queue a stopped seed's current stage */
  resume: (seedId: string) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/resume`, {
      method: 'POST',
    }),
  /** Send a seed back to an earlier stage (resets approvals from there on) */
  moveBack: (seedId: string, payload: { stage: SeedStage; reason: string }) =>
    request<Seed>(`/api/v1/seeds/${encodeURIComponent(seedId)}/move-back`, {
      method: 'POST',
      body: payload,
    }),
  /** Request an additional stage agent run (second opinion) for Ideate, Plan, or Review */
  requestSecondOpinion: (
    seedId: string,
    payload: { agent_id: string; compute_backend_id?: string | null }
  ) =>
    request<Run>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/second-opinion`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  /** Select which agent run's draft (or 'original') is active on the seed for Ideate or Plan */
  selectRun: (seedId: string, runId: string) =>
    request<Seed>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/select-run/${encodeURIComponent(runId)}`,
      {
        method: 'POST',
      }
    ),
  listAttachments: (seedId: string) =>
    request<SeedAttachment[]>(`/api/v1/seeds/${encodeURIComponent(seedId)}/attachments`),
  /** Upload one file (raw body; the server keeps its name and type) */
  uploadAttachment: async (seedId: string, file: File): Promise<SeedAttachment> => {
    const res = await fetch(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/attachments?filename=${encodeURIComponent(file.name || 'pasted-file')}`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': file.type || 'application/octet-stream',
          Accept: 'application/json',
          'X-GitSeed-CSRF': '1',
        },
        body: file,
      }
    )
    if (!res.ok) {
      if (res.status === 401) {
        notifyUnauthorized()
      }
      let detail = `Upload failed (HTTP ${res.status})`
      try {
        const data = (await res.json()) as { detail?: unknown }
        if (typeof data?.detail === 'string') detail = data.detail
      } catch {
        /* not JSON */
      }
      throw new ApiError(res.status, detail)
    }
    return (await res.json()) as SeedAttachment
  },
  deleteAttachment: (seedId: string, attachmentId: string) =>
    request<void>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/attachments/${encodeURIComponent(attachmentId)}`,
      { method: 'DELETE' }
    ),
  attachmentDownloadUrl: (seedId: string, attachmentId: string) =>
    `/api/v1/seeds/${encodeURIComponent(seedId)}/attachments/${encodeURIComponent(attachmentId)}/download`,
  listLinks: (seedId: string) =>
    request<SeedLinkItem[]>(`/api/v1/seeds/${encodeURIComponent(seedId)}/links`),
  addLink: (
    seedId: string,
    payload: { target_seed_id: string; kind?: 'related' | 'follow_up' }
  ) =>
    request<SeedLinkItem>(`/api/v1/seeds/${encodeURIComponent(seedId)}/links`, {
      method: 'POST',
      body: payload,
    }),
  deleteLink: (seedId: string, linkId: string) =>
    request<void>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/links/${encodeURIComponent(linkId)}`,
      { method: 'DELETE' }
    ),
  listFollowUpSuggestions: (seedId: string) =>
    request<FollowUpSuggestionsResponse>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/follow-up-suggestions`
    ),
  plantFollowUpSuggestion: (
    seedId: string,
    index: number,
    payload: { start?: boolean } = {}
  ) =>
    request<Seed>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/follow-up-suggestions/${index}/plant`,
      { method: 'POST', body: { start: Boolean(payload.start) } }
    ),
  dismissFollowUpSuggestion: (seedId: string, index: number) =>
    request<FollowUpSuggestionsResponse>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/follow-up-suggestions/${index}/dismiss`,
      { method: 'POST' }
    ),
  listTasks: (seedId: string) =>
    request<SeedTask[]>(`/api/v1/seeds/${encodeURIComponent(seedId)}/tasks`),
  listRuns: (seedId: string, limit = 200) =>
    request<Run[]>(
      `/api/v1/runs?seed_id=${encodeURIComponent(seedId)}&limit=${limit}`
    ),
  createTask: (
    seedId: string,
    payload: {
      title: string
      description?: string
      position?: number | null
    }
  ) =>
    request<SeedTask>(`/api/v1/seeds/${encodeURIComponent(seedId)}/tasks`, {
      method: 'POST',
      body: payload,
    }),
  updateTask: (
    seedId: string,
    taskId: string,
    payload: {
      title?: string
      description?: string
      position?: number | null
      status?: TaskStatus
    }
  ) =>
    request<SeedTask>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/tasks/${encodeURIComponent(taskId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  deleteTask: (seedId: string, taskId: string) =>
    request<void>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/tasks/${encodeURIComponent(taskId)}`,
      {
        method: 'DELETE',
      }
    ),
  listApprovals: (seedId: string, stage?: SeedStage) =>
    request<Approval[]>(
      stage
        ? `/api/v1/seeds/${encodeURIComponent(seedId)}/approvals?stage=${encodeURIComponent(stage)}`
        : `/api/v1/seeds/${encodeURIComponent(seedId)}/approvals`
    ),
  createApproval: (
    seedId: string,
    payload: {
      decision: ApprovalDecision
      comment?: string | null
    }
  ) =>
    request<Approval>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/approvals`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  listComments: (seedId: string) =>
    request<SeedComment[]>(`/api/v1/seeds/${encodeURIComponent(seedId)}/comments`),
  createComment: (seedId: string, payload: { body: string }) =>
    request<SeedComment>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/comments`,
      {
        method: 'POST',
        body: payload,
      }
    ),
  updateComment: (
    seedId: string,
    commentId: string,
    payload: { body: string }
  ) =>
    request<SeedComment>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/comments/${encodeURIComponent(commentId)}`,
      {
        method: 'PATCH',
        body: payload,
      }
    ),
  deleteComment: (seedId: string, commentId: string) =>
    request<SeedComment>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/comments/${encodeURIComponent(commentId)}`,
      {
        method: 'DELETE',
      }
    ),
  getChanges: (seedId: string, repoId?: number | null) =>
    request<SeedChangesResponse>(
      repoId
        ? `/api/v1/seeds/${encodeURIComponent(seedId)}/changes?repo_id=${encodeURIComponent(String(repoId))}`
        : `/api/v1/seeds/${encodeURIComponent(seedId)}/changes`
    ),
  createPullRequest: (seedId: string, repoId?: number | null) =>
    request<PullRequestStatus>(
      repoId
        ? `/api/v1/seeds/${encodeURIComponent(seedId)}/pull-request?repo_id=${encodeURIComponent(String(repoId))}`
        : `/api/v1/seeds/${encodeURIComponent(seedId)}/pull-request`,
      {
        method: 'POST',
      }
    ),
  createPullRequestComment: (
    seedId: string,
    payload: {
      body: string
      repo_id?: number | null
      mirror_to_seed?: boolean
    }
  ) =>
    request<PullRequestCommentItem>(
      `/api/v1/seeds/${encodeURIComponent(seedId)}/pull-request/comments`,
      {
        method: 'POST',
        body: payload,
      }
    ),
}

