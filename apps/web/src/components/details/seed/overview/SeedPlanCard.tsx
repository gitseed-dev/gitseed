import React, { useState } from 'react'
import {
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Code2,
  Columns2,
  Edit3,
  Eye,
  Layers,
} from 'lucide-react'
import { Button, Card } from '@heroui/react'
import { MarkdownContent } from '../../../common/MarkdownContent'
import { SeedDraftPillsBar } from './SeedDraftPillsBar'
import {
  AgentEditingNote,
  SectionAgentStatus,
  editorRows,
  hasActiveTextSelection,
  isLongMarkdown,
  sectionCardClass,
} from './useJustUpdated'
import type { Run, Seed } from '../../../../types'

export interface SeedPlanCardProps {
  seed: Seed
  canEditPlan: boolean
  isPlanWorking: boolean
  workingHandle: string
  planUpdatedBy: string | null
  planCycleRuns: Run[]
  planAllRunsCount: number
  executeAllRunsCount: number
  showPlanDraftPills: boolean
  activePlanRunId: string | null
  selectingRunId: string | null
  resolveRunAgentHandle: (run: Run) => string
  onSelectPlanDraft: (runId: string) => void
  onOpenComparePlan: () => void
  onOpenCompareExecute: () => void
  isEditingPlan: boolean
  planDraft: string
  onChangePlanDraft: (val: string) => void
  isSavingPlan: boolean
  onStartEditPlan: () => void
  onCancelEditPlan: () => void
  onSavePlan: () => void
}

export const SeedPlanCard: React.FC<SeedPlanCardProps> = ({
  seed,
  canEditPlan,
  isPlanWorking,
  workingHandle,
  planUpdatedBy,
  planCycleRuns,
  planAllRunsCount,
  executeAllRunsCount,
  showPlanDraftPills,
  activePlanRunId,
  selectingRunId,
  resolveRunAgentHandle,
  onSelectPlanDraft,
  onOpenComparePlan,
  onOpenCompareExecute,
  isEditingPlan,
  planDraft,
  onChangePlanDraft,
  isSavingPlan,
  onStartEditPlan,
  onCancelEditPlan,
  onSavePlan,
}) => {
  const [isPlanCollapsed, setIsPlanCollapsed] = useState(false)
  const [showRawPlan, setShowRawPlan] = useState(false)
  const [isPlanExpandedFull, setIsPlanExpandedFull] = useState(false)

  const planIsLong = isLongMarkdown(seed.plan)

  return (
    <Card className={sectionCardClass(isPlanWorking)}>
      <div
        className={`flex flex-col gap-2.5 min-w-0 ${
          isPlanCollapsed && !isEditingPlan
            ? ''
            : 'pb-3 border-b border-zinc-100 dark:border-zinc-800'
        }`}
      >
        <div className="flex items-center justify-between gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setIsPlanCollapsed((prev) => !prev)}
            className="flex items-center gap-2.5 text-left cursor-pointer group min-w-0 flex-1"
          >
            <div className="w-8 h-8 rounded-xl bg-teal-500/10 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
              <Layers size={16} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 min-w-0">
                <h3 className="font-heading font-bold text-sm sm:text-base text-zinc-900 dark:text-zinc-100 truncate">
                  Implementation Plan
                </h3>
                <span className="text-zinc-400 group-hover:text-zinc-700 dark:group-hover:text-zinc-200 transition shrink-0">
                  {isPlanCollapsed && !isEditingPlan ? (
                    <ChevronRight size={16} />
                  ) : (
                    <ChevronDown size={16} />
                  )}
                </span>
              </div>
              <p
                className="text-xs text-zinc-500 dark:text-zinc-400 truncate"
                title="Step-by-step execution blueprint produced during the Plan stage"
              >
                Step-by-step execution blueprint produced during the Plan stage
              </p>
            </div>
          </button>

          <div className="flex items-center gap-1.5 shrink-0">
            <SectionAgentStatus
              working={isPlanWorking}
              handle={workingHandle}
              verb="planning"
              updatedBy={planUpdatedBy}
            />
            {seed.plan && !isEditingPlan && !isPlanCollapsed && (
              <button
                type="button"
                onClick={() => setShowRawPlan((prev) => !prev)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl text-xs font-medium text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer shrink-0 whitespace-nowrap"
                title={
                  showRawPlan
                    ? 'Switch to rendered Markdown'
                    : 'Switch to raw Markdown'
                }
              >
                {showRawPlan ? <Eye size={13} /> : <Code2 size={13} />}
                <span>{showRawPlan ? 'Rendered' : 'Raw'}</span>
              </button>
            )}
            {canEditPlan && !isEditingPlan && (
              <button
                type="button"
                onClick={() => {
                  setIsPlanCollapsed(false)
                  onStartEditPlan()
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl text-xs font-medium text-zinc-500 dark:text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer shrink-0 whitespace-nowrap"
              >
                <Edit3 size={13} />
                <span>Edit</span>
              </button>
            )}
          </div>
        </div>

        {(!isPlanCollapsed || isEditingPlan) &&
          (showPlanDraftPills ||
            planAllRunsCount >= 2 ||
            executeAllRunsCount >= 2) && (
            <div className="flex items-center justify-between gap-2 flex-wrap min-w-0">
              {showPlanDraftPills && (
                <SeedDraftPillsBar
                  runs={planCycleRuns}
                  activeRunId={activePlanRunId}
                  selectingRunId={selectingRunId}
                  canSelect={canEditPlan}
                  title={
                    canEditPlan
                      ? 'Pick a plan draft as the starting point, then edit before approving'
                      : 'Plan drafts'
                  }
                  resolveRunAgentHandle={resolveRunAgentHandle}
                  onSelectRun={onSelectPlanDraft}
                />
              )}

              {(planAllRunsCount >= 2 || executeAllRunsCount >= 2) && (
                <div className="flex items-center gap-2 flex-wrap shrink-0">
                  {planAllRunsCount >= 2 && (
                    <button
                      type="button"
                      onClick={onOpenComparePlan}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-semibold bg-teal-500/10 hover:bg-teal-500/20 text-teal-700 dark:text-teal-300 border border-teal-500/25 transition cursor-pointer shrink-0 whitespace-nowrap"
                      title="Compare Plan drafts side-by-side without changing the active plan"
                    >
                      <Columns2 size={13} className="shrink-0" />
                      <span>Compare Drafts ({planAllRunsCount})</span>
                    </button>
                  )}

                  {executeAllRunsCount >= 2 && (
                    <button
                      type="button"
                      onClick={onOpenCompareExecute}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-semibold bg-zinc-100 dark:bg-zinc-800 hover:bg-zinc-200/80 dark:hover:bg-zinc-700/80 text-zinc-700 dark:text-zinc-200 border border-zinc-200 dark:border-zinc-700 transition cursor-pointer shrink-0 whitespace-nowrap"
                      title="Compare Execute runs side-by-side"
                    >
                      <Columns2 size={13} className="shrink-0" />
                      <span>Compare Execute ({executeAllRunsCount})</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
      </div>

      {isPlanWorking && isEditingPlan && (
        <AgentEditingNote handle={workingHandle} />
      )}

      {(!isPlanCollapsed || (isEditingPlan && canEditPlan)) &&
        (isEditingPlan && canEditPlan ? (
          <div className="flex flex-col gap-3">
            <textarea
              rows={editorRows(planDraft)}
              value={planDraft}
              onChange={(e) => onChangePlanDraft(e.target.value)}
              placeholder="Outline files to modify, test strategy, and rollout sequence..."
              autoFocus
              className="w-full p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 resize-y"
            />
            <div className="flex items-center justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={onCancelEditPlan}
                className="rounded-xl text-xs font-semibold cursor-pointer"
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                size="sm"
                isDisabled={
                  isSavingPlan || planDraft.trim() === (seed.plan || '').trim()
                }
                onClick={onSavePlan}
                className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                <Check size={13} />
                <span>{isSavingPlan ? 'Saving...' : 'Save Plan'}</span>
              </Button>
            </div>
          </div>
        ) : seed.plan ? (
          <div
            onClick={(e) => {
              if (!canEditPlan || hasActiveTextSelection()) return
              const target = e.target as HTMLElement
              if (target.closest('a, button')) return
              setIsPlanCollapsed(false)
              onStartEditPlan()
            }}
            title={canEditPlan ? 'Click to edit implementation plan' : undefined}
            className={`flex flex-col min-w-0 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200 dark:border-zinc-700/80 overflow-hidden ${
              canEditPlan
                ? 'cursor-text hover:border-teal-500/40 transition-colors'
                : ''
            }`}
          >
            <div
              className={`relative p-4 min-w-0 overflow-hidden ${
                planIsLong && !isPlanExpandedFull ? 'max-h-60' : ''
              }`}
            >
              {showRawPlan ? (
                <pre className="text-xs sm:text-sm font-mono text-zinc-800 dark:text-zinc-200 whitespace-pre-wrap wrap-break-word overflow-x-auto max-w-full leading-relaxed">
                  {seed.plan}
                </pre>
              ) : (
                <MarkdownContent content={seed.plan} />
              )}
              {planIsLong && !isPlanExpandedFull && (
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-linear-to-t from-zinc-50 via-zinc-50/90 to-transparent dark:from-zinc-900 dark:via-zinc-900/90 dark:to-transparent"
                />
              )}
            </div>
            {planIsLong && (
              <button
                type="button"
                onClick={() => setIsPlanExpandedFull((prev) => !prev)}
                className="w-full py-2 px-4 border-t border-zinc-200/80 dark:border-zinc-700/70 bg-zinc-100/70 dark:bg-zinc-800/70 hover:bg-zinc-200/60 dark:hover:bg-zinc-800 text-xs font-semibold text-teal-600 dark:text-teal-400 flex items-center justify-center gap-1.5 transition cursor-pointer"
              >
                {isPlanExpandedFull ? (
                  <>
                    <ChevronUp size={14} />
                    <span>Show less</span>
                  </>
                ) : (
                  <>
                    <ChevronDown size={14} />
                    <span>Show full plan</span>
                  </>
                )}
              </button>
            )}
          </div>
        ) : (
          <p
            onClick={() => {
              if (canEditPlan) {
                setIsPlanCollapsed(false)
                onStartEditPlan()
              }
            }}
            className={`text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 italic ${
              canEditPlan
                ? 'cursor-pointer hover:text-teal-600 dark:hover:text-teal-400 transition'
                : ''
            }`}
          >
            The Plan stage agent will generate the implementation blueprint here
            {canEditPlan ? ', or click to write it.' : '.'}
          </p>
        ))}
    </Card>
  )
}

