import React, { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  DollarSign,
  ExternalLink,
  GitPullRequest,
  Loader2,
  MessageSquare,
  MessageSquareWarning,
  Pin,
  PinOff,
  Play,
  Send,
  ShieldCheck,
  Square,
  Terminal,
  XCircle,
} from 'lucide-react'
import { Button } from '@heroui/react'
import {
  formatUsd,
  getSeedAttentionReason,
  resolveRunContextWindow,
} from '../../../utils/format'
import { doesSeedStageRequireGate } from '../../../utils/seeds'
import { ContextWindowBadge } from '../../common/ContextWindowBadge'
import { GovernanceDecisionPrompt } from './banner/GovernanceDecisionPrompt'
import { extractLiveRunActivity } from './banner/liveRunActivity'
import { SecondOpinionMenu } from './banner/SecondOpinionMenu'
import { SuggestedFollowUpsCard } from './banner/SuggestedFollowUpsCard'
import { useSeedGovernanceState } from './banner/useSeedGovernanceState'
import type {
  Approval,
  PullRequestStatus,
  Run,
  Seed,
  SeedTask,
  StagePolicy,
} from '../../../types'

export interface SeedGovernanceBannerProps {
  seed: Seed
  currentPolicy: StagePolicy | null
  effectivePolicies?: StagePolicy[]
  approvals: Approval[]
  runs?: Run[]
  tasks?: SeedTask[]
  pullRequestUrl?: string | null
  pullRequestStatus?: PullRequestStatus | null
  canApprove: boolean
  canContribute: boolean
  canRequestChanges?: boolean
  onRefresh: () => Promise<void>
  onOpenPullRequest?: () => void
  onOpenRuns?: () => void
}

export const SeedGovernanceBanner: React.FC<SeedGovernanceBannerProps> = ({
  seed,
  currentPolicy,
  effectivePolicies,
  approvals,
  runs = [],
  tasks = [],
  pullRequestUrl = null,
  pullRequestStatus = null,
  canApprove,
  canContribute,
  canRequestChanges,
  onRefresh,
  onOpenPullRequest,
  onOpenRuns,
}) => {
  const [logPeekOpen, setLogPeekOpen] = useState(false)
  const s = useSeedGovernanceState({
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
  })

  const bannerRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    const root = document.documentElement
    const el = bannerRef.current
    if (!el || !s.isPinned) {
      root.style.setProperty('--seed-banner-offset', '0px')
      return
    }
    const update = () =>
      root.style.setProperty('--seed-banner-offset', `${el.offsetHeight}px`)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => {
      observer.disconnect()
      root.style.setProperty('--seed-banner-offset', '0px')
    }
  }, [s.isPinned])

  if (s.isMergedOrClosed) {
    return null
  }

  const stageRequiresGate = doesSeedStageRequireGate(
    seed,
    seed.stage,
    currentPolicy,
    effectivePolicies
  )

  const isErrorTone = s.isBlocked || s.isFailed
  const isGateTone = s.isAwaitingApproval
  const isWorkingTone = s.isRunning
  const isStagedTone = s.isStaged

  const activeRunningRun = s.isRunning
    ? runs.find(
        (r) =>
          r.stage === seed.stage &&
          (r.status === 'running' || r.status === 'starting')
      ) || runs.find((r) => r.status === 'running' || r.status === 'starting')
    : undefined
  const activeRunOutput = (activeRunningRun?.output || {}) as Record<string, unknown>
  const liveActivity = extractLiveRunActivity(activeRunOutput.log_tail)
  const activeTurnCount =
    typeof activeRunOutput.turn_count === 'number' && activeRunOutput.turn_count > 0
      ? activeRunOutput.turn_count
      : null

  const containerClasses = isErrorTone
    ? 'bg-rose-50/95 dark:bg-rose-950/90 border-rose-500/35 shadow-sm'
    : isGateTone
      ? 'bg-amber-50/95 dark:bg-amber-950/90 border-amber-500/35 shadow-sm'
      : isWorkingTone
        ? 'bg-sky-50/95 dark:bg-sky-950/90 border-sky-500/35 shadow-sm'
        : isStagedTone
          ? 'bg-indigo-50/95 dark:bg-indigo-950/90 border-indigo-500/35 shadow-sm'
          : 'bg-white/92 dark:bg-zinc-900/92 border-zinc-200/80 dark:border-zinc-700/80 shadow-xs'

  const stickyClasses = s.isPinned
    ? 'sticky top-0 z-20 max-h-[45vh] overflow-y-auto dark:ring-1 dark:ring-white/[0.04]'
    : ''

  return (
    <>
      <div
        ref={bannerRef}
        className={`${
          s.isBannerCollapsed ? 'px-3.5 py-2.5' : 'p-4 sm:p-5'
        } rounded-2xl border backdrop-blur-xl flex flex-col gap-3 ${stickyClasses} ${containerClasses}`}
      >
        <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-3 min-w-0">
          <div className="flex items-start gap-3 min-w-0 flex-1">
            <div
              className={`${
                s.isBannerCollapsed
                  ? 'w-7 h-7 rounded-lg'
                  : 'w-9 h-9 rounded-xl mt-0.5'
              } flex items-center justify-center shrink-0 ${
                isErrorTone
                  ? 'bg-rose-500/15 text-rose-600 dark:text-rose-400'
                  : isGateTone
                    ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                    : isWorkingTone
                      ? 'bg-sky-500/15 text-sky-600 dark:text-sky-400'
                      : isStagedTone
                        ? 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-400'
                        : 'bg-zinc-100 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300'
              }`}
            >
              {isErrorTone ? (
                <AlertTriangle size={s.isBannerCollapsed ? 15 : 18} />
              ) : isGateTone ? (
                <ShieldCheck size={s.isBannerCollapsed ? 15 : 18} />
              ) : isWorkingTone ? (
                <Loader2
                  size={s.isBannerCollapsed ? 15 : 18}
                  className="animate-spin"
                />
              ) : isStagedTone ? (
                <Play size={s.isBannerCollapsed ? 15 : 18} />
              ) : s.isStopped ? (
                <Square size={s.isBannerCollapsed ? 13 : 16} />
              ) : (
                <Clock size={s.isBannerCollapsed ? 15 : 18} />
              )}
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="font-heading font-bold text-sm sm:text-base text-zinc-900 dark:text-zinc-100">
                  {s.isBlocked || s.isFailed
                    ? getSeedAttentionReason(seed)
                    : s.isAwaitingApproval
                      ? seed.workflow_track === 'streamlined' &&
                        seed.stage === 'plan'
                        ? 'Spec & Plan Stage Gate'
                        : `${s.stageLabel} Stage Gate`
                      : s.isRunning
                        ? `${s.runningAgentLabel} ${s.runningVerb} working · ${s.runningElapsed}`
                        : s.isStaged
                          ? `Staged in ${s.stageLabel} · Ready to Start`
                          : s.isStopped
                            ? `Stopped in ${s.stageLabel}`
                            : `Waiting for a runner · ${s.queueOrdinal} in queue`}
                </h3>

                {s.isRunning && s.activeRun && (
                  <ContextWindowBadge
                    contextWindow={resolveRunContextWindow(s.activeRun)}
                  />
                )}

                {s.isAwaitingApproval && (
                  <>
                    <span className="px-2 py-0.5 rounded-md text-xs font-mono font-semibold bg-white/80 dark:bg-zinc-900/80 border border-zinc-200 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-300">
                      {s.activeApprovers.size} / {s.minApprovers} approvals
                    </span>
                    {currentPolicy?.min_approver_role === 'maintainer' && (
                      <span className="text-xs text-zinc-500 dark:text-zinc-400">
                        · Maintainer required
                      </span>
                    )}
                    {!canApprove &&
                      canContribute &&
                      currentPolicy?.allow_self_approval === false &&
                      currentPolicy?.min_approver_role !== 'maintainer' ? (
                        <span className="text-xs text-amber-600 dark:text-amber-400 font-medium">
                          {seed.created_by === s.user?.id
                            ? '· Self-approval disabled in Policies'
                            : '· You edited code on this seed (self-approval disabled)'}
                        </span>
                      ) : !canApprove && canContribute ? (
                        <span className="text-xs text-zinc-500 dark:text-zinc-400">
                          · Restricted to authorized {s.stageLabel} gate approvers
                        </span>
                      ) : null}
                  </>
                )}

                {s.isAwaitingApproval && s.reviewRejectedByAgent && (
                  <span className="px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 border border-amber-500/30 text-amber-700 dark:text-amber-300">
                    Changes requested by{' '}
                    {s.rejectingReviewerHandles.join(', ')}
                  </span>
                )}

                {s.isAwaitingApproval && seed.blocked_reason && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 border border-amber-500/30 text-amber-800 dark:text-amber-300">
                    <AlertTriangle size={11} className="shrink-0" />
                    <span>
                      {seed.stage === 'merge' ? 'Merge waiting' : 'Action needed'}
                    </span>
                  </span>
                )}

                {s.isAwaitingApproval && s.policyLimitWarningMessage && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 border border-amber-500/30 text-amber-800 dark:text-amber-300">
                    <AlertTriangle size={11} className="shrink-0" />
                    <span>{s.policyLimitWarningMessage}</span>
                  </span>
                )}

                {pullRequestStatus &&
                  pullRequestStatus.state === 'open' &&
                  (seed.stage === 'review' || seed.stage === 'merge') && (
                    <>
                      {pullRequestStatus.ci_status === 'pending' && (
                        <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold bg-sky-500/15 border border-sky-500/30 text-sky-700 dark:text-sky-300">
                          <Loader2 size={11} className="animate-spin shrink-0" />
                          <span>
                            {pullRequestStatus.ci_summary
                              ? `CI Running (${pullRequestStatus.ci_summary})`
                              : 'CI Pipeline Running'}
                          </span>
                        </span>
                      )}
                      {pullRequestStatus.ci_status === 'failing' && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/15 border border-rose-500/30 text-rose-700 dark:text-rose-300">
                          <XCircle size={11} className="shrink-0" />
                          <span>
                            {pullRequestStatus.ci_summary
                              ? `CI Failing (${pullRequestStatus.ci_summary})`
                              : 'CI Pipeline Failing'}
                          </span>
                        </span>
                      )}
                      {pullRequestStatus.review_status ===
                        'changes_requested' && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/15 border border-rose-500/30 text-rose-700 dark:text-rose-300">
                          <AlertCircle size={11} className="shrink-0" />
                          <span>PR Changes Requested</span>
                        </span>
                      )}
                      {pullRequestStatus.review_status ===
                        'review_required' && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 border border-amber-500/30 text-amber-700 dark:text-amber-300">
                          <Clock size={11} className="shrink-0" />
                          <span>Awaiting PR Approval</span>
                        </span>
                      )}
                      {pullRequestStatus.has_conflicts && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/15 border border-rose-500/30 text-rose-700 dark:text-rose-300">
                          <AlertTriangle size={11} className="shrink-0" />
                          <span>Merge Conflicts</span>
                        </span>
                      )}
                      {pullRequestStatus.ready_to_merge && !seed.blocked_reason && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                          <Check size={11} className="shrink-0" />
                          <span>
                            {pullRequestStatus.ci_status === 'passing'
                              ? 'CI Passing · Ready to Merge'
                              : 'Ready to Merge'}
                          </span>
                        </span>
                      )}
                    </>
                  )}

                {s.isQueued && s.stageAgent && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-mono bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 text-zinc-700 dark:text-zinc-300">
                    <Bot size={12} className="text-teal-500" />@
                    {s.stageAgent.handle}
                  </span>
                )}
              </div>

              {!s.isBannerCollapsed && (
                <p className="text-xs sm:text-sm text-zinc-600 dark:text-zinc-400 mt-0.5 wrap-break-word">
                  {s.isBlocked
                    ? `Spent ${formatUsd(seed.spent)}${
                        seed.budget_cap
                          ? ` of ${formatUsd(seed.budget_cap)} cap`
                          : ''
                      }. Raise the budget limit or approve the next spend checkpoint to resume.`
                    : s.isFailed
                      ? 'The latest stage run encountered an error. Inspect the Runs tab or click Retry in the header when ready.'
                      : s.isAwaitingApproval
                        ? seed.stage === 'merge'
                          ? seed.blocked_reason
                            ? seed.blocked_reason
                            : s.isPrMergeBlocked &&
                                pullRequestStatus?.block_reason
                              ? `${pullRequestStatus.block_reason} Merge will unlock automatically as soon as PR checks and approvals pass.`
                              : pullRequestStatus
                                ? 'PR is ready to merge. Approve to finalize this seed and merge into the default branch, or Request Changes to send back to Execute.'
                                : 'Ready to merge into the default branch. Approve to finalize this seed, or Request Changes to send back to Execute.'
                          : seed.blocked_reason
                            ? seed.blocked_reason
                            : s.reviewRejectedByAgent
                              ? 'A reviewer flagged blocking issues that should be fixed before merge. Click Request Changes to return this seed to Execute (@coder).'
                              : `Approve to advance this seed from ${s.stageLabel} to the next stage.`
                        : s.isRunning
                          ? !stageRequiresGate
                            ? `Advances automatically when ${s.runningAgentLabel} ${s.runningFinishVerb}.`
                            : `Approval opens when ${s.runningAgentLabel} ${s.runningFinishVerb}.`
                          : s.isStaged
                            ? 'This seed is staged and will not be picked up by agents until someone clicks Start Work.'
                            : s.isStopped
                              ? `The agent was stopped. Resume restarts the ${s.stageLabel} stage; the branch and anything already pushed are kept, and so are your messages.`
                              : !stageRequiresGate
                                ? `Advances automatically when ${
                                    s.stageAgent
                                      ? `@${s.stageAgent.handle}`
                                      : '@architect'
                                  } finishes.`
                                : `Approval opens when ${
                                    s.stageAgent
                                      ? `@${s.stageAgent.handle}`
                                      : '@architect'
                                  } finishes.`}
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap shrink-0">
            {s.isStaged && canContribute && (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => void s.handleStartSeed()}
                isDisabled={s.isSubmitting}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                <Play size={14} />
                <span>{s.isSubmitting ? 'Starting...' : 'Start Work'}</span>
              </Button>
            )}
            {s.isRunning && onOpenRuns && !s.confirmStop && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={onOpenRuns}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
              >
                <Terminal size={13} />
                <span>Live logs</span>
              </Button>
            )}
            {s.isRunning && canContribute && !s.confirmStop && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => s.setMessageOpen((v) => !v)}
                isDisabled={s.isSubmitting}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
              >
                <MessageSquare size={14} />
                <span>Message</span>
              </Button>
            )}
            {(s.isRunning || s.isQueued) && canContribute && !s.confirmStop && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => s.setConfirmStop(true)}
                isDisabled={s.isSubmitting}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
              >
                <Square size={12} />
                <span>Stop</span>
              </Button>
            )}
            {(s.isRunning || s.isQueued) && canContribute && s.confirmStop && (
              <div className="flex items-center gap-2 text-xs">
                <span className="text-zinc-700 dark:text-zinc-300 font-medium">
                  Stop {s.isRunning ? s.runningAgentLabel : 'this seed'}?
                </span>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void s.handleStopSeed()}
                  isDisabled={s.isSubmitting}
                  className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer bg-rose-600 hover:bg-rose-500 text-white"
                >
                  {s.isSubmitting ? (
                    <Loader2 size={12} className="animate-spin" />
                  ) : (
                    <Square size={12} />
                  )}
                  <span>Stop</span>
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => s.setConfirmStop(false)}
                  isDisabled={s.isSubmitting}
                  className="rounded-xl text-xs font-semibold cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
                >
                  Cancel
                </Button>
              </div>
            )}
            {s.isStopped && canContribute && (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => void s.handleResumeSeed()}
                isDisabled={s.isSubmitting}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {s.isSubmitting ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Play size={14} />
                )}
                <span>Resume</span>
              </Button>
            )}
            {s.resolvedPrUrl &&
              (seed.stage === 'review' || seed.stage === 'merge') && (
                <div className="inline-flex items-center gap-1">
                  {onOpenPullRequest ? (
                    <button
                      type="button"
                      onClick={onOpenPullRequest}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-white/90 dark:bg-zinc-900/90 hover:bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/30 transition cursor-pointer"
                      title="Inspect Pull Request, CI checks, comments, and diff inside GitSeed"
                    >
                      <GitPullRequest size={13} />
                      <span>
                        {pullRequestStatus?.number
                          ? `PR #${pullRequestStatus.number}`
                          : 'Pull Request'}
                      </span>
                    </button>
                  ) : null}
                  <a
                    href={s.resolvedPrUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    title="Open Pull Request on Git host in a new tab"
                    className={
                      onOpenPullRequest
                        ? 'inline-flex items-center justify-center p-1.5 rounded-xl text-xs bg-white/90 dark:bg-zinc-900/90 hover:bg-teal-500/10 text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 border border-zinc-200 dark:border-zinc-700/80 transition cursor-pointer'
                        : 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-white/90 dark:bg-zinc-900/90 hover:bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/30 transition cursor-pointer'
                    }
                  >
                    {!onOpenPullRequest && (
                      <>
                        <GitPullRequest size={13} />
                        <span>View Pull Request</span>
                      </>
                    )}
                    <ExternalLink size={12} />
                  </a>
                </div>
              )}
            {s.isBlocked && canContribute && (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => void s.handleUnblockBudget()}
                isDisabled={s.isSubmitting}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                <DollarSign size={14} />
                <span>Add $25 &amp; Unblock</span>
              </Button>
            )}

            {s.isAwaitingApproval && canApprove && (
              <span
                className="inline-flex"
                title={
                  s.isPrMergeBlocked
                    ? pullRequestStatus?.block_reason ||
                      'Pull Request checks, approvals, or merge conflicts must be resolved before merging.'
                    : undefined
                }
              >
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  onClick={() =>
                    s.setActivePrompt(
                      s.activePrompt === 'approved' ? null : 'approved'
                    )
                  }
                  isDisabled={s.isSubmitting || s.isPrMergeBlocked}
                  className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <Check size={14} />
                  <span>
                    {seed.stage === 'merge'
                      ? s.isPrMergeBlocked
                        ? 'Merge Locked (PR Not Ready)'
                        : 'Approve & Merge'
                      : `Approve ${s.stageLabel}`}
                  </span>
                </Button>
              </span>
            )}

            {s.canRequestSecondOpinion && (
              <SecondOpinionMenu
                isOpen={s.secondOpinionOpen}
                onToggleOpen={() => s.setSecondOpinionOpen((v) => !v)}
                onClose={() => s.setSecondOpinionOpen(false)}
                isSubmitting={s.isSubmitting}
                stageLabel={s.stageLabel}
                nonCancelledCycleRunsCount={s.nonCancelledCycleRunsCount}
                eligibleAgents={s.eligibleSecondOpinionAgents}
                onSelectAgent={(agentId) =>
                  void s.handleRequestSecondOpinion(agentId)
                }
              />
            )}

            {s.isAwaitingApproval && s.effectiveCanDecide && (
              <>
                <Button
                  type="button"
                  variant={s.reviewRejectedByAgent ? 'primary' : 'secondary'}
                  size="sm"
                  onClick={() => {
                    const next =
                      s.activePrompt === 'changes_requested'
                        ? null
                        : 'changes_requested'
                    s.setActivePrompt(next)
                    if (
                      next === 'changes_requested' &&
                      !s.comment.trim() &&
                      s.defaultReviewRemediationComment
                    ) {
                      s.setComment(
                        `Fix the issues identified during review: ${s.defaultReviewRemediationComment}`
                      )
                    }
                  }}
                  isDisabled={s.isSubmitting}
                  className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
                >
                  <MessageSquareWarning size={14} />
                  <span>Request Changes</span>
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    s.setActivePrompt(
                      s.activePrompt === 'rejected' ? null : 'rejected'
                    )
                  }
                  isDisabled={s.isSubmitting}
                  className="rounded-xl text-xs font-semibold text-rose-600 dark:text-rose-400 flex items-center gap-1.5 cursor-pointer border border-zinc-200 dark:border-zinc-700/80"
                >
                  <XCircle size={14} />
                  <span>Reject &amp; close</span>
                </Button>
              </>
            )}

            <div className="inline-flex items-center gap-0.5 ml-0.5">
              <button
                type="button"
                onClick={s.toggleUserPinned}
                title={
                  s.userPinned
                    ? 'Unpin banner so it scrolls normally with the page'
                    : 'Pin banner to top while scrolling'
                }
                aria-label={s.userPinned ? 'Unpin banner' : 'Pin banner'}
                className="p-1.5 rounded-lg text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-black/5 dark:hover:bg-white/10 transition cursor-pointer"
              >
                {s.userPinned ? <PinOff size={13} /> : <Pin size={13} />}
              </button>
              <button
                type="button"
                onClick={() => s.setIsBannerCollapsed((prev) => !prev)}
                title={
                  s.isBannerCollapsed
                    ? 'Expand banner details'
                    : 'Compact banner'
                }
                aria-label={
                  s.isBannerCollapsed ? 'Expand banner' : 'Compact banner'
                }
                className="p-1.5 rounded-lg text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-black/5 dark:hover:bg-white/10 transition cursor-pointer"
              >
                {s.isBannerCollapsed ? (
                  <ChevronDown size={14} />
                ) : (
                  <ChevronUp size={14} />
                )}
              </button>
            </div>
          </div>
        </div>

        {s.isRunning && !s.isBannerCollapsed && (
          <div
            data-testid="seed-live-activity-ticker"
            className="rounded-xl border border-sky-500/20 bg-white/75 dark:bg-zinc-950/50 overflow-hidden"
          >
            <div className="px-3 py-2 flex items-center justify-between gap-3 text-xs">
              <button
                type="button"
                onClick={() =>
                  liveActivity.tailLines.length > 0 && setLogPeekOpen((v) => !v)
                }
                disabled={liveActivity.tailLines.length === 0}
                className="flex items-center gap-2 min-w-0 flex-1 text-left cursor-pointer disabled:cursor-default"
                title={
                  liveActivity.tailLines.length > 0
                    ? 'Click to peek recent runner output'
                    : undefined
                }
              >
                <span className="w-1.5 h-1.5 rounded-full bg-sky-500 animate-pulse shrink-0" />
                {activeTurnCount !== null && (
                  <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-700 dark:text-sky-300 border border-sky-500/20 shrink-0">
                    Turn {activeTurnCount}
                  </span>
                )}
                <span className="font-mono text-[11px] text-zinc-700 dark:text-zinc-300 truncate">
                  {liveActivity.latestLine || 'Starting container & preparing workspace…'}
                </span>
                {liveActivity.tailLines.length > 1 && (
                  <span className="text-zinc-400 shrink-0">
                    {logPeekOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  </span>
                )}
              </button>
              {onOpenRuns && (
                <button
                  type="button"
                  onClick={onOpenRuns}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 dark:text-sky-300 hover:underline shrink-0 cursor-pointer"
                >
                  <span>View full logs</span>
                  <ArrowRight size={11} />
                </button>
              )}
            </div>
            {logPeekOpen && liveActivity.tailLines.length > 0 && (
              <pre className="px-3 py-2.5 text-[11px] leading-relaxed font-mono text-zinc-200 bg-zinc-950 border-t border-zinc-800 max-h-36 overflow-y-auto whitespace-pre-wrap break-words">
                {liveActivity.tailLines.join('\n')}
              </pre>
            )}
          </div>
        )}

        {s.messageOpen && s.isRunning && (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              void s.handleSendMessage()
            }}
            className="flex items-center gap-1.5 pl-3 pr-1.5 py-1.5 rounded-xl bg-white/90 dark:bg-zinc-900/90 border border-zinc-200 dark:border-zinc-700/80 focus-within:border-teal-500 transition"
          >
            <input
              autoFocus
              value={s.messageText}
              onChange={(e) => s.setMessageText(e.target.value)}
              onKeyDown={(e) => e.key === 'Escape' && s.setMessageOpen(false)}
              placeholder={`Tell ${s.runningAgentLabel} something while it works…`}
              className="flex-1 min-w-0 bg-transparent text-sm text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none"
            />
            <button
              type="submit"
              disabled={!s.messageText.trim() || s.isSubmitting}
              title="Send"
              className="h-8 w-8 rounded-lg bg-teal-600 hover:bg-teal-500 disabled:opacity-40 text-white flex items-center justify-center cursor-pointer shrink-0"
            >
              {s.isSubmitting ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Send size={14} />
              )}
            </button>
          </form>
        )}

        {s.messageNotice && (
          <div className="text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-1.5">
            <Check size={13} className="shrink-0" />
            {s.messageNotice}
          </div>
        )}

        {s.error && (
          <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs text-rose-600 dark:text-rose-400 flex items-center gap-2">
            <AlertCircle size={14} className="shrink-0" />
            <span>{s.error}</span>
          </div>
        )}

        {s.activePrompt && s.isAwaitingApproval && (
          <GovernanceDecisionPrompt
            activePrompt={s.activePrompt}
            stage={seed.stage}
            stageLabel={s.stageLabel}
            returnsToExecuteOnChanges={s.returnsToExecuteOnChanges}
            comment={s.comment}
            onChangeComment={s.setComment}
            defaultReviewRemediationComment={s.defaultReviewRemediationComment}
            isSubmitting={s.isSubmitting}
            onCancel={() => {
              s.setActivePrompt(null)
              s.setComment('')
            }}
            onSubmit={(decision) => void s.handleDecision(decision)}
          />
        )}
      </div>

      {s.isAwaitingApproval &&
        seed.stage === 'plan' &&
        s.suggestedFollowUps.length > 0 && (
          <SuggestedFollowUpsCard
            suggestedFollowUps={s.suggestedFollowUps}
            maxTasks={currentPolicy?.max_tasks ?? 5}
            canContribute={canContribute}
            creatingFollowUpIdx={s.creatingFollowUpIdx}
            createdFollowUps={s.createdFollowUps}
            onCreateFollowUp={(item, idx) =>
              void s.handleCreateFollowUp(item, idx)
            }
          />
        )}
    </>
  )
}
