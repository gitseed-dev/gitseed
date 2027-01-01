import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../../../api/client'
import { queryKeys } from '../../../../api/queryClient'
import { useAuth } from '../../../../context/AuthContext'
import { useData } from '../../../../context/DataContext'
import { filterStageAgentsForStage } from '../../../../utils/agents'
import { formatElapsedDuration } from '../../../../utils/format'
import { safeExternalUrl } from '../../../../utils/gitUrls'
import { STAGE_LABELS, unblockSeedBudget } from '../../../../utils/seeds'
import type {
  Approval,
  ApprovalDecision,
  PullRequestStatus,
  Run,
  Seed,
  SeedTask,
  StagePolicy,
  SuggestedFollowUpSeed,
} from '../../../../types'

function formatOrdinal(n: number): string {
  const mod100 = n % 100
  if (mod100 >= 11 && mod100 <= 13) return `${n}th`
  switch (n % 10) {
    case 1:
      return `${n}st`
    case 2:
      return `${n}nd`
    case 3:
      return `${n}rd`
    default:
      return `${n}th`
  }
}

export interface UseSeedGovernanceStateOptions {
  seed: Seed
  currentPolicy: StagePolicy | null
  approvals: Approval[]
  runs: Run[]
  tasks: SeedTask[]
  pullRequestUrl: string | null
  pullRequestStatus: PullRequestStatus | null
  canApprove: boolean
  canContribute: boolean
  canRequestChanges?: boolean
  onRefresh: () => Promise<void>
}

export function useSeedGovernanceState({
  seed,
  currentPolicy,
  approvals,
  runs,
  tasks,
  pullRequestUrl,
  pullRequestStatus,
  canApprove,
  canContribute,
  canRequestChanges,
  onRefresh,
}: UseSeedGovernanceStateOptions) {
  const effectiveCanDecide =
    canRequestChanges ??
    (canApprove ||
      (canContribute && currentPolicy?.min_approver_role !== 'maintainer'))
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const { allSeeds, agents, allEvents } = useData()

  const [activePrompt, setActivePrompt] = useState<
    'approved' | 'changes_requested' | 'rejected' | null
  >(null)
  const [comment, setComment] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [creatingFollowUpIdx, setCreatingFollowUpIdx] = useState<number | null>(
    null
  )
  const [createdFollowUps, setCreatedFollowUps] = useState<
    Record<number, { id: string; number: number }>
  >({})
  const [isBannerCollapsed, setIsBannerCollapsed] = useState(false)
  const [userPinned, setUserPinned] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('gitseed_seed_banner_pinned') !== '0'
    } catch {
      return true
    }
  })

  const [messageOpen, setMessageOpen] = useState(false)
  const [messageText, setMessageText] = useState('')
  const [messageNotice, setMessageNotice] = useState<string | null>(null)
  const messageNoticeTimerRef = useRef<number | null>(null)
  const [confirmStop, setConfirmStop] = useState(false)
  const [secondOpinionOpen, setSecondOpinionOpen] = useState(false)

  useEffect(() => {
    return () => {
      if (messageNoticeTimerRef.current !== null) {
        window.clearTimeout(messageNoticeTimerRef.current)
        messageNoticeTimerRef.current = null
      }
    }
  }, [])

  const isStaged = seed.status === 'staged'
  const isQueued = seed.status === 'queued'
  const isRunning = seed.status === 'running'
  const isStopped = seed.status === 'stopped'
  const isAwaitingApproval = seed.status === 'awaiting_approval'
  const isBlocked = seed.status === 'blocked'
  const isFailed = seed.status === 'failed'
  const isMergedOrClosed = seed.status === 'merged' || seed.status === 'closed'
  const isPinned = !isMergedOrClosed && userPinned

  const stageLabel = STAGE_LABELS[seed.stage] || seed.stage
  const minApprovers = currentPolicy?.min_approvers ?? 1
  const stageAgent = currentPolicy?.agent_id
    ? agents.find((a) => a.id === currentPolicy.agent_id)
    : undefined

  const stageEnteredMs = seed.stage_entered_at
    ? new Date(seed.stage_entered_at).getTime()
    : 0
  const latestChangesReqMs = Math.max(
    0,
    ...approvals
      .filter(
        (a) =>
          a.stage === seed.stage &&
          a.decision === 'changes_requested' &&
          Boolean(a.created_at)
      )
      .map((a) => new Date(a.created_at!).getTime())
      .filter((ms) => Number.isFinite(ms))
  )
  const cycleStartMs = Math.max(stageEnteredMs, latestChangesReqMs)

  const currentCycleRuns = [...runs]
    .filter((r) => {
      if (r.stage !== seed.stage) return false
      if (cycleStartMs && r.created_at) {
        const createdMs = new Date(r.created_at).getTime()
        if (Number.isFinite(createdMs) && createdMs < cycleStartMs - 1000) {
          return false
        }
      }
      return true
    })
    .sort(
      (a, b) =>
        new Date(a.created_at || 0).getTime() -
        new Date(b.created_at || 0).getTime()
    )

  const queuedSeeds = allSeeds
    .filter((s) => s.status === 'queued')
    .sort(
      (a, b) =>
        new Date(a.stage_entered_at || a.created_at || 0).getTime() -
        new Date(b.stage_entered_at || b.created_at || 0).getTime()
    )
  const queueIndex = queuedSeeds.findIndex((s) => s.id === seed.id)
  const queueOrdinal = formatOrdinal(queueIndex >= 0 ? queueIndex + 1 : 1)

  const activeStageRuns = (
    currentCycleRuns.length > 0 ? currentCycleRuns : runs
  ).filter(
    (r) =>
      r.stage === seed.stage &&
      (r.status === 'running' ||
        r.status === 'starting' ||
        r.status === 'queued')
  )
  const activeRun = activeStageRuns[0]
  const runningAgent = activeRun?.agent_id
    ? agents.find((a) => a.id === activeRun.agent_id)
    : stageAgent
  const activeHandles = Array.from(
    new Set(
      activeStageRuns
        .map((r) => {
          const ag = r.agent_id
            ? agents.find((a) => a.id === r.agent_id)
            : undefined
          return ag ? `@${ag.handle}` : null
        })
        .filter((h): h is string => Boolean(h))
    )
  )
  const runningAgentLabel =
    activeHandles.length > 1
      ? activeHandles.join(' & ')
      : activeHandles[0] ||
        (runningAgent ? `@${runningAgent.handle}` : 'Stage agent')
  const runningVerb = activeHandles.length > 1 ? 'are' : 'is'
  const runningFinishVerb = activeHandles.length > 1 ? 'finish' : 'finishes'
  const runningElapsed = formatElapsedDuration(
    activeRun?.started_at || seed.stage_entered_at
  )

  let latestCodeEditMs = 0
  for (const ev of allEvents) {
    if (
      ev.seed_id === seed.id &&
      ev.type === 'stage.changed' &&
      ev.data?.reason === 'code_edited' &&
      ev.occurred_at
    ) {
      const evMs = new Date(ev.occurred_at).getTime()
      if (Number.isFinite(evMs) && evMs > latestCodeEditMs) {
        latestCodeEditMs = evMs
      }
    }
  }
  const approvalCutoffMs = Math.max(stageEnteredMs || 0, latestCodeEditMs)
  const expectedHeadSha =
    (seed.stage === 'review' || seed.stage === 'merge') && pullRequestStatus?.head_sha
      ? pullRequestStatus.head_sha
      : null
  const expectedRepoName = pullRequestStatus?.repository_full_name || null

  const currentStageApprovals = approvals.filter((a) => {
    if (a.stage !== seed.stage) return false
    if (approvalCutoffMs && a.created_at) {
      const createdMs = new Date(a.created_at).getTime()
      if (Number.isFinite(createdMs) && createdMs < approvalCutoffMs) {
        return false
      }
    }
    return true
  })
  const activeApprovers = new Set<string>()
  for (const a of currentStageApprovals) {
    if (a.decision === 'changes_requested' || a.decision === 'rejected') {
      activeApprovers.clear()
    } else if (a.decision === 'approved' && a.decided_by) {
      if (expectedHeadSha && expectedRepoName) {
        const snap = (a.snapshot || {}) as Record<string, unknown>
        const heads =
          snap.commit_heads && typeof snap.commit_heads === 'object'
            ? (snap.commit_heads as Record<string, unknown>)
            : null
        const approvedSha = heads ? heads[expectedRepoName] : undefined
        if (typeof approvedSha === 'string' && approvedSha && approvedSha !== expectedHeadSha) {
          continue
        }
      }
      activeApprovers.add(a.decided_by)
    }
  }

  const latestReviewRun = [...runs]
    .filter((r) => r.stage === 'review' && r.status === 'succeeded')
    .sort(
      (a, b) =>
        new Date(b.created_at || 0).getTime() -
        new Date(a.created_at || 0).getTime()
    )[0]
  const succeededCycleReviewRuns =
    seed.stage === 'review'
      ? currentCycleRuns.filter((r) => r.status === 'succeeded')
      : []
  const reviewRunsToInspect =
    succeededCycleReviewRuns.length > 0
      ? succeededCycleReviewRuns
      : latestReviewRun
        ? [latestReviewRun]
        : []
  const rejectingReviewRuns = reviewRunsToInspect.filter(
    (r) => ((r.output || {}) as Record<string, unknown>).approved === false
  )

  const latestStageRun = [...runs]
    .filter(
      (r) =>
        (r.stage === seed.stage ||
          (seed.stage === 'plan' && r.stage === 'ideate')) &&
        r.status === 'succeeded'
    )
    .sort(
      (a, b) =>
        new Date(b.created_at || 0).getTime() -
        new Date(a.created_at || 0).getTime()
    )[0]
  const latestStageOut = (latestStageRun?.output || {}) as Record<
    string,
    unknown
  >

  const policyLimitWarningMessage = (() => {
    const rawWarn = latestStageOut.policy_limit_warning as
      | Record<string, unknown>
      | undefined
    if (seed.stage === 'ideate') {
      const count = seed.acceptance_criteria.length
      const minC = currentPolicy?.min_acceptance_criteria
      const maxC = currentPolicy?.max_acceptance_criteria
      if (typeof minC === 'number' && count < minC) {
        return `${count} ${count === 1 ? 'criterion' : 'criteria'}, policy minimum is ${minC}`
      }
      if (typeof maxC === 'number' && count > maxC) {
        return `${count} criteria, policy maximum is ${maxC}`
      }
      if (
        rawWarn?.field === 'acceptance_criteria' &&
        typeof rawWarn.message === 'string' &&
        typeof maxC === 'number' &&
        count > maxC
      ) {
        return rawWarn.message
      }
    } else if (seed.stage === 'plan') {
      const count = tasks.length
      const maxT = currentPolicy?.max_tasks
      if (typeof maxT === 'number' && count > maxT) {
        return `${count} tasks, policy maximum is ${maxT}`
      }
      if (
        rawWarn?.field === 'tasks' &&
        typeof rawWarn.message === 'string' &&
        typeof maxT === 'number' &&
        count > maxT
      ) {
        return rawWarn.message
      }
    }
    return null
  })()

  const suggestedFollowUps: SuggestedFollowUpSeed[] = (() => {
    if (seed.stage !== 'plan') return []
    const rawList = (
      Array.isArray(latestStageOut.suggested_follow_ups)
        ? latestStageOut.suggested_follow_ups
        : Array.isArray(
              (
                latestStageOut.fast_tracked_plan as
                  | Record<string, unknown>
                  | undefined
              )?.suggested_follow_ups
            )
          ? (latestStageOut.fast_tracked_plan as Record<string, unknown>)
              .suggested_follow_ups
          : []
    ) as unknown[]
    return rawList
      .filter((item): item is Record<string, unknown> =>
        Boolean(
          item &&
            typeof item === 'object' &&
            typeof (item as Record<string, unknown>).title === 'string'
        )
      )
      .map((item) => ({
        title: String(item.title || '').trim(),
        description: String(item.description || '').trim(),
        rationale: item.rationale ? String(item.rationale).trim() : null,
      }))
      .filter((item) => Boolean(item.title))
  })()

  const errorText = (err: unknown, fallback: string) =>
    err instanceof ApiError
      ? err.detail
      : err instanceof Error
        ? err.message
        : fallback

  const refreshSeedQueries = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
      queryClient.invalidateQueries({ queryKey: queryKeys.seedDetail(seed.id) }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.seedActivity(seed.id),
      }),
      queryClient.invalidateQueries({ queryKey: queryKeys.runs }),
      queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
    ])
    await onRefresh()
  }

  const handleCreateFollowUp = async (
    item: SuggestedFollowUpSeed,
    idx: number
  ) => {
    if (creatingFollowUpIdx !== null || createdFollowUps[idx]) return
    setCreatingFollowUpIdx(idx)
    setError(null)
    try {
      const descParts = [item.description || ''].filter(Boolean)
      if (item.rationale) {
        descParts.push(`_Split from #${seed.number}: ${item.rationale}_`)
      }
      const created = await api.seeds.create({
        project_id: seed.project_id,
        title: item.title,
        description: descParts.join('\n\n'),
        autonomy: seed.autonomy,
        tags: seed.tags,
        staged: true,
      })
      await api.seeds.addLink(created.id, {
        target_seed_id: seed.id,
        kind: 'follow_up',
      })
      setCreatedFollowUps((prev) => ({
        ...prev,
        [idx]: { id: created.id, number: created.number },
      }))
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({ queryKey: ['seedLinks', seed.id] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
    } catch (err) {
      setError(errorText(err, 'Failed to create follow-up seed.'))
    } finally {
      setCreatingFollowUpIdx(null)
    }
  }

  const reviewRejectedByAgent =
    seed.stage === 'review' && rejectingReviewRuns.length > 0
  const rejectingReviewerHandles = Array.from(
    new Set(
      rejectingReviewRuns.map((r) => {
        const ag = r.agent_id
          ? agents.find((a) => a.id === r.agent_id)
          : undefined
        return ag ? `@${ag.handle}` : '@reviewer'
      })
    )
  )
  const reviewFindings = rejectingReviewRuns.flatMap((r) => {
    const out = (r.output || {}) as Record<string, unknown>
    return Array.isArray(out.findings)
      ? out.findings.filter(
          (f): f is string => typeof f === 'string' && Boolean(f.trim())
        )
      : []
  })
  const reviewSummaryComment = rejectingReviewRuns
    .map((r) => {
      const out = (r.output || {}) as Record<string, unknown>
      return typeof out.summary_comment === 'string'
        ? out.summary_comment.trim()
        : ''
    })
    .filter(Boolean)
    .join(' | ')
  const defaultReviewRemediationComment =
    reviewSummaryComment || reviewFindings.join('; ') || ''
  const returnsToExecuteOnChanges =
    seed.stage === 'review' || seed.stage === 'merge'

  const isMultiOpinionStage =
    seed.stage === 'ideate' || seed.stage === 'plan' || seed.stage === 'review'
  const nonCancelledCycleRuns = currentCycleRuns.filter(
    (r) => r.status !== 'cancelled'
  )
  const usedCycleAgentIds = new Set(
    nonCancelledCycleRuns
      .filter(
        (r) =>
          r.status === 'queued' ||
          r.status === 'starting' ||
          r.status === 'running' ||
          r.status === 'succeeded'
      )
      .map((r) => r.agent_id)
      .filter((id): id is string => Boolean(id))
  )
  const eligibleSecondOpinionAgents = filterStageAgentsForStage(
    agents.filter((a) => !a.archived_at && a.enabled && a.kind === 'stage'),
    seed.stage
  ).filter((a) => !usedCycleAgentIds.has(a.id))
  const canRequestSecondOpinion =
    isAwaitingApproval &&
    isMultiOpinionStage &&
    canContribute &&
    currentPolicy?.allow_second_opinions !== false &&
    nonCancelledCycleRuns.length < 3 &&
    eligibleSecondOpinionAgents.length > 0

  const handleRequestSecondOpinion = async (agentId: string) => {
    setIsSubmitting(true)
    setError(null)
    setSecondOpinionOpen(false)
    try {
      await api.seeds.requestSecondOpinion(seed.id, { agent_id: agentId })
      await refreshSeedQueries()
    } catch (err) {
      setError(errorText(err, 'Failed to request second opinion.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const resolvedPrUrl = (() => {
    const statusUrl = safeExternalUrl(pullRequestStatus?.pull_request_url)
    if (statusUrl) return statusUrl
    const directUrl = safeExternalUrl(pullRequestUrl)
    if (directUrl) return directUrl
    for (const r of runs) {
      const out = (r.output || {}) as Record<string, unknown>
      const runPrUrl = safeExternalUrl(
        typeof out.pull_request_url === 'string' ? out.pull_request_url : null
      )
      if (runPrUrl) return runPrUrl
    }
    return null
  })()

  const isPrMergeBlocked =
    seed.stage === 'merge' &&
    ((pullRequestStatus?.state === 'open' && pullRequestStatus?.ready_to_merge === false) ||
      Boolean(seed.blocked_reason))

  const handleDecision = async (decision: ApprovalDecision) => {
    const effectiveComment =
      comment.trim() ||
      (decision === 'changes_requested' ? defaultReviewRemediationComment : '')
    if (
      (decision === 'changes_requested' || decision === 'rejected') &&
      !effectiveComment
    ) {
      setError('Please provide a comment explaining your decision.')
      return
    }
    setIsSubmitting(true)
    setError(null)
    try {
      await api.seeds.createApproval(seed.id, {
        decision,
        comment: effectiveComment || null,
      })
      setComment('')
      setActivePrompt(null)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedTasks(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedApprovals(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedActivity(seed.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.runs }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      await onRefresh()
    } catch (err) {
      setError(errorText(err, 'Failed to submit decision.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleUnblockBudget = async () => {
    setIsSubmitting(true)
    setError(null)
    try {
      await unblockSeedBudget(seed)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedActivity(seed.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      await onRefresh()
    } catch (err) {
      setError(errorText(err, 'Failed to unblock seed.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleStartSeed = async () => {
    setIsSubmitting(true)
    setError(null)
    try {
      await api.seeds.start(seed.id)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.seeds }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedDetail(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedActivity(seed.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
      ])
      await onRefresh()
    } catch (err) {
      setError(errorText(err, 'Failed to start seed.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleStopSeed = async () => {
    setIsSubmitting(true)
    setError(null)
    try {
      await api.seeds.stop(seed.id)
      setConfirmStop(false)
      setMessageOpen(false)
      await refreshSeedQueries()
    } catch (err) {
      setError(errorText(err, 'Failed to stop the agent.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleResumeSeed = async () => {
    setIsSubmitting(true)
    setError(null)
    try {
      await api.seeds.resume(seed.id)
      await refreshSeedQueries()
    } catch (err) {
      setError(errorText(err, 'Failed to resume.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleSendMessage = async () => {
    const text = messageText.trim()
    if (!text) return
    const handle = runningAgent?.handle
    const body =
      handle && !text.toLowerCase().includes(`@${handle.toLowerCase()}`)
        ? `@${handle} ${text}`
        : text
    setIsSubmitting(true)
    setError(null)
    try {
      await api.seeds.createComment(seed.id, { body })
      setMessageText('')
      setMessageOpen(false)
      if (messageNoticeTimerRef.current !== null) {
        window.clearTimeout(messageNoticeTimerRef.current)
      }
      setMessageNotice(
        `Sent. ${handle ? `@${handle}` : 'The agent'} will see it within a few seconds.`
      )
      messageNoticeTimerRef.current = window.setTimeout(() => {
        messageNoticeTimerRef.current = null
        setMessageNotice(null)
      }, 5_000)
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedComments(seed.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.seedActivity(seed.id),
        }),
      ])
    } catch (err) {
      setError(errorText(err, 'Failed to send message.'))
    } finally {
      setIsSubmitting(false)
    }
  }

  const toggleUserPinned = () => {
    setUserPinned((prev) => {
      const next = !prev
      try {
        window.localStorage.setItem(
          'gitseed_seed_banner_pinned',
          next ? '1' : '0'
        )
      } catch {
        /* ignore */
      }
      return next
    })
  }

  return {
    user,
    effectiveCanDecide,
    activePrompt,
    setActivePrompt,
    comment,
    setComment,
    isSubmitting,
    error,
    creatingFollowUpIdx,
    createdFollowUps,
    isBannerCollapsed,
    setIsBannerCollapsed,
    userPinned,
    toggleUserPinned,
    isPinned,
    messageOpen,
    setMessageOpen,
    messageText,
    setMessageText,
    messageNotice,
    confirmStop,
    setConfirmStop,
    secondOpinionOpen,
    setSecondOpinionOpen,
    isStaged,
    isQueued,
    isRunning,
    isStopped,
    isAwaitingApproval,
    isBlocked,
    isFailed,
    isMergedOrClosed,
    stageLabel,
    minApprovers,
    stageAgent,
    queueOrdinal,
    activeRun,
    runningAgentLabel,
    runningVerb,
    runningFinishVerb,
    runningElapsed,
    activeApprovers,
    policyLimitWarningMessage,
    suggestedFollowUps,
    reviewRejectedByAgent,
    rejectingReviewerHandles,
    defaultReviewRemediationComment,
    returnsToExecuteOnChanges,
    nonCancelledCycleRunsCount: nonCancelledCycleRuns.length,
    eligibleSecondOpinionAgents,
    canRequestSecondOpinion,
    resolvedPrUrl,
    isPrMergeBlocked,
    handleCreateFollowUp,
    handleRequestSecondOpinion,
    handleDecision,
    handleUnblockBudget,
    handleStartSeed,
    handleStopSeed,
    handleResumeSeed,
    handleSendMessage,
  }
}

