import React from 'react'
import { Check, Loader2, XCircle } from 'lucide-react'
import type { Run } from '../../../../types'

export interface SeedDraftPillsBarProps {
  runs: Run[]
  activeRunId: string | null
  selectingRunId: string | null
  canSelect: boolean
  title: string
  resolveRunAgentHandle: (run: Run) => string
  onSelectRun: (runId: string) => void
  includeUserDraft?: boolean
  isUserDraftActive?: boolean
  userDraftTitle?: string
  onSelectUserDraft?: () => void
}

export const SeedDraftPillsBar: React.FC<SeedDraftPillsBarProps> = ({
  runs,
  activeRunId,
  selectingRunId,
  canSelect,
  title,
  resolveRunAgentHandle,
  onSelectRun,
  includeUserDraft = false,
  isUserDraftActive = false,
  userDraftTitle,
  onSelectUserDraft,
}) => {
  return (
    <div
      className="inline-flex items-center gap-1 flex-wrap p-1 rounded-xl bg-zinc-100/90 dark:bg-zinc-800/80 border border-zinc-200/80 dark:border-zinc-700/80 max-w-full min-w-0"
      title={title}
    >
      {runs.map((r) => {
        const handle = resolveRunAgentHandle(r)
        const isSucceeded = r.status === 'succeeded'
        const isActive =
          r.status === 'running' ||
          r.status === 'starting' ||
          r.status === 'queued'
        const isFailed = r.status === 'failed' || r.status === 'timed_out'
        const isSelected = isSucceeded && activeRunId === r.id
        const isSelecting = selectingRunId === r.id

        if (isFailed) {
          return (
            <span
              key={r.id}
              title={r.error || `${handle} run failed`}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-mono font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20 max-w-full min-w-0 shrink-0 whitespace-nowrap"
            >
              <XCircle size={11} className="shrink-0" />
              <span className="max-w-[140px] sm:max-w-[160px] truncate">
                {handle}
              </span>
              <span className="text-xs shrink-0">Failed</span>
            </span>
          )
        }

        if (isActive) {
          return (
            <span
              key={r.id}
              title={`${handle} is running`}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-mono font-medium bg-sky-500/10 text-sky-700 dark:text-sky-300 border border-sky-500/20 max-w-full min-w-0 shrink-0 whitespace-nowrap"
            >
              <Loader2 size={11} className="animate-spin shrink-0" />
              <span className="max-w-[140px] sm:max-w-[160px] truncate">
                {handle}
              </span>
            </span>
          )
        }

        return (
          <button
            key={r.id}
            type="button"
            title={handle}
            disabled={!canSelect || Boolean(selectingRunId)}
            onClick={() => onSelectRun(r.id)}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-mono font-semibold transition max-w-full min-w-0 shrink-0 whitespace-nowrap ${
              isSelected
                ? 'bg-white dark:bg-zinc-900 text-teal-600 dark:text-teal-400 shadow-2xs border border-teal-500/30'
                : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100'
            } ${canSelect ? 'cursor-pointer' : 'cursor-default'}`}
          >
            {isSelecting ? (
              <Loader2 size={11} className="animate-spin shrink-0" />
            ) : isSelected ? (
              <Check size={11} className="text-teal-500 shrink-0" />
            ) : null}
            <span className="max-w-[140px] sm:max-w-[160px] truncate">
              {handle}
            </span>
          </button>
        )
      })}

      {includeUserDraft && onSelectUserDraft && (
        <button
          type="button"
          disabled={Boolean(selectingRunId)}
          onClick={onSelectUserDraft}
          title={userDraftTitle}
          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition cursor-pointer shrink-0 whitespace-nowrap ${
            isUserDraftActive
              ? 'bg-white dark:bg-zinc-900 text-teal-600 dark:text-teal-400 shadow-2xs border border-teal-500/30'
              : 'text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100'
          }`}
        >
          {selectingRunId === 'original' ? (
            <Loader2 size={11} className="animate-spin shrink-0" />
          ) : activeRunId === 'original' ? (
            <Check size={11} className="text-teal-500 shrink-0" />
          ) : null}
          <span>Your draft</span>
        </button>
      )}
    </div>
  )
}

