import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  ArrowUpRight,
  CalendarClock,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  EyeOff,
  FileCode2,
  GitBranch,
  GitCommit,
  History,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Sprout,
  SquareTerminal,
  Terminal,
} from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { formatTokens, formatUsd, stripAnsi } from '../../../utils/format'
import { safeExternalUrl } from '../../../utils/gitUrls'
import {
  formatRunDuration,
  getRoutineRunBadgeMeta,
  getSeverityClasses,
  isRoutineRunActive,
} from '../../../utils/routines'
import { MarkdownContent } from '../../common/MarkdownContent'
import {
  AutoTailFollowPill,
  AutoTailPinButton,
} from '../../common/AutoTailControls'
import { useAutoTailScroll } from '../../../hooks/useAutoTailScroll'
import { RuntimeIcon } from '../../common/ProviderIcon'
import { Tooltip } from '../../common/Tooltip'
import { RoutineReceiptModal } from './RoutineReceiptModal'
import { RoutineRunArtifactsSection } from './RoutineRunArtifactsSection'
import type {
  Agent,
  Routine,
  RoutineFindingItem,
  RoutineRun,
  RoutineRunLogsResponse,
  RoutineUsedCarryover,
  Seed,
  User,
} from '../../../types'

export interface RoutineRunInspectorProps {
  routine: Routine
  runsCount: number
  selectedRun: RoutineRun | null
  fallbackUsedCarryover?: RoutineUsedCarryover | null
  runAgent: Agent | null
  triggeredByUser: User | null
  allSeeds: Seed[]
  canModify: boolean
  nowMs: number
  logsExpanded: boolean
  runLogs: RoutineRunLogsResponse | undefined
  isCancelling: boolean
  promotingKey: string | null
  plantedSeedsByKey: Record<string, Seed>
  startingSessionKey: string | null
  togglingFindingIdx: number | null
  isAcknowledgingRun: boolean
  onToggleLogsExpanded: () => void
  onCancelRun: (runId: string) => void
  onNavigateToSeed: (seedId: string) => void
  onAcknowledgeRun: (acknowledged: boolean, ignoreRemaining?: boolean) => void
  onToggleFindingIgnored: (findingIdx: number, nextIgnored: boolean) => void
  onPlantSeed: (
    key: string,
    payload: {
      title: string
      description: string
      staged: boolean
      findingIndex?: number
    }
  ) => void
  onInvestigateInSession: (key: string, finding: RoutineFindingItem) => void
}

export const RoutineRunInspector: React.FC<RoutineRunInspectorProps> = ({
  routine,
  runsCount,
  selectedRun,
  fallbackUsedCarryover = null,
  runAgent,
  triggeredByUser,
  allSeeds,
  canModify,
  nowMs,
  logsExpanded,
  runLogs,
  isCancelling,
  promotingKey,
  plantedSeedsByKey,
  startingSessionKey,
  togglingFindingIdx,
  isAcknowledgingRun,
  onToggleLogsExpanded,
  onCancelRun,
  onNavigateToSeed,
  onAcknowledgeRun,
  onToggleFindingIgnored,
  onPlantSeed,
  onInvestigateInSession,
}) => {
  const [summaryExpanded, setSummaryExpanded] = useState(false)
  const [receiptModalOpen, setReceiptModalOpen] = useState(false)

  const cleanedRoutineLogTail = runLogs?.log_tail ? stripAnsi(runLogs.log_tail) : ''
  const isSelectedRunLive = Boolean(
    selectedRun && isRoutineRunActive(selectedRun.status)
  )
  const logTailScroll = useAutoTailScroll({
    contentKey: cleanedRoutineLogTail,
    isLive: isSelectedRunLive,
    resetKey: selectedRun?.id ?? null,
  })

  useEffect(() => {
    setSummaryExpanded(false)
    setReceiptModalOpen(false)
  }, [selectedRun?.id])

  if (!selectedRun) {
    return (
      <Card className="p-10 text-center rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs">
        <div className="flex flex-col items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-teal-500/10 border border-teal-500/20 text-teal-600 dark:text-teal-400 flex items-center justify-center">
            <CalendarClock size={20} />
          </div>
          <h3 className="font-heading text-base font-bold text-zinc-900 dark:text-zinc-100">
            {runsCount === 0 ? 'No runs recorded yet' : 'No run selected'}
          </h3>
          <p className="text-sm text-zinc-500 dark:text-zinc-400 max-w-md leading-relaxed">
            {runsCount === 0
              ? 'Run this routine now or wait for the next schedule to inspect findings and logs.'
              : 'Select a routine execution from the left panel to inspect its report and logs.'}
          </p>
        </div>
      </Card>
    )
  }

  const isSelectedRunActive = isRoutineRunActive(selectedRun.status)
  const isSelectedRunFailed =
    selectedRun.status === 'failed' || selectedRun.status === 'timed_out'
  const defaultPlantStaged = routine.seed_start_mode !== 'auto_start'

  const findingsList = selectedRun.output?.findings || []
  const runArtifacts = selectedRun.output?.artifacts || []
  const ignoredFindingSet = new Set<number>(
    (selectedRun.output?.ignored_finding_indices || []).filter(
      (idx): idx is number => typeof idx === 'number'
    )
  )
  const persistedPlantedByIdx =
    selectedRun.output?.planted_finding_seeds &&
      typeof selectedRun.output.planted_finding_seeds === 'object'
      ? selectedRun.output.planted_finding_seeds
      : {}
  const runFindingsAcknowledged = Boolean(
    selectedRun.output?.findings_acknowledged
  )
  const proposedSeeds = selectedRun.output?.proposed_seeds || []
  const createdSeedIds = selectedRun.output?.created_seed_ids || []
  const carryoverNote =
    typeof selectedRun.output?.carryover_note === 'string' &&
      selectedRun.output.carryover_note.trim()
      ? selectedRun.output.carryover_note.trim()
      : null

  const rawPersistedUsedCarryover = selectedRun.output?.used_carryover
  const effectiveUsedCarryover: RoutineUsedCarryover | null =
    rawPersistedUsedCarryover &&
      typeof rawPersistedUsedCarryover === 'object' &&
      typeof rawPersistedUsedCarryover.note === 'string' &&
      rawPersistedUsedCarryover.note.trim()
      ? rawPersistedUsedCarryover
      : fallbackUsedCarryover

  const usedCarryoverDateLabel = effectiveUsedCarryover?.from_run_at
    ? new Date(effectiveUsedCarryover.from_run_at).toLocaleDateString([], {
        month: 'short',
        day: 'numeric',
      })
    : null

  const inputTokens = selectedRun.input_tokens || 0
  const outputTokens = selectedRun.output_tokens || 0
  const selectedRunTokens = inputTokens + outputTokens
  const selectedRunCost = Number(selectedRun.cost || 0)
  const selectedRunStartedAt = selectedRun.started_at || selectedRun.created_at
  const safePrUrl = safeExternalUrl(selectedRun.output?.pull_request_url)
  const hasSignedReceipt =
    !isSelectedRunActive &&
    selectedRun.status !== 'skipped' &&
    selectedRun.status !== 'cancelled'

  const summaryText = selectedRun.summary_markdown || ''
  const shouldCollapseSummaryByDefault =
    runArtifacts.length > 0 &&
    (summaryText.length > 260 || summaryText.split('\n').length > 3)

  const badge = getRoutineRunBadgeMeta(
    selectedRun.status,
    selectedRun.outcome,
    runFindingsAcknowledged
  )

  return (
    <Card className="p-5 sm:p-6 rounded-2xl border border-zinc-200/80 dark:border-zinc-700/80 bg-white/88 dark:bg-zinc-900/88 backdrop-blur-xl shadow-xs flex flex-col gap-5">
      {/* Run Header */}
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 pb-4 border-b border-zinc-200/70 dark:border-zinc-800">
        <div className="flex flex-col gap-1.5 min-w-0">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${badge.classes}`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${badge.dotClass}`} />
              <span>{badge.label}</span>
            </span>
            {selectedRunStartedAt && (
              <span className="text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 tabular-nums">
                {new Date(selectedRunStartedAt).toLocaleString([], {
                  month: 'short',
                  day: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </span>
            )}
            {selectedRun.attempt > 1 && (
              <span className="px-2 py-0.5 rounded-md bg-zinc-100 dark:bg-zinc-800 text-xs font-medium text-zinc-600 dark:text-zinc-300 tabular-nums">
                Attempt #{selectedRun.attempt}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap text-xs sm:text-sm text-zinc-500 dark:text-zinc-400">
            {runAgent && (
              <span className="inline-flex items-center gap-1.5 font-mono text-xs sm:text-sm font-medium text-teal-700 dark:text-teal-300">
                <RuntimeIcon runtime={selectedRun.runtime} size={13} />
                <span>@{runAgent.handle}</span>
              </span>
            )}
            {selectedRun.model && selectedRun.model !== 'default' && (
              <>
                <span className="text-zinc-300 dark:text-zinc-600">·</span>
                <span className="font-mono text-xs">{selectedRun.model}</span>
              </>
            )}
            <span className="text-zinc-300 dark:text-zinc-600">·</span>
            <span>
              {selectedRun.trigger === 'manual'
                ? `Manual${triggeredByUser
                  ? ` by ${triggeredByUser.preferred_name ||
                  triggeredByUser.name ||
                  triggeredByUser.email
                  }`
                  : ''
                }`
                : selectedRun.trigger === 'api'
                  ? 'API trigger'
                  : 'Scheduled'}
            </span>
            {selectedRun.ref && (
              <>
                <span className="text-zinc-300 dark:text-zinc-600">·</span>
                <span className="inline-flex items-center gap-1 font-mono text-xs">
                  <GitBranch size={12} />
                  {selectedRun.ref}
                </span>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2.5 text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 shrink-0 tabular-nums flex-wrap">
          <div className="flex flex-col sm:items-end gap-0.5">
            {selectedRunCost > 0 && (
              <span className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                {formatUsd(selectedRunCost)}
              </span>
            )}
            <span className="text-xs text-zinc-500 dark:text-zinc-400 inline-flex items-center gap-1.5">
              {inputTokens > 0 && outputTokens > 0 ? (
                <Tooltip
                  content={`${formatTokens(inputTokens)} input · ${formatTokens(outputTokens)} output`}
                >
                  <span className="cursor-help">
                    {formatTokens(selectedRunTokens)} tok
                  </span>
                </Tooltip>
              ) : inputTokens === 0 && outputTokens > 0 ? (
                <Tooltip content="CLI or subscription runtime reported output tokens only">
                  <span className="cursor-help">
                    {formatTokens(outputTokens)} output tok
                  </span>
                </Tooltip>
              ) : inputTokens > 0 ? (
                <span>{formatTokens(inputTokens)} input tok</span>
              ) : hasSignedReceipt ? (
                <Tooltip content="This CLI runtime or subscription login did not report token usage">
                  <span className="text-zinc-400 dark:text-zinc-500 cursor-help">
                    Usage unavailable
                  </span>
                </Tooltip>
              ) : null}
              {(selectedRunTokens > 0 || hasSignedReceipt) && <span>·</span>}
              <span>
                {formatRunDuration(
                  selectedRun.started_at,
                  selectedRun.finished_at,
                  nowMs
                )}
              </span>
            </span>
          </div>

          {hasSignedReceipt && (
            <Tooltip content="Inspect and verify Ed25519-signed execution receipt">
              <button
                type="button"
                onClick={() => setReceiptModalOpen(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-zinc-100 hover:bg-teal-500/10 dark:bg-zinc-800/80 dark:hover:bg-teal-500/15 border border-zinc-200 dark:border-zinc-700/80 text-xs font-semibold text-zinc-700 dark:text-zinc-200 hover:text-teal-700 dark:hover:text-teal-300 transition cursor-pointer"
              >
                <ShieldCheck size={13} className="text-teal-500 shrink-0" />
                <span>Signed receipt</span>
              </button>
            </Tooltip>
          )}

          {isSelectedRunActive && canModify && (
            <Button
              size="sm"
              variant="danger"
              isDisabled={isCancelling}
              onPress={() => onCancelRun(selectedRun.id)}
              className="rounded-xl text-xs font-semibold cursor-pointer"
            >
              Stop
            </Button>
          )}
        </div>
      </div>

      {/* Consumed Carryover Provenance */}
      {effectiveUsedCarryover && (
        <div className="px-3.5 py-2 rounded-xl bg-teal-500/6 border border-teal-500/20 flex items-center justify-between gap-2 flex-wrap text-xs">
          <Tooltip content={effectiveUsedCarryover.note}>
            <span className="inline-flex items-center gap-1.5 font-medium text-teal-800 dark:text-teal-200 cursor-help">
              <History size={13} className="text-teal-500 shrink-0" />
              <span>
                {usedCarryoverDateLabel
                  ? `Using carryover from ${usedCarryoverDateLabel}`
                  : 'Using carryover from previous run'}
              </span>
            </span>
          </Tooltip>
          <span className="text-zinc-500 dark:text-zinc-400 truncate max-w-md">
            {effectiveUsedCarryover.note}
          </span>
        </div>
      )}

      {/* Parameterized Inputs Used */}
      {Object.keys(selectedRun.inputs || {}).length > 0 && (
        <div className="flex items-center gap-2 flex-wrap px-3.5 py-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-xs">
          <span className="font-semibold text-zinc-600 dark:text-zinc-300">
            Inputs:
          </span>
          {Object.entries(selectedRun.inputs).map(([k, v]) => (
            <span
              key={k}
              className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 font-mono text-xs text-zinc-700 dark:text-zinc-200"
            >
              {k}={String(v)}
            </span>
          ))}
        </div>
      )}

      {/* Error Banner */}
      {selectedRun.error && (
        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 flex items-start gap-3">
          <AlertTriangle
            size={16}
            className="text-rose-500 shrink-0 mt-0.5"
          />
          <div className="min-w-0 flex-1 space-y-1">
            <p className="text-sm font-semibold text-rose-800 dark:text-rose-200">
              Execution failed
            </p>
            <p className="text-xs sm:text-sm text-rose-700 dark:text-rose-300 leading-relaxed whitespace-pre-wrap break-words">
              {selectedRun.error}
            </p>
          </div>
        </div>
      )}

      {/* Branch / Commit / PR Output Strip */}
      {(selectedRun.output?.branch_name ||
        selectedRun.output?.commit_sha ||
        safePrUrl) && (
          <div className="p-3.5 rounded-xl bg-teal-500/8 border border-teal-500/25 flex items-center justify-between gap-3 flex-wrap text-xs sm:text-sm">
            <div className="flex items-center gap-3 flex-wrap font-mono text-xs text-zinc-700 dark:text-zinc-200">
              {selectedRun.output?.branch_name && (
                <span className="inline-flex items-center gap-1.5">
                  <GitBranch size={13} className="text-teal-500" />
                  <span>{selectedRun.output.branch_name}</span>
                </span>
              )}
              {selectedRun.output?.commit_sha && (
                <span className="inline-flex items-center gap-1 text-zinc-500">
                  <GitCommit size={13} />
                  <span>{selectedRun.output.commit_sha.slice(0, 8)}</span>
                </span>
              )}
            </div>
            {safePrUrl && (
              <a
                href={safePrUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline"
              >
                <span>Open Pull Request</span>
                <ExternalLink size={12} />
              </a>
            )}
          </div>
        )}

      {/* Created Seeds Strip */}
      {createdSeedIds.length > 0 && (
        <div className="p-3.5 rounded-xl bg-emerald-500/8 border border-emerald-500/25 flex items-center gap-2 flex-wrap text-xs sm:text-sm">
          <span className="font-semibold text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1.5">
            <Sprout size={14} />
            <span>Seeds Created ({createdSeedIds.length}):</span>
          </span>
          {createdSeedIds.map((sid) => {
            const matched = allSeeds.find((s) => s.id === sid)
            return (
              <button
                key={sid}
                type="button"
                onClick={() => onNavigateToSeed(sid)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-zinc-900 border border-emerald-500/30 text-xs font-medium text-zinc-800 dark:text-zinc-200 hover:border-teal-500 cursor-pointer transition"
              >
                {matched ? (
                  <>
                    <span className="font-mono font-semibold">
                      #{matched.number}
                    </span>
                    <span>{matched.title}</span>
                  </>
                ) : (
                  <span className="font-mono">{sid}</span>
                )}
                <ArrowUpRight size={12} />
              </button>
            )
          })}
        </div>
      )}

      {/* Lead with Output Deliverables (HTML dashboards, CSV/JSON exports, Markdown/Charts) */}
      {runArtifacts.length > 0 && (
        <RoutineRunArtifactsSection
          runId={selectedRun.id}
          artifacts={runArtifacts}
        />
      )}

      {/* Executive Summary Markdown (concise & collapsible when deliverable artifacts exist) */}
      {(selectedRun.summary_markdown ||
        isSelectedRunActive ||
        !isSelectedRunFailed) && (
        <div className="flex flex-col gap-2">
          <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
            Summary Report
          </h4>
          {selectedRun.summary_markdown ? (
            <div className="p-4 sm:p-5 rounded-xl bg-zinc-50/80 dark:bg-zinc-950/60 border border-zinc-200/70 dark:border-zinc-800 text-sm flex flex-col gap-2.5">
              <div
                className={
                  shouldCollapseSummaryByDefault && !summaryExpanded
                    ? 'max-h-[4.75rem] overflow-hidden relative'
                    : ''
                }
              >
                <MarkdownContent content={selectedRun.summary_markdown} />
              </div>
              {shouldCollapseSummaryByDefault && (
                <div>
                  <button
                    type="button"
                    onClick={() => setSummaryExpanded((prev) => !prev)}
                    className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
                  >
                    {summaryExpanded ? 'Show less' : 'Show full report'}
                  </button>
                </div>
              )}
            </div>
          ) : isSelectedRunActive ? (
            <div className="p-5 rounded-xl bg-sky-500/5 border border-sky-500/20 flex items-center gap-3 text-sm text-sky-700 dark:text-sky-300">
              <Loader2 size={16} className="animate-spin shrink-0" />
              <span>
                Agent is running this routine. Live container output is
                streaming below…
              </span>
            </div>
          ) : (
            <p className="text-sm text-zinc-500 dark:text-zinc-400">
              No summary report was recorded for this run.
            </p>
          )}
        </div>
      )}

      {/* Structured Findings */}
      {findingsList.length > 0 && (
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2">
              <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
                Findings ({findingsList.length})
              </h4>
              {ignoredFindingSet.size > 0 && (
                <span className="text-xs text-zinc-400 dark:text-zinc-500 tabular-nums">
                  · {ignoredFindingSet.size} ignored
                </span>
              )}
            </div>

            {canModify && (
              <div className="flex items-center gap-2">
                {runFindingsAcknowledged ? (
                  <div className="inline-flex items-center gap-2">
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/25 text-xs font-semibold">
                      <CheckCheck size={12} />
                      <span>Reviewed</span>
                    </span>
                    <button
                      type="button"
                      disabled={isAcknowledgingRun}
                      onClick={() => onAcknowledgeRun(false)}
                      className="text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200 hover:underline cursor-pointer disabled:opacity-50"
                    >
                      Reopen
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    disabled={isAcknowledgingRun}
                    onClick={() => onAcknowledgeRun(true, false)}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 border border-zinc-200 dark:border-zinc-700 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                  >
                    {isAcknowledgingRun ? (
                      <Loader2 size={12} className="animate-spin" />
                    ) : (
                      <CheckCheck size={12} className="text-teal-500" />
                    )}
                    <span>Mark reviewed</span>
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-col gap-3">
            {findingsList.map((finding, idx) => {
              const fKey = `finding-${selectedRun.id}-${idx}`
              const persistedSeedId = persistedPlantedByIdx[String(idx)]
              const planted =
                plantedSeedsByKey[fKey] ||
                (persistedSeedId
                  ? allSeeds.find((s) => s.id === persistedSeedId) || null
                  : null)
              const isIgnored =
                ignoredFindingSet.has(idx) && !planted && !persistedSeedId

              return (
                <div
                  key={fKey}
                  className={`p-4 rounded-xl border flex flex-col gap-2.5 transition ${isIgnored
                      ? 'border-zinc-200/60 dark:border-zinc-800 bg-zinc-50/40 dark:bg-zinc-900/30 opacity-65'
                      : 'border-zinc-200/80 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-800/40'
                    }`}
                >
                  <div className="flex items-start justify-between gap-2.5 flex-wrap">
                    <div className="flex items-center gap-2 flex-wrap min-w-0">
                      <span
                        className={`px-2 py-0.5 rounded-md text-xs font-semibold uppercase tracking-wide border ${getSeverityClasses(
                          finding.severity
                        )}`}
                      >
                        {finding.severity}
                      </span>
                      <span
                        className={`text-sm font-semibold ${isIgnored
                            ? 'line-through text-zinc-500 dark:text-zinc-400'
                            : 'text-zinc-900 dark:text-zinc-100'
                          }`}
                      >
                        {finding.title}
                      </span>
                      {isIgnored && (
                        <span className="px-2 py-0.5 rounded-md bg-zinc-200/70 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-400 text-xs font-medium">
                          Ignored
                        </span>
                      )}
                    </div>
                    {finding.file_path && (
                      <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-zinc-200/70 dark:bg-zinc-900 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                        <FileCode2 size={12} />
                        <span>{finding.file_path}</span>
                      </span>
                    )}
                  </div>

                  {finding.detail && !isIgnored && (
                    <p className="text-sm text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                      {finding.detail}
                    </p>
                  )}

                  {canModify && (
                    <div className="flex items-center justify-between gap-2 flex-wrap pt-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        {planted || persistedSeedId ? (
                          <button
                            type="button"
                            onClick={() =>
                              onNavigateToSeed(planted?.id || persistedSeedId!)
                            }
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                          >
                            <CheckCircle2 size={13} />
                            <span>
                              {planted
                                ? `Planted #${planted.number} (${planted.status})`
                                : `Planted Seed (${persistedSeedId})`}
                            </span>
                            <ArrowUpRight size={12} />
                          </button>
                        ) : isIgnored ? (
                          <button
                            type="button"
                            disabled={togglingFindingIdx === idx}
                            onClick={() => onToggleFindingIgnored(idx, false)}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-300 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                          >
                            {togglingFindingIdx === idx ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <RotateCcw size={12} />
                            )}
                            <span>Undo ignore</span>
                          </button>
                        ) : (
                          <>
                            <Button
                              size="sm"
                              variant="secondary"
                              isDisabled={Boolean(promotingKey)}
                              onPress={() =>
                                onPlantSeed(fKey, {
                                  title: finding.title,
                                  description: [
                                    finding.detail || '',
                                    finding.file_path
                                      ? `\nFile: \`${finding.file_path}\``
                                      : '',
                                  ]
                                    .join('\n')
                                    .trim(),
                                  staged: defaultPlantStaged,
                                  findingIndex: idx,
                                })
                              }
                              className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                            >
                              {promotingKey === fKey ? (
                                <Loader2 size={12} className="animate-spin" />
                              ) : (
                                <Sprout size={13} className="text-teal-500" />
                              )}
                              <span>
                                {defaultPlantStaged
                                  ? 'Plant Seed (Staged)'
                                  : 'Plant & Auto-Start'}
                              </span>
                            </Button>
                            <button
                              type="button"
                              disabled={Boolean(promotingKey)}
                              onClick={() =>
                                onPlantSeed(fKey, {
                                  title: finding.title,
                                  description: [
                                    finding.detail || '',
                                    finding.file_path
                                      ? `\nFile: \`${finding.file_path}\``
                                      : '',
                                  ]
                                    .join('\n')
                                    .trim(),
                                  staged: !defaultPlantStaged,
                                  findingIndex: idx,
                                })
                              }
                              className="text-xs font-medium text-zinc-500 hover:text-teal-600 dark:hover:text-teal-400 px-2 py-1 cursor-pointer transition"
                            >
                              {defaultPlantStaged
                                ? 'or Auto-Start'
                                : 'or Plant Staged'}
                            </button>

                            <Button
                              size="sm"
                              variant="ghost"
                              isDisabled={Boolean(startingSessionKey)}
                              onPress={() =>
                                onInvestigateInSession(fKey, finding)
                              }
                              className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 text-zinc-600 dark:text-zinc-300 cursor-pointer"
                            >
                              {startingSessionKey === fKey ? (
                                <Loader2 size={12} className="animate-spin" />
                              ) : (
                                <SquareTerminal size={13} />
                              )}
                              <span>Investigate</span>
                            </Button>
                          </>
                        )}
                      </div>

                      {!planted && !persistedSeedId && !isIgnored && (
                        <button
                          type="button"
                          disabled={togglingFindingIdx === idx}
                          onClick={() => onToggleFindingIgnored(idx, true)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200 hover:bg-zinc-200/60 dark:hover:bg-zinc-700/60 transition cursor-pointer disabled:opacity-50"
                        >
                          {togglingFindingIdx === idx ? (
                            <Loader2 size={12} className="animate-spin" />
                          ) : (
                            <EyeOff size={12} />
                          )}
                          <span>Ignore</span>
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Proposed Seeds */}
      {proposedSeeds.length > 0 && (
        <div className="flex flex-col gap-3">
          <h4 className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5">
            <Sparkles size={13} className="text-teal-500" />
            <span>Proposed Seed Drafts ({proposedSeeds.length})</span>
          </h4>
          <div className="flex flex-col gap-3">
            {proposedSeeds.map((draft, idx) => {
              const pKey = `proposal-${selectedRun.id}-${idx}`
              const planted = plantedSeedsByKey[pKey]
              return (
                <div
                  key={pKey}
                  className="p-4 rounded-xl border border-teal-500/25 bg-teal-500/5 flex flex-col gap-2"
                >
                  <div className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                    {draft.title}
                  </div>
                  {draft.description && (
                    <p className="text-sm text-zinc-600 dark:text-zinc-300 leading-relaxed whitespace-pre-wrap">
                      {draft.description}
                    </p>
                  )}
                  {draft.rationale && (
                    <p className="text-xs text-zinc-500 dark:text-zinc-400">
                      Rationale: {draft.rationale}
                    </p>
                  )}
                  {canModify && (
                    <div className="flex items-center gap-2 flex-wrap pt-1">
                      {planted ? (
                        <button
                          type="button"
                          onClick={() => onNavigateToSeed(planted.id)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 text-xs font-semibold cursor-pointer"
                        >
                          <CheckCircle2 size={13} />
                          <span>
                            Planted #{planted.number} ({planted.status})
                          </span>
                          <ArrowUpRight size={12} />
                        </button>
                      ) : (
                        <>
                          <Button
                            size="sm"
                            variant="secondary"
                            isDisabled={Boolean(promotingKey)}
                            onPress={() =>
                              onPlantSeed(pKey, {
                                title: draft.title,
                                description: draft.description || '',
                                staged: true,
                              })
                            }
                            className="rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                          >
                            <Sprout size={13} className="text-teal-500" />
                            <span>Plant as Staged</span>
                          </Button>
                          <Button
                            size="sm"
                            variant="primary"
                            isDisabled={Boolean(promotingKey)}
                            onPress={() =>
                              onPlantSeed(pKey, {
                                title: draft.title,
                                description: draft.description || '',
                                staged: false,
                              })
                            }
                            className="rounded-xl text-xs font-semibold bg-teal-600 hover:bg-teal-500 text-white inline-flex items-center gap-1.5 cursor-pointer"
                          >
                            <Play size={12} />
                            <span>Plant & Auto-Start</span>
                          </Button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Memory for Next Run */}
      {carryoverNote && (
        <div className="p-3.5 rounded-xl bg-zinc-100/80 dark:bg-zinc-800/60 border border-zinc-200/70 dark:border-zinc-700/60 text-sm flex flex-col gap-1">
          <span className="text-xs font-bold uppercase tracking-wider text-zinc-600 dark:text-zinc-300">
            Memory for next run
          </span>
          <span className="text-zinc-700 dark:text-zinc-200 leading-relaxed">
            {carryoverNote}
          </span>
        </div>
      )}

      {/* Collapsible Container Logs */}
      <div className="border-t border-zinc-200/70 dark:border-zinc-800 pt-3.5">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={onToggleLogsExpanded}
            className="flex-1 flex items-center justify-between text-sm font-semibold text-zinc-700 dark:text-zinc-200 hover:text-zinc-900 dark:hover:text-zinc-100 cursor-pointer py-1"
          >
            <span className="inline-flex items-center gap-2">
              <Terminal size={14} className="text-zinc-400" />
              <span>Execution Logs</span>
              {isSelectedRunActive && (
                <span className="px-2 py-0.5 rounded-md bg-sky-500/15 text-sky-600 dark:text-sky-300 text-xs font-semibold">
                  Live
                </span>
              )}
            </span>
            {logsExpanded ? (
              <ChevronDown size={15} className="text-zinc-400" />
            ) : (
              <ChevronRight size={15} className="text-zinc-400" />
            )}
          </button>

          {logsExpanded && Boolean(cleanedRoutineLogTail) && (
            <AutoTailPinButton
              isPinned={logTailScroll.isPinned}
              onToggle={logTailScroll.togglePin}
            />
          )}
        </div>

        {logsExpanded && (
          <div className="relative mt-2.5">
            <pre
              ref={logTailScroll.containerRef}
              onScroll={logTailScroll.handleScroll}
              className="p-4 rounded-xl bg-zinc-950 text-zinc-200 font-mono text-xs leading-relaxed overflow-x-auto max-h-96 overflow-y-auto border border-zinc-800 whitespace-pre-wrap"
            >
              {cleanedRoutineLogTail
                ? cleanedRoutineLogTail
                : isSelectedRunActive
                  ? 'Waiting for container log output…'
                  : 'No log output captured for this execution.'}
            </pre>

            {Boolean(cleanedRoutineLogTail) &&
              !logTailScroll.isPinned &&
              (isSelectedRunActive || logTailScroll.hasNewOutput) && (
                <AutoTailFollowPill onPinToBottom={logTailScroll.pinToBottom} />
              )}
          </div>
        )}
      </div>

      <RoutineReceiptModal
        isOpen={receiptModalOpen}
        onClose={() => setReceiptModalOpen(false)}
        runId={selectedRun.id}
        routineName={routine.name}
      />
    </Card>
  )
}
