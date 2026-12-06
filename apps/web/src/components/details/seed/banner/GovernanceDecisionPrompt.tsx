import React from 'react'
import { Button } from '@heroui/react'
import { VoiceDictationButton } from '../../../common/VoiceDictationButton'
import type { ApprovalDecision, SeedStage } from '../../../../types'

export interface GovernanceDecisionPromptProps {
  activePrompt: 'approved' | 'changes_requested' | 'rejected'
  stage: SeedStage
  stageLabel: string
  returnsToExecuteOnChanges: boolean
  comment: string
  onChangeComment: React.Dispatch<React.SetStateAction<string>>
  defaultReviewRemediationComment: string
  isSubmitting: boolean
  onCancel: () => void
  onSubmit: (decision: ApprovalDecision) => void
}

export const GovernanceDecisionPrompt: React.FC<
  GovernanceDecisionPromptProps
> = ({
  activePrompt,
  stage,
  stageLabel,
  returnsToExecuteOnChanges,
  comment,
  onChangeComment,
  defaultReviewRemediationComment,
  isSubmitting,
  onCancel,
  onSubmit,
}) => {
  return (
    <div className="pt-3 border-t border-zinc-200/70 dark:border-zinc-700/70 flex flex-col gap-2.5">
      <label className="text-xs font-semibold text-zinc-800 dark:text-zinc-200">
        {activePrompt === 'approved'
          ? stage === 'merge'
            ? 'Confirm final approval to merge and finalize this seed (optional approval note):'
            : `Confirm approval to advance ${stageLabel} to the next stage (optional approval note):`
          : activePrompt === 'changes_requested'
            ? returnsToExecuteOnChanges
              ? 'Describe the fixes needed (creates a remediation task and returns this seed to Execute):'
              : 'Describe the changes needed before advancing:'
            : 'Provide a reason for rejecting and closing this seed:'}
      </label>
      <div className="flex flex-col sm:flex-row gap-2">
        <div className="relative flex-1 flex">
          <input
            type="text"
            value={comment}
            onChange={(e) => onChangeComment(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                onSubmit(activePrompt)
              }
            }}
            placeholder={
              activePrompt === 'approved'
                ? 'Optional approval note (or click Confirm to approve)...'
                : activePrompt === 'changes_requested'
                  ? 'e.g. Add test coverage for token bucket expiration edge cases...'
                  : 'e.g. Superseded by gateway-level rate limiting...'
            }
            autoFocus
            className="w-full h-10 px-3.5 pr-9 text-sm rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500"
          />
          <VoiceDictationButton
            className="absolute right-2 top-1/2 -translate-y-1/2"
            onTranscript={(spoken) =>
              onChangeComment((prev) =>
                prev.trim() ? `${prev.trim()} ${spoken}` : spoken
              )
            }
          />
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={onCancel}
            className="rounded-xl text-xs font-semibold cursor-pointer"
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="primary"
            size="sm"
            isDisabled={
              isSubmitting ||
              (activePrompt !== 'approved' &&
                !comment.trim() &&
                !(
                  activePrompt === 'changes_requested' &&
                  defaultReviewRemediationComment
                ))
            }
            onClick={() => onSubmit(activePrompt)}
            className={`rounded-xl text-xs font-semibold cursor-pointer ${
              activePrompt === 'rejected'
                ? 'bg-rose-600 hover:bg-rose-500 text-white'
                : ''
            }`}
          >
            {activePrompt === 'approved'
              ? stage === 'merge'
                ? 'Confirm Approve & Merge'
                : `Confirm Approve ${stageLabel}`
              : activePrompt === 'changes_requested'
                ? returnsToExecuteOnChanges
                  ? 'Send Back to Execute'
                  : 'Submit Changes Request'
                : 'Confirm Reject & Close'}
          </Button>
        </div>
      </div>
    </div>
  )
}

