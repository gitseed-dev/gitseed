import React from 'react'
import {
  AlertCircle,
  Check,
  Columns2,
  GitBranch,
  GitCommit,
  ListChecks,
  Loader2,
} from 'lucide-react'
import { formatDurationMs, formatTokens, formatUsd } from '../../../../utils/format'
import { STAGE_LABELS } from '../../../../utils/seeds'
import { MarkdownContent } from '../../../common/MarkdownContent'
import { Modal } from '../../../common/Modal'
import type { Agent, Run, SeedStage } from '../../../../types'

export interface SeedDraftCompareModalProps {
  compareStage: SeedStage | null
  compareRunAId: string
  compareRunBId: string
  onChangeCompareRunAId: (id: string) => void
  onChangeCompareRunBId: (id: string) => void
  onSwitchCompareStage: (stage: SeedStage) => void
  onClose: () => void
  getAllStageRuns: (stage: SeedStage) => Run[]
  agents: Agent[]
  resolveRunAgentHandle: (run: Run) => string
  canEditSpec: boolean
  canEditPlan: boolean
  activeIdeateRunId: string | null
  activePlanRunId: string | null
  selectingRunId: string | null
  onSelectDraftRun: (runId: string, stage: 'ideate' | 'plan') => void
}

export const SeedDraftCompareBody: React.FC<
  Omit<SeedDraftCompareModalProps, 'onClose'>
> = ({
  compareStage,
  compareRunAId,
  compareRunBId,
  onChangeCompareRunAId,
  onChangeCompareRunBId,
  onSwitchCompareStage,
  getAllStageRuns,
  agents,
  resolveRunAgentHandle,
  canEditSpec,
  canEditPlan,
  activeIdeateRunId,
  activePlanRunId,
  selectingRunId,
  onSelectDraftRun,
}) => {
  if (!compareStage) return null

  const stageRuns = getAllStageRuns(compareStage)
  const comparableStages = (
    ['ideate', 'plan', 'execute', 'review'] as SeedStage[]
  ).filter((st) => getAllStageRuns(st).length >= 2)
  const runA =
    stageRuns.find((r) => r.id === compareRunAId) || stageRuns[0] || null
  const runB =
    stageRuns.find((r) => r.id === compareRunBId) ||
    stageRuns[stageRuns.length - 1] ||
    null
  const stageUnlocked =
    (compareStage === 'ideate' && canEditSpec) ||
    (compareStage === 'plan' && canEditPlan)

  const renderRunColumn = (
    slotLabel: string,
    selectedRun: Run | null,
    onSelectId: (nextId: string) => void
  ) => {
    if (!selectedRun) {
      return (
        <div className="p-4 rounded-xl border border-zinc-200 dark:border-zinc-800 text-xs text-zinc-500">
          No run available.
        </div>
      )
    }
    const handle = resolveRunAgentHandle(selectedRun)
    const ag = selectedRun.agent_id
      ? agents.find((a) => a.id === selectedRun.agent_id)
      : undefined
    const runtimeName = selectedRun.runtime || ag?.runtime || 'cli'
    const modelName = selectedRun.model || ag?.model || 'default'
    const out = (selectedRun.output || {}) as Record<string, unknown>
    const durationMs =
      selectedRun.started_at && selectedRun.finished_at
        ? Math.max(
            0,
            new Date(selectedRun.finished_at).getTime() -
              new Date(selectedRun.started_at).getTime()
          )
        : null
    const isCurrentDraft =
      (compareStage === 'ideate' && activeIdeateRunId === selectedRun.id) ||
      (compareStage === 'plan' && activePlanRunId === selectedRun.id)

    const criteriaList = Array.isArray(out.acceptance_criteria)
      ? out.acceptance_criteria.filter(
          (c): c is string => typeof c === 'string' && Boolean(c.trim())
        )
      : []
    const planTasks = Array.isArray(out.tasks)
      ? out.tasks.filter(
          (t): t is Record<string, unknown> =>
            Boolean(t) && typeof t === 'object'
        )
      : []
    const execSummary =
      typeof out.summary_comment === 'string' && out.summary_comment.trim()
        ? out.summary_comment.trim()
        : typeof out.summary === 'string' && out.summary.trim()
          ? out.summary.trim()
          : ''
    const execBranchName =
      typeof out.branch_name === 'string' && out.branch_name.trim()
        ? out.branch_name.trim()
        : null
    const execCommitSha =
      typeof out.commit_sha === 'string' && out.commit_sha.trim()
        ? out.commit_sha.trim()
        : null
    const execCompletedTaskIds = Array.isArray(out.completed_task_ids)
      ? out.completed_task_ids.filter(
          (tid): tid is string => typeof tid === 'string' && Boolean(tid.trim())
        )
      : []
    const execFiles = Array.isArray(out.files_modified)
      ? out.files_modified.filter((f): f is string => typeof f === 'string')
      : Array.isArray(out.files_changed)
        ? out.files_changed.filter((f): f is string => typeof f === 'string')
        : []
    const reviewFindings = Array.isArray(out.findings)
      ? out.findings.filter(
          (f): f is string => typeof f === 'string' && Boolean(f.trim())
        )
      : []

    return (
      <div className="rounded-2xl border border-zinc-200 dark:border-zinc-700/80 bg-zinc-50/60 dark:bg-zinc-950/60 p-4 flex flex-col gap-3 min-w-0">
        <div className="flex flex-col gap-2 pb-3 border-b border-zinc-200/80 dark:border-zinc-800">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              {slotLabel}
            </span>
            <div className="flex items-center gap-1.5">
              {isCurrentDraft && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-teal-500/15 text-teal-700 dark:text-teal-300 border border-teal-500/30">
                  <Check size={10} />
                  <span>Active Draft</span>
                </span>
              )}
              {stageUnlocked &&
                selectedRun.status === 'succeeded' &&
                (compareStage === 'ideate' || compareStage === 'plan') && (
                  <button
                    type="button"
                    disabled={Boolean(selectingRunId) || isCurrentDraft}
                    onClick={() => onSelectDraftRun(selectedRun.id, compareStage)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-teal-600 hover:bg-teal-500 disabled:opacity-50 text-white transition cursor-pointer"
                  >
                    {selectingRunId === selectedRun.id ? (
                      <Loader2 size={11} className="animate-spin" />
                    ) : (
                      <Check size={11} />
                    )}
                    <span>
                      {isCurrentDraft ? 'Selected' : 'Select This Draft'}
                    </span>
                  </button>
                )}
            </div>
          </div>

          <select
            aria-label={`Select ${slotLabel}`}
            value={selectedRun.id}
            onChange={(e) => onSelectId(e.target.value)}
            className="w-full h-9 px-2.5 rounded-xl text-xs font-mono bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
          >
            {stageRuns.map((r) => {
              const rHandle = resolveRunAgentHandle(r)
              const rModel =
                r.model ||
                agents.find((a) => a.id === r.agent_id)?.model ||
                'default'
              return (
                <option key={r.id} value={r.id}>
                  Attempt #{r.attempt} · {rHandle} · {rModel} ({r.status})
                </option>
              )
            })}
          </select>

          <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-zinc-600 dark:text-zinc-400">
            <span className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800">
              {handle} · {runtimeName}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800">
              {modelName}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800">
              {formatUsd(selectedRun.cost)} ·{' '}
              {formatTokens(
                (selectedRun.input_tokens || 0) +
                  (selectedRun.output_tokens || 0)
              )}{' '}
              tok
            </span>
            <span className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800">
              {formatDurationMs(durationMs)}
            </span>
          </div>
        </div>

        {selectedRun.error && (
          <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs font-mono text-rose-700 dark:text-rose-300">
            {selectedRun.error}
          </div>
        )}

        {compareStage === 'ideate' && (
          <div className="flex flex-col gap-3 text-xs">
            {typeof out.title === 'string' && out.title.trim() && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-0.5">
                  Proposed Title
                </div>
                <div className="font-semibold text-zinc-900 dark:text-zinc-100">
                  {out.title}
                </div>
              </div>
            )}
            {typeof out.description === 'string' && out.description.trim() && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Summary
                </div>
                <MarkdownContent content={out.description} />
              </div>
            )}
            <div>
              <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                Specification
              </div>
              {typeof out.specification === 'string' &&
              out.specification.trim() ? (
                <div className="p-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800 max-h-80 overflow-y-auto">
                  <MarkdownContent content={out.specification} />
                </div>
              ) : (
                <p className="italic text-zinc-400">
                  No specification output recorded on this run.
                </p>
              )}
            </div>
            {criteriaList.length > 0 && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Acceptance Criteria ({criteriaList.length})
                </div>
                <ul className="list-disc list-inside space-y-1 text-zinc-800 dark:text-zinc-200">
                  {criteriaList.map((c, idx) => (
                    <li key={`${idx}-${c}`}>{c}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {compareStage === 'plan' && (
          <div className="flex flex-col gap-3 text-xs">
            <div>
              <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                Implementation Plan
              </div>
              {typeof out.plan === 'string' && out.plan.trim() ? (
                <div className="p-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800 max-h-80 overflow-y-auto">
                  <MarkdownContent content={out.plan} />
                </div>
              ) : (
                <p className="italic text-zinc-400">
                  No implementation plan recorded on this run.
                </p>
              )}
            </div>
            {planTasks.length > 0 && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Proposed Tasks ({planTasks.length})
                </div>
                <ol className="list-decimal list-inside space-y-1 text-zinc-800 dark:text-zinc-200">
                  {planTasks.map((t, idx) => (
                    <li key={idx}>
                      <span className="font-medium">
                        {String(t.title || `Task ${idx + 1}`)}
                      </span>
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        )}

        {compareStage === 'execute' && (
          <div className="flex flex-col gap-3 text-xs">
            {(execBranchName ||
              execCommitSha ||
              execCompletedTaskIds.length > 0) && (
              <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800 font-mono text-zinc-700 dark:text-zinc-200">
                {execBranchName && (
                  <span className="inline-flex items-center gap-1">
                    <GitBranch size={12} className="text-teal-500" />
                    <span>{execBranchName}</span>
                  </span>
                )}
                {execCommitSha && (
                  <span className="inline-flex items-center gap-1 text-zinc-500 dark:text-zinc-400">
                    <GitCommit size={12} />
                    <span>{execCommitSha.slice(0, 8)}</span>
                  </span>
                )}
                {execCompletedTaskIds.length > 0 && (
                  <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 font-sans font-semibold">
                    <ListChecks size={12} />
                    <span>
                      {execCompletedTaskIds.length} task
                      {execCompletedTaskIds.length === 1 ? '' : 's'} completed
                    </span>
                  </span>
                )}
              </div>
            )}

            <div>
              <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                Execution Summary
              </div>
              {execSummary ? (
                <div className="p-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800 max-h-80 overflow-y-auto">
                  <MarkdownContent content={execSummary} />
                </div>
              ) : (
                <p className="italic text-zinc-400">
                  No execution summary recorded on this run.
                </p>
              )}
            </div>

            {execCompletedTaskIds.length > 0 && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Completed Task IDs ({execCompletedTaskIds.length})
                </div>
                <div className="flex flex-wrap gap-1.5 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                  {execCompletedTaskIds.map((tid) => (
                    <span
                      key={tid}
                      className="px-2 py-0.5 rounded-md bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800"
                    >
                      {tid}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {execFiles.length > 0 && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Files Modified ({execFiles.length})
                </div>
                <ul className="space-y-0.5 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                  {execFiles.map((fp) => (
                    <li key={fp}>{fp}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {compareStage === 'review' && (
          <div className="flex flex-col gap-3 text-xs">
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-zinc-400">
                Verdict:
              </span>
              {selectedRun.status === 'succeeded' ? (
                out.approved !== false ? (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                    <Check size={11} />
                    <span>Approved</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/15 text-amber-800 dark:text-amber-300">
                    <AlertCircle size={11} />
                    <span>Changes Requested</span>
                  </span>
                )
              ) : (
                <span className="text-zinc-500">{selectedRun.status}</span>
              )}
            </div>
            {typeof out.summary_comment === 'string' &&
              out.summary_comment.trim() && (
                <div className="p-3 rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200/80 dark:border-zinc-800 max-h-72 overflow-y-auto">
                  <MarkdownContent content={out.summary_comment} />
                </div>
              )}
            {reviewFindings.length > 0 && (
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1">
                  Findings ({reviewFindings.length})
                </div>
                <ul className="list-disc list-inside space-y-1 text-zinc-800 dark:text-zinc-200">
                  {reviewFindings.map((f, idx) => (
                    <li key={`${idx}-${f}`}>{f}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400">
        <span>
          Read-only comparison of parallel or sequential second-opinion runs.
          Switching dropdowns does not modify the Seed.
        </span>
        {comparableStages.length > 1 && (
          <div className="inline-flex items-center gap-1 p-1 rounded-xl bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700">
            {comparableStages.map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => onSwitchCompareStage(st)}
                className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition cursor-pointer ${
                  compareStage === st
                    ? 'bg-white dark:bg-zinc-900 text-teal-600 dark:text-teal-400 shadow-2xs'
                    : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100'
                }`}
              >
                {STAGE_LABELS[st]} ({getAllStageRuns(st).length})
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
        {renderRunColumn('Run A', runA, onChangeCompareRunAId)}
        {renderRunColumn('Run B', runB, onChangeCompareRunBId)}
      </div>
    </div>
  )
}

export const SeedDraftCompareModal: React.FC<SeedDraftCompareModalProps> = (
  props
) => {
  if (!props.compareStage) return null

  return (
    <Modal
      isOpen={true}
      onClose={props.onClose}
      size="5xl"
      title={
        <span className="flex items-center gap-2">
          <Columns2 size={18} className="text-teal-500 shrink-0" />
          <span>Compare {STAGE_LABELS[props.compareStage]} Drafts</span>
        </span>
      }
    >
      <SeedDraftCompareBody {...props} />
    </Modal>
  )
}
