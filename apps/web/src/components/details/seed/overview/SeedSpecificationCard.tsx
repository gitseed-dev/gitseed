import React, { useState } from 'react'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Code2,
  Columns2,
  Edit3,
  Eye,
  FileText,
  GripVertical,
  History,
  ListChecks,
  Plus,
  RotateCcw,
  X,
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

export interface SeedSpecificationCardProps {
  seed: Seed
  canEditSpec: boolean
  isSpecWorking: boolean
  workingHandle: string
  specUpdatedBy: string | null
  ideateAgentHandle: string
  maxAcceptanceCriteria: number
  ideateCycleRuns: Run[]
  ideateAllRunsCount: number
  showIdeateDraftPills: boolean
  activeIdeateRunId: string | null
  selectingRunId: string | null
  hasUserDraft: boolean
  hasOriginalRefinementDiff: boolean
  wasTitleRefined: boolean
  originalTitle: string | null
  originalDescription: string | null
  wasCriteriaRefined: boolean
  originalCriteria: string[]
  showOriginalSubmission: boolean
  onToggleOriginalSubmission: () => void
  isRestoringOriginal: boolean
  onRestoreOriginalSubmission: () => void
  onSelectIdeateDraft: (runIdOrOriginal: string) => void
  onOpenCompareIdeate: () => void
  resolveRunAgentHandle: (run: Run) => string
  isEditingSpec: boolean
  specDraft: string
  onChangeSpecDraft: (val: string) => void
  isSavingSpec: boolean
  onStartEditSpec: () => void
  onCancelEditSpec: () => void
  onSaveSpec: () => void
  isEditingCriteria: boolean
  criteriaDraft: string[]
  onChangeCriteriaDraft: React.Dispatch<React.SetStateAction<string[]>>
  isSavingCriteria: boolean
  onStartEditCriteria: () => void
  onCancelEditCriteria: () => void
  onSaveCriteria: () => void
}

export const SeedSpecificationCard: React.FC<SeedSpecificationCardProps> = ({
  seed,
  canEditSpec,
  isSpecWorking,
  workingHandle,
  specUpdatedBy,
  ideateAgentHandle,
  maxAcceptanceCriteria,
  ideateCycleRuns,
  ideateAllRunsCount,
  showIdeateDraftPills,
  activeIdeateRunId,
  selectingRunId,
  hasUserDraft,
  hasOriginalRefinementDiff,
  wasTitleRefined,
  originalTitle,
  originalDescription,
  wasCriteriaRefined,
  originalCriteria,
  showOriginalSubmission,
  onToggleOriginalSubmission,
  isRestoringOriginal,
  onRestoreOriginalSubmission,
  onSelectIdeateDraft,
  onOpenCompareIdeate,
  resolveRunAgentHandle,
  isEditingSpec,
  specDraft,
  onChangeSpecDraft,
  isSavingSpec,
  onStartEditSpec,
  onCancelEditSpec,
  onSaveSpec,
  isEditingCriteria,
  criteriaDraft,
  onChangeCriteriaDraft,
  isSavingCriteria,
  onStartEditCriteria,
  onCancelEditCriteria,
  onSaveCriteria,
}) => {
  const [isSpecSectionCollapsed, setIsSpecSectionCollapsed] = useState(false)
  const [isTechSpecCollapsed, setIsTechSpecCollapsed] = useState(false)
  const [isCriteriaCollapsed, setIsCriteriaCollapsed] = useState(false)
  const [showRawSpec, setShowRawSpec] = useState(false)
  const [isSpecExpandedFull, setIsSpecExpandedFull] = useState(false)
  const [draggedCriterionIdx, setDraggedCriterionIdx] = useState<number | null>(
    null
  )

  const specIsLong = isLongMarkdown(seed.specification)

  const handleMoveCriterion = (index: number, direction: -1 | 1) => {
    onChangeCriteriaDraft((prev) => {
      const targetIndex = index + direction
      if (targetIndex < 0 || targetIndex >= prev.length) return prev
      const next = [...prev]
      const [moved] = next.splice(index, 1)
      next.splice(targetIndex, 0, moved)
      return next
    })
  }

  return (
    <Card className={sectionCardClass(isSpecWorking)}>
      <div
        className={`flex flex-col gap-2.5 min-w-0 ${
          isSpecSectionCollapsed
            ? ''
            : 'pb-3 border-b border-zinc-100 dark:border-zinc-800'
        }`}
      >
        <div className="flex items-center justify-between gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setIsSpecSectionCollapsed((prev) => !prev)}
            className="flex items-center gap-2.5 text-left cursor-pointer group min-w-0 flex-1"
          >
            <div className="w-8 h-8 rounded-xl bg-teal-500/10 text-teal-600 dark:text-teal-400 flex items-center justify-center shrink-0">
              <FileText size={16} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 min-w-0">
                <h3 className="font-heading font-bold text-sm sm:text-base text-zinc-900 dark:text-zinc-100 truncate">
                  Specification &amp; Requirements
                </h3>
                <span className="text-zinc-400 group-hover:text-zinc-700 dark:group-hover:text-zinc-200 transition shrink-0">
                  {isSpecSectionCollapsed ? (
                    <ChevronRight size={16} />
                  ) : (
                    <ChevronDown size={16} />
                  )}
                </span>
              </div>
              <p
                className="text-xs text-zinc-500 dark:text-zinc-400 truncate"
                title="Problem summary, technical architecture, and scope constraints"
              >
                Problem summary, technical architecture, and scope constraints
              </p>
            </div>
          </button>

          <SectionAgentStatus
            working={isSpecWorking}
            handle={workingHandle}
            verb="drafting"
            updatedBy={specUpdatedBy}
          />
        </div>

        {!isSpecSectionCollapsed &&
          (showIdeateDraftPills || ideateAllRunsCount >= 2) && (
            <div className="flex items-center justify-between gap-2 flex-wrap min-w-0">
              {showIdeateDraftPills && (
                <SeedDraftPillsBar
                  runs={ideateCycleRuns}
                  activeRunId={activeIdeateRunId}
                  selectingRunId={selectingRunId}
                  canSelect={canEditSpec}
                  title={
                    canEditSpec
                      ? 'Pick a draft as the starting point, then edit before approving'
                      : 'Ideate drafts'
                  }
                  resolveRunAgentHandle={resolveRunAgentHandle}
                  onSelectRun={(runId) => onSelectIdeateDraft(runId)}
                  includeUserDraft={hasUserDraft}
                  isUserDraftActive={
                    activeIdeateRunId === 'original' ||
                    (!canEditSpec && showOriginalSubmission)
                  }
                  userDraftTitle={
                    canEditSpec
                      ? 'Use your draft from before Ideate as the starting point'
                      : 'Toggle viewing your draft from before Ideate'
                  }
                  onSelectUserDraft={() => onSelectIdeateDraft('original')}
                />
              )}

              {ideateAllRunsCount >= 2 && (
                <button
                  type="button"
                  onClick={onOpenCompareIdeate}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-semibold bg-teal-500/10 hover:bg-teal-500/20 text-teal-700 dark:text-teal-300 border border-teal-500/25 transition cursor-pointer shrink-0 whitespace-nowrap"
                  title="Compare Ideate drafts side-by-side without changing the active draft"
                >
                  <Columns2 size={13} className="shrink-0" />
                  <span>Compare Drafts ({ideateAllRunsCount})</span>
                </button>
              )}
            </div>
          )}
      </div>

      {isSpecWorking && (isEditingSpec || isEditingCriteria) && (
        <AgentEditingNote handle={workingHandle} />
      )}

      {!isSpecSectionCollapsed && (
        <>
          {(seed.description || hasOriginalRefinementDiff) && (
            <div className="flex flex-col gap-1.5 min-w-0">
              <div className="flex items-center justify-between gap-2 min-w-0">
                <span className="text-xs font-bold uppercase tracking-wider text-zinc-400 dark:text-zinc-500 shrink-0">
                  Summary
                </span>
                {hasOriginalRefinementDiff && !showIdeateDraftPills && (
                  <button
                    type="button"
                    onClick={onToggleOriginalSubmission}
                    title={`Refined by ${ideateAgentHandle} · ${
                      showOriginalSubmission
                        ? 'Hide your draft'
                        : 'View your draft'
                    }`}
                    className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-lg text-xs font-medium bg-zinc-100/80 dark:bg-zinc-800/80 text-zinc-600 dark:text-zinc-300 hover:text-teal-600 dark:hover:text-teal-400 border border-zinc-200/70 dark:border-zinc-700/70 transition cursor-pointer max-w-full min-w-0"
                  >
                    <History size={11} className="shrink-0" />
                    <span className="truncate">
                      Refined by {ideateAgentHandle} ·{' '}
                      {showOriginalSubmission
                        ? 'Hide your draft'
                        : 'View your draft'}
                    </span>
                  </button>
                )}
              </div>
              {seed.description && (
                <MarkdownContent content={seed.description} className="text-sm" />
              )}
              {hasOriginalRefinementDiff && showOriginalSubmission && (
                <div className="mt-1 p-3.5 rounded-xl bg-zinc-50/90 dark:bg-zinc-800/50 border border-zinc-200/80 dark:border-zinc-700/80 flex flex-col gap-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-zinc-600 dark:text-zinc-300 flex items-center gap-1.5">
                      <History
                        size={12}
                        className="text-teal-600 dark:text-teal-400"
                      />
                      <span>Your Draft (Before Ideate)</span>
                    </span>
                    {canEditSpec && (
                      <button
                        type="button"
                        disabled={isRestoringOriginal}
                        onClick={onRestoreOriginalSubmission}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-semibold text-teal-600 dark:text-teal-400 hover:bg-teal-500/10 transition cursor-pointer disabled:opacity-50"
                      >
                        <RotateCcw size={11} />
                        <span>
                          {isRestoringOriginal ? 'Restoring…' : 'Use your draft'}
                        </span>
                      </button>
                    )}
                  </div>
                  {wasTitleRefined && originalTitle && (
                    <div className="flex flex-col gap-0.5">
                      <span className="text-xs font-bold uppercase tracking-wider text-zinc-400">
                        Initial Title
                      </span>
                      <p className="text-zinc-700 dark:text-zinc-200 font-medium">
                        {originalTitle}
                      </p>
                    </div>
                  )}
                  {originalDescription && (
                    <div className="flex flex-col gap-0.5">
                      <span className="text-xs font-bold uppercase tracking-wider text-zinc-400">
                        Initial Summary
                      </span>
                      <MarkdownContent
                        content={originalDescription}
                        className="text-zinc-700 dark:text-zinc-300"
                      />
                    </div>
                  )}
                  {wasCriteriaRefined && originalCriteria.length > 0 && (
                    <div className="flex flex-col gap-1">
                      <span className="text-xs font-bold uppercase tracking-wider text-zinc-400">
                        Initial Acceptance Criteria ({originalCriteria.length})
                      </span>
                      <ul className="list-disc list-inside space-y-0.5 text-zinc-700 dark:text-zinc-300">
                        {originalCriteria.map((item, idx) => (
                          <li key={`${idx}-${item}`}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="flex flex-col gap-1.5 min-w-0">
            <div className="flex items-center justify-between gap-2 min-w-0">
              <button
                type="button"
                onClick={() => setIsTechSpecCollapsed((prev) => !prev)}
                className="inline-flex items-center gap-1 text-xs font-bold uppercase tracking-wider text-zinc-400 dark:text-zinc-500 hover:text-zinc-700 dark:hover:text-zinc-300 transition cursor-pointer min-w-0"
              >
                {isTechSpecCollapsed && !isEditingSpec ? (
                  <ChevronRight size={13} className="shrink-0" />
                ) : (
                  <ChevronDown size={13} className="shrink-0" />
                )}
                <span className="truncate">Technical Specification</span>
              </button>
              <div className="flex items-center gap-1.5 shrink-0">
                {seed.specification && !isTechSpecCollapsed && !isEditingSpec && (
                  <button
                    type="button"
                    onClick={() => setShowRawSpec((prev) => !prev)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-medium text-zinc-500 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer shrink-0 whitespace-nowrap"
                    title={
                      showRawSpec
                        ? 'Switch to rendered Markdown'
                        : 'Switch to raw Markdown'
                    }
                  >
                    {showRawSpec ? <Eye size={12} /> : <Code2 size={12} />}
                    <span>{showRawSpec ? 'Rendered' : 'Raw'}</span>
                  </button>
                )}
                {canEditSpec && !isEditingSpec && (
                  <button
                    type="button"
                    onClick={() => {
                      setIsTechSpecCollapsed(false)
                      onStartEditSpec()
                    }}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-medium text-zinc-500 dark:text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer shrink-0 whitespace-nowrap"
                  >
                    <Edit3 size={12} />
                    <span>Edit</span>
                  </button>
                )}
              </div>
            </div>
            {(!isTechSpecCollapsed || (isEditingSpec && canEditSpec)) &&
              (isEditingSpec && canEditSpec ? (
                <div className="flex flex-col gap-2.5">
                  <textarea
                    rows={editorRows(specDraft)}
                    value={specDraft}
                    onChange={(e) => onChangeSpecDraft(e.target.value)}
                    placeholder="Describe technical architecture, requirements, and scope constraints (Markdown supported)..."
                    autoFocus
                    className="w-full p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-xs sm:text-sm font-mono text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 resize-y"
                  />
                  <div className="flex items-center justify-end gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={onCancelEditSpec}
                      className="rounded-xl text-xs font-semibold cursor-pointer"
                    >
                      Cancel
                    </Button>
                    <Button
                      type="button"
                      variant="primary"
                      size="sm"
                      isDisabled={
                        isSavingSpec ||
                        specDraft.trim() === (seed.specification || '').trim()
                      }
                      onClick={onSaveSpec}
                      className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                    >
                      <Check size={13} />
                      <span>{isSavingSpec ? 'Saving...' : 'Save'}</span>
                    </Button>
                  </div>
                </div>
              ) : seed.specification ? (
                <div
                  onClick={(e) => {
                    if (!canEditSpec || hasActiveTextSelection()) return
                    const target = e.target as HTMLElement
                    if (target.closest('a, button')) return
                    setIsTechSpecCollapsed(false)
                    onStartEditSpec()
                  }}
                  title={canEditSpec ? 'Click to edit specification' : undefined}
                  className={`flex flex-col min-w-0 rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200 dark:border-zinc-700/80 overflow-hidden ${
                    canEditSpec
                      ? 'cursor-text hover:border-teal-500/40 transition-colors'
                      : ''
                  }`}
                >
                  <div
                    className={`relative p-4 min-w-0 overflow-hidden ${
                      specIsLong && !isSpecExpandedFull ? 'max-h-60' : ''
                    }`}
                  >
                    {showRawSpec ? (
                      <pre className="text-xs sm:text-sm font-mono text-zinc-800 dark:text-zinc-200 whitespace-pre-wrap wrap-break-word overflow-x-auto max-w-full leading-relaxed">
                        {seed.specification}
                      </pre>
                    ) : (
                      <MarkdownContent content={seed.specification} />
                    )}
                    {specIsLong && !isSpecExpandedFull && (
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-linear-to-t from-zinc-50 via-zinc-50/90 to-transparent dark:from-zinc-900 dark:via-zinc-900/90 dark:to-transparent"
                      />
                    )}
                  </div>
                  {specIsLong && (
                    <button
                      type="button"
                      onClick={() => setIsSpecExpandedFull((prev) => !prev)}
                      className="w-full py-2 px-4 border-t border-zinc-200/80 dark:border-zinc-700/70 bg-zinc-100/70 dark:bg-zinc-800/70 hover:bg-zinc-200/60 dark:hover:bg-zinc-800 text-xs font-semibold text-teal-600 dark:text-teal-400 flex items-center justify-center gap-1.5 transition cursor-pointer"
                    >
                      {isSpecExpandedFull ? (
                        <>
                          <ChevronUp size={14} />
                          <span>Show less</span>
                        </>
                      ) : (
                        <>
                          <ChevronDown size={14} />
                          <span>Show full specification</span>
                        </>
                      )}
                    </button>
                  )}
                </div>
              ) : (
                <p
                  onClick={() => {
                    if (canEditSpec) {
                      setIsTechSpecCollapsed(false)
                      onStartEditSpec()
                    }
                  }}
                  className={`text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 italic ${
                    canEditSpec
                      ? 'cursor-pointer hover:text-teal-600 dark:hover:text-teal-400 transition'
                      : ''
                  }`}
                >
                  No technical specification yet. {ideateAgentHandle} will draft
                  one during Ideate
                  {canEditSpec ? ', or click here to write it.' : '.'}
                </p>
              ))}
          </div>

          {/* Acceptance Criteria */}
          <div className="pt-2 border-t border-zinc-100 dark:border-zinc-800 flex flex-col gap-2.5 min-w-0">
            <div className="flex items-center justify-between gap-2 min-w-0">
              <button
                type="button"
                onClick={() => setIsCriteriaCollapsed((prev) => !prev)}
                className="text-xs font-bold uppercase tracking-wider text-zinc-400 dark:text-zinc-500 hover:text-zinc-700 dark:hover:text-zinc-300 transition flex items-center gap-1.5 cursor-pointer min-w-0"
              >
                {isCriteriaCollapsed && !isEditingCriteria ? (
                  <ChevronRight size={13} className="shrink-0" />
                ) : (
                  <ChevronDown size={13} className="shrink-0" />
                )}
                <ListChecks size={13} className="shrink-0" />
                <span className="truncate">
                  Acceptance Criteria ({seed.acceptance_criteria.length})
                </span>
              </button>
              {canEditSpec && !isEditingCriteria && (
                <button
                  type="button"
                  onClick={() => {
                    setIsCriteriaCollapsed(false)
                    onStartEditCriteria()
                  }}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-medium text-zinc-500 dark:text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition cursor-pointer shrink-0 whitespace-nowrap"
                >
                  <Edit3 size={12} />
                  <span>Edit</span>
                </button>
              )}
            </div>

            {(!isCriteriaCollapsed || (isEditingCriteria && canEditSpec)) &&
              (isEditingCriteria && canEditSpec ? (
                <div className="flex flex-col gap-2 min-w-0">
                  {criteriaDraft.map((criterion, idx) => (
                    <div
                      key={idx}
                      draggable
                      onDragStart={() => setDraggedCriterionIdx(idx)}
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={() => {
                        if (
                          draggedCriterionIdx === null ||
                          draggedCriterionIdx === idx
                        ) {
                          setDraggedCriterionIdx(null)
                          return
                        }
                        onChangeCriteriaDraft((prev) => {
                          const next = [...prev]
                          const [moved] = next.splice(draggedCriterionIdx, 1)
                          next.splice(idx, 0, moved)
                          return next
                        })
                        setDraggedCriterionIdx(null)
                      }}
                      onDragEnd={() => setDraggedCriterionIdx(null)}
                      className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border transition ${
                        draggedCriterionIdx === idx
                          ? 'border-teal-500 opacity-60'
                          : 'border-zinc-200 dark:border-zinc-700/80'
                      }`}
                    >
                      <span
                        className="text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200 cursor-grab active:cursor-grabbing shrink-0"
                        title="Drag to reorder"
                      >
                        <GripVertical size={14} />
                      </span>
                      <div className="flex items-center gap-0.5 shrink-0">
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => handleMoveCriterion(idx, -1)}
                          title="Move up"
                          className="p-1 rounded-md text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-zinc-200/60 dark:hover:bg-zinc-700/60 disabled:opacity-30 cursor-pointer disabled:cursor-default"
                        >
                          <ArrowUp size={12} />
                        </button>
                        <button
                          type="button"
                          disabled={idx === criteriaDraft.length - 1}
                          onClick={() => handleMoveCriterion(idx, 1)}
                          title="Move down"
                          className="p-1 rounded-md text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200 hover:bg-zinc-200/60 dark:hover:bg-zinc-700/60 disabled:opacity-30 cursor-pointer disabled:cursor-default"
                        >
                          <ArrowDown size={12} />
                        </button>
                      </div>
                      <input
                        type="text"
                        value={criterion}
                        onChange={(e) => {
                          const val = e.target.value
                          onChangeCriteriaDraft((prev) =>
                            prev.map((item, i) => (i === idx ? val : item))
                          )
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            onChangeCriteriaDraft((prev) => {
                              const next = [...prev]
                              next.splice(idx + 1, 0, '')
                              return next
                            })
                          }
                        }}
                        placeholder={`Criterion ${idx + 1}...`}
                        className="flex-1 min-w-0 bg-transparent text-xs sm:text-sm text-zinc-900 dark:text-zinc-100 focus:outline-none py-1"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          onChangeCriteriaDraft((prev) =>
                            prev.filter((_, i) => i !== idx)
                          )
                        }
                        title="Remove criterion"
                        className="p-1 rounded-md text-zinc-400 hover:text-rose-500 hover:bg-rose-500/10 transition cursor-pointer shrink-0"
                      >
                        <X size={13} />
                      </button>
                    </div>
                  ))}

                  {criteriaDraft.filter((c) => c.trim()).length >
                    maxAcceptanceCriteria && (
                    <div className="px-3 py-2 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2">
                      <AlertTriangle
                        size={13}
                        className="shrink-0 text-amber-500"
                      />
                      <span>
                        {criteriaDraft.filter((c) => c.trim()).length} criteria
                        (stage policy maximum for agents is{' '}
                        {maxAcceptanceCriteria}; people can still save more).
                      </span>
                    </div>
                  )}

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() =>
                        onChangeCriteriaDraft((prev) => [...prev, ''])
                      }
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-semibold text-teal-600 dark:text-teal-400 hover:bg-teal-500/10 transition cursor-pointer"
                    >
                      <Plus size={13} />
                      <span>Add criterion</span>
                    </button>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={onCancelEditCriteria}
                        className="rounded-xl text-xs font-semibold cursor-pointer"
                      >
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        variant="primary"
                        size="sm"
                        isDisabled={
                          isSavingCriteria ||
                          JSON.stringify(
                            criteriaDraft.map((c) => c.trim()).filter(Boolean)
                          ) === JSON.stringify(seed.acceptance_criteria)
                        }
                        onClick={onSaveCriteria}
                        className="rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                      >
                        <Check size={13} />
                        <span>{isSavingCriteria ? 'Saving...' : 'Save'}</span>
                      </Button>
                    </div>
                  </div>
                </div>
              ) : seed.acceptance_criteria.length === 0 ? (
                <p
                  onClick={() => {
                    if (canEditSpec) {
                      setIsCriteriaCollapsed(false)
                      onStartEditCriteria()
                    }
                  }}
                  className={`text-xs sm:text-sm text-zinc-500 dark:text-zinc-400 italic ${
                    canEditSpec
                      ? 'cursor-pointer hover:text-teal-600 dark:hover:text-teal-400 transition'
                      : ''
                  }`}
                >
                  No acceptance criteria defined yet
                  {canEditSpec ? '. Click to add criteria.' : '.'}
                </p>
              ) : (
                <div
                  onClick={(e) => {
                    if (!canEditSpec || hasActiveTextSelection()) return
                    const target = e.target as HTMLElement
                    if (target.closest('a, button')) return
                    setIsCriteriaCollapsed(false)
                    onStartEditCriteria()
                  }}
                  title={
                    canEditSpec
                      ? 'Click to edit or reorder acceptance criteria'
                      : undefined
                  }
                  className="flex flex-col gap-1.5 min-w-0"
                >
                  {seed.acceptance_criteria.map((criterion, idx) => (
                    <div
                      key={`${idx}-${criterion}`}
                      className={`px-3.5 py-2.5 min-w-0 overflow-hidden rounded-xl bg-zinc-50/80 dark:bg-zinc-800/40 border border-zinc-200 dark:border-zinc-700/80 flex items-start gap-2.5 text-xs sm:text-sm text-zinc-800 dark:text-zinc-200 ${
                        canEditSpec
                          ? 'cursor-text hover:border-teal-500/40 transition-colors'
                          : ''
                      }`}
                    >
                      <CheckCircle2
                        size={15}
                        className={`shrink-0 mt-0.5 ${
                          seed.status === 'merged'
                            ? 'text-emerald-500'
                            : 'text-teal-600 dark:text-teal-400'
                        }`}
                      />
                      <div className="min-w-0 flex-1 wrap-break-word">
                        <MarkdownContent content={criterion} />
                      </div>
                    </div>
                  ))}
                </div>
              ))}
          </div>
        </>
      )}
    </Card>
  )
}

